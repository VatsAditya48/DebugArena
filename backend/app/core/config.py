from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "DebugArena API"
    app_version: str = "0.1.0"
    environment: str = "development"
    database_url: str
    secret_key: str = Field(min_length=32)
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    cors_origin_regex: str | None = None
    frontend_host: str | None = None

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Convert postgres:// or postgresql:// URLs to psycopg3 dialect."""
        if not isinstance(value, str):
            return value
        if value.startswith("postgres://"):
            return "postgresql+psycopg://" + value[len("postgres://") :]
        if value.startswith("postgresql://"):
            return "postgresql+psycopg://" + value[len("postgresql://") :]
        return value

    # Code execution engine settings (Docker is strictly mandatory in production)
    code_runner_backend: str = "docker"
    code_runner_image: str = "debugarena-runner:latest"
    code_runner_timeout_seconds: float = 5.0
    max_source_code_bytes: int = 65536
    max_stdin_bytes: int = 32768

    # Guided AI Debugging & Gemini settings
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_api_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_timeout_seconds: float = 12.0
    debug_default_max_total_tokens: int = 2500
    debug_default_max_output_tokens: int = 200
    debug_default_max_ai_requests: int = 10
    debug_default_max_context_bytes: int = 8192

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [
            origin.strip().rstrip("/")
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]
        if self.frontend_host:
            host = self.frontend_host.strip().rstrip("/")
            if host:
                origin = host if host.startswith(("http://", "https://")) else f"https://{host}"
                if origin not in origins:
                    origins.append(origin)
        return origins


settings = Settings()
