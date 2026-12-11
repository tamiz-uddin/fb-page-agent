"""Test environment, set before any project module (and so config.settings) is imported.

Values here are placeholders; tests never read the real .env (python-dotenv does
not override variables that are already set).
"""
import os
import tempfile

_tmp = tempfile.mkdtemp()

os.environ.update(
    FB_APP_ID="222",
    FB_APP_SECRET="test-secret",
    FB_VERIFY_TOKEN="test-verify",
    FB_PAGE_ACCESS_TOKEN="test-page-token",
    FB_PAGE_ID="111",
    FB_GRAPH_VERSION="v27.0",
    ANTHROPIC_API_KEY="test-placeholder",
    OPENAI_API_KEY="test-placeholder",
    OPENAI_MODEL="test-model",
    OPENAI_BASE_URL="",
    DRY_RUN="false",
    LLM_PROVIDER="anthropic",
    ADMIN_USERNAME="admin",
    SESSION_SECRET="test-session-secret",
    COOKIE_SECURE="false",
    DATABASE_PATH=":memory:",
    DATABASE_URL="",
    RETENTION_DAYS="30",
    TELEGRAM_BOT_TOKEN="",
    KNOWLEDGE_FILE=os.path.join(_tmp, "knowledge.md"),
    STATIC_DIR=os.path.join(_tmp, "no-dist"),
)

import auth  # noqa: E402

os.environ["ADMIN_PASSWORD_HASH"] = auth.hash_password("correct horse battery")
