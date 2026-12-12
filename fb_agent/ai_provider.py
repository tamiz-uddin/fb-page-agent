"""Which language model the agent uses, editable from the dashboard.

Settings saved from the dashboard override .env; until something is saved,
the LLM_* / OPENAI_* / MISTRAL_* values in .env apply.

API keys:
- Encrypted at rest with a key derived from SESSION_SECRET (security.encrypt_secret).
- Never returned to the browser: the API only says whether a key is saved.
- Bound to the host they were entered for. Pointing a provider at a different
  address requires entering the key again, so a saved key cannot be sent to a
  new server by changing only the URL.
"""
import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlparse

import db
import security
from config import settings

PROVIDERS: dict[str, dict] = {
    "mistral": {"label": "Mistral", "default_url": "https://api.mistral.ai/v1", "env_key": "MISTRAL_API_KEY",
                "urls": {"https://api.mistral.ai/v1": "Global", "https://api.eu.mistral.ai/v1": "EU (EU/EFTA processing)",
                         "https://api.us.mistral.ai/v1": "US"}},
    "anthropic": {"label": "Claude (Anthropic)", "default_url": "", "env_key": "ANTHROPIC_API_KEY", "urls": {}},
    "openai": {"label": "OpenAI or compatible", "default_url": "https://api.openai.com/v1", "env_key": "OPENAI_API_KEY",
               "urls": {}},
}
_K_CONFIG = "llm_config"
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_lock = threading.Lock()
_cache: "LLMConfig | None" = None


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    model: str
    base_url: str  # "" for Anthropic's default
    json_mode: bool
    api_key: str  # "" means: let the SDK find credentials (Anthropic profile)
    source: str  # "dashboard" or ".env"

    @property
    def openai_compatible(self) -> bool:
        return self.provider in ("openai", "mistral")


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def check_url(url: str) -> str:
    """HTTPS only, except plain HTTP to this machine (a local Ollama or LM Studio)."""
    url = url.strip().rstrip("/")
    parts = urlparse(url)
    if parts.scheme == "https" and parts.hostname:
        return url
    if parts.scheme == "http" and (parts.hostname or "").lower() in _LOOPBACK:
        return url
    raise ConfigError("Use an https:// address (plain http only for localhost).")


def _env_config() -> LLMConfig:
    if settings.openai_compatible:
        default = PROVIDERS[settings.llm_provider]["default_url"]
        return LLMConfig(settings.llm_provider, settings.openai_model, settings.openai_base_url or default,
                         settings.openai_json_mode, settings.openai_api_key, ".env")
    return LLMConfig("anthropic", settings.claude_model, "", True, os.environ.get("ANTHROPIC_API_KEY", ""), ".env")


def _stored_key(provider: str, base_url: str) -> str:
    raw = db.get_setting(f"llm_key_{provider}")
    if raw:
        try:
            data = json.loads(security.decrypt_secret(raw) or "{}")
        except ValueError:
            return ""
        if isinstance(data, dict) and data.get("key") and data.get("host") == _host(base_url):
            return str(data["key"])
        return ""
    env = _env_config()
    if env.provider == provider and _host(env.base_url) == _host(base_url):
        return env.api_key
    if provider == "anthropic":
        return os.environ.get("ANTHROPIC_API_KEY", "")
    return ""


def current() -> LLMConfig:
    global _cache
    with _lock:
        if _cache is None:
            raw = db.get_setting(_K_CONFIG)
            try:
                c = json.loads(raw) if raw else None
            except ValueError:
                c = None
            if isinstance(c, dict) and c.get("provider") in PROVIDERS and c.get("model"):
                _cache = LLMConfig(c["provider"], str(c["model"]), str(c.get("base_url") or ""),
                                   bool(c.get("json_mode", True)),
                                   _stored_key(c["provider"], str(c.get("base_url") or "")), "dashboard")
            else:
                # No dashboard config, or a corrupt one: fall back to .env
                # rather than failing every request.
                _cache = _env_config()
        return _cache


def _invalidate() -> None:
    global _cache
    with _lock:
        _cache = None
    _clients.clear()


def saved_key(provider: str, base_url: str) -> str:
    """The saved key for a provider, only if it was entered for this host.

    Server-side reuse (e.g. Mistral transcription with the chat key); the
    value must never be returned to the browser."""
    if provider not in PROVIDERS:
        return ""
    return _stored_key(provider, base_url)


def has_key(provider: str, base_url: str | None = None) -> bool:
    if provider not in PROVIDERS:
        return False
    return bool(_stored_key(provider, base_url if base_url is not None else PROVIDERS[provider]["default_url"]))


