"""Settings loaded from environment variables (or a local .env file).

Secrets are never hardcoded: copy .env.example to .env and fill it in.
"""
import os

from dotenv import load_dotenv

load_dotenv()


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


class Settings:
    def __init__(self) -> None:
        # Meta app + Page
        self.app_id = _required("FB_APP_ID")  # App settings > Basic > App ID (not secret)
        self.app_secret = _required("FB_APP_SECRET")  # App settings > Basic > App secret
        self.verify_token = _required("FB_VERIFY_TOKEN")  # any random string you choose
        self.page_access_token = _required("FB_PAGE_ACCESS_TOKEN")
        self.page_id = _required("FB_PAGE_ID")
        self.graph_version = os.environ.get("FB_GRAPH_VERSION", "v26.0")

        # Behaviour
        # DRY_RUN=true: decide and log, but never post anything to Facebook.
        self.dry_run = os.environ.get("DRY_RUN", "true").lower() != "false"
        self.knowledge_file = os.environ.get("KNOWLEDGE_FILE", "knowledge.md")

        # LLM provider: "anthropic" (Claude) or "openai" (any OpenAI-compatible API)
        self.llm_provider = os.environ.get("LLM_PROVIDER", "anthropic").strip().lower()
        if self.llm_provider not in ("anthropic", "openai"):
            raise RuntimeError("LLM_PROVIDER must be 'anthropic' or 'openai'")

        # Claude (credentials come from ANTHROPIC_API_KEY or `ant auth login`)
        self.claude_model = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")

        # OpenAI-compatible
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


settings = Settings()
