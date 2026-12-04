"""Application settings, loaded from environment variables / backend/.env."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # ---- App ----
    app_name: str = "Production Intelligence Agents"
    environment: str = "dev"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # ---- Database (Neon / any PostgreSQL) ----
    # Neon example: postgresql+psycopg://user:pass@ep-xxx.region.aws.neon.tech/neondb?sslmode=require
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/agentdb"
    # Optional read-only role used by the agent's SQL tool. Falls back to database_url
    # (queries are still forced into READ ONLY transactions).
    readonly_database_url: str | None = None
    # Prefix for this app's own tables so we never collide with other teams in a shared Neon DB.
    table_prefix: str = "pa_"
    # In-memory cache of mapped entities (seconds). The app refreshes it in the background at about
    # half this interval, so pages never wait on the database. 0 disables caching.
    data_cache_ttl_s: int = 120

    # ---- Domo AI (LLM) ----
    llm_provider: str = "domo"          # "domo" or "none" (offline, rule-based answers)
    domo_subdomain: str | None = None   # e.g. gwcteq-partner
    domo_token: str | None = None
    domo_model: str | None = None       # e.g. domo.domo_ai.domogpt-small-v2.1:anthropic
    domo_use_response_format: bool = False
    llm_temperature: float = 0.1
    llm_max_tokens: int = 1500
    agent_max_steps: int = 5

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def llm_enabled(self) -> bool:
        return self.llm_provider.lower() == "domo" and bool(self.domo_subdomain and self.domo_token)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()


def T(name: str) -> str:
    """Return the prefixed name of one of this app's own tables."""
    return f"{settings.table_prefix}{name}"
