"""A small worker pool for follow-up work that must not delay a reply or a request
(learning the owner's voice, updating what the assistant remembers about someone)."""
import logging
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("fb_agent.jobs")
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="assistant")
# Tests set this to True to run jobs inline.
inline = False


def submit(fn, *args, **kwargs) -> None:
    def run():
        try:
            fn(*args, **kwargs)
        except Exception as exc:  # background work must never crash the server
            log.error("Background job %s failed: %s: %s", fn.__name__, type(exc).__name__, str(exc)[:200])

    if inline:
        run()
    else:
        _pool.submit(run)
