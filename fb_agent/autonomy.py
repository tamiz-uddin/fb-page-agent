"""How much the agent may do on its own, and the safety limits around it.

- Trust levels per topic: "auto" (send when the agent is confident), "review"
  (always ask the owner) or "default" (follow the global mode).
- Low-confidence answers always wait for the owner.
- Per-person limit: at most N automatic replies to one person per hour.
- Circuit breaker: several failed sends in a few minutes switch the global
  mode to review and tell the owner.
- Always-reply (owner opt-in, off by default, personal DMs): every genuine
  message gets a sent reply — trust rules, low confidence, the per-person
  rate limit, review mode and a critic hold no longer wait for approval.
  Dry-run still blocks (it is the owner's test switch), and per-person
  pause / sleep-hours queue are enforced in app.py, not here.
"""
import json
import logging
import time

import bus
import critic
import db
from agent import TOPICS, Decision

log = logging.getLogger("fb_agent.autonomy")

RULES = ("default", "auto", "review")
# Every topic follows the global mode until the owner says otherwise. The agent itself never decides
# money matters: it sends a holding reply and flags a follow-up (see agent.SYSTEM_PROMPT).
DEFAULT_TRUST: dict[str, str] = {}
BREAKER_ERRORS = 3
BREAKER_WINDOW = 600


def always_reply_enabled() -> bool:
    """Owner opt-in; dashboard value wins, ALWAYS_REPLY_ENABLED is the default."""
    import config

    raw = db.get_setting("always_reply_enabled")
    return (raw == "true") if raw is not None else config.settings.always_reply_enabled


def settings() -> dict:
    trust = {**DEFAULT_TRUST, **json.loads(db.get_setting("trust", "{}") or "{}")}
    return {
        "trust": {t: trust.get(t, "default") for t in TOPICS},
        "rate_limit_per_hour": int(db.get_setting("rate_limit_per_hour", "5")),
        "memory_enabled": db.get_setting("memory_enabled", "true") == "true",
        # Memory 2.0 (structured facts/loops/recall): off until the owner opts in.
        "memory2_enabled": db.get_setting("memory2_enabled", "false") == "true",
        "voice_enabled": db.get_setting("voice_enabled", "true") == "true",
        "always_reply_enabled": always_reply_enabled(),
        "digest_enabled": db.get_setting("digest_enabled", "true") == "true",
        "digest_hour": int(db.get_setting("digest_hour", "21")),
        # Self-check critic (Phase 3): off by default, personal DMs first,
        # LLM calls capped per day. See critic.py.
        **critic.settings(),
        "critic_llm_calls_today": critic.llm_calls_today(),
    }


def save(values: dict) -> dict:
    """Save owner-chosen settings. A trust level the owner sets by hand is
    remembered as manual: learn_from_edits will not override it. Setting a
    topic back to 'default' hands it back to learning."""
    if "trust" in values:
        trust = {t: r for t, r in values["trust"].items() if t in TOPICS and r in RULES}
        db.set_setting("trust", json.dumps(trust))
        manual = _manual_trust()
        for topic, rule in trust.items():
            if rule == "default":
                manual.pop(topic, None)
            else:
                manual[topic] = time.time()
        db.set_setting("trust_manual", json.dumps(manual))
    if "rate_limit_per_hour" in values:
        db.set_setting("rate_limit_per_hour", str(max(0, min(int(values["rate_limit_per_hour"]), 100))))
    if "digest_hour" in values:
        db.set_setting("digest_hour", str(max(0, min(int(values["digest_hour"]), 23))))
    for key in ("memory_enabled", "memory2_enabled", "voice_enabled", "digest_enabled",
                "always_reply_enabled"):
        if key in values:
            db.set_setting(key, "true" if values[key] else "false")
    critic.save(values)
    return settings()


