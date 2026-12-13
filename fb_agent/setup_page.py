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
# messages alone misses first contact: Get Started/ice breakers are
# postbacks, m.me links are referrals, and standby is where events go
# when another app is the primary receiver.
FIELDS = ["messages", "messaging_postbacks", "messaging_referrals",
          "messaging_optins", "standby", "feed"]

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # request URLs can carry tokens

info = fb_client.inspect_token(settings.page_access_token)
print("configured token type:", info.get("type"), "| valid:", info.get("is_valid"))
missing = REQUIRED_SCOPES - set(info.get("scopes", []))
print("missing permissions:", sorted(missing) or "none")

fb_client.page_token()
print("page token: OK (in memory)")

callback, app_fields = fb_client.app_subscription_fields()
print("app webhook fields before:", app_fields or "nothing")
if not callback:
    raise SystemExit("No webhook callback URL yet: set it in Messenger API Settings first.")
if not set(FIELDS) <= set(app_fields):
    fb_client.set_app_subscription(callback, sorted(set(app_fields) | set(FIELDS)))
print("app webhook fields now:", fb_client.app_subscription_fields()[1])

before = fb_client.subscribed_fields()
print("subscribed before:", before or "nothing")
if not set(FIELDS) <= set(before):
    fb_client.subscribe_page(sorted(set(before) | set(FIELDS)))
print("subscribed now:", fb_client.subscribed_fields())
