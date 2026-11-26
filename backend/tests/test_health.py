from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


def test_health_returns_200_and_reflects_mock_mode_true(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "true")
    monkeypatch.setenv("APP_VERSION", "0.1.0")
    get_settings.cache_clear()

    client = TestClient(app)
    resp = client.get("/api/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "status": "ok",
        "version": "0.1.0",
        "mock_mode": True,
        "ocr_loaded": False,
    }


def test_health_reflects_mock_mode_false_and_exposes_no_secrets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    secret_or = "secret-openrouter-health-check"
    secret_cf_id = "secret-cf-id-health-check"
    secret_cf_tok = "secret-cf-token-health-check"

    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "false")
    monkeypatch.setenv("APP_VERSION", "1.2.3")
    monkeypatch.setenv("OPENROUTER_API_KEY", secret_or)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", secret_cf_id)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", secret_cf_tok)
    get_settings.cache_clear()

    client = TestClient(app)
    resp = client.get("/api/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["version"] == "1.2.3"
    assert body["mock_mode"] is False
    assert body["ocr_loaded"] is False
    for secret in (secret_or, secret_cf_id, secret_cf_tok):
        assert secret not in resp.text
