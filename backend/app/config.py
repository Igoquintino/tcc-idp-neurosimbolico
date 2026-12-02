from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["development", "test", "production"]

_SECRET_PLACEHOLDERS = frozenset(
    {
        "sua_chave_openrouter_aqui",
        "seu_account_id_cloudflare_aqui",
        "seu_token_workers_ai_aqui",
    }
)


def _is_missing_or_placeholder(value: SecretStr | None) -> bool:
    if value is None:
        return True
    raw = value.get_secret_value().strip()
    return not raw or raw in _SECRET_PLACEHOLDERS


class Settings(BaseSettings):
    """Configurações da aplicação carregadas exclusivamente via ambiente / .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Execução ---
    APP_ENV: AppEnv = "development"
    MOCK_EXTERNAL_APIS: bool = True
    APP_VERSION: str = "0.1.0"
    LOG_LEVEL: str = "INFO"
    CORS_ORIGINS: str = "http://localhost:5173"
    MAX_UPLOAD_MB: int = 15
    DATA_DIR: Path = Path("/app/data")
    MODELS_DIR: Path = Path("/app/models")
    PROFILES_DIR: Path | None = None
    FIXTURES_DIR: Path | None = None

    # --- Jev 1.14 via OpenRouter ---
    OPENROUTER_API_KEY: SecretStr | None = None
    OPENROUTER_DECISIONS_URL: str = "https://openrouter.ai/api/alpha/decisions"
    JEV_MODEL_ID: str = "typesafe/jev-1.14"
    JEV_TIMEOUT_S: int = 30

    # --- Gemma 4 via Cloudflare Workers AI ---
    CLOUDFLARE_ACCOUNT_ID: SecretStr | None = None
    CLOUDFLARE_API_TOKEN: SecretStr | None = None
    CLOUDFLARE_VLM_MODEL: str = "@cf/google/gemma-4-26b-a4b-it"
    VLM_TEMPERATURE: float = 0.0
    VLM_SEED: int = 42
    VLM_BATCH_SIZE: int = 10
    VLM_TIMEOUT_S: int = 30
    HTTP_MAX_RETRIES: int = 3

    # --- CSV ---
    CSV_DELIMITER: str = ";"

    @property
    def mock_mode(self) -> bool:
        return self.MOCK_EXTERNAL_APIS

    @property
    def version(self) -> str:
        return self.APP_VERSION

    @property
    def data_dir(self) -> Path:
        return self.DATA_DIR

    @property
    def cors_origins_list(self) -> list[str]:
        origins: list[str] = []
        for raw_origin in self.CORS_ORIGINS.split(","):
            cleaned = raw_origin.strip().rstrip("/")
            if cleaned:
                origins.append(cleaned)
        return origins

    @model_validator(mode="after")
    def _validate_production_and_credentials(self) -> "Settings":
        if self.APP_ENV == "production":
            if "MOCK_EXTERNAL_APIS" not in self.model_fields_set:
                raise ValueError(
                    "APP_ENV=production exige definição explícita de MOCK_EXTERNAL_APIS "
                    "('false' em produção real ou 'true' apenas para homologação controlada)."
                )
            origins = self.cors_origins_list
            if not origins or any(origin == "*" for origin in origins):
                raise ValueError(
                    "APP_ENV=production exige CORS_ORIGINS explícito e sem wildcard ('*')."
                )

        if self.MOCK_EXTERNAL_APIS:
            return self

        required_secrets = (
            ("OPENROUTER_API_KEY", self.OPENROUTER_API_KEY),
            ("CLOUDFLARE_ACCOUNT_ID", self.CLOUDFLARE_ACCOUNT_ID),
            ("CLOUDFLARE_API_TOKEN", self.CLOUDFLARE_API_TOKEN),
        )
        missing = [name for name, val in required_secrets if _is_missing_or_placeholder(val)]
        if missing:
            raise ValueError(
                "MOCK_EXTERNAL_APIS=false exige credenciais válidas para: "
                f"{', '.join(missing)}. Configure-as no arquivo .env."
            )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Retorna instância única (cacheada) das configurações da aplicação."""
    return Settings()
