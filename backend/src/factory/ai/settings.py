"""Settings from environment variables that start with `AI_`. Keys never leave the server."""

from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AiSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AI_",
        env_ignore_empty=True,
        frozen=True,
        hide_input_in_errors=True,  # it would print the key
        str_strip_whitespace=True,  # "AI_MODEL= name" in a .env file
    )

    # demo: the deterministic router. llm: a model plans, with fallback if templates are allowed.
    mode: Literal["demo", "llm", "off"] = "demo"

    # Any endpoint that speaks the OpenAI chat completions API, such as Ollama's /v1.
    base_url: str | None = None
    model: str | None = None
    api_key: SecretStr | None = None
    # For the whole call: waiting for a free slot, the request and its answer.
    timeout_s: float = Field(default=20.0, gt=0, le=120)
    max_tokens: int = Field(default=400, ge=64, le=4000)
    # Some newer models take only max_completion_tokens, and no temperature.
    token_limit_field: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"
    send_temperature: bool = True
    # json_schema: strict structured output. json_object: JSON mode. none: the prompt only.
    structured_output: Literal["json_schema", "json_object", "none"] = "json_schema"
    allow_generated_cypher: bool = True
    allow_templates: bool = True

    # For everyone together, in both modes: each question costs database reads.
    max_questions_per_minute: int = Field(default=60, ge=1, le=6000)
    max_concurrent: int = Field(default=4, ge=1, le=64)

    # Cypher-only mode: into how many tasks the manager may divide a question. Each has its own
    # query, and the queries are written at the same time. 1: never, which saves one request.
    max_tasks: int = Field(default=3, ge=1, le=5)

    # Optional least-privilege credentials for generated queries. Neo4j Community has no roles.
    neo4j_user: str | None = None
    neo4j_password: SecretStr | None = None

    @property
    def llm_configured(self) -> bool:
        return self.mode == "llm" and bool(self.base_url) and bool(self.model)


def load_ai_settings() -> AiSettings:
    return AiSettings()
