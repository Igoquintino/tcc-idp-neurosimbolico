import csv
from io import BytesIO, StringIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import get_settings
from app.main import app, create_app
from app.pipeline.csv_exporter import export_document_csv
from app.schemas import DocumentResponse
from app.services import profile_loader, storage


def _make_image_bytes(fmt: str = "JPEG", size: tuple[int, int] = (400, 300)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, color=(240, 240, 240)).save(buf, format=fmt)
    return buf.getvalue()


def _make_jpeg_bytes(size: tuple[int, int] = (400, 300)) -> bytes:
    return _make_image_bytes("JPEG", size=size)


@pytest.fixture()
def api_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "true")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    return TestClient(app)


def test_health_endpoint(api_client: TestClient) -> None:
    resp = api_client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["mock_mode"] is True
    assert body["ocr_loaded"] is False


def test_list_and_get_profiles(api_client: TestClient) -> None:
    list_resp = api_client.get("/api/profiles")
    assert list_resp.status_code == 200
    profiles = list_resp.json()
    assert len(profiles) >= 1
    first = profiles[0]
    assert first["profile_id"] == "zootecnia_controle_semanal_v1"
    assert "GAIOLA" in first["columns"]
    assert first["export_mode"] == "layout_papel"

    detail_resp = api_client.get("/api/profiles/zootecnia_controle_semanal_v1")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["profile_id"] == "zootecnia_controle_semanal_v1"
    assert detail["document_title"] == "Ficha de controle semanal"


def test_get_profile_not_found_returns_error_envelope(api_client: TestClient) -> None:
    resp = api_client.get("/api/profiles/perfil_inexistente_v1")
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == "profile_not_found"
    assert "message" in body


