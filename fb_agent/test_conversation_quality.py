"""Conversation quality: the playbook, register rules and avoid-repeating list.

Regression context (owner screenshot, 2026-12-12): a personal Banglish DM
went "Hey" -> "hey!", "Kemon acho?" -> "valo achi, tui?", "Aito valo, ki
koroc" -> "haha bhalo, valo thakbi, tui?" — same question every turn, tumi
downgraded to tui, nothing reacted to or added. These tests pin the prompt
ingredients that fix that; reply quality itself needs live Playground
testing with the owner's model.
"""
from pathlib import Path
from types import SimpleNamespace

import agent
import training
from agent import Decision

PACK = (Path(__file__).parent / "pretraining.md").read_text(encoding="utf-8")

SCREENSHOT_TURNS = [
    ("them", "Hey"), ("me", "hey!"),
    ("them", "Kemon acho?"), ("me", "valo achi, tui?"),
    ("them", "Aito valo, ki koroc"),
]


def _capture(monkeypatch):
    seen = {}

    def fake(cfg, system, content):
        seen["system"] = system
        seen["content"] = content
        return Decision(action="reply", reply="aito chill kortesi, tumi ki koro ekhon?",
                        reason="small talk", topic="greeting")

    monkeypatch.setattr(agent.ai_provider, "current",
                        lambda: SimpleNamespace(openai_compatible=False))
    monkeypatch.setattr(agent, "_decide_anthropic", fake)
    return seen


def test_personal_dm_prompt_carries_playbook_and_avoid_list(monkeypatch, tmp_path):
    monkeypatch.setattr(agent.settings, "pretraining_file",
                        str(Path(__file__).parent / "pretraining.md"))
    monkeypatch.setattr(agent.settings, "knowledge_file", str(tmp_path / "knowledge.md"))
    seen = _capture(monkeypatch)
    context = training.format_history(SCREENSHOT_TURNS, mode="personal")
    agent.decide("dm", "Aito valo, ki koroc", context=context, scope="personal")
    system = seen["system"]
    # The craft loop and its anti-dead-end rules are in the prompt.
    assert "react, add, hook" in system
    assert "at most one question" in system
    assert "never repeat a question" in system
    # Register: the exact screenshot failure is called out.
    assert "Never downgrade" in system
    assert '"valo achi, tui?" to an "acho"' in system
    # The agent's own recent lines are listed so it cannot re-ask "tui?".
    assert "<avoid_repeating>" in system
    assert "- valo achi, tui?" in system
    assert "- hey!" in system


def test_playbook_absent_for_comments_and_business_scopes(monkeypatch, tmp_path):
    monkeypatch.setattr(agent.settings, "pretraining_file",
                        str(Path(__file__).parent / "pretraining.md"))
    monkeypatch.setattr(agent.settings, "knowledge_file", str(tmp_path / "knowledge.md"))
    seen = _capture(monkeypatch)
    # Personal scope but a public comment: no playbook, stays short/professional.
    agent.decide("comment", "nice post!", context="", scope="personal")
    assert "<pretraining>" not in seen["system"]
    assert "react, add, hook" not in seen["system"]
    # Business scopes never get it, DM or not; professional tone rules remain.
    for scope in ("conversation", "business"):
        agent.decide("dm", "price koto?", context="", scope=scope)
        assert "<pretraining>" not in seen["system"]
        assert "Never claim to be human" in seen["system"]


def test_avoid_repeating_caps_and_clips_sent_lines():
    turns = [("them", f"msg {i}") for i in range(3)]
    turns += [("me", f"line {i}") for i in range(6)]
    turns.append(("me", "x" * 300))
    history = training.format_history(turns, mode="personal")
    avoid = history.split("<avoid_repeating>")[1]
    assert "- line 0" not in avoid and "- line 1" not in avoid  # only the last 4
    assert "- line 5" in avoid
    assert "x" * 161 not in avoid  # clipped
    # No sent lines yet -> no section at all.
    assert "<avoid_repeating>" not in training.format_history([("them", "hi")], mode="personal")
    assert training.format_history([], mode="personal") == ""


def test_shipped_pack_teaches_the_screenshot_scenario():
    # The exact dead-end exchange is a worked bad-vs-good example.
    assert "Aito valo, ki koroc" in PACK
    assert "aito chill kortesi, tumi ki koro ekhon" in PACK
    # ...and the old pack's dead-end examples no longer teach the habit.
    assert '"bus e chhilam, tui?"' not in PACK
    assert 'ask back "tui kemon achis?"' not in agent.PERSONAL_PROMPT


def test_pack_covers_relationships_and_guardrails():
    for section in ("Close friend", "Girlfriend / partner", "Brother / sister",
                    "Parents / elders", "New / unknown person", "Dry reply rescue",
                    "Family check-in", "Emotional moment", "Closing gracefully"):
        assert section in PACK, section
    # Partner/family warmth with hard guardrails, unknown = low pressure.
    assert "no jealousy, guilt-tripping, love-bombing" in PACK
    assert "never invent or assume a relationship" in PACK
    assert "Unknown relationship" in PACK and "friendly-neutral" in PACK
    # Authenticity: share only from stored context or a vague present mood.
    assert "never an invented place, plan or event" in PACK
    assert "never claim" in PACK and "to be human" in PACK


def test_register_rules_in_pack_and_prompt():
    assert "never downgrade" in PACK.lower()
    assert '"achis", "koros", "jabi"' in PACK  # tui verb forms
    assert '"achen", "korchen", "jaben"' in PACK  # apni verb forms
    assert "Never mix registers" in PACK
    assert "register comes from the conversation, not the relationship label" in agent.PERSONAL_PROMPT



def test_unedited_old_pack_in_volume_upgrades_itself(monkeypatch, tmp_path):
    # Docker seeds pretraining.md into the data volume once; without this, a
    # deploy would keep serving the old playbook forever.
    import hashlib

    volume = tmp_path / "pretraining.md"
    volume.write_text("OLD SHIPPED PACK", encoding="utf-8")
    monkeypatch.setattr(agent.settings, "pretraining_file", str(volume))
    monkeypatch.setattr(agent, "_OLD_PACK_SHA256",
                        {hashlib.sha256(b"OLD SHIPPED PACK").hexdigest()})
    assert agent._pretraining() == PACK
    assert volume.read_text(encoding="utf-8") == PACK  # written through


def test_owner_edited_pack_is_never_overwritten(monkeypatch, tmp_path):
    volume = tmp_path / "pretraining.md"
    volume.write_text("# my own pack\nMARKER_OWNER_EDIT", encoding="utf-8")
    monkeypatch.setattr(agent.settings, "pretraining_file", str(volume))
    assert agent._pretraining() == "# my own pack\nMARKER_OWNER_EDIT"
    assert volume.read_text(encoding="utf-8") == "# my own pack\nMARKER_OWNER_EDIT"