def public() -> dict:
    c = current()
    return {
        "provider": c.provider, "model": c.model, "base_url": c.base_url, "json_mode": c.json_mode,
        "source": c.source, "has_key": bool(c.api_key),
        "saved_keys": {k: has_key(k, c.base_url if k == c.provider else v["default_url"]) for k, v in PROVIDERS.items()},
        "providers": [{"id": k, "label": v["label"], "default_url": v["default_url"],
                       "urls": [{"url": u, "label": lbl} for u, lbl in v["urls"].items()]}
                      for k, v in PROVIDERS.items()],
    }


def draft(provider: str, model: str, base_url: str | None, json_mode: bool, api_key: str | None) -> LLMConfig:
    """A config to test or save. Without api_key, the saved key is used only for the same host."""
    if provider not in PROVIDERS:
        raise ConfigError("Unknown provider.")
    url = "" if provider == "anthropic" else check_url(base_url or PROVIDERS[provider]["default_url"])
    key = (api_key or "").strip() or _stored_key(provider, url)
    if not key and provider != "anthropic":
        raise ConfigError("Enter the API key for this provider and address.")
    return LLMConfig(provider, (model or "").strip(), url, json_mode, key, "dashboard")


def save(cfg: LLMConfig, new_key: bool) -> dict:
    if not cfg.model:
        raise ConfigError("Choose a model.")
    if new_key:
        db.set_setting(f"llm_key_{cfg.provider}",
                       security.encrypt_secret(json.dumps({"key": cfg.api_key, "host": _host(cfg.base_url)})))
    db.set_setting(_K_CONFIG, json.dumps({"provider": cfg.provider, "model": cfg.model, "base_url": cfg.base_url,
                                          "json_mode": cfg.json_mode}))
    _invalidate()
    return public()


def forget_key(provider: str) -> dict:
    db.set_setting(f"llm_key_{provider}", "")
    _invalidate()
    return public()


def reset_to_env() -> dict:
    db.set_setting(_K_CONFIG, "")
    _invalidate()
    return public()


_clients: dict[str, object] = {}


def _client_id(cfg: LLMConfig) -> str:
    return hashlib.sha256(f"{cfg.provider}|{cfg.base_url}|{cfg.api_key}".encode()).hexdigest()


def openai_client(cfg: LLMConfig):
    import openai

    cid = _client_id(cfg)
    if cid not in _clients:
        if len(_clients) >= 8:
            _clients.clear()  # do not retain every key ever tested in memory
        _clients[cid] = openai.OpenAI(api_key=cfg.api_key or "none", base_url=cfg.base_url or None, timeout=60.0)
    return _clients[cid]


def anthropic_client(cfg: LLMConfig):
    import anthropic

    cid = _client_id(cfg)
    if cid not in _clients:
        if len(_clients) >= 8:
            _clients.clear()
        # Without a key the SDK uses ANTHROPIC_API_KEY or an `ant auth login` profile.
        _clients[cid] = anthropic.Anthropic(api_key=cfg.api_key) if cfg.api_key else anthropic.Anthropic()
    return _clients[cid]


_STATUS_HINTS = {
    401: "The API key was rejected.",
    402: "No API credit: the account or plan does not include API usage.",
    403: "This key is not allowed to use that model.",
    404: "Model or address not found.",
    429: "Rate limited or out of quota.",
}


def explain_error(exc: Exception) -> str:
    return _explain(exc)


def _explain(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    if status:
        return _STATUS_HINTS.get(status, f"The provider answered with an error ({status}).")
    if "Connection" in type(exc).__name__ or "Timeout" in type(exc).__name__:
        return "Could not reach the provider at that address."
    return "The request failed."


def list_models(cfg: LLMConfig) -> list[str]:
    try:
        if cfg.openai_compatible:
            return sorted(m.id for m in openai_client(cfg).models.list())
        return [m.id for m in anthropic_client(cfg).models.list(limit=100)]
    except Exception as exc:  # noqa: BLE001 - every provider error becomes a short message
        raise ConfigError(_explain(exc)) from None


def test(cfg: LLMConfig) -> dict:
    """One tiny request. Returns ok and the round-trip time; never echoes provider error bodies."""
    if not cfg.model:
        raise ConfigError("Choose a model.")
    started = time.monotonic()
    try:
        if cfg.openai_compatible:
            r = openai_client(cfg).chat.completions.create(
                model=cfg.model, max_tokens=5, messages=[{"role": "user", "content": "Reply with: OK"}])
            ok = bool(r.choices)
        else:
            r = anthropic_client(cfg).messages.create(
                model=cfg.model, max_tokens=5, messages=[{"role": "user", "content": "Reply with: OK"}])
            ok = bool(r.content)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": _explain(exc)}
    return {"ok": ok, "ms": round((time.monotonic() - started) * 1000)}
