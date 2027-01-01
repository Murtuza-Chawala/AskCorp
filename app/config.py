"""Centralized configuration via Pydantic Settings (.env backed)."""

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AskCorp"
    app_env: str = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    jwt_secret_key: str = "askcorp-local-dev-jwt-secret-key-2026"
    session_expire_hours: int = 12

    # LLM Providers (Gemini/OpenRouter free tier, opt-in paid Grok)
    default_llm_provider: str = "gemini"
    default_gemini_model: str = "gemini-flash-lite-latest"
    gemini_fallback_models: str = "gemini-3.5-flash,gemini-3-flash-preview"
    gemini_api_key: str = ""

    openrouter_api_key: str = ""
    default_openrouter_model: str = "meta-llama/llama-3.3-70b-instruct:free"

    # Explicit opt-in: Grok API requests may be billed. Never fall back to Grok.
    grok_enabled: bool = False
    xai_api_key: str = ""
    default_grok_model: str = "grok-4.7"

    @property
    def effective_provider(self) -> str:
        provider = self.default_llm_provider.strip().lower()
        if provider == "gemini" and not self.gemini_api_key.strip():
            return "local"
        if provider == "openrouter" and not self.openrouter_api_key.strip():
            return "local"
        return provider

    def default_model_for(self, provider: str) -> str:
        return {
            "local": "extractive",
            "gemini": self.default_gemini_model,
            "openrouter": self.default_openrouter_model,
            "grok": self.default_grok_model,
        }.get(provider.strip().lower(), self.default_gemini_model)

    # Langfuse Observability (optional free cloud tier)
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = "https://cloud.langfuse.com"

    # Google OAuth2 / OIDC SSO (optional; local Enterprise SSO simulator always available)
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/auth/google/callback"

    # Storage paths
    app_db_path: str = "data/askcorp.db"
    checkpoint_db_path: str = "data/langgraph_checkpoints.db"
    docs_dir: str = "data/docs"
    faiss_index_dir: str = "data/faiss_index"

    @property
    def base_dir(self) -> Path:
        return Path(__file__).resolve().parent.parent

    @property
    def db_file(self) -> Path:
        p = Path(self.app_db_path)
        return p if p.is_absolute() else self.base_dir / p

    @property
    def checkpoint_file(self) -> Path:
        p = Path(self.checkpoint_db_path)
        return p if p.is_absolute() else self.base_dir / p

    @property
    def docs_path(self) -> Path:
        p = Path(self.docs_dir)
        return p if p.is_absolute() else self.base_dir / p

    @property
    def faiss_path(self) -> Path:
        p = Path(self.faiss_index_dir)
        return p if p.is_absolute() else self.base_dir / p

    @property
    def gemini_fallbacks(self) -> list[str]:
        return [m.strip() for m in self.gemini_fallback_models.split(",") if m.strip()]

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key)

    @property
    def google_sso_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()
