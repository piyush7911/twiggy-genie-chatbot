from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
WEB_DIST = ROOT / "web/dist"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", extra="ignore", hide_input_in_errors=True
    )
    database_url: SecretStr
    direct_database_url: SecretStr | None = None
    public_origin: str = "http://localhost:5173"
    model_calls_per_day: int = 500
    port: int = 8000
    openai_base_url: str = "https://api.openai.com/v1"
    openai_api_key: SecretStr = SecretStr("")
    openai_model: str = "gpt-4.1-mini"
    openai_embedding_model: str = "text-embedding-3-small"

    def url(self, migrate=False):
        secret = (self.direct_database_url if migrate else None) or self.database_url
        return secret.get_secret_value().replace("postgresql://", "postgresql+psycopg://", 1)


settings = Settings()
