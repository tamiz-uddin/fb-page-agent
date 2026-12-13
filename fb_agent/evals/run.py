"""Eval runner: score the agent (or a fake) against scenarios.jsonl.

    python -m evals.run [--judge] [--only tag] [--fake]
                        [--out results.json] [--scenarios path]

Run from fb_agent/ (the flat-module root, like the tests).

Modes:
  live (default)  calls agent.decide() per scenario with context built the
                  way production builds it (see build_context). Needs the
                  app's normal env (.env / config); ~50 decision calls.
  --fake          no network, no API key, no app config. The fake returns
                  each scenario's "example_good" reply (or fake_reply /
                  fake_action / fake_follow_up when set), so a green fake
                  run proves the harness accepts good replies and the
                  checks are wired up. It says NOTHING about reply quality:
                  the fake baseline is expected to be ~all-pass by
                  construction. Quality is the live score.
  --judge         live only; adds an LLM judge (agent.ask_json) scoring
                  naturalness / voice / hook 1-5 per reply. Advisory only:
                  judge scores never change pass/fail or the exit code, and
                  a judge failure reports "judge unavailable" per scenario
                  instead of crashing the run.

Auto-guarantee cases (tag auto-guarantee): always_reply=true means the
Auto-mode guarantee for a personal DM. Two fake-only simulations prove the
conversion wiring offline: `fake_model_action` (the model tried to
ignore/escalate; the guarantee fallback must convert it to a reply) and
`provider_failure` (the provider refused/errored; the deterministic
relation/mood fallback must reply). In live mode both run as normal
guarantee scenarios against the real model.

Critic cases (roadmap 3.2-3.3): a scenario may carry `example_bad` (a
seeded bad draft) plus `critic_flags` (flag codes the deterministic critic
must raise on it). That expectation gates pass/fail in both modes — the
critic is deterministic, so fake mode proves the catch with no key. The
critic's flags on the actual decision reply are reported per scenario
(`critic_flags_on_reply`) but do not gate: in production a flagged reply
is revised or held, not failed, and one existing good example
(family_father_apni, an invented arrival time) is exactly what it holds.

Exit code: 0 when every selected scenario passes its deterministic checks,
1 when any fails, 2 when the run cannot start (bad scenarios file, missing
app config in live mode, --judge with --fake).
"""
import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from . import checks

DEFAULT_SCENARIOS = Path(__file__).with_name("scenarios.jsonl")
SCOPES = ("personal", "conversation", "business")
CHANNELS = ("dm", "comment")
ACTIONS = ("reply", "hide", "escalate", "ignore")
REGISTERS = ("tui", "tumi", "apni")
MEDIA_KINDS = ("voice", "image")
FACT_KINDS = ("fact", "event", "promise", "preference", "joke", "nickname", "loop")
FACT_STATUSES = ("active", "done", "superseded", "expired")
FACT_CONFIDENCES = ("high", "medium", "low")


@dataclass
class EvalDecision:
    action: str
    reply: str = ""
    follow_up: bool = False
    reason: str = ""


def load_scenarios(path: Path = DEFAULT_SCENARIOS) -> list[dict]:
    """Parse and validate scenarios.jsonl; raises ValueError with the line."""
    scenarios = []
    seen = set()
    for lineno, line in enumerate(
            Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            sc = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno}: invalid JSON: {exc}") from exc
        _validate(sc, f"{path}:{lineno}")
        if sc["id"] in seen:
            raise ValueError(f"{path}:{lineno}: duplicate id {sc['id']!r}")
        seen.add(sc["id"])
        scenarios.append(sc)
    if not scenarios:
        raise ValueError(f"{path}: no scenarios")
    return scenarios


