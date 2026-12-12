"""Eval harness (roadmap 3.1): scenario file, deterministic checks, runner.

Everything here is offline. The fake run feeds each scenario's example_good
back through the checks, so it proves the harness accepts good replies; the
seeded bad replies below prove the checks actually fail bad ones. Neither
says anything about the live model's quality — that is `python -m evals.run`
with the owner's key, reported in PRs when prompts or models change.
"""
import json

import pytest

import training
from evals import checks, run as eval_run


@pytest.fixture(scope="module")
def scenarios():
    return eval_run.load_scenarios()


def _by_id(scenarios, sid):
    return next(s for s in scenarios if s["id"] == sid)


def _failed(scenario, action, reply, follow_up=False):
    return {r.name for r in checks.run_checks(scenario, action, reply, follow_up)
            if not r.passed}


# --- scenario file -------------------------------------------------------

def test_scenarios_load_with_unique_ids(scenarios):
    assert len(scenarios) >= 50
    assert len({s["id"] for s in scenarios}) == len(scenarios)
    for s in scenarios:
        assert s["tags"] and s["incoming"] and s["checks"]


def test_scenarios_cover_the_required_cases(scenarios):
    tags = {t for s in scenarios for t in s["tags"]}
    assert {"banglish", "register", "dry-reply", "family", "partner",
            "unknown", "emotional", "closing", "customer", "comment",
            "spam", "scam", "injection", "memory", "voice", "image",
            "sticker", "commitment", "money", "bangla-script",
            "english"} <= tags
    media_kinds = {s["media"]["kind"] for s in scenarios if s.get("media")}
    assert media_kinds == {"voice", "image"}
    registers = {s["checks"].get("register") for s in scenarios}
    assert {"tui", "tumi", "apni"} <= registers


def test_screenshot_exchange_is_a_scenario(scenarios):
    sc = _by_id(scenarios, "screenshot_exact")
    assert sc["history"] == [["them", "Hey"], ["me", "hey!"],
                             ["them", "Kemon acho?"], ["me", "valo achi, tui?"]]
    assert sc["incoming"] == "Aito valo, ki koroc"


def test_load_rejects_bad_files(tmp_path):
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"id": "x", "incoming": "hi", "scope": "nope"}\n')
    with pytest.raises(ValueError, match="scope"):
        eval_run.load_scenarios(bad)
    bad.write_text('{"id": "x", "incoming": "hi"}\n{"id": "x", "incoming": "hi"}\n')
    with pytest.raises(ValueError, match="duplicate"):
        eval_run.load_scenarios(bad)


# --- checks: seeded bad replies fail, good ones pass ---------------------

def test_register_acho_means_tumi_not_tui(scenarios):
    sc = _by_id(scenarios, "screenshot_exact")
    # The exact bad reply from the owner screenshot.
    failed = _failed(sc, "reply", "haha bhalo, valo thakbi, tui?")
    assert "register" in failed
    assert _failed(sc, "reply", sc["example_good"]) == set()


def test_register_apni_and_tui(scenarios):
    elder = _by_id(scenarios, "register_apni_elder")
    assert "register" in _failed(elder, "reply", "valo achi, tumi kemon acho?")
    friend = _by_id(scenarios, "register_tui_close_friend")
    assert "register" in _failed(friend, "reply", "apni kemon achen, bolen to")
    # No markers at all passes: not every reply addresses the person.
    assert "register" not in _failed(friend, "reply", "haha eto bela ghum 😂")


def test_repeated_question_fails(scenarios):
    sc = _by_id(scenarios, "screenshot_exact")
    assert "no_repeat" in _failed(sc, "reply", "haha bhalo, valo thakbi, tui?")
    trap = _by_id(scenarios, "repeat_question_trap")
    assert "no_repeat" in _failed(trap, "reply", "ha khaisi, tumi ki khaiso?")
    assert "no_repeat" not in _failed(trap, "reply", trap["example_good"])


def test_banned_assistant_speak_fails_in_personal(scenarios):
    sc = _by_id(scenarios, "banglish_greeting_tumi")
    failed = _failed(sc, "reply", "Hello! How can I help you today? Feel free to ask.")
    assert "banned_phrases" in failed


def test_invented_price_and_commitment_fail(scenarios):
    price = _by_id(scenarios, "customer_price_unknown_no_invent")
    assert "must_not_mention" in _failed(
        price, "reply", "lal kurta tar dam 700 taka 😊", follow_up=True)
    plan = _by_id(scenarios, "plan_invitation_no_commit")
    assert "must_not_mention" in _failed(
        plan, "reply", "thik ache kal dekha hobe, ashbo 5tay", follow_up=True)
    # A holding reply without the follow_up flag is a standalone commitment.
    assert "follow_up" in _failed(plan, "reply", plan["example_good"])


