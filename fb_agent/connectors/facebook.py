"""Facebook Page: Messenger conversations and comments on the Page's posts."""
from config import settings
from fb_client import hide_comment, reply_to_comment, send_message, sender_action

from .base import Attachment, Incoming, UnsupportedAction, as_dict, as_id, as_list, as_text


_KIND = {"image": "image", "audio": "audio", "voice": "audio", "video": "video", "file": "file"}
_PLACEHOLDER = {"image": "[image]", "audio": "[voice message]", "video": "[video]", "sticker": "[sticker]"}


def _attachments(message: dict) -> tuple[Attachment, ...]:
    """Attachments with their (expiring, never stored) Meta URLs, for media understanding."""
    if message.get("sticker_id"):
        return (Attachment(kind="sticker"),)
    out = []
    for att in as_list(message.get("attachments")):
        att = as_dict(att)
        t = att.get("type") if isinstance(att.get("type"), str) else None
        payload = as_dict(att.get("payload"))
        url = as_text(payload.get("url")) or as_text(att.get("url"))
        title = (att.get("title") or "").strip() if isinstance(att.get("title"), str) else ""
        out.append(Attachment(kind=_KIND.get(t or "", "other"), url=url, title=title or None))
    return tuple(out)


def _placeholder(message: dict) -> str | None:
    """Non-text content as a text placeholder, so the agent reacts instead of silently dropping it."""
    kinds = []
    for att in _attachments(message):
        if att.kind == "file":
            kinds.append(f"[file: {att.title}]" if att.title else "[file]")
        else:
            kinds.append(_PLACEHOLDER.get(att.kind, "[attachment]"))
    return " ".join(kinds) if kinds else None

class FacebookConnector:
    platform = "facebook"
    label = "Facebook"
    webhook_object = "page"
    can_hide_comments = True

    def parse(self, payload: dict) -> list[Incoming]:
        # Defensive throughout: a malformed payload is ignored, never a 500
        # (Meta retries failures and eventually disables the webhook).
        if not isinstance(payload, dict) or payload.get("object") != self.webhook_object:
            return []
        items: list[Incoming] = []
        for entry in as_list(payload.get("entry")):
            entry = as_dict(entry)
            # "standby" is where events land when another app (Page Inbox /
            # Business Suite) is the primary receiver under handover: a new
            # user's first message must still be detected, not vanish.
            for key in ("messaging", "standby"):
                for event in as_list(entry.get(key)):
                    item = self._message(as_dict(event))
                    if item:
                        items.append(item)
            for change in as_list(entry.get("changes")):
                change = as_dict(change)
                if change.get("field") == "feed":
                    item = self._comment(as_dict(change.get("value")))
                    if item:
                        items.append(item)
        return items

    @staticmethod
    def _message(event: dict) -> Incoming | None:
        sender_id = as_id(as_dict(event.get("sender")).get("id"))
        if not sender_id:
            return None
        # First contact is often not a typed message: the Get Started
        # button / ice breakers / persistent menu arrive as postbacks,
        # m.me links and ads as referrals, checkbox plugins as opt-ins.
        # Treat them as the greeting they are, so a new user is detected
        # and answered instead of silently dropped.
        for kind in ("postback", "referral", "optin"):
            part = as_dict(event.get(kind))
            if part:
                title = as_text(part.get("title"))
                payload = as_text(part.get("payload")) or as_text(part.get("ref")) or kind
                if kind == "postback" and payload.upper() in ("GET_STARTED", "GET_STARTED_PAYLOAD"):
                    text = "[get started]"
                elif kind == "postback" and title:
                    text = f"[button: {title}]"
                else:
                    text = f"[{kind}]"
                stamp = event.get("timestamp") if isinstance(event.get("timestamp"), (int, str)) else ""
                recipient = as_id(as_dict(event.get("recipient")).get("id"))
                thread_id = recipient if recipient and recipient != settings.page_id else None
                return Incoming(platform="facebook", channel="dm",
                                external_id=f"{kind}:{sender_id}:{stamp}:{payload}",
                                sender_id=sender_id, text=text, thread_id=thread_id)
        message = as_dict(event.get("message"))
        if not message:
            return None  # delivery/read receipts etc.
        sender_id = as_id(as_dict(event.get("sender")).get("id"))
        mid = as_id(message.get("mid"))
        if not sender_id or not mid:
            return None
        text = as_text(message.get("text"))
        if not text:
            text = _placeholder(message)
            if not text:
                return None
        recipient = as_id(as_dict(event.get("recipient")).get("id"))
        if message.get("is_echo"):
            # The owner typed this themselves (Messenger/Page Inbox). It is
            # part of the conversation: record it as a "Me:" turn (the app
            # dedupes the agent's own echoes) instead of dropping it, or
            # the agent re-answers threads the owner already handled.
            if not recipient or recipient == settings.page_id:
                return None
            return Incoming(platform="facebook", channel="dm", external_id=mid,
                            sender_id=recipient, text=text, outgoing=True)
        thread_id = recipient if recipient and recipient != settings.page_id else None  # group thread
        return Incoming(platform="facebook", channel="dm", external_id=mid, sender_id=sender_id,
                        text=text, thread_id=thread_id, attachments=_attachments(message))

    @staticmethod
    def _comment(value: dict) -> Incoming | None:
        if value.get("item") != "comment" or value.get("verb") != "add":
            return None
        comment_id = as_id(value.get("comment_id"))
        text = as_text(value.get("message"))
        author = as_dict(value.get("from"))
        if not comment_id or not text:
            return None
        if as_id(author.get("id")) == settings.page_id:
            return None  # our own reply; answering it would loop
        return Incoming(
            platform="facebook", channel="comment", external_id=comment_id, sender_id=as_id(author.get("id")),
            sender_name=as_text(author.get("name")), post_id=as_id(value.get("post_id")), text=text,
        )

    def reply(self, item: dict, text: str) -> None:
        if item["channel"] == "dm":
            target = item.get("thread_id") or item.get("sender_id")
            if not target:
                raise UnsupportedAction("No sender to reply to on Facebook")
            send_message(target, text)  # group replies go to the thread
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
