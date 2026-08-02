from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="PIGION_", extra="ignore")

    api_key: str = Field(min_length=16)
    gemini_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GEMINI_API_KEY", "PIGION_GEMINI_API_KEY"),
    )
    gemini_model: str = "gemini-2.5-flash-lite"
    database_path: Path = Path("./data/pigion.db")
    host: str = "0.0.0.0"
    port: int = Field(default=8787, ge=1, le=65535)
    timezone: str = "UTC"
    max_session_messages: int = Field(default=12, ge=2, le=50)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"unknown timezone: {value}") from exc
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