def test_post_documents_invalid_profile_returns_404(api_client: TestClient) -> None:
    resp = api_client.post(
        "/api/documents",
        files={"file": ("ficha.jpg", _make_jpeg_bytes(), "image/jpeg")},
        data={"profile_id": "inexistente_v1"},
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "profile_not_found"


@pytest.mark.parametrize(
    ("filename", "payload"),
    [
        ("empty.jpg", b""),
        ("corrupt.jpg", b"definitely-not-an-image"),
    ],
)
def test_post_documents_invalid_image_returns_400(
    api_client: TestClient, filename: str, payload: bytes
) -> None:
    resp = api_client.post(
        "/api/documents",
        files={"file": (filename, payload, "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "invalid_image"


def test_post_documents_exceeding_max_upload_mb_returns_400(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "true")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    get_settings.cache_clear()
    client = TestClient(app)

    oversized = b"\xff\xd8\xff" + (b"0" * (1024 * 1024 + 100))
    resp = client.post(
        "/api/documents",
        files={"file": ("grande.jpg", oversized, "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "invalid_image"


def test_missing_job_routes_return_404_job_not_found(api_client: TestClient) -> None:
    job_id = "job-nao-existe"
    checks = [
        api_client.get(f"/api/documents/{job_id}"),
        api_client.get(f"/api/documents/{job_id}/image"),
        api_client.get(f"/api/documents/{job_id}/cells/b1-r1-OVOS_INT/crop"),
        api_client.patch(
            f"/api/documents/{job_id}/cells/b1-r1-OVOS_INT",
            json={"action": "confirm"},
        ),
        api_client.post(f"/api/documents/{job_id}/approve"),
        api_client.get(f"/api/documents/{job_id}/export"),
        api_client.get(f"/api/documents/{job_id}/corrections"),
    ]
    for resp in checks:
        assert resp.status_code == 404
        assert resp.json()["code"] == "job_not_found"


def test_not_ready_job_returns_409_job_not_ready(api_client: TestClient) -> None:
    created = storage.create_job(
        _make_jpeg_bytes(),
        profile_id="zootecnia_controle_semanal_v1",
        job_id="job-queued-only",
    )
    checks = [
        api_client.get(f"/api/documents/{created.job_id}/cells/b1-r1-OVOS_INT/crop"),
        api_client.patch(
            f"/api/documents/{created.job_id}/cells/b1-r1-OVOS_INT",
            json={"action": "confirm"},
        ),
        api_client.post(f"/api/documents/{created.job_id}/approve"),
        api_client.get(f"/api/documents/{created.job_id}/export"),
    ]
    for resp in checks:
        assert resp.status_code == 409
        assert resp.json()["code"] == "job_not_ready"


def test_full_document_lifecycle_review_approve_and_export(
    api_client: TestClient,
) -> None:
    img_bytes = _make_jpeg_bytes((640, 480))
    create_resp = api_client.post(
        "/api/documents",
        files={"file": ("ficha.jpg", img_bytes, "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    assert create_resp.status_code == 202
    created = create_resp.json()
    job_id = created["job_id"]
    assert created["status"] == "queued"

    # BackgroundTasks rodou ao finalizar o POST no TestClient
    status_resp = api_client.get(f"/api/documents/{job_id}")
    assert status_resp.status_code == 200
    status_body = status_resp.json()
    assert status_body["status"] == "review_pending"
    assert status_body["stage"] == "done"
    assert status_body["progress"] == pytest.approx(1.0)
    assert status_body["result"] is not None

    # Imagem normalizada
    img_resp = api_client.get(f"/api/documents/{job_id}/image")
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"].startswith("image/jpeg")
    assert img_resp.content == img_bytes

    # Recorte de célula de linha e de metadado
    crop_resp = api_client.get(f"/api/documents/{job_id}/cells/b2-r5-OVOS_INT/crop?pad=8")
    assert crop_resp.status_code == 200
    assert crop_resp.headers["content-type"].startswith("image/png")
    with Image.open(BytesIO(crop_resp.content)) as cropped:
        assert cropped.format == "PNG"
        assert cropped.size[0] > 0 and cropped.size[1] > 0

    meta_crop_resp = api_client.get(f"/api/documents/{job_id}/cells/b1-meta-data_coleta/crop")
    assert meta_crop_resp.status_code == 200
    assert meta_crop_resp.headers["content-type"].startswith("image/png")

    missing_crop = api_client.get(f"/api/documents/{job_id}/cells/b9-r9-INEXISTENTE/crop")
    assert missing_crop.status_code == 404
    assert missing_crop.json()["code"] == "cell_not_found"

    # Edição inválida (action=edit sem value)
    bad_patch = api_client.patch(
        f"/api/documents/{job_id}/cells/b2-r5-OVOS_INT",
        json={"action": "edit"},
    )
    assert bad_patch.status_code == 400
    assert bad_patch.json()["code"] == "invalid_correction"

    # PATCH célula inexistente
    missing_patch = api_client.patch(
        f"/api/documents/{job_id}/cells/nao_existe",
        json={"action": "confirm"},
    )
    assert missing_patch.status_code == 404
    assert missing_patch.json()["code"] == "cell_not_found"

    # PATCH editando b2-r5-OVOS_INT de raw_value="9" para human_value=8
    patch_resp = api_client.patch(
        f"/api/documents/{job_id}/cells/b2-r5-OVOS_INT",
        json={"action": "edit", "value": 8, "note": "Conferido visualmente"},
    )
    assert patch_resp.status_code == 200
    patched_cell = patch_resp.json()
    assert patched_cell["raw_value"] == "9"
    assert patched_cell["parsed_value"] == 9
    assert patched_cell["human_value"] == 8
    assert patched_cell["reviewed"] is True
    assert patched_cell["needs_review"] is False

    # Log de correções
    corr_resp = api_client.get(f"/api/documents/{job_id}/corrections")
    assert corr_resp.status_code == 200
    corrections = corr_resp.json()
    assert len(corrections) == 1
    assert corrections[0]["cell_id"] == "b2-r5-OVOS_INT"
    assert corrections[0]["raw_value"] == "9"
    assert corrections[0]["previous_value"] == 9
    assert corrections[0]["new_value"] == 8
    assert corrections[0]["action"] == "edit"

    # Exportação layout_papel antes de aprovar (review_pending permitido)
    export_resp = api_client.get(f"/api/documents/{job_id}/export")
    assert export_resp.status_code == 200
    assert export_resp.headers["content-type"].startswith("text/csv")
    assert export_resp.headers.get("x-content-type-options") == "nosniff"
    disp = export_resp.headers["content-disposition"]
    assert "attachment" in disp
    assert 'filename="zootecnia_controle_semanal_v1_1_14-11-26_layout_papel.csv"' in disp
    assert export_resp.content.startswith(b"\xef\xbb\xbf")

    csv_text = export_resp.content.decode("utf-8-sig")
    rows = list(csv.reader(StringIO(csv_text), delimiter=";"))
    # O valor editado (8) deve aparecer na linha 5 do bloco 2 no lugar de 9
    assert any("8" in r and "9" not in r for r in rows if r and r[0] == "5")

    # Exportação tabular_tidy
    tidy_resp = api_client.get(f"/api/documents/{job_id}/export?mode=tabular_tidy")
    assert tidy_resp.status_code == 200
    assert tidy_resp.headers.get("x-content-type-options") == "nosniff"
    assert (
        'filename="zootecnia_controle_semanal_v1_1_14-11-26_tabular_tidy.csv"'
        in tidy_resp.headers["content-disposition"]
    )
    assert tidy_resp.content.startswith(b"\xef\xbb\xbf")
    tidy_rows = list(csv.reader(StringIO(tidy_resp.content.decode("utf-8-sig")), delimiter=";"))
    assert tidy_rows[0] == [
        "data_coleta",
        "grupo",
        "GAIOLA",
        "N_AVES",
        "OVOS_INT",
        "OVOS_QUEB",
        "AVES_MORTAS",
    ]
    assert any(r[2] == "5" and r[4] == "8" for r in tidy_rows[1:])

    # Aprovação (aceita sem body ou com reviewer)
    approve_resp = api_client.post(f"/api/documents/{job_id}/approve")
    assert approve_resp.status_code == 200
    approved = approve_resp.json()
    assert approved["status"] == "approved"
    assert approved["result"] is not None

    # Exportação após approved continua permitida (200 OK)
    export_approved = api_client.get(f"/api/documents/{job_id}/export?mode=tabular_tidy")
    assert export_approved.status_code == 200
    assert export_approved.content == tidy_resp.content

    # Edição bloqueada após aprovação (409 job_locked)
    locked_resp = api_client.patch(
        f"/api/documents/{job_id}/cells/b2-r5-OVOS_INT",
        json={"action": "edit", "value": 10},
    )
    assert locked_resp.status_code == 409
    assert locked_resp.json()["code"] == "job_locked"


def test_approve_accepts_optional_reviewer_and_empty_json(
    api_client: TestClient,
) -> None:
    resp_a = api_client.post(
        "/api/documents",
        files={"file": ("a.jpg", _make_jpeg_bytes(), "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    job_a = resp_a.json()["job_id"]
    assert api_client.post(f"/api/documents/{job_a}/approve", json={}).status_code == 200

    resp_b = api_client.post(
        "/api/documents",
        files={"file": ("b.jpg", _make_jpeg_bytes(), "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    job_b = resp_b.json()["job_id"]
    assert (
        api_client.post(
            f"/api/documents/{job_b}/approve", json={"reviewer": "Pesquisador"}
        ).status_code
        == 200
    )


@pytest.mark.parametrize(
    ("cell_id", "actions"),
    [
        ("b1-r1-OVOS_INT", [("edit", 11), ("edit", 12), ("confirm", None)]),
        ("b1-r1-GAIOLA", [("confirm", None), ("edit", 99)]),
        ("b1-meta-data_coleta", [("edit", "20/11/26")]),
    ],
)
def test_patch_cell_preserves_raw_value_property(
    api_client: TestClient,
    cell_id: str,
    actions: list[tuple[str, int | float | str | None]],
) -> None:
    """Propriedade INV-01: PATCH /cells/{cell_id} nunca altera raw_value."""
    create_resp = api_client.post(
        "/api/documents",
        files={"file": ("prop.jpg", _make_jpeg_bytes(), "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    job_id = create_resp.json()["job_id"]

    doc_before = api_client.get(f"/api/documents/{job_id}").json()["result"]
    raw_before = None
    parsed_before = None
    for block in doc_before["blocks"]:
        for mcell in block["metadata_cells"].values():
            if mcell["cell_id"] == cell_id:
                raw_before = mcell["raw_value"]
                parsed_before = mcell["parsed_value"]
        for row in block["rows"]:
            for cell in row["cells"].values():
                if cell["cell_id"] == cell_id:
                    raw_before = cell["raw_value"]
                    parsed_before = cell["parsed_value"]

    for action, value in actions:
        payload: dict[str, object] = {"action": action}
        if value is not None:
            payload["value"] = value
        patch_resp = api_client.patch(
            f"/api/documents/{job_id}/cells/{cell_id}",
            json=payload,
        )
        assert patch_resp.status_code == 200
        body = patch_resp.json()
        assert body["raw_value"] == raw_before
        assert body["parsed_value"] == parsed_before

    history = api_client.get(f"/api/documents/{job_id}/corrections").json()
    assert len(history) == len(actions)
    for entry in history:
        assert entry["raw_value"] == raw_before


def test_post_documents_accepts_force_rotation_and_export_uses_csv_delimiter(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "true")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CSV_DELIMITER", ",")
    get_settings.cache_clear()
    client = TestClient(app)

    create_resp = client.post(
        "/api/documents",
        files={"file": ("rot.jpg", _make_jpeg_bytes((320, 240)), "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1", "force_rotation": "90"},
    )
    assert create_resp.status_code == 202
    job_id = create_resp.json()["job_id"]

    export_resp = client.get(f"/api/documents/{job_id}/export?mode=tabular_tidy")
    assert export_resp.status_code == 200
    header_line = export_resp.content.decode("utf-8-sig").splitlines()[0]
    assert header_line == "data_coleta,grupo,GAIOLA,N_AVES,OVOS_INT,OVOS_QUEB,AVES_MORTAS"


def test_cors_default_allows_localhost_5173_and_blocks_unknown_origin(
    api_client: TestClient,
) -> None:
    allowed = api_client.options(
        "/api/documents",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"

    blocked = api_client.options(
        "/api/documents",
        headers={
            "Origin": "http://malicious.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "access-control-allow-origin" not in blocked.headers


def test_cors_custom_origins_read_from_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "true")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CORS_ORIGINS", "https://app1.example, https://app2.example")
    get_settings.cache_clear()

    client = TestClient(create_app())

    allowed = client.options(
        "/api/documents",
        headers={
            "Origin": "https://app2.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "https://app2.example"

    blocked = client.options(
        "/api/documents",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "access-control-allow-origin" not in blocked.headers


def test_post_documents_20mb_payload_rejected_with_default_15mb_limit(
    api_client: TestClient,
) -> None:
    payload_20mb = b"\xff\xd8\xff" + (b"0" * (20 * 1024 * 1024 - 3))
    resp = api_client.post(
        "/api/documents",
        files={"file": ("enorme.jpg", payload_20mb, "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "invalid_image"


@pytest.mark.parametrize("mime_type", ["application/pdf", "text/plain"])
def test_post_documents_rejects_disallowed_mime_types(
    api_client: TestClient, mime_type: str
) -> None:
    resp = api_client.post(
        "/api/documents",
        files={"file": ("arquivo.bin", _make_jpeg_bytes(), mime_type)},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "invalid_image"


@pytest.mark.parametrize("declared_mime", ["image/gif", "image/png"])
def test_post_documents_rejects_gif_even_when_disguised_as_png(
    api_client: TestClient, declared_mime: str
) -> None:
    gif_bytes = _make_image_bytes("GIF", size=(100, 100))
    resp = api_client.post(
        "/api/documents",
        files={"file": ("anim.gif", gif_bytes, declared_mime)},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "invalid_image"


@pytest.mark.parametrize(
    ("pil_fmt", "filename", "mime_type"),
    [
        ("PNG", "ficha.png", "image/png"),
        ("WEBP", "ficha.webp", "image/webp"),
    ],
)
def test_post_documents_accepts_valid_png_and_webp(
    api_client: TestClient, pil_fmt: str, filename: str, mime_type: str
) -> None:
    img_bytes = _make_image_bytes(pil_fmt, size=(320, 240))
    resp = api_client.post(
        "/api/documents",
        files={"file": (filename, img_bytes, mime_type)},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    assert resp.status_code == 202
    job_id = resp.json()["job_id"]
    assert resp.json()["status"] == "queued"

    img_resp = api_client.get(f"/api/documents/{job_id}/image")
    assert img_resp.status_code == 200
    assert img_resp.content.startswith(b"\xff\xd8\xff")
    with Image.open(BytesIO(img_resp.content)) as out_img:
        assert out_img.format == "JPEG"
        assert out_img.size == (320, 240)


def test_post_documents_png_with_force_rotation_normalizes_to_rotated_jpeg(
    api_client: TestClient,
) -> None:
    png_bytes = _make_image_bytes("PNG", size=(320, 240))
    create_resp = api_client.post(
        "/api/documents",
        files={"file": ("ficha.png", png_bytes, "image/png")},
        data={"profile_id": "zootecnia_controle_semanal_v1", "force_rotation": "90"},
    )
    assert create_resp.status_code == 202
    job_id = create_resp.json()["job_id"]

    status_body = api_client.get(f"/api/documents/{job_id}").json()
    assert status_body["result"]["stats"]["rotation_applied"] == 90

    img_resp = api_client.get(f"/api/documents/{job_id}/image")
    assert img_resp.status_code == 200
    assert img_resp.content.startswith(b"\xff\xd8\xff")
    with Image.open(BytesIO(img_resp.content)) as out_img:
        assert out_img.format == "JPEG"
        assert out_img.size == (240, 320)


def test_post_documents_large_jpeg_normalizes_to_max_2500(
    api_client: TestClient,
) -> None:
    large_jpeg = _make_jpeg_bytes((3200, 2400))
    create_resp = api_client.post(
        "/api/documents",
        files={"file": ("grande.jpg", large_jpeg, "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    assert create_resp.status_code == 202
    job_id = create_resp.json()["job_id"]

    status_body = api_client.get(f"/api/documents/{job_id}").json()
    assert status_body["result"]["stats"]["rotation_applied"] == 0

    img_resp = api_client.get(f"/api/documents/{job_id}/image")
    assert img_resp.status_code == 200
    assert img_resp.content.startswith(b"\xff\xd8\xff")
    with Image.open(BytesIO(img_resp.content)) as out_img:
        assert out_img.format == "JPEG"
        assert max(out_img.size) == 2500
        assert out_img.size == (2500, 1875)


def test_export_route_sanitizes_edited_metadata_in_filename_and_matches_csv_exporter(
    api_client: TestClient,
) -> None:
    create_resp = api_client.post(
        "/api/documents",
        files={"file": ("ficha.jpg", _make_jpeg_bytes((400, 300)), "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    assert create_resp.status_code == 202
    job_id = create_resp.json()["job_id"]

    patch_resp = api_client.patch(
        f"/api/documents/{job_id}/cells/b1-meta-data_coleta",
        json={"action": "edit", "value": "20/11/26"},
    )
    assert patch_resp.status_code == 200

    status_body = api_client.get(f"/api/documents/{job_id}").json()
    doc = DocumentResponse.model_validate(status_body["result"])
    profile = profile_loader.load_profile("zootecnia_controle_semanal_v1")

    export_resp = api_client.get(f"/api/documents/{job_id}/export?mode=tabular_tidy")
    assert export_resp.status_code == 200
    assert export_resp.headers.get("x-content-type-options") == "nosniff"
    assert (
        'filename="zootecnia_controle_semanal_v1_1_20-11-26_tabular_tidy.csv"'
        in export_resp.headers["content-disposition"]
    )
    assert export_resp.content == export_document_csv(
        doc, "tabular_tidy", profile=profile
    )


def test_approve_persists_review_metrics_and_get_review_metrics(
    api_client: TestClient,
) -> None:
    create_a = api_client.post(
        "/api/documents",
        files={"file": ("a.jpg", _make_jpeg_bytes(), "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    job_a = create_a.json()["job_id"]

    # Antes de aprovar: lista vazia
    empty_metrics = api_client.get(f"/api/documents/{job_a}/review-metrics")
    assert empty_metrics.status_code == 200
    assert empty_metrics.json() == []

    payload = {
        "reviewer": "Operador",
        "review_metrics": {
            "review_started_at": "2026-12-02T12:10:00Z",
            "review_finished_at": "2026-12-02T12:11:15Z",
            "duration_ms": 75000,
            "cells_flagged": 3,
            "cells_confirmed": 2,
            "cells_edited": 1,
            "keyboard_actions": 6,
            "mouse_actions": 1,
            "keyboard_vs_mouse_ratio": 0.8571,
        },
    }
    approve_resp = api_client.post(f"/api/documents/{job_a}/approve", json=payload)
    assert approve_resp.status_code == 200
    assert approve_resp.json()["status"] == "approved"

    metrics_resp = api_client.get(f"/api/documents/{job_a}/review-metrics")
    assert metrics_resp.status_code == 200
    entries = metrics_resp.json()
    assert len(entries) == 1
    assert entries[0]["job_id"] == job_a
    assert entries[0]["reviewer"] == "Operador"
    assert entries[0]["review_started_at"] == "2026-12-02T12:10:00Z"
    assert entries[0]["review_finished_at"] == "2026-12-02T12:11:15Z"
    assert entries[0]["cells_flagged"] == 3
    assert entries[0]["cells_confirmed"] == 2
    assert entries[0]["cells_edited"] == 1
    assert entries[0]["keyboard_vs_mouse_ratio"] == pytest.approx(0.8571)
    assert api_client.get(f"/api/documents/{job_a}/corrections").json() == []

    # Job sem review_metrics continua 200 no approve e [] em review-metrics
    create_b = api_client.post(
        "/api/documents",
        files={"file": ("b.jpg", _make_jpeg_bytes(), "image/jpeg")},
        data={"profile_id": "zootecnia_controle_semanal_v1"},
    )
    job_b = create_b.json()["job_id"]
    assert api_client.post(f"/api/documents/{job_b}/approve").status_code == 200
    assert api_client.get(f"/api/documents/{job_b}/review-metrics").json() == []

    # Job inexistente -> 404
    missing_resp = api_client.get("/api/documents/nao-existe/review-metrics")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["code"] == "job_not_found"


def _generic_profile_payload(profile_id: str = "ensaio_lab_v1") -> dict:
    return {
        "profile_id": profile_id,
        "schema_version": "1.0",
        "domain": "Laboratório - Ensaios",
        "document_title": "Planilha de ensaio",
        "layout": {
            "multi_block": False,
            "row_mode": "dynamic",
            "expected_rows_per_block": None,
            "block_anchor_header": "AMOSTRA_ID",
            "footer_anchors": ["OBS"],
            "peripheral_metadata": [
                {
                    "field": "data_ensaio",
                    "search_zones": ["top_header"],
                    "regex": r"^\d{2}/\d{2}/\d{4}$",
                    "propagate_to_rows": True,
                }
            ],
        },
        "columns": [
            {
                "canonical_name": "AMOSTRA_ID",
                "aliases": ["AMOSTRA", "ID"],
                "data_type": "integer",
                "extractor": "ppocr_onnx",
                "required": True,
                "regex": r"^\d{1,4}$",
            },
            {
                "canonical_name": "PESO_LIQ",
                "aliases": ["PESO", "Peso Liq"],
                "data_type": "decimal",
                "extractor": "ppocr_onnx",
                "required": False,
                "range": {"min": 0, "max": 500},
            },
        ],
        "validation_rules": [
            {
                "rule_id": "peso_alto",
                "expression": "PESO_LIQ > 400",
                "severity": "warning",
                "auto_correct": False,
                "message": "Peso acima do limiar esperado.",
            }
        ],
        "jev": {
            "enabled": True,
            "granularity": "row",
            "question_templates": ["value_plausible"],
        },
        "confidence_threshold": 0.85,
        "export_mode": "tabular_tidy",
    }


def test_post_profiles_validate_endpoint_t7_11(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """T7.11 / INV-02, INV-04, INV-06: POST /api/profiles/validate valida sem gravar em disco."""
    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "true")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PROFILES_DIR", str(profiles_dir))
    get_settings.cache_clear()
    profile_loader.clear_profile_cache()
    client = TestClient(app)

    valid_payload = _generic_profile_payload("ensaio_lab_v1")
    ok_resp = client.post("/api/profiles/validate", json=valid_payload)
    assert ok_resp.status_code == 200
    assert ok_resp.json() == {"valid": True, "errors": []}
    assert list(profiles_dir.glob("*.json")) == []

    # INV-02: auto_correct=True rejeitado
    bad_auto = _generic_profile_payload("ensaio_bad_auto_v1")
    bad_auto["validation_rules"][0]["auto_correct"] = True
    auto_resp = client.post("/api/profiles/validate", json=bad_auto)
    assert auto_resp.status_code == 200
    auto_body = auto_resp.json()
    assert auto_body["valid"] is False
    assert any("auto_correct" in err for err in auto_body["errors"])

    # INV-06: expressão maliciosa rejeitada pela AST whitelist
    bad_ast = _generic_profile_payload("ensaio_bad_ast_v1")
    bad_ast["validation_rules"][0]["expression"] = "__import__('os').system('id')"
    ast_resp = client.post("/api/profiles/validate", json=bad_ast)
    assert ast_resp.status_code == 200
    ast_body = ast_resp.json()
    assert ast_body["valid"] is False
    assert any("validation_rules[0].expression" in err for err in ast_body["errors"])

    # Regex inválida rejeitada
    bad_regex = _generic_profile_payload("ensaio_bad_re_v1")
    bad_regex["columns"][0]["regex"] = "[invalida"
    re_resp = client.post("/api/profiles/validate", json=bad_regex)
    assert re_resp.status_code == 200
    re_body = re_resp.json()
    assert re_body["valid"] is False
    assert any("columns[0].regex" in err for err in re_body["errors"])


def test_post_profiles_creates_lists_and_rejects_duplicates_t7_11(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """T7.11 / INV-02, INV-04, INV-06, INV-09, INV-11: POST /api/profiles cria, isola e bloqueia colisões."""
    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "true")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PROFILES_DIR", str(profiles_dir))
    get_settings.cache_clear()
    profile_loader.clear_profile_cache()
    client = TestClient(app)

    payload = _generic_profile_payload("ensaio_lab_v1")
    create_resp = client.post("/api/profiles", json=payload)
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created == {
        "profile_id": "ensaio_lab_v1",
        "domain": "Laboratório - Ensaios",
        "document_title": "Planilha de ensaio",
        "columns": ["AMOSTRA_ID", "PESO_LIQ"],
        "export_mode": "tabular_tidy",
    }

    # Disponível imediatamente em GET /api/profiles e GET /api/profiles/{id}
    list_resp = client.get("/api/profiles")
    assert list_resp.status_code == 200
    assert [p["profile_id"] for p in list_resp.json()] == ["ensaio_lab_v1"]

    detail_resp = client.get("/api/profiles/ensaio_lab_v1")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["profile_id"] == "ensaio_lab_v1"

    # Utilizável imediatamente em POST /api/documents
    doc_resp = client.post(
        "/api/documents",
        files={"file": ("ensaio.jpg", _make_jpeg_bytes(), "image/jpeg")},
        data={"profile_id": "ensaio_lab_v1"},
    )
    assert doc_resp.status_code == 202

    # Colisão de profile_id -> 409 profile_already_exists (INV-09)
    dup_resp = client.post("/api/profiles", json=payload)
    assert dup_resp.status_code == 409
    assert dup_resp.json()["code"] == "profile_already_exists"

    # Inválido (INV-02 auto_correct=True) -> 422 invalid_profile com details.errors
    bad_payload = _generic_profile_payload("ensaio_invalido_v1")
    bad_payload["validation_rules"][0]["auto_correct"] = True
    bad_resp = client.post("/api/profiles", json=bad_payload)
    assert bad_resp.status_code == 422
    bad_body = bad_resp.json()
    assert bad_body["code"] == "invalid_profile"
    assert bad_body["details"] and bad_body["details"]["errors"]
    assert not (profiles_dir / "ensaio_invalido_v1.json").exists()






