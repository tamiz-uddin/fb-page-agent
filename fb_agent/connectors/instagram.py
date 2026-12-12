"""Instagram: DMs and comments on the connected professional account.

Registered only when IG_USER_ID is set (see connectors/__init__.py). Webhook
payloads with object=instagram are parsed here; actions go through the
Graph API with the IG user id. Note: Instagram comments cannot be hidden via
the API, so hide raises UnsupportedAction (the agent escalates instead).
"""
from config import settings
from fb_client import ig_reply_comment, ig_send_message

from .base import Incoming, UnsupportedAction
from .facebook import _placeholder


class InstagramConnector:
    platform = "instagram"
    label = "Instagram"
    webhook_object = "instagram"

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
                if change.get("field") == "comments":
                    item = self._comment(change.get("value", {}))
                    if item:
                        items.append(item)
        return items

    @staticmethod
    def _message(event: dict) -> Incoming | None:
        message = event.get("message")
        if not message or message.get("is_echo"):
            return None
        sender_id = event.get("sender", {}).get("id")
        mid = message.get("mid")
        if not sender_id or not mid:
            return None
        text = message.get("text") or _placeholder(message)
        if not text:
            return None
        return Incoming(platform="instagram", channel="dm", external_id=mid, sender_id=sender_id, text=text)

    @staticmethod
    def _comment(value: dict) -> Incoming | None:
        comment_id = value.get("id")
        text = value.get("text")
        author = value.get("from", {})
        if not comment_id or not text:
            return None
        if author.get("id") == settings.instagram_user_id:
            return None  # our own reply
        return Incoming(platform="instagram", channel="comment", external_id=comment_id,
                        sender_id=author.get("id"), sender_name=author.get("username"),
                        post_id=value.get("media_id"), text=text)

    def reply(self, item: dict, text: str) -> None:
        if item["channel"] == "dm":
            ig_send_message(settings.instagram_user_id, item["sender_id"], text)
        else:
            ig_reply_comment(item["external_id"], text)

    def hide(self, item: dict) -> None:
        raise UnsupportedAction("Instagram comments cannot be hidden through the API")
