"""Application settings loaded from environment variables."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the Expense Claim Checker."""

    database_url: str = "postgresql://postgres:postgres@localhost:5432/expense_claims"
    groq_api_key: str = ""
    llm_model: str = "llama-3.1-8b-instant"
    embedding_model: str = "all-MiniLM-L6-v2"
    policy_path: str = "data/policy.md"
    daily_meal_cap_inr: float = 800.0
    hotel_approval_threshold_inr: float = 4000.0
    enable_semantic_embeddings: bool = True

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
