"""In-process publish/subscribe for live dashboard updates (Server-Sent Events).

Webhook work runs in worker threads, so publish() hands messages to the event
loop with call_soon_threadsafe.
"""
import asyncio
import json
import logging

log = logging.getLogger("fb_agent.bus")

_loop: asyncio.AbstractEventLoop | None = None
_subscribers: set[asyncio.Queue] = set()


def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _loop
    _loop = loop


def subscribe() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=200)
    _subscribers.add(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    _subscribers.discard(q)


def _deliver(message: str) -> None:
    for q in list(_subscribers):
        try:
            q.put_nowait(message)
        except asyncio.QueueFull:
            pass  # a stalled client misses updates; it reloads on reconnect


def publish(kind: str, data: dict) -> None:
    # Live updates are best-effort: a bad payload or a closed loop must never
    # fail the request/webhook that published it.
    try:
        message = json.dumps({"type": kind, "data": data})
    except (TypeError, ValueError) as exc:
        log.warning("Dropping unserialisable %s update: %s", kind, type(exc).__name__)
        return
    if _loop is None or _loop.is_closed():
        return
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    try:
        if running is _loop:
            _deliver(message)
        else:
            _loop.call_soon_threadsafe(_deliver, message)
    except RuntimeError:
        pass  # loop closed between the check and the call
