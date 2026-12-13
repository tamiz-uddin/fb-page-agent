from dataclasses import dataclass
from typing import Literal, Protocol

Channel = Literal["dm", "comment"]


class UnsupportedAction(ValueError):
    """The platform or channel cannot do this (e.g. hide a direct message)."""


@dataclass(frozen=True)
class Attachment:
    """One non-text attachment. The URL is Meta-hosted and expires quickly,
    so it is used during processing and never stored."""

    kind: str                 # audio | image | video | file | sticker | other
    url: str | None = None
    title: str | None = None


@dataclass(frozen=True)
class Incoming:
    """One message or comment, the same shape for every platform."""

    platform: str
    channel: Channel
    external_id: str          # platform's message or comment id (used to de-duplicate retries)
    sender_id: str | None
    text: str
    sender_name: str | None = None
    post_id: str | None = None
    thread_id: str | None = None  # group thread id, when the DM is in a group
    attachments: tuple[Attachment, ...] = ()
    outgoing: bool = False    # echo of a message the owner sent themselves
                              # (Messenger/Page Inbox): record as history, never answer


def hide_supported(platform: str, channel: str) -> bool:
    """Whether a comment can be hidden on this platform. Instagram's API has no
    hide for comments, and direct messages can never be hidden. Keep in step
    with each connector's `can_hide_comments` (agent.decide uses this rule)."""
    return channel == "comment" and platform == "facebook"


def as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def as_list(value) -> list:
    return value if isinstance(value, list) else []


def as_id(value) -> str | None:
    """A platform id as a string, or None for anything unusable (malformed payloads)."""
    if isinstance(value, str) and value:
        return value
    if isinstance(value, int):
        return str(value)
    return None


def as_text(value) -> str | None:
    return value if isinstance(value, str) and value else None


class Connector(Protocol):
    platform: str             # "facebook", "instagram", ...
    label: str                # shown in the dashboard and the prompt
    webhook_object: str       # value of "object" in Meta webhook payloads
    can_hide_comments: bool   # False where the API cannot hide comments (Instagram)

    def parse(self, payload: dict) -> list[Incoming]:
        """Webhook payload (already signature-checked) to zero or more items. Skips our own echoes."""
        ...

    def reply(self, item: dict, text: str) -> None:
        """Answer a stored event: a direct message back, or a public comment reply."""
        ...

    # Optional: def signal(self, item: dict, action: str) -> None  ("mark_seen" / "typing_on")

    def hide(self, item: dict) -> None:
        """Hide a comment (reversible). Raises UnsupportedAction for direct messages."""
        ...
