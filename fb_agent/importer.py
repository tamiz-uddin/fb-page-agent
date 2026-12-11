"""Import the owner's past chats as voice examples.

The owner pastes a chat (e.g. copied from a Messenger export) and the agent
learns their style from it. Accepted formats:

- Line format, one message per line, tagged by who wrote it:
      them: assalamualaikum
      me: wa alaikumussalam, kemon acho?
  "them"/"they"/"other" mark the other person; "me"/"you"/"owner" mark the
  owner. "draft:"/"agent:" before a "me:" line records an assistant draft the
  owner replaced. Several lines in a row from the same person are joined.
  Lines without a tag continue the previous speaker.
- JSON: [{"incoming": "...", "reply": "...", "draft": "..."}, ...]

HTML tags are stripped, so a raw Messenger HTML export can be pasted too, as
long as the them:/me: tags (or the two people's names mapped below) appear.
"""
import html
import json
import re

import db

MAX_EXAMPLES_PER_IMPORT = 500
MAX_TEXT = 2000

_THEM = {"them", "they", "other"}
_ME = {"me", "you", "owner"}
_DRAFT = {"draft", "agent", "assistant", "bot"}
_PREFIX = re.compile(r"^\s*([A-Za-z][A-Za-z ]{0,19})\s*:\s*(.*)$")
_TAG = re.compile(r"<[^>]+>")


def _clean(line: str) -> str:
    if "<" in line and ">" in line:
        line = html.unescape(_TAG.sub(" ", line))
    return " ".join(line.split())


def parse_examples(text: str) -> tuple[list[dict], list[str]]:
    """Parse pasted chat text into [{"incoming", "reply", "draft"}] plus notes about skipped lines."""
    text = text.strip()
    notes: list[str] = []
    if not text:
        return [], ["nothing to import"]

    if text.startswith("["):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            return [], [f"not valid JSON: {exc}"]
        examples = []
        for i, item in enumerate(data[:MAX_EXAMPLES_PER_IMPORT]):
            if not isinstance(item, dict) or not item.get("incoming") or not item.get("reply"):
                notes.append(f"JSON item {i + 1} skipped: needs 'incoming' and 'reply'")
                continue
            examples.append({
                "incoming": str(item["incoming"])[:MAX_TEXT],
                "reply": str(item["reply"])[:MAX_TEXT],
                "draft": str(item["draft"])[:MAX_TEXT] if item.get("draft") else None,
            })
        if len(data) > MAX_EXAMPLES_PER_IMPORT:
            notes.append(f"only the first {MAX_EXAMPLES_PER_IMPORT} examples were taken")
        return examples, notes

    examples: list[dict] = []
    last_them: str | None = None
    pending_draft: str | None = None
    skipped_me = 0
    for raw in text.splitlines():
        line = _clean(raw)
        if not line:
            continue
        m = _PREFIX.match(line)
        role, body = (m.group(1).lower(), m.group(2)) if m else (None, line)
        if role in _THEM:
            last_them = f"{last_them} {body}".strip() if last_them else body
        elif role in _ME:
            if last_them:
                examples.append({"incoming": last_them[:MAX_TEXT], "reply": body[:MAX_TEXT], "draft": pending_draft})
                pending_draft = None
                last_them = None  # one reply per incoming message; a second "me:" starts a new turn
            else:
                skipped_me += 1
                pending_draft = None
        elif role in _DRAFT:
            pending_draft = body[:MAX_TEXT]
        elif last_them is None:
            skipped_me += 1  # untagged line before anything else
        else:
            last_them = f"{last_them} {body}".strip()  # untagged continuation of the last message
        if len(examples) >= MAX_EXAMPLES_PER_IMPORT:
            notes.append(f"stopped after {MAX_EXAMPLES_PER_IMPORT} examples")
            break
    if skipped_me:
        notes.append(f"{skipped_me} line(s) skipped: a 'me:' line needs a 'them:' line before it")
    if not examples:
        notes.append("no 'them:'/'me:' pairs found — see the format hint above the box")
    return examples, notes


def import_text(text: str, platform: str = "facebook", channel: str = "dm") -> dict:
    """Parse and store. Returns {"added": n, "notes": [...]}."""
    examples, notes = parse_examples(text)
    for ex in examples:
        db.add_voice_example(ex["incoming"], ex["reply"], ex.get("draft"), platform=platform, channel=channel)
    return {"added": len(examples), "notes": notes}
