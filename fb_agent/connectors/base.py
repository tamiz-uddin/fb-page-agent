from dataclasses import dataclass
from typing import Literal, Protocol

Channel = Literal["dm", "comment"]


class UnsupportedAction(ValueError):
    """The platform or channel cannot do this (e.g. hide a direct message)."""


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


class Connector(Protocol):
    platform: str             # "facebook", "instagram", ...
    label: str                # shown in the dashboard and the prompt
    webhook_object: str       # value of "object" in Meta webhook payloads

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
