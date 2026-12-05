"""Application configuration loaded from environment variables."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the portfolio management engine."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development")
    app_name: str = Field(default="autonomous-portfolio-engine")
    log_level: str = Field(default="INFO")

    database_url: str = Field(
        default="postgresql+psycopg://yubi_portfolio:yubi_portfolio_dev_password@localhost:5432/yubi_portfolio_db"
    )
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_max_overflow: int = Field(default=20, ge=0, le=100)

    simulation_default_seed: int = Field(default=42)
    simulation_base_currency: str = Field(default="USD", min_length=3, max_length=3)
    transaction_commission_bps: int = Field(default=5, ge=0)
    transaction_slippage_bps: int = Field(default=5, ge=0)
    agent_timeout_seconds: float = Field(default=10.0, gt=0.0)
    agent_max_retries: int = Field(default=2, ge=0)
    max_worker_concurrency: int = Field(default=8, ge=1, le=64)
    authorization_ttl_seconds: int = Field(default=3600, ge=1)

    api_host: str = Field(default="0.0.0.0")
    api_port: int = Field(default=8000, ge=1, le=65535)
    cors_origins: str = Field(default="http://localhost:5173,http://localhost:3000")

    @property
    def cors_origin_list(self) -> list[str]:
        """Parse comma-separated CORS origins."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