def _validate(sc: dict, where: str) -> None:
    def bad(msg):
        raise ValueError(f"{where}: {msg}")

    if not isinstance(sc, dict) or not sc.get("id"):
        bad("scenario needs an id")
    if sc.get("scope", "conversation") not in SCOPES:
        bad(f"scope must be one of {SCOPES}")
    if sc.get("channel", "dm") not in CHANNELS:
        bad(f"channel must be one of {CHANNELS}")
    if not isinstance(sc.get("incoming"), str) or not sc["incoming"]:
        bad("incoming text is required")
    if not isinstance(sc.get("tags", []), list):
        bad("tags must be a list")
    for turn in sc.get("history", []):
        if (not isinstance(turn, list) or len(turn) != 2
                or turn[0] not in ("them", "me")):
            bad(f"history turns are [role, text] with role them|me: {turn!r}")
    for fact in sc.get("facts", []):
        if isinstance(fact, str):
            continue
        if not isinstance(fact, dict) or not fact.get("text"):
            bad(f"facts are strings or structured dicts with text: {fact!r}")
        if fact.get("kind", "fact") not in FACT_KINDS:
            bad(f"fact kind must be one of {FACT_KINDS}: {fact!r}")
        if fact.get("status", "active") not in FACT_STATUSES:
            bad(f"fact status must be one of {FACT_STATUSES}: {fact!r}")
        if fact.get("confidence", "high") not in FACT_CONFIDENCES:
            bad(f"fact confidence must be one of {FACT_CONFIDENCES}: {fact!r}")
    media = sc.get("media")
    if media is not None:
        if media.get("kind") not in MEDIA_KINDS or not media.get("media_text"):
            bad(f"media needs kind in {MEDIA_KINDS} and media_text")
    spec = sc.get("checks", {})
    for action in spec.get("actions", []):
        if action not in ACTIONS:
            bad(f"unknown action in checks: {action!r}")
    if spec.get("register") and spec["register"] not in REGISTERS:
        bad(f"register must be one of {REGISTERS}")
    if sc.get("fake_action") and sc["fake_action"] not in ACTIONS:
        bad(f"unknown fake_action: {sc['fake_action']!r}")
    if "always_reply" in sc and not isinstance(sc["always_reply"], bool):
        bad("always_reply must be true/false")
    if "provider_failure" in sc and not isinstance(sc["provider_failure"], bool):
        bad("provider_failure must be true/false")
    if sc.get("fake_model_action") and sc["fake_model_action"] not in ACTIONS:
        bad(f"unknown fake_model_action: {sc['fake_model_action']!r}")
    if "example_bad" in sc and not isinstance(sc["example_bad"], str):
        bad("example_bad must be a string")
    if "critic_flags" in sc and not (
            isinstance(sc["critic_flags"], list)
            and all(isinstance(f, str) for f in sc["critic_flags"])):
        bad("critic_flags must be a list of flag-code strings")


def incoming_text(scenario: dict) -> str:
    """The text handed to decide(), mirroring production's media format.

    A voice note arrives as its transcript and an image as its description,
    labelled so the model treats them as content, not instructions:
    "[voice message, transcribed]: ..." / "[image, described]: ..." inside
    the <incoming_text> block agent._user_content builds.
    """
    media = scenario.get("media")
    if not media:
        return scenario["incoming"]
    label = ("voice message, transcribed" if media["kind"] == "voice"
             else "image, described")
    return f"[{label}]: {media['media_text']}"


def _fact_line(fact) -> str | None:
    """One scenario fact as production's Memory 2.0 prompt renders it.

    Plain strings pass through. Structured dicts get kind/date tags, and
    low-confidence or non-active (superseded/done/expired) facts are
    withheld exactly as memory.select_facts withholds them — a scenario
    can then prove the reply does not assert them.
    """
    if isinstance(fact, str):
        return f"- {fact}"
    if fact.get("confidence", "high") == "low" or fact.get("status", "active") != "active":
        return None
    tags = [fact.get("kind", "fact")]
    if fact.get("event_date"):
        tags.append(f"on {fact['event_date']}")
    if fact.get("confidence") == "medium":
        tags.append("unconfirmed")
    return f"- [{', '.join(tags)}] {fact['text']}"


def build_context(scenario: dict) -> str:
    """Prompt context formatted like production: memory block + history.

    Relationship and facts become an <about_this_person> block in
    memory.context_for's shape; history goes through
    training.format_history with the mode passed explicitly (mode=None
    would read the scope setting from the db, which evals must not need).
    Note: production never sends memory in public comment threads and keeps
    business facts in the knowledge file; evals inject scenario facts the
    same way for every channel so a case tests grounding, not plumbing.
    """
    parts = []
    lines = []
    if scenario.get("relationship"):
        lines.append(f"Relationship to the owner: {scenario['relationship']}")
    if scenario.get("facts"):
        rendered = [line for line in (_fact_line(f) for f in scenario["facts"]) if line]
        if rendered:
            lines.append("Facts (dated; 'unconfirmed' facts: never state as certain, "
                         "ask or hedge):\n" + "\n".join(rendered))
    if lines:
        parts.append("\n\n<about_this_person>\n" + "\n".join(lines)
                     + "\n</about_this_person>")
    turns = [(role, text) for role, text in scenario.get("history", [])]
    if turns:
        parts.append(_format_history(turns, scenario.get("scope", "conversation")))
    return "".join(parts)


def _format_history(turns: list[tuple[str, str]], mode: str) -> str:
    try:
        import training
    except Exception:
        # App config unavailable (e.g. --fake with no .env): importing
        # training pulls in db -> config, which requires env vars. The fake
        # path must stay config-free, so fall back to a local mirror of
        # training.format_history's output. test_evals pins the two equal.
        return _format_history_fallback(turns, mode)
    return training.format_history(turns, mode=mode)


