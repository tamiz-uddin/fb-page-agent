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
    pending_reply: str | None = None
    pending_draft: str | None = None
    last_role: str | None = None  # for untagged continuation lines
    skipped_me = 0

    def flush() -> None:
        nonlocal last_them, pending_reply, pending_draft
        if last_them and pending_reply:
            examples.append({"incoming": last_them[:MAX_TEXT], "reply": pending_reply[:MAX_TEXT],
                             "draft": pending_draft})
        last_them = pending_reply = pending_draft = None

    for raw in text.splitlines():
        line = _clean(raw)
        if not line:
            continue
        m = _PREFIX.match(line)
        role, body = (m.group(1).lower(), m.group(2)) if m else (None, line)
        if role in _THEM:
            if pending_reply is not None:
                flush()  # the previous exchange is complete
            # Several lines in a row from the same person are joined.
            last_them = f"{last_them} {body}".strip() if last_them else body
            last_role = "them"
        elif role in _ME:
            if last_them:
                pending_reply = f"{pending_reply} {body}".strip() if pending_reply else body
                last_role = "me"
            else:
                skipped_me += 1
                pending_draft = None
                last_role = None
        elif role in _DRAFT:
            if pending_reply is not None:
                flush()  # a draft belongs to the next reply, not the last one
            pending_draft = f"{pending_draft} {body}".strip()[:MAX_TEXT] if pending_draft else body[:MAX_TEXT]
            last_role = "draft"
        elif last_role == "me" and pending_reply:
            pending_reply = f"{pending_reply} {body}".strip()  # untagged continuation
        elif last_role == "draft" and pending_draft:
            pending_draft = f"{pending_draft} {body}".strip()[:MAX_TEXT]
        elif last_them is not None and pending_reply is None:
            last_them = f"{last_them} {body}".strip()
            last_role = "them"
        else:
            skipped_me += 1  # untagged line before anything else
        if len(examples) >= MAX_EXAMPLES_PER_IMPORT:
            notes.append(f"stopped after {MAX_EXAMPLES_PER_IMPORT} examples")
            break
    else:
        flush()
    if skipped_me:
        notes.append(f"{skipped_me} line(s) skipped: a 'me:' line needs a 'them:' line before it")
    if not examples:
        notes.append("no 'them:'/'me:' pairs found — see the format hint above the box")
    return examples, notes


def _key(platform: str, channel: str, incoming: str, reply: str, draft: str | None) -> tuple:
    norm = lambda value: " ".join((value or "").split())  # noqa: E731
    return (platform, channel, norm(incoming), norm(reply), norm(draft or ""))


def import_text(text: str, platform: str = "facebook", channel: str = "dm") -> dict:
    """Parse and store. Returns {"added": n, "notes": [...]}.

    Re-importing the same chat adds nothing twice: examples already stored
    (or repeated within this paste) are skipped and reported.
    """
    examples, notes = parse_examples(text)
    seen = {_key(e["platform"], e["channel"], e["incoming"], e["reply"], e.get("draft"))
            for e in db.list_voice_examples(limit=100_000)}
    added = duplicates = 0
    for ex in examples:
        key = _key(platform, channel, ex["incoming"], ex["reply"], ex.get("draft"))
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        db.add_voice_example(ex["incoming"], ex["reply"], ex.get("draft"), platform=platform, channel=channel)
        added += 1
    if duplicates:
        notes.append(f"{duplicates} duplicate example(s) skipped (already imported)")
    return {"added": added, "notes": notes}
