"""Instagram: DMs and comments on the connected professional account.

Registered only when IG_USER_ID is set (see connectors/__init__.py). Webhook
payloads with object=instagram are parsed here; actions go through the
Graph API with the IG user id. Note: Instagram comments cannot be hidden via
the API, so hide raises UnsupportedAction (the agent escalates instead).
"""
from config import settings
from fb_client import ig_reply_comment, ig_send_message

from .base import Incoming, UnsupportedAction, as_dict, as_id, as_list, as_text
from .facebook import _attachments, _placeholder


class InstagramConnector:
    platform = "instagram"
    label = "Instagram"
    webhook_object = "instagram"
    can_hide_comments = False  # the Instagram API cannot hide comments

    def parse(self, payload: dict) -> list[Incoming]:
        # Defensive throughout: a malformed payload is ignored, never a 500.
        if not isinstance(payload, dict) or payload.get("object") != self.webhook_object:
            return []
        items: list[Incoming] = []
        for entry in as_list(payload.get("entry")):
            entry = as_dict(entry)
            for event in as_list(entry.get("messaging")) + as_list(entry.get("standby")):
                item = self._message(as_dict(event))
                if item:
                    items.append(item)
            for change in as_list(entry.get("changes")):
                change = as_dict(change)
                if change.get("field") == "comments":
                    item = self._comment(as_dict(change.get("value")))
                    if item:
                        items.append(item)
        return items

    @staticmethod
    def _message(event: dict) -> Incoming | None:
        # Ice-breaker / Get Started taps arrive as postbacks, not messages.
        postback = as_dict(event.get("postback"))
        if postback:
            sender_id = as_id(as_dict(event.get("sender")).get("id"))
            if not sender_id:
                return None
            title = as_text(postback.get("title"))
            payload = as_text(postback.get("payload")) or "postback"
            stamp = event.get("timestamp") if isinstance(event.get("timestamp"), (int, str)) else ""
            text = "[get started]" if payload.upper().startswith("GET_STARTED") else (
                f"[button: {title}]" if title else "[postback]")
            return Incoming(platform="instagram", channel="dm",
                            external_id=f"postback:{sender_id}:{stamp}:{payload}",
                            sender_id=sender_id, text=text)
        message = as_dict(event.get("message"))
        if not message:
            return None
        sender_id = as_id(as_dict(event.get("sender")).get("id"))
        mid = as_id(message.get("mid"))
        if not sender_id or not mid:
            return None
        text = as_text(message.get("text")) or _placeholder(message)
        if not text:
            return None
        if message.get("is_echo"):
            recipient = as_id(as_dict(event.get("recipient")).get("id"))
            if not recipient or recipient == settings.instagram_user_id:
                return None
            return Incoming(platform="instagram", channel="dm", external_id=mid,
                            sender_id=recipient, text=text, outgoing=True)
        return Incoming(platform="instagram", channel="dm", external_id=mid, sender_id=sender_id, text=text,
                        attachments=_attachments(message))

    @staticmethod
    def _comment(value: dict) -> Incoming | None:
        comment_id = as_id(value.get("id"))
        text = as_text(value.get("text"))
        author = as_dict(value.get("from"))
        if not comment_id or not text:
            return None
        if as_id(author.get("id")) == settings.instagram_user_id:
            return None  # our own reply
        # Meta sends the media as value.media.id (not value.media_id, which was
        # always null); accept the flat shape too, just in case.
        post_id = as_id(as_dict(value.get("media")).get("id")) or as_id(value.get("media_id"))
        return Incoming(platform="instagram", channel="comment", external_id=comment_id,
                        sender_id=as_id(author.get("id")), sender_name=as_text(author.get("username")),
                        post_id=post_id, text=text)

    def reply(self, item: dict, text: str) -> None:
        if item["channel"] == "dm":
            if not item.get("sender_id"):
                raise UnsupportedAction("No sender to reply to on Instagram")
            ig_send_message(settings.instagram_user_id, item["sender_id"], text)
        else:
            ig_reply_comment(item["external_id"], text)

    def hide(self, item: dict) -> None:
        raise UnsupportedAction("Instagram comments cannot be hidden through the API")
