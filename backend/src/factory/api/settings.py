"""Settings from environment variables that start with `FACTORY_`."""

from pathlib import Path
from typing import Annotated, Any

from pydantic import BeforeValidator, Field, SecretStr
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy import URL

from factory.domain.config import DEFAULT_CONFIG_DIR


def _split(value: Any) -> Any:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


CommaSeparated = Annotated[tuple[str, ...], NoDecode, BeforeValidator(_split)]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FACTORY_",
        env_ignore_empty=True,
        frozen=True,
        hide_input_in_errors=True,  # it would print passwords
    )

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5433
    postgres_db: str = "factory"
    postgres_user: str = "factory"
    postgres_password: SecretStr

    neo4j_uri: str = "bolt://127.0.0.1:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: SecretStr

    # Without a token nobody can change anything through the API.
    admin_token: SecretStr | None = Field(default=None, min_length=16)
    host: str = "127.0.0.1"
    port: int = 8000
    allowed_hosts: CommaSeparated = ("localhost", "127.0.0.1")
    cors_origins: CommaSeparated = ()  # browsers only; empty keeps CORS off

    config_dir: Path = DEFAULT_CONFIG_DIR
    scenario: str = "nominal_baseline"

    # Raw telemetry: readings, asset states and snapshots. Everything else is kept.
    telemetry_keep_runs: int = Field(default=5, ge=1)
    telemetry_keep_steps: int = Field(default=14_400, ge=600)

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


def load_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # required values come from the environment
