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

    # A trusted server configuration owns model selection and credentials.
    default_llm_provider: str = "local"
    llm_model: str = ""
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_factory: str = ""
    llm_fallback_models: str = ""

    @property
    def configured_models(self) -> list[str]:
        if not self.llm_model.strip() or not (self.llm_base_url.strip() or self.llm_factory.strip()):
            return []
        names = [self.llm_model, *self.llm_fallback_models.split(",")]
        return list(dict.fromkeys(m.strip() for m in names if m.strip()))

    @property
    def effective_provider(self) -> str:
        if self.default_llm_provider.strip().lower() == "configured" and self.configured_models:
            return "configured"
        return "local"

    def default_model_for(self, provider: str) -> str:
        return self.llm_model.strip() if provider == "configured" else "extractive"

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
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key)

    @property
    def google_sso_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()
