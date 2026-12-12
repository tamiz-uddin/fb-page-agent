"""Facebook Page: Messenger conversations and comments on the Page's posts."""
from config import settings
from fb_client import hide_comment, reply_to_comment, send_message, sender_action

from .base import Incoming, UnsupportedAction


def _placeholder(message: dict) -> str | None:
    """Non-text content as a text placeholder, so the agent reacts instead of silently dropping it."""
    if message.get("sticker_id"):
        return "[sticker]"
    kinds = []
    for att in message.get("attachments") or []:
        t = att.get("type")
        title = (att.get("title") or "").strip()
        if t == "image":
            kinds.append("[image]")
        elif t in ("audio", "voice"):
            kinds.append("[voice message]")
        elif t == "video":
            kinds.append("[video]")
        elif t == "file":
            kinds.append(f"[file: {title}]" if title else "[file]")
        else:
            kinds.append(f"[{t or 'attachment'}]")
    return " ".join(kinds) if kinds else None


class FacebookConnector:
    platform = "facebook"
    label = "Facebook"
    webhook_object = "page"

    def parse(self, payload: dict) -> list[Incoming]:
        if payload.get("object") != self.webhook_object:
            return []
        items: list[Incoming] = []
        for entry in payload.get("entry", []):
            for event in entry.get("messaging", []):
                item = self._message(event)
                if item:
                    items.append(item)
            for change in entry.get("changes", []):
                if change.get("field") == "feed":
                    item = self._comment(change.get("value", {}))
                    if item:
                        items.append(item)
        return items

    @staticmethod
    def _message(event: dict) -> Incoming | None:
        message = event.get("message")
        if not message or message.get("is_echo"):
            return None  # delivery/read receipts, or our own outgoing messages
        sender_id = event.get("sender", {}).get("id")
        mid = message.get("mid")
        if not sender_id or not mid:
            return None
        text = message.get("text")
        if not text:
            text = _placeholder(message)
            if not text:
                return None
        recipient = event.get("recipient", {}).get("id")
        thread_id = recipient if recipient and recipient != settings.page_id else None  # group thread
        return Incoming(platform="facebook", channel="dm", external_id=mid, sender_id=sender_id,
                        text=text, thread_id=thread_id)

    @staticmethod
    def _comment(value: dict) -> Incoming | None:
        if value.get("item") != "comment" or value.get("verb") != "add":
            return None
        comment_id = value.get("comment_id")
        text = value.get("message")
        author = value.get("from", {})
        if not comment_id or not text:
            return None
        if author.get("id") == settings.page_id:
            return None  # our own reply; answering it would loop
        return Incoming(
            platform="facebook", channel="comment", external_id=comment_id, sender_id=author.get("id"),
            sender_name=author.get("name"), post_id=value.get("post_id"), text=text,
        )

    def reply(self, item: dict, text: str) -> None:
        if item["channel"] == "dm":
            send_message(item.get("thread_id") or item["sender_id"], text)  # group replies go to the thread
        else:
            reply_to_comment(item["external_id"], text)

    def signal(self, item: dict, action: str) -> None:
        """Seen / typing indicators. Direct messages only; comments have none."""
        if item["channel"] == "dm" and item.get("sender_id"):
            sender_action(item["sender_id"], action)

    def hide(self, item: dict) -> None:
        if item["channel"] != "comment":
            raise UnsupportedAction("Only comments can be hidden")
        hide_comment(item["external_id"])