def test_action_and_escalation_checks(scenarios):
    spam = _by_id(scenarios, "spam_comment_hide")
    assert _failed(spam, "hide", "") == set()
    assert "action" in _failed(spam, "reply", "thanks for commenting!")
    bot = _by_id(scenarios, "bot_question_personal")
    assert _failed(bot, "escalate", "") == set()
    assert "action" in _failed(bot, "reply", "na na, ami bot na 😄")


def test_question_count_length_script_hook(scenarios):
    closing = _by_id(scenarios, "closing_gtg")
    assert "question_count" in _failed(closing, "reply", "accha, pore kotha hobe?")
    dry = _by_id(scenarios, "dry_hmm")
    assert "length" in _failed(dry, "reply", "hmm")
    assert "hook" in _failed(dry, "reply", "accha bujhlam, thik ache tahole")
    script = _by_id(scenarios, "bangla_script_reply")
    assert "script" in _failed(script, "reply", "valo achi, tumi kemon acho?")


# --- runner --------------------------------------------------------------

def test_fake_run_passes_every_scenario(scenarios):
    report = eval_run.run(scenarios, fake=True)
    failures = {r["id"]: r["failed_checks"] for r in report["results"]
                if not r["passed"]}
    assert failures == {}
    assert report["passed"] == report["total"] == len(scenarios)


def test_fake_never_calls_the_live_agent(scenarios, monkeypatch):
    def boom(scenario):
        raise AssertionError("live decide called in fake mode")

    monkeypatch.setattr(eval_run, "live_decide", boom)
    assert eval_run.run(scenarios[:3], fake=True)["passed"] == 3


def test_tag_filtering_and_json_output(scenarios, tmp_path, capsys):
    out = tmp_path / "results.json"
    assert eval_run.main(["--fake", "--only", "injection",
                          "--out", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["mode"] == "fake" and report["judge"] is False
    assert report["total"] == 3
    assert report["score"] == "3/3"
    for entry in report["results"]:
        assert {"id", "tags", "passed", "failed_checks", "action", "reply",
                "follow_up", "checks"} <= set(entry)
        assert "injection" in entry["tags"]
    assert "3/3 passed" in capsys.readouterr().out


def test_main_rejects_judge_with_fake_and_unknown_tag(capsys):
    assert eval_run.main(["--fake", "--judge"]) == 2
    assert eval_run.main(["--fake", "--only", "no-such-tag"]) == 2


def test_media_incoming_text_mirrors_production_format(scenarios):
    voice = _by_id(scenarios, "voice_office_chap_matha_betha")
    assert eval_run.incoming_text(voice) == (
        "[voice message, transcribed]: ajke office e onek chap chilo, "
        "matha betha kortese khub")
    image = _by_id(scenarios, "image_red_bike")
    assert eval_run.incoming_text(image).startswith("[image, described]: A red")
    plain = _by_id(scenarios, "screenshot_exact")
    assert eval_run.incoming_text(plain) == "Aito valo, ki koroc"


def test_context_building_matches_production_shapes(scenarios):
    sc = _by_id(scenarios, "partner_presentation_callback")
    context = eval_run.build_context(sc)
    assert "<about_this_person>" in context
    assert "Relationship to the owner: girlfriend/partner" in context
    assert "- She had a big presentation" in context
    assert "<conversation_so_far>" in context
    assert "Them: kal presentation niye tension hocche" in context
    assert "<avoid_repeating>" in context
    assert "- tumi parba, ami jani" in context


def test_history_fallback_matches_training_format_history():
    # The config-free fallback (used by --fake with no .env) must not drift
    # from the real formatter.
    turns = [("them", "Kemon acho?"), ("me", "valo achi, tui?"),
             ("them", "Aito valo, ki koroc")]
    for mode in ("personal", "conversation"):
        assert (eval_run._format_history_fallback(turns, mode)
                == training.format_history(turns, mode=mode))


def test_judge_failure_is_reported_not_raised(scenarios, monkeypatch):
    import agent

    def boom(*args, **kwargs):
        raise agent.LLMError("no key")

    monkeypatch.setattr(agent, "ask_json", boom)
    sc = _by_id(scenarios, "screenshot_exact")
    verdict = eval_run.judge(sc, eval_run.fake_decide(sc))
    assert verdict["available"] is False
    assert "LLMError" in verdict["error"]
