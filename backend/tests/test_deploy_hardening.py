"""Testes TDD de endurecimento de produção, lockfile, CORS e deploy free-tier (T9.1 e T9.2)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from app.config import Settings, get_settings
from app.main import create_app
from app.services import mock_fixtures
from fastapi.testclient import TestClient
from pydantic import ValidationError

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"

_SECRET_OPENROUTER = "test-openrouter-prod-secret-987"
_SECRET_CF_ACCOUNT = "test-cf-account-prod-123"
_SECRET_CF_TOKEN = "test-cf-token-prod-456"

_PINNED_LOCK_RE = re.compile(
    r"^(?P<name>[A-Za-z0-9_.-]+)(?:\[[A-Za-z0-9_,.-]+\])?==(?P<version>[^\s#]+)$"
)


def _normalize_pkg(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def test_production_requires_explicit_mock_external_apis(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """T9.1 / INV-11: em APP_ENV=production, MOCK_EXTERNAL_APIS não pode ficar implícito."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MOCK_EXTERNAL_APIS", raising=False)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("CORS_ORIGINS", "https://tcc-idp.pages.dev")
    get_settings.cache_clear()

    with pytest.raises(ValidationError) as exc_info:
        get_settings()

    assert "MOCK_EXTERNAL_APIS" in str(exc_info.value)

    # Explícito em produção com credenciais válidas deve funcionar
    settings = Settings(
        _env_file=None,
        APP_ENV="production",
        MOCK_EXTERNAL_APIS=False,
        CORS_ORIGINS="https://tcc-idp.pages.dev",
        OPENROUTER_API_KEY=_SECRET_OPENROUTER,
        CLOUDFLARE_ACCOUNT_ID=_SECRET_CF_ACCOUNT,
        CLOUDFLARE_API_TOKEN=_SECRET_CF_TOKEN,
    )
    assert settings.APP_ENV == "production"
    assert settings.MOCK_EXTERNAL_APIS is False


@pytest.mark.parametrize(
    "bad_cors",
    ["*", "https://tcc-idp.pages.dev,*", "https://tcc-idp.pages.dev, * ", "   "],
)
def test_production_rejects_wildcard_or_empty_cors_origins(bad_cors: str) -> None:
    """T9.2 / INV-11: produção rejeita CORS wildcard (`*`) ou vazio."""
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            _env_file=None,
            APP_ENV="production",
            MOCK_EXTERNAL_APIS=True,
            CORS_ORIGINS=bad_cors,
        )

    assert "CORS_ORIGINS" in str(exc_info.value)