def may_send(decision: Decision, mode: str, ev: dict,
             critic_verdict: str | None = None,
             always_reply: bool = False) -> tuple[bool, str | None]:
    """Whether the agent may carry out a reply/hide itself. Returns (send, note for the owner).

    A critic "escalate" verdict (Phase 3) forces owner review regardless of
    trust rule or mode; "ok"/"revised" leave the normal rules in charge.

    always_reply (owner opt-in, personal DMs only — the caller scopes it):
    a reply sends without approval whatever the trust rule, confidence,
    rate limit, review mode or critic verdict say. Dry-run still blocks:
    it is the owner's explicit test switch, and Always-reply must never
    turn a test into a real send. Hides keep the normal rules.
    """
    if mode == "dry_run":
        return False, None
    if always_reply and decision.action == "reply":
        return True, None
    if critic_verdict == "escalate":
        return False, "The self-check held this reply for you."
    cfg = settings()
    rule = cfg["trust"].get(decision.topic, "default")
    send = mode == "auto"
    note = None
    if rule == "review" and send:
        send, note = False, f"Topic '{decision.topic}' is set to always ask you."
    elif rule == "auto" and decision.confidence == "high":
        send = True
    if send and decision.confidence == "low":
        send, note = False, "The agent was not confident."
    limit = cfg["rate_limit_per_hour"]
    if send and limit and ev.get("sender_id"):
        recent = db.agent_replies_since(ev["platform"], ev["sender_id"], time.time() - 3600)
        if recent >= limit:
            send, note = False, f"Already {recent} automatic replies to this person in the last hour."
    return send, note


EDIT_MIN_SAMPLES = 5
EDIT_RATE = 0.5
EDIT_WINDOW_DAYS = 90  # only recent rewrites teach; ancient history must not re-flip a topic


def _manual_trust() -> dict:
    try:
        manual = json.loads(db.get_setting("trust_manual", "{}") or "{}")
    except ValueError:
        return {}
    return manual if isinstance(manual, dict) else {}


def learn_from_edits() -> list[str]:
    """Topics the owner keeps rewriting become 'review' automatically. Returns the changed topics.

    The rate is rewrites / agent-drafted replies (see db.topic_edit_stats),
    over the last EDIT_WINDOW_DAYS only, and a trust level the owner set by
    hand is never overridden — otherwise un-learning a topic in Settings
    would silently re-flip on the next edit, forever.
    """
    edits, drafted = db.topic_edit_stats(since=time.time() - EDIT_WINDOW_DAYS * 86400)
    trust = dict(settings()["trust"])
    manual = _manual_trust()
    changed = []
    for topic, n in drafted.items():
        if topic in manual and trust.get(topic) != "default":
            continue  # the owner decided this one themselves
        if n >= EDIT_MIN_SAMPLES and edits.get(topic, 0) / n >= EDIT_RATE and trust.get(topic) != "review":
            trust[topic] = "review"
            changed.append(topic)
    if changed:
        db.set_setting("trust", json.dumps(trust))
        bus.publish("settings", {"trust": {t: "review" for t in changed}, "by": "learned from your edits"})
        log.info("Learned from edits: these topics now always ask you first: %s", ", ".join(changed))
    return changed


def check_breaker(current_mode: str) -> bool:
    """After a failed send: too many failures recently switch auto mode to review. Returns True if tripped."""
    if current_mode != "auto" or db.errors_since(time.time() - BREAKER_WINDOW) < BREAKER_ERRORS:
        return False
    db.set_setting("mode", "review")
    bus.publish("settings", {"mode": "review", "by": "safety"})
    log.warning("Circuit breaker: %d failed sends in %d s, switched to review mode", BREAKER_ERRORS, BREAKER_WINDOW)
    import telegram_bot

    try:
        if telegram_bot.enabled() and telegram_bot.owner_chat_id() is not None:
            telegram_bot.send("Several replies failed to send in the last few minutes, so I switched to "
                              "<b>Review first</b>. Check Settings > Connection health, then send /resume.")
    except Exception:
        pass
    return True
