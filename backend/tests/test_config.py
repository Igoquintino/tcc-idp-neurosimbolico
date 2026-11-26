from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings

_SECRET_OPENROUTER = "test-openrouter-secret-xyz987"
_SECRET_CF_ACCOUNT = "test-cf-account-secret-123"
_SECRET_CF_TOKEN = "test-cf-token-secret-456"


def test_settings_defaults_in_mock_mode(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    for var in ("OPENROUTER_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "true")
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.MOCK_EXTERNAL_APIS is True
    assert settings.mock_mode is True
    assert settings.APP_VERSION == "0.1.0"
    assert settings.version == "0.1.0"
    assert settings.LOG_LEVEL == "INFO"
    assert settings.CORS_ORIGINS == "http://localhost:5173"
    assert settings.cors_origins_list == ["http://localhost:5173"]
    assert settings.MAX_UPLOAD_MB == 15
    assert settings.DATA_DIR == Path("/app/data")
    assert settings.data_dir == Path("/app/data")
    assert settings.MODELS_DIR == Path("/app/models")
    assert settings.OPENROUTER_DECISIONS_URL == "https://openrouter.ai/api/alpha/decisions"
    assert settings.JEV_MODEL_ID == "typesafe/jev-1.14"
    assert settings.JEV_TIMEOUT_S == 30
    assert settings.CLOUDFLARE_VLM_MODEL == "@cf/google/gemma-4-26b-a4b-it"
    assert settings.VLM_TEMPERATURE == 0.0
    assert settings.VLM_SEED == 42
    assert settings.VLM_BATCH_SIZE == 10
    assert settings.VLM_TIMEOUT_S == 30
    assert settings.HTTP_MAX_RETRIES == 3
    assert settings.CSV_DELIMITER == ";"


def test_fail_fast_when_not_mock_and_secrets_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    for var in ("OPENROUTER_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "false")
    get_settings.cache_clear()

    with pytest.raises(ValidationError) as exc_info:
        get_settings()

    msg = str(exc_info.value)
    assert "OPENROUTER_API_KEY" in msg
    assert "CLOUDFLARE_ACCOUNT_ID" in msg
    assert "CLOUDFLARE_API_TOKEN" in msg


@pytest.mark.parametrize(
    ("missing_var", "placeholder"),
    [
        ("OPENROUTER_API_KEY", "sua_chave_openrouter_aqui"),
        ("CLOUDFLARE_ACCOUNT_ID", "seu_account_id_cloudflare_aqui"),
        ("CLOUDFLARE_API_TOKEN", "seu_token_workers_ai_aqui"),
    ],
)
def test_fail_fast_when_not_mock_and_placeholder_used(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    missing_var: str,
    placeholder: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "false")
    monkeypatch.setenv("OPENROUTER_API_KEY", _SECRET_OPENROUTER)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", _SECRET_CF_ACCOUNT)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", _SECRET_CF_TOKEN)
    monkeypatch.setenv(missing_var, placeholder)
    get_settings.cache_clear()

    with pytest.raises(ValidationError) as exc_info:
        get_settings()

    assert missing_var in str(exc_info.value)


def test_secrets_hidden_in_repr_str_and_json(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    settings = Settings(
        _env_file=None,
        MOCK_EXTERNAL_APIS=False,
        OPENROUTER_API_KEY=_SECRET_OPENROUTER,
        CLOUDFLARE_ACCOUNT_ID=_SECRET_CF_ACCOUNT,
        CLOUDFLARE_API_TOKEN=_SECRET_CF_TOKEN,
    )

    serialized = f"{repr(settings)}\n{str(settings)}\n{settings.model_dump_json()}"
    for secret in (_SECRET_OPENROUTER, _SECRET_CF_ACCOUNT, _SECRET_CF_TOKEN):
        assert secret not in serialized


def test_get_settings_lru_cache_and_clear(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("APP_VERSION", "1.0.0")
    get_settings.cache_clear()

    first = get_settings()
    second = get_settings()
    assert first is second
    assert first.version == "1.0.0"

    monkeypatch.setenv("APP_VERSION", "2.0.0")
    assert get_settings().version == "1.0.0"

    get_settings.cache_clear()
    assert get_settings().version == "2.0.0"
