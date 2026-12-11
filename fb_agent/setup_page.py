"""One-off setup check: resolve the Page token and subscribe the Page to webhooks.

Run:  .venv/bin/python setup_page.py
Prints token type, permissions and subscriptions. Never prints a token.
"""
import logging

import fb_client
from config import settings

REQUIRED_SCOPES = {
    "pages_messaging", "pages_manage_metadata", "pages_read_engagement",
    "pages_read_user_content", "pages_manage_engagement",
}
FIELDS = ["messages", "feed"]

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

info = fb_client.inspect_token(settings.page_access_token)
print("configured token type:", info.get("type"), "| valid:", info.get("is_valid"))
missing = REQUIRED_SCOPES - set(info.get("scopes", []))
print("missing permissions:", sorted(missing) or "none")

fb_client.page_token()
print("page token: OK (in memory)")

before = fb_client.subscribed_fields()
print("subscribed before:", before or "nothing")
if not set(FIELDS) <= set(before):
    fb_client.subscribe_page(sorted(set(before) | set(FIELDS)))
print("subscribed now:", fb_client.subscribed_fields())
