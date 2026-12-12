"""Platform connectors: one per social network, all behind the same interface.

A connector turns a platform's webhook payload into `Incoming` items and
carries out the few actions the agent may take. The pipeline in app.py only
talks to connectors, so adding a platform means adding one module here and
registering it below.
"""
from config import settings

from .base import Connector, Incoming, UnsupportedAction, hide_supported
from .facebook import FacebookConnector

_REGISTRY: dict[str, Connector] = {}


def register(connector: Connector) -> None:
    _REGISTRY[connector.platform] = connector


def get(platform: str) -> Connector:
    try:
        return _REGISTRY[platform]
    except KeyError:
        raise UnsupportedAction(f"No connector for platform {platform!r}") from None


def all_connectors() -> list[Connector]:
    return list(_REGISTRY.values())


def can_hide(platform: str, channel: str) -> bool:
    """Whether hiding is possible here, per the registered connector (falling
    back to the platform rule for a platform that is not registered)."""
    connector = _REGISTRY.get(platform)
    if connector is not None:
        return channel == "comment" and bool(getattr(connector, "can_hide_comments", False))
    return hide_supported(platform, channel)


register(FacebookConnector())

if settings.instagram_user_id:  # optional second platform
    from .instagram import InstagramConnector

    register(InstagramConnector())

__all__ = ["Connector", "Incoming", "UnsupportedAction", "register", "get", "all_connectors", "can_hide"]