def test_cors_origins_strips_trailing_slash_and_allows_preflight() -> None:
    """T9.2: normaliza `/` final em CORS_ORIGINS e responde preflight OPTIONS corretamente."""
    settings = Settings(
        _env_file=None,
        APP_ENV="production",
        MOCK_EXTERNAL_APIS=True,
        CORS_ORIGINS="https://tcc-idp.pages.dev/, http://localhost:5173/",
    )
    assert settings.cors_origins_list == [
        "https://tcc-idp.pages.dev",
        "http://localhost:5173",
    ]

    app = create_app(settings=settings)
    client = TestClient(app)
    resp = client.options(
        "/api/health",
        headers={
            "Origin": "https://tcc-idp.pages.dev",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "https://tcc-idp.pages.dev"


def test_fixtures_dir_configurable_via_settings_in_mock_fixtures(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """T9.1: FIXTURES_DIR em Settings redireciona leitura de fixtures mock sem alterar padrão."""
    vlm_dir = tmp_path / "vlm"
    jev_dir = tmp_path / "jev"
    vlm_dir.mkdir()
    jev_dir.mkdir()

    (vlm_dir / "custom_tally.json").write_text(
        json.dumps({"choices": [{"message": {"content": '{"cells": []}'}}]}),
        encoding="utf-8",
    )
    (jev_dir / "custom_row.json").write_text(
        json.dumps({"answers": {"COL_plausivel": {"noul": 0.93}}}),
        encoding="utf-8",
    )

    monkeypatch.setenv("FIXTURES_DIR", str(tmp_path))
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "true")
    get_settings.cache_clear()

    try:
        vlm_payload = mock_fixtures.load_vlm_fixture("custom_tally")
        jev_payload = mock_fixtures.load_jev_fixture("custom_row")
        assert vlm_payload["choices"][0]["message"]["content"] == '{"cells": []}'
        assert jev_payload["answers"]["COL_plausivel"]["noul"] == 0.93

        # Fallback para DEFAULT_FIXTURES_DIR quando FIXTURES_DIR=None
        monkeypatch.delenv("FIXTURES_DIR", raising=False)
        get_settings.cache_clear()
        default_vlm = mock_fixtures.load_vlm_fixture("tally_batch_ok")
        assert default_vlm["model"] == "@cf/google/gemma-4-26b-a4b-it"
    finally:
        monkeypatch.delenv("FIXTURES_DIR", raising=False)
        get_settings.cache_clear()


def test_dockerfile_and_compose_hardening_t9_1() -> None:
    """T9.1 / INV-08 / INV-09 / INV-11: Dockerfile não-root, healthcheck, 1 worker e composes seguros."""
    dockerfile = (BACKEND_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM python:3.12.3-slim" in dockerfile
    assert "PIP_NO_CACHE_DIR=1" in dockerfile
    assert "OMP_NUM_THREADS=1" in dockerfile
    assert "APP_ENV=production" in dockerfile
    assert "USER appuser" in dockerfile
    assert "HEALTHCHECK" in dockerfile
    assert "/api/health" in dockerfile
    assert "--workers 1" in dockerfile
    # Evitar duplicação literal da versão do opencv-python-headless fora do requirements.txt
    assert "opencv-python-headless==" not in dockerfile

    compose_dev = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "mem_limit: 512m" in compose_dev
    assert "./backend/data:/app/data" in compose_dev
    assert "--reload" in compose_dev
    assert "npm ci" in compose_dev
    assert "VITE_API_PROXY_TARGET=http://backend:8000" in compose_dev
    assert "service_healthy" in compose_dev
    assert compose_dev.endswith("\n")

    prod_compose_path = REPO_ROOT / "docker-compose.prod.yml"
    assert prod_compose_path.is_file(), "docker-compose.prod.yml ausente."
    compose_prod = prod_compose_path.read_text(encoding="utf-8")
    assert "mem_limit: 512m" in compose_prod
    assert "APP_ENV=production" in compose_prod
    assert "./backend/tests" not in compose_prod
    assert "./backend/app:/app/app" not in compose_prod


def test_requirements_lock_pinned_without_dev_or_forbidden_packages() -> None:
    """T9.1 / INV-07 / INV-08 / INV-09: requirements.lock.txt 100% fixado para Python 3.12.3."""
    lock_path = BACKEND_DIR / "requirements.lock.txt"
    assert lock_path.is_file(), "backend/requirements.lock.txt ausente."

    content = lock_path.read_text(encoding="utf-8")
    assert "Python 3.12.3" in content

    pinned: dict[str, str] = {}
    for raw_line in content.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        assert not line.startswith(("-r ", "--requirement ", "-e ", "--editable ")), (
            f"Lockfile não deve conter diretivas relativas: {line!r}"
        )
        match = _PINNED_LOCK_RE.match(line)
        assert match is not None, f"Pacote sem pin '==' no lockfile: {line!r}"
        pinned[_normalize_pkg(match.group("name"))] = match.group("version")

    for required in (
        "fastapi",
        "uvicorn",
        "pydantic",
        "pydantic-settings",
        "httpx",
        "numpy",
        "opencv-python-headless",
        "onnxruntime",
        "rapidfuzz",
        "pillow",
        "rapidocr-onnxruntime",
    ):
        assert required in pinned, f"Dependência de produção ausente no lockfile: {required}"

    forbidden = {
        "opencv-python",
        "paddle",
        "paddlepaddle",
        "paddleocr",
        "requests",
        "pytest",
        "pytest-asyncio",
        "ruff",
        "jiwer",
        "scikit-learn",
        "scipy",
    }
    found_forbidden = forbidden & set(pinned.keys())
    assert not found_forbidden, (
        f"Pacotes dev/GUI/proibidos encontrados no requirements.lock.txt: {sorted(found_forbidden)}"
    )


def test_free_tier_deploy_artifacts_and_no_secrets_t9_2() -> None:
    """T9.2 / INV-05 / INV-11: Render, Cloudflare Pages, guia e .env.example sem segredos."""
    render_path = REPO_ROOT / "render.yaml"
    assert render_path.is_file(), "render.yaml ausente."
    render_text = render_path.read_text(encoding="utf-8")
    assert "runtime: docker" in render_text
    assert "healthCheckPath: /api/health" in render_text
    assert "APP_ENV" in render_text and "production" in render_text
    assert "MOCK_EXTERNAL_APIS" in render_text
    assert "sync: false" in render_text
    assert "sk-or-v1-" not in render_text
    assert "cfut_" not in render_text

    redirects_path = FRONTEND_DIR / "public" / "_redirects"
    assert redirects_path.is_file(), "frontend/public/_redirects ausente para SPA."
    assert "/index.html 200" in redirects_path.read_text(encoding="utf-8")

    guide_path = REPO_ROOT / "docs" / "deploy" / "guia_deploy_free_tier.md"
    assert guide_path.is_file(), "docs/deploy/guia_deploy_free_tier.md ausente."
    guide_text = guide_path.read_text(encoding="utf-8")
    for required_term in ("CORS_ORIGINS", "VITE_API_BASE_URL", "docker stats", "512", "LGPD"):
        assert required_term in guide_text

    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "APP_ENV=" in env_example
    assert "FIXTURES_DIR" in env_example
    assert env_example.endswith("\n")