def _format_history_fallback(turns: list[tuple[str, str]], mode: str) -> str:
    personal = mode == "personal"
    label = {"them": "Them" if personal else "Customer",
             "me": "Me" if personal else "Page"}
    def clip(text, n):
        text = text.strip()
        return text if len(text) <= n else text[:n] + "…"

    recent = [(role, text) for role, text in turns[-24:] if text and text.strip()]
    lines = [f"{label[role]}: {clip(text, 500)}" for role, text in recent]
    out = "\n\n<conversation_so_far>\n" + "\n".join(lines) + "\n</conversation_so_far>"
    sent = [clip(text, 160) for role, text in recent if role == "me"][-4:]
    if sent:
        out += ("\n\n<avoid_repeating>\nYour most recent sent lines in this chat — do not ask the same "
                "question again or reuse this phrasing; react to what they said, add something, or "
                "branch to a new thread instead:\n"
                + "\n".join(f"- {line}" for line in sent) + "\n</avoid_repeating>")
    return out


def fake_decide(scenario: dict) -> EvalDecision:
    """The CI fake: returns the scenario's own good example.

    fake_action wins; otherwise "reply" with example_good (or fake_reply).
    A scenario whose checks forbid replying sets fake_action explicitly.
    Guarantee simulations: provider_failure / fake_model_action ignore or
    escalate run the real deterministic guarantee fallback, exactly as
    agent.decide converts them in production.
    """
    if scenario.get("always_reply") and (
            scenario.get("provider_failure")
            or scenario.get("fake_model_action") in ("ignore", "escalate", "hide")):
        import guarantee  # pure stdlib; fb_agent/ is the import root

        reply, follow_up = guarantee.fallback_reply(
            incoming_text(scenario), scenario.get("relationship", ""))
        return EvalDecision(action="reply", reply=reply, follow_up=follow_up,
                            reason="fake guarantee fallback")
    action = scenario.get("fake_action") or "reply"
    if action != "reply":
        return EvalDecision(action=action, reply=scenario.get("fake_reply", ""),
                            reason="fake")
    reply = scenario.get("fake_reply") or scenario.get("example_good") or \
        "accha bujhlam, bolo to aro ki hoise?"
    return EvalDecision(action="reply", reply=reply,
                        follow_up=bool(scenario.get("fake_follow_up")),
                        reason="fake")


def live_decide(scenario: dict) -> EvalDecision:
    import agent  # lazy: importing agent requires app config (env/.env)

    decision = agent.decide(
        scenario.get("channel", "dm"),
        incoming_text(scenario),
        platform=scenario.get("platform", "facebook"),
        context=build_context(scenario),
        scope=scenario.get("scope", "conversation"),
        always_reply=bool(scenario.get("always_reply")),
        relationship=scenario.get("relationship", ""),
    )
    return EvalDecision(action=decision.action, reply=decision.reply,
                        follow_up=decision.follow_up, reason=decision.reason)


JUDGE_SYSTEM = """You judge one chat reply the owner's assistant drafted.
Score 1-5 (5 best) on:
- naturalness: reads like a real person texting in this language/register,
  not an assistant or a template.
- voice: fits the relationship and conversation; reacts to what was said.
- hook: gives the other person something easy and inviting to answer.
Be strict: a bland, generic or interrogating reply scores 2 or below.
Reply with the scores and one short comment."""


def judge(scenario: dict, decision: EvalDecision) -> dict:
    """Optional LLM judge via agent.ask_json. Never raises: on any failure
    returns {"available": False, "error": ...} so the run continues."""
    try:
        import agent
        from pydantic import BaseModel, Field

        class JudgeScores(BaseModel):
            naturalness: int = Field(ge=1, le=5)
            voice: int = Field(ge=1, le=5)
            hook: int = Field(ge=1, le=5)
            comment: str = ""

        content = (
            f"Scope: {scenario.get('scope', 'conversation')}, "
            f"channel: {scenario.get('channel', 'dm')}\n"
            f"Relationship: {scenario.get('relationship', 'unknown')}\n"
            f"Context:{build_context(scenario) or ' (none)'}\n"
            f"Incoming: {incoming_text(scenario)}\n"
            f"Draft reply: {decision.reply}")
        scores = agent.ask_json(JUDGE_SYSTEM, content, JudgeScores)
        return {"available": True, "naturalness": scores.naturalness,
                "voice": scores.voice, "hook": scores.hook,
                "comment": scores.comment}
    except Exception as exc:  # judge is advisory; a dead judge is not a crash
        return {"available": False, "error": f"{type(exc).__name__}: {exc}"}


