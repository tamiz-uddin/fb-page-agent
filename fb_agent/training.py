"""How the owner trains the agent beyond its knowledge and voice.

- scope: "personal" (a personal account: writes as the owner to friends, family and
  partner), "conversation" (a business Page handling the whole relationship: small
  talk, emotions, rapport) or "business" (business questions only).
- persona: free text on how the assistant should come across.
- rules: the owner's own instructions ("never promise same-day delivery").
- history: the recent conversation with the person, so replies continue it.
"""
import json
import time

import db

SCOPES = ("personal", "conversation", "business")
MAX_RULES = 50
HISTORY_TURNS = 12


def scope() -> str:
    value = db.get_setting("scope", "conversation")
    return value if value in SCOPES else "conversation"


def status() -> dict:
    return {"scope": scope(), "persona": db.get_setting("persona", ""), "rules": rules()}


def rules() -> list[str]:
    return json.loads(db.get_setting("owner_rules", "[]") or "[]")


def save(values: dict) -> dict:
    if values.get("scope") in SCOPES:
        db.set_setting("scope", values["scope"])
    if "persona" in values:
        db.set_setting("persona", (values["persona"] or "").strip()[:3000])
    if "rules" in values:
        cleaned = [r.strip()[:300] for r in values["rules"] if r and r.strip()][:MAX_RULES]
        db.set_setting("owner_rules", json.dumps(cleaned))
    return status()


def context() -> str:
    parts = []
    persona = db.get_setting("persona", "").strip()
    if persona:
        parts.append(f"\n\n<persona>\n{persona}\n</persona>")
    owner_rules = rules()
    if owner_rules:
        parts.append("\n\n<owner_rules>\n" + "\n".join(f"- {r}" for r in owner_rules) + "\n</owner_rules>")
    return "".join(parts)


def _clip(text: str | None, n: int = 500) -> str:
    # Head+tail: the actual question in a long message/transcript is usually
    # at the end; head-only clipping cut exactly the part to answer.
    text = (text or "").strip()
    if len(text) <= n:
        return text
    head = n * 2 // 3
    return text[:head] + " … " + text[-(n - head):]


AVOID_LINES = 4  # recent sent lines listed so the model does not repeat itself


def format_history(turns: list[tuple[str, str]], mode: str | None = None) -> str:
    """turns: (role, text) oldest first, role "them" (the other person) or "me" (the owner's side).

    Also appends an <avoid_repeating> section with the owner's most recent
    sent lines: models left to themselves re-ask the same question every
    turn ("valo achi, tui?" ... "tui?"), which reads as interrogation and
    kills the chat. Naming the lines explicitly stops that far better than
    a general "don't repeat yourself" instruction.
    """
    if not turns:
        return ""
    personal = (mode or scope()) == "personal"
    label = {"them": "Them" if personal else "Customer", "me": "Me" if personal else "Page"}
    # turns may carry a timestamp as third element; gap markers stop
    # yesterday's topic reading as the current thread.
    norm = [(t[0], t[1], t[2] if len(t) > 2 else None) for t in turns]
    recent = [(role, text, ts) for role, text, ts in norm[-HISTORY_TURNS * 2:]
              if text and text.strip()]
    lines = []
    prev_ts = None
    for role, text, ts in recent:
        if ts and prev_ts and ts - prev_ts > 6 * 3600:
            days = int((ts - prev_ts) // 86400)
            lines.append(f"— {days} day{'s' if days != 1 else ''} later —" if days
                         else "— later that day —")
        lines.append(f"{label[role]}: {_clip(text)}")
        if ts:
            prev_ts = ts
    out = "\n\n<conversation_so_far>\n" + "\n".join(lines) + "\n</conversation_so_far>"
    sent = [_clip(text, 160) for role, text, _ts in recent if role == "me"][-AVOID_LINES:]
    if sent:
        out += ("\n\n<avoid_repeating>\nYour most recent sent lines in this chat — do not ask the same "
                "question again or reuse this phrasing; react to what they said, add something, or "
                "branch to a new thread instead:\n"
                + "\n".join(f"- {line}" for line in sent) + "\n</avoid_repeating>")
    return out


def history_for(ev: dict) -> str:
    """The person's recent direct-message exchange before this event."""
    if ev["channel"] != "dm" or not ev.get("sender_id"):
        return ""
    since = time.time() - 30 * 86400
    turns: list[tuple[str, str]] = []
    for e in db.thread_events_before(ev["platform"], ev["sender_id"], ev["id"],
                                     channel="dm", limit=HISTORY_TURNS + 4):
        if e["created_at"] < since:
            continue
        if e.get("text"):
            said = e["text"]
            if e.get("media_text"):  # transcript/description, so follow-ups know the content
                said = e["media_text"] if said.strip() in ("[voice message]", "[image]") else f"{said}\n{e['media_text']}"
            turns.append(("them", said, e["created_at"]))
        # Only replies that actually went out. RESOLVED is deliberately not
        # here: resolving keeps the agent's unsent suggestion in `reply`, and
        # showing it as a "Me:" turn would tell the agent it said things that
        # were never sent. (A holding reply that was sent and later followed
        # up appears as the separate SENT follow-up event.)
        if (e.get("reply") and e["status"] in (db.SENT, db.FOLLOW_UP)
                and e.get("handled_by") and e.get("action") in (None, "reply")):
            turns.append(("me", e["reply"], e.get("updated_at") or e["created_at"]))
    return format_history(turns)
