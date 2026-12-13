"""Settings loaded from environment variables (or a local .env file).

Secrets are never hardcoded: copy .env.example to .env and fill it in.
"""
import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

load_dotenv()


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


class Settings:
    def __init__(self) -> None:
        self.app_id = _required("FB_APP_ID")  # App settings > Basic > App ID (not secret)
        self.app_secret = _required("FB_APP_SECRET")  # App settings > Basic > App secret
        self.verify_token = _required("FB_VERIFY_TOKEN")  # any random string you choose
        self.page_access_token = _required("FB_PAGE_ACCESS_TOKEN")
        self.page_id = _required("FB_PAGE_ID")
        self.graph_version = os.environ.get("FB_GRAPH_VERSION", "v26.0")
        # Instagram (optional): the IG user id of the connected professional account. Empty = disabled.
        self.instagram_user_id = os.environ.get("IG_USER_ID", "").strip()

        # DRY_RUN=true: decide and log, but never post anything to Facebook.
        self.dry_run = os.environ.get("DRY_RUN", "true").lower() != "false"
        self.knowledge_file = os.environ.get("KNOWLEDGE_FILE", "knowledge.md")
        # Built-in pretraining pack (relationship playbooks, conversation craft), personal mode only.
        # Lives next to the knowledge file: repo root in dev, the writable /data volume in Docker.
        self.pretraining_file = str(Path(self.knowledge_file).with_name("pretraining.md"))

        # LLM provider: "anthropic" (Claude), "mistral" (Mistral API) or "openai" (any OpenAI-compatible API)
        self.llm_provider = os.environ.get("LLM_PROVIDER", "anthropic").strip().lower()
        if self.llm_provider not in ("anthropic", "openai", "mistral"):
            raise RuntimeError("LLM_PROVIDER must be 'anthropic', 'openai' or 'mistral'")
        # Mistral's chat completions API is reached through the same OpenAI-compatible client.
        self.openai_compatible = self.llm_provider in ("openai", "mistral")

        # Claude (credentials come from ANTHROPIC_API_KEY or `ant auth login`)
        self.claude_model = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")

        # OpenAI-compatible (also used for Mistral, with its own key, model and URL)
        if self.llm_provider == "mistral":
            self.openai_api_key = _required("MISTRAL_API_KEY")
            self.openai_model = _required("MISTRAL_MODEL")
            # api.eu.mistral.ai keeps processing in the EU/EFTA (costs more); api.us.mistral.ai in the US.
            self.openai_base_url = os.environ.get("MISTRAL_BASE_URL", "").strip() or "https://api.mistral.ai/v1"
        else:
            if self.llm_provider == "openai":
                self.openai_api_key = _required("OPENAI_API_KEY")
                self.openai_model = _required("OPENAI_MODEL")
            else:
                self.openai_api_key = os.environ.get("OPENAI_API_KEY", "")
                self.openai_model = os.environ.get("OPENAI_MODEL", "")
            # Empty = https://api.openai.com/v1. Otherwise the provider's base URL.
            self.openai_base_url = os.environ.get("OPENAI_BASE_URL", "").strip()
        # Sends response_format={"type": "json_object"}; set false if the provider rejects it.
        self.openai_json_mode = os.environ.get("OPENAI_JSON_MODE", "true").lower() != "false"

        self.admin_username = _required("ADMIN_USERNAME")
        # Generate with: python auth.py hash   (never store the plain password)
        self.admin_password_hash = _required("ADMIN_PASSWORD_HASH")
        # Signs the session cookie. Generate with: python -c "import secrets; print(secrets.token_urlsafe(48))"
        self.session_secret = _required("SESSION_SECRET")
        # true behind HTTPS (production). Set false only for http://localhost development.
        self.cookie_secure = os.environ.get("COOKIE_SECURE", "true").lower() != "false"
        self.database_path = os.environ.get("DATABASE_PATH", "data/agent.db")
        # PostgreSQL in production, e.g. postgresql+psycopg://user:pass@host:5432/agent.
        # Empty: a local SQLite file at DATABASE_PATH (development and tests).
        self.database_url = os.environ.get("DATABASE_URL", "").strip()
        # Stored messages and comments are deleted after this many days (0 = keep forever).
        try:
            self.retention_days = int(os.environ.get("RETENTION_DAYS", "30"))
        except ValueError:
            raise RuntimeError("RETENTION_DAYS must be a whole number of days") from None
        # Times shown to / reasoned about by the agent use this timezone, not the
        # server's (a VPS is often UTC). An unknown name falls back safely
        # instead of stopping the server from starting.
        self.timezone = os.environ.get("AGENT_TIMEZONE", "").strip() or "Asia/Dhaka"
        try:
            self.tzinfo = ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            self.timezone = "Asia/Dhaka"
            self.tzinfo = ZoneInfo(self.timezone)
        self.agent_timezone = self.timezone  # alias matching the env var name
        # Public address, e.g. https://agent.tamiz.pro (links in the data deletion callback). Optional.
        self.public_url = os.environ.get("PUBLIC_URL", "").strip().rstrip("/")

        # Media understanding (Phase 1, off by default; dashboard Settings > AI
        # overrides these). Voice transcription uses an OpenAI-compatible
        # endpoint (Mistral Voxtral included; the dashboard preset reuses the
        # saved Mistral key, Anthropic has no audio API).
        self.media_voice_enabled = os.environ.get("MEDIA_VOICE_ENABLED", "false").lower() == "true"
        self.media_image_enabled = os.environ.get("MEDIA_IMAGE_ENABLED", "false").lower() == "true"
        self.transcribe_base_url = os.environ.get("TRANSCRIBE_BASE_URL", "").strip()
        self.transcribe_model = os.environ.get("TRANSCRIBE_MODEL", "").strip()
        self.transcribe_key = os.environ.get("TRANSCRIBE_API_KEY", "").strip()

        # Self-check critic (Phase 3, off by default; dashboard Settings >
        # Assistant overrides these). Scope: personal_dm | dm | all. The
        # daily cap bounds LLM-critic calls (0 = deterministic checks only;
        # flagged replies then wait for the owner instead of auto-sending).
        self.critic_enabled = os.environ.get("CRITIC_ENABLED", "false").lower() == "true"
        self.critic_scope = os.environ.get("CRITIC_SCOPE", "personal_dm").strip().lower()
        if self.critic_scope not in ("personal_dm", "dm", "all"):
            self.critic_scope = "personal_dm"
        try:
            self.critic_daily_cap = max(0, min(int(os.environ.get("CRITIC_DAILY_CAP", "50")), 1000))
        except ValueError:
            raise RuntimeError("CRITIC_DAILY_CAP must be a whole number") from None

        # Always-reply toggle (off by default; dashboard Settings >
        # Assistant overrides this). Auto mode already guarantees a sent,
        # relation/mood-based reply to every genuine personal DM; this
        # toggle only extends that guarantee into Review-first mode.
        # Per-person pause and dry-run still apply. See guarantee.py.
        self.always_reply_enabled = os.environ.get("ALWAYS_REPLY_ENABLED", "false").lower() == "true"

        # Telegram approvals (optional). Create a bot with @BotFather and put its token here;
        # then connect your own chat from the dashboard (Settings > Telegram).
        self.telegram_bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


settings = Settings()