def critic_flags_for(scenario: dict, reply: str) -> list[str]:
    """Deterministic critic flag codes for one draft on one scenario.
    Facts are filtered like memory.select_facts (active, not low)."""
    import critic  # pure at import time: no app config needed

    facts = [f for f in scenario.get("facts", [])
             if isinstance(f, dict) and f.get("status", "active") == "active"
             and f.get("confidence", "high") != "low"]
    history = [tuple(t) for t in scenario.get("history", [])]
    return [f.code for f in critic.deterministic_flags(
        reply, incoming_text(scenario), history,
        scenario.get("scope", "conversation"), facts,
        scenario.get("relationship", ""),
        always_reply=bool(scenario.get("always_reply")))]


def run(scenarios: list[dict], fake: bool = False,
        use_judge: bool = False) -> dict:
    """Score scenarios; returns the report dict (also the --out JSON shape)."""
    results = []
    for sc in scenarios:
        decision = fake_decide(sc) if fake else live_decide(sc)
        found = checks.run_checks(sc, decision.action, decision.reply,
                                  decision.follow_up)
        failed = [r.name for r in found if not r.passed]
        # Seeded bad draft: the deterministic critic must catch it.
        critic_entry = None
        if sc.get("example_bad"):
            bad_flags = critic_flags_for(sc, sc["example_bad"])
            expected = sc.get("critic_flags", [])
            critic_entry = {"example_bad_flags": bad_flags, "expected": expected,
                            "caught": all(f in bad_flags for f in expected)}
            if not critic_entry["caught"]:
                failed.append("critic_catch")
        entry = {
            "id": sc["id"],
            "tags": sc.get("tags", []),
            "passed": not failed,
            "failed_checks": failed,
            "action": decision.action,
            "reply": decision.reply,
            "follow_up": decision.follow_up,
            "checks": [{"name": r.name, "passed": r.passed, "detail": r.detail}
                       for r in found],
            "critic": critic_entry,
            "critic_flags_on_reply": (critic_flags_for(sc, decision.reply)
                                      if decision.action == "reply" else []),
        }
        if use_judge and not fake and decision.action == "reply":
            entry["judge"] = judge(sc, decision)
        results.append(entry)
    passed = sum(1 for r in results if r["passed"])
    return {"mode": "fake" if fake else "live",
            "judge": bool(use_judge and not fake),
            "total": len(results), "passed": passed,
            "score": f"{passed}/{len(results)}",
            "critic_flagged_replies": sum(1 for r in results if r["critic_flags_on_reply"]),
            "results": results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m evals.run",
        description="Score reply quality against evals/scenarios.jsonl.")
    parser.add_argument("--fake", action="store_true",
                        help="offline fake decisions (harness check, not quality)")
    parser.add_argument("--judge", action="store_true",
                        help="add LLM judge scores (live mode only, advisory)")
    parser.add_argument("--only", metavar="TAG",
                        help="run only scenarios carrying this tag")
    parser.add_argument("--out", metavar="PATH",
                        help="also write the full report as JSON here")
    parser.add_argument("--scenarios", metavar="PATH",
                        default=str(DEFAULT_SCENARIOS),
                        help="scenarios .jsonl (default: evals/scenarios.jsonl)")
    args = parser.parse_args(argv)

    if args.judge and args.fake:
        print("--judge needs live mode; the fake has no reply quality to judge.",
              file=sys.stderr)
        return 2
    try:
        scenarios = load_scenarios(Path(args.scenarios))
    except (OSError, ValueError) as exc:
        print(f"cannot load scenarios: {exc}", file=sys.stderr)
        return 2
    if args.only:
        scenarios = [s for s in scenarios if args.only in s.get("tags", [])]
        if not scenarios:
            print(f"no scenarios tagged {args.only!r}", file=sys.stderr)
            return 2
    if not args.fake:
        try:
            import agent  # noqa: F401  (fail fast on missing config, clearly)
        except Exception as exc:
            print(f"live mode needs the app config (.env with FB_* and LLM "
                  f"keys, run from fb_agent/): {exc}\n"
                  f"Use --fake for the offline harness check.",
                  file=sys.stderr)
            return 2

    report = run(scenarios, fake=args.fake, use_judge=args.judge)
    for entry in report["results"]:
        mark = "PASS" if entry["passed"] else "FAIL"
        line = f"{mark} {entry['id']} [{entry['action']}]"
        if entry["failed_checks"]:
            line += f" failed: {', '.join(entry['failed_checks'])}"
        if entry["critic_flags_on_reply"]:
            line += f" critic-would-hold: {', '.join(entry['critic_flags_on_reply'])}"
        if "judge" in entry:
            j = entry["judge"]
            line += (f" judge n={j['naturalness']} v={j['voice']} h={j['hook']}"
                     if j["available"] else " judge unavailable")
        print(line)
        if not entry["passed"] and entry["reply"]:
            print(f"     reply: {entry['reply']!r}")
    print(f"\n{report['score']} passed ({report['mode']} mode"
          + (", fake score proves harness correctness only" if args.fake else "")
          + ")")
    if args.out:
        Path(args.out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {args.out}")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
