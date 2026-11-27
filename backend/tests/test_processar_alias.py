from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import get_settings
from app.main import app


def _make_jpeg_bytes(size: tuple[int, int] = (320, 240)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, color=(240, 240, 240)).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture()
def api_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "true")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    return TestClient(app)


def test_post_processar_alias_creates_job_and_completes_pipeline(
    api_client: TestClient,
) -> None:
    resp = api_client.post(
        "/processar",
        files={"file": ("ficha.jpg", _make_jpeg_bytes(), "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    assert resp.status_code == 202
    created = resp.json()
    assert created["status"] == "queued"
    job_id = created["job_id"]

    status_resp = api_client.get(f"/api/documents/{job_id}")
    assert status_resp.status_code == 200
    status_body = status_resp.json()
    assert status_body["status"] == "review_pending"
    assert status_body["result"] is not None


def test_post_api_processar_alias_returns_202(api_client: TestClient) -> None:
    resp = api_client.post(
        "/api/processar",
        files={"file": ("ficha.jpg", _make_jpeg_bytes(), "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    assert resp.status_code == 202
    assert resp.json()["status"] == "queued"


def test_post_processar_alias_propagates_profile_not_found_and_invalid_image(
    api_client: TestClient,
) -> None:
    missing_profile = api_client.post(
        "/processar",
        files={"file": ("ficha.jpg", _make_jpeg_bytes(), "image/jpeg")},
        data={"profile_id": "nao_existe_v1"},
    )
    assert missing_profile.status_code == 404
    assert missing_profile.json()["code"] == "profile_not_found"

    invalid_mime = api_client.post(
        "/processar",
        files={"file": ("doc.pdf", _make_jpeg_bytes(), "application/pdf")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    assert invalid_mime.status_code == 400
    assert invalid_mime.json()["code"] == "invalid_image"
