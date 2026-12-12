"""Shadow-data evals (roadmap step 3.4): turn real corrections into
candidate eval scenarios so the set grows from what actually went wrong.

Two sources, both already recorded on events:
- owner-edited pairs: the agent proposed `draft`, the owner sent `reply`
  instead (`db.edited_events`);
- critic-revised pairs: the critic caught `draft` and the revised `reply`
  is what went out (`db.critic_revised_events`).

Each becomes a scenario in the scenarios.jsonl shape: `example_bad` is the
draft that was wrong, `example_good` is what was actually sent, and
`critic_flags` records which deterministic critic flags the bad draft
raises today (empty when the critic would not have caught it — those are
the interesting ones to review). Nothing is added automatically: the
owner reviews the export (`GET /api/shadow/export`), fixes checks/tags,
and pastes the lines worth keeping into scenarios.jsonl.

Pure functions over event dicts, like checks.py: no db, no config.
"""
MAX_HISTORY_TURNS = 12
MAX_TEXT_CHARS = 1000


def _clip(text: str | None) -> str:
    return (text or "").strip()[:MAX_TEXT_CHARS]


def scenario_from_event(ev: dict, history=(), scope: str = "personal",
                        source: str = "owner-edited") -> dict | None:
    """One candidate scenario from a draft/sent pair, or None when the pair
    is not usable (no incoming text, no draft, or draft == sent)."""
    incoming = _clip(ev.get("media_text") or ev.get("text"))
    bad = _clip(ev.get("draft"))
    good = _clip(ev.get("reply"))
    if not incoming or not bad or not good or bad == good:
        return None
    turns = [[role, _clip(text)] for role, text in history if _clip(text)][-MAX_HISTORY_TURNS:]
    # Which deterministic flags does the bad draft raise today? Imported
    # lazily: critic imports evals.checks, and this module must stay
    # importable from the API without a cycle at module load.
    import critic

    flags = critic.deterministic_flags(bad, incoming, [tuple(t) for t in turns], scope)
    return {
        "id": f"shadow_{ev['id']}",
        "tags": ["shadow", source],
        "scope": scope,
        "channel": ev.get("channel") or "dm",
        "history": turns,
        "incoming": incoming,
        "example_bad": bad,
        "example_good": good,
        "critic_flags": [f.code for f in flags],
        # Deliberately minimal checks: the owner adds register/must-mention
        # when reviewing. A personal reply asks at most one question.
        "checks": {"actions": ["reply"],
                   **({"max_questions": 1} if scope == "personal" else {})},
    }


def scenarios_from_pairs(pairs, scope: str = "personal") -> list[dict]:
    """pairs: [(event, history, source), ...] -> candidate scenarios,
    deduped by event id (an owner edit wins over a critic revision of the
    same event, since the owner had the last word)."""
    seen: set[int] = set()
    out = []
    for ev, history, source in pairs:
        if ev.get("id") in seen:
            continue
        scenario = scenario_from_event(ev, history, scope=scope, source=source)
        if scenario:
            seen.add(ev["id"])
            out.append(scenario)
    return out
