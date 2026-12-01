"""Testes TDD do wrapper local OCR ONNX (Task T3.2 — rapidocr-onnxruntime)."""

from __future__ import annotations

import ast
import hashlib
import json
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from app.config import get_settings
from app.main import app
from app.pipeline.ocr_onnx import (
    REQUIRED_MODEL_ROLES,
    OcrModelError,
    OcrOnnxEngine,
    get_ocr_engine,
    get_ocr_models_sha256,
    is_ocr_loaded,
    reset_ocr_engine,
    resolve_models_dir,
)
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _clean_ocr_singleton():
    reset_ocr_engine()
    get_settings.cache_clear()
    yield
    reset_ocr_engine()
    get_settings.cache_clear()


def _create_fake_models_dir(base_dir: Path) -> tuple[Path, dict[str, str]]:
    models_dir = base_dir / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    payloads = {
        "det": b"fake-det-onnx-weights-payload",
        "cls": b"fake-cls-onnx-weights-payload",
        "rec": b"fake-rec-onnx-weights-payload",
    }
    filenames = {
        "det": "det.onnx",
        "cls": "cls.onnx",
        "rec": "rec.onnx",
    }
    hashes: dict[str, str] = {}
    models_manifest: dict[str, Any] = {}
    for role, data in payloads.items():
        file_path = models_dir / filenames[role]
        file_path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        hashes[role] = digest
        models_manifest[role] = {
            "role": role,
            "filename": filenames[role],
            "url": f"https://example.org/{filenames[role]}",
            "sha256": digest,
            "size_bytes": len(data),
        }

    manifest = {
        "schema_version": "1.0",
        "runtime": "rapidocr-onnxruntime==1.4.4",
        "models": models_manifest,
    }
    (models_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return models_dir, hashes


class _FakeRapidOcrBackend:
    def __init__(self, **kwargs: Any) -> None:
        self.init_kwargs = kwargs
        self.calls: list[dict[str, Any]] = []
        self.handler: Any = None

    def __call__(
        self,
        img: np.ndarray,
        use_det: bool | None = None,
        use_cls: bool | None = None,
        use_rec: bool | None = None,
        **kwargs: Any,
    ) -> tuple[Any, Any]:
        self.calls.append(
            {
                "shape": img.shape,
                "dtype": str(img.dtype),
                "use_det": use_det,
                "use_cls": use_cls,
                "use_rec": use_rec,
            }
        )
        if self.handler is not None:
            return self.handler(img, use_det=use_det, use_cls=use_cls, use_rec=use_rec)
        return ([[[[0, 0], [10, 0], [10, 10], [0, 10]], "12", 0.98]], [0.01, 0.01, 0.01])


def _render_text_crop(text: str, width: int = 200, height: int = 64) -> np.ndarray:
    img = np.full((height, width, 3), 255, dtype=np.uint8)
    if text:
        cv2.putText(img, text, (10, 46), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 2, cv2.LINE_AA)
    return img


def test_lazy_singleton_starts_unloaded_and_is_thread_safe(tmp_path: Path) -> None:
    """INV-08: singleton inicia descarregado e cria apenas 1 instância sob concorrência."""
    models_dir, expected_hashes = _create_fake_models_dir(tmp_path)
    assert is_ocr_loaded() is False
    assert get_ocr_models_sha256() == {}

    creation_count = 0
    count_lock = threading.Lock()
    captured_kwargs: list[dict[str, Any]] = []

    def slow_factory(**kwargs: Any) -> _FakeRapidOcrBackend:
        nonlocal creation_count
        time.sleep(0.03)
        with count_lock:
            creation_count += 1
            captured_kwargs.append(kwargs)
        return _FakeRapidOcrBackend(**kwargs)

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(get_ocr_engine, models_dir, engine_factory=slow_factory)
            for _ in range(4)
        ]
        instances = [f.result() for f in futures]

    assert creation_count == 1
    assert len({id(inst) for inst in instances}) == 1
    assert is_ocr_loaded() is True
    assert get_ocr_models_sha256() == expected_hashes
    assert captured_kwargs[0]["intra_op_num_threads"] == 1
    assert captured_kwargs[0]["inter_op_num_threads"] == 1

    reset_ocr_engine()
    assert is_ocr_loaded() is False
    assert get_ocr_models_sha256() == {}


def test_health_endpoint_reflects_ocr_loaded_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """/api/health reflete is_ocr_loaded() sem forçar carregamento antecipado."""
    models_dir, _ = _create_fake_models_dir(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "true")
    monkeypatch.setenv("APP_VERSION", "0.1.0")
    get_settings.cache_clear()

    client = TestClient(app)
    resp_before = client.get("/api/health")
    assert resp_before.status_code == 200
    assert resp_before.json()["ocr_loaded"] is False
    assert is_ocr_loaded() is False

    get_ocr_engine(models_dir, engine_factory=lambda **kw: _FakeRapidOcrBackend(**kw))
    resp_after = client.get("/api/health")
    assert resp_after.status_code == 200
    assert resp_after.json()["ocr_loaded"] is True


def test_integrity_validation_rejects_missing_or_tampered_models(tmp_path: Path) -> None:
    """INV-09 / INV-05: falha rápida em manifesto/pesos ausentes ou adulterados sem deixar singleton sujo."""
    models_dir, expected_hashes = _create_fake_models_dir(tmp_path)
    engine = OcrOnnxEngine(models_dir, engine_factory=lambda **kw: _FakeRapidOcrBackend(**kw))
    assert engine.models_sha256 == expected_hashes

    # 1) SHA-256 divergente (mesmo tamanho)
    tampered_dir, _ = _create_fake_models_dir(tmp_path / "case_sha")
    rec_file = tampered_dir / "rec.onnx"
    original = rec_file.read_bytes()
    rec_file.write_bytes(b"X" + original[1:])
    with pytest.raises(OcrModelError, match="SHA-256"):
        get_ocr_engine(tampered_dir, engine_factory=lambda **kw: _FakeRapidOcrBackend(**kw))
    assert is_ocr_loaded() is False

    # 2) Tamanho divergente
    size_dir, _ = _create_fake_models_dir(tmp_path / "case_size")
    (size_dir / "cls.onnx").write_bytes(b"short")
    with pytest.raises(OcrModelError, match="Tamanho"):
        OcrOnnxEngine(size_dir, engine_factory=lambda **kw: _FakeRapidOcrBackend(**kw))

    # 3) Modelo ausente
    missing_dir, _ = _create_fake_models_dir(tmp_path / "case_missing")
    (missing_dir / "det.onnx").unlink()
    with pytest.raises(OcrModelError, match="ausente"):
        OcrOnnxEngine(missing_dir, engine_factory=lambda **kw: _FakeRapidOcrBackend(**kw))

    # 4) Manifesto ausente
    no_manifest = tmp_path / "no_manifest"
    no_manifest.mkdir()
    with pytest.raises(OcrModelError, match="manifest"):
        OcrOnnxEngine(no_manifest, engine_factory=lambda **kw: _FakeRapidOcrBackend(**kw))

    # 5) Path traversal no filename do manifesto
    traversal_dir, _ = _create_fake_models_dir(tmp_path / "case_traversal")
    manifest_path = traversal_dir / "manifest.json"
    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_data["models"]["det"]["filename"] = "../escape.onnx"
    manifest_path.write_text(json.dumps(manifest_data), encoding="utf-8")
    with pytest.raises(OcrModelError, match="filename"):
        OcrOnnxEngine(traversal_dir, engine_factory=lambda **kw: _FakeRapidOcrBackend(**kw))


def test_read_handles_edge_inputs_empty_white_grayscale_bgra_and_score_clamping(
    tmp_path: Path,
) -> None:
    """Trata None, array vazio, grayscale 2D, BGRA 4 canais, ordenação multi-box e clamping de score."""
    models_dir, _ = _create_fake_models_dir(tmp_path)
    backend = _FakeRapidOcrBackend()
    engine = OcrOnnxEngine(models_dir, engine_factory=lambda **kw: backend)

    # Entradas vazias / None
    assert engine.read(None) == ("", 0.0)
    assert engine.read(np.empty((0, 0, 3), dtype=np.uint8)) == ("", 0.0)
    assert engine.read(np.zeros((10,), dtype=np.uint8)) == ("", 0.0)
    assert backend.calls == []

    # Grayscale 2D e BGRA 4 canais convertidos para 3 canais BGR
    gray = np.full((32, 64), 255, dtype=np.uint8)
    bgra = np.full((32, 64, 4), 255, dtype=np.uint8)
    assert engine.read(gray) == ("12", 0.98)
    assert engine.read(bgra) == ("12", 0.98)
    assert backend.calls[0]["shape"] == (32, 64, 3)
    assert backend.calls[1]["shape"] == (32, 64, 3)

    # Múltiplas caixas fora de ordem + clamping de score (NaN e > 1.0)
    def multi_box_handler(img, *, use_det, use_cls, use_rec):
        return (
            [
                [[[100, 12], [160, 12], [160, 32], [100, 32]], "11/26", 1.25],
                [[[10, 10], [60, 10], [60, 30], [10, 30]], "15/", float("nan")],
                [[[10, 50], [90, 50], [90, 70], [10, 70]], "OBS", -0.4],
            ],
            [0.01, 0.01, 0.01],
        )

    backend.handler = multi_box_handler
    lines = engine.read_lines(np.full((80, 180, 3), 255, dtype=np.uint8))
    assert lines == [("15/", 0.0), ("11/26", 1.0), ("OBS", 0.0)]

    text, score = engine.read(np.full((80, 180, 3), 255, dtype=np.uint8))
    assert text == "15/ 11/26 OBS"
    assert 0.0 <= score <= 1.0


def test_read_fallback_to_rec_only_when_det_returns_none(tmp_path: Path) -> None:
    """Quando det retorna None, fallback_rec_only=True tenta rec-only e fallback_rec_only=False retorna vazio."""
    models_dir, _ = _create_fake_models_dir(tmp_path)
    backend = _FakeRapidOcrBackend()

    def det_miss_handler(img, *, use_det, use_cls, use_rec):
        if use_det:
            return (None, None)
        return ([["42", 0.91]], [0.005])

    backend.handler = det_miss_handler
    engine = OcrOnnxEngine(models_dir, engine_factory=lambda **kw: backend)
    crop = np.full((32, 64, 3), 255, dtype=np.uint8)

    assert engine.read(crop, fallback_rec_only=True) == ("42", 0.91)
    assert backend.calls[-2]["use_det"] is True
    assert backend.calls[-1]["use_det"] is False
    assert backend.calls[-1]["use_cls"] is False
    assert backend.calls[-1]["use_rec"] is True

    assert engine.read(crop, fallback_rec_only=False) == ("", 0.0)


def test_resolve_models_dir_respects_settings_and_local_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """INV-11: resolve MODELS_DIR via Settings, com fallback local só para /app/models padrão."""
    custom_dir = tmp_path / "custom_models"
    custom_dir.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "true")
    monkeypatch.setenv("MODELS_DIR", str(custom_dir))
    get_settings.cache_clear()
    assert resolve_models_dir() == custom_dir

    # Diretório customizado inexistente deve falhar rápido
    missing_custom = tmp_path / "does_not_exist"
    monkeypatch.setenv("MODELS_DIR", str(missing_custom))
    get_settings.cache_clear()
    with pytest.raises(OcrModelError, match="MODELS_DIR"):
        resolve_models_dir()

    # Caminho padrão /app/models inexistente no host faz fallback para backend/models
    monkeypatch.setenv("MODELS_DIR", "/app/models")
    get_settings.cache_clear()
    if not Path("/app/models").exists():
        assert resolve_models_dir() == BACKEND_DIR / "models"


def test_real_rapidocr_reads_synthetic_digits_and_header() -> None:
    """Critério T3.2: RapidOCR real lê dígitos/cabeçalho/data e devolve vazio em recorte branco."""
    real_models_dir = BACKEND_DIR / "models"
    manifest = json.loads((real_models_dir / "manifest.json").read_text(encoding="utf-8"))
    expected_hashes = {
        role: entry["sha256"]
        for role, entry in manifest["models"].items()
        if role in REQUIRED_MODEL_ROLES
    }

    engine = get_ocr_engine(real_models_dir)
    assert is_ocr_loaded() is True
    assert engine.models_sha256 == expected_hashes

    for expected_text in ("12", "104", "GAIOLA", "15/11/26"):
        crop = _render_text_crop(expected_text)
        text, score = engine.read(crop)
        assert text == expected_text
        assert 0.85 <= score <= 1.0

    blank_crop = _render_text_crop("")
    assert engine.read(blank_crop) == ("", 0.0)


def test_ocr_process_memory_peak_under_512mb_inv08() -> None:
    """INV-08: pico de RAM (ru_maxrss) do processo com RapidOCR carregado fica abaixo de 512 MB."""
    worker_code = """
import resource, sys
from pathlib import Path
import cv2, numpy as np

sys.path.insert(0, str(Path("backend").resolve()))
from app.pipeline.ocr_onnx import get_ocr_engine

engine = get_ocr_engine(Path("backend/models").resolve())
for label in ("1", "12", "104", "GAIOLA", "15/11/26"):
    img = np.full((64, 200, 3), 255, dtype=np.uint8)
    cv2.putText(img, label, (10, 46), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 2, cv2.LINE_AA)
    text, score = engine.read(img)
    assert text == label, f"Esperado {label!r}, obtido {text!r}"
    assert score >= 0.85

assert "paddle" not in sys.modules
assert "paddlepaddle" not in sys.modules
rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
print(f"OCR_MAX_RSS_MB={rss_mb:.2f}")
assert rss_mb < 512.0, f"Pico de RAM excedeu 512 MB: {rss_mb:.2f} MB"
"""
    # Launcher intermediário limpo para não herdar hiwater_rss do processo pytest (MEMORY.md)
    launcher_code = (
        "import os, subprocess, sys; "
        "env = os.environ.copy(); "
        "env['OMP_NUM_THREADS'] = '1'; "
        f"proc = subprocess.run([sys.executable, '-c', {worker_code!r}], "
        "capture_output=True, text=True, env=env); "
        "sys.stdout.write(proc.stdout); "
        "sys.stderr.write(proc.stderr); "
        "sys.exit(proc.returncode)"
    )
    repo_root = BACKEND_DIR.parent
    result = subprocess.run(
        [sys.executable, "-c", launcher_code],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"Falha no subprocesso de RAM:\n{result.stdout}\n{result.stderr}"
    assert "OCR_MAX_RSS_MB=" in result.stdout


def test_no_network_imports_or_dotenv_access_in_ocr_onnx() -> None:
    """INV-05 / INV-07 / INV-11: ocr_onnx.py não importa cliente HTTP, paddle nem lê .env diretamente."""
    module_path = BACKEND_DIR / "app" / "pipeline" / "ocr_onnx.py"
    source = module_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(module_path))

    forbidden_roots = {"httpx", "requests", "urllib", "paddle", "paddleocr", "dotenv"}
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root in forbidden_roots:
                    imported.append(root)
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".", 1)[0]
            if root in forbidden_roots:
                imported.append(root)

    assert imported == [], f"Imports proibidos em ocr_onnx.py: {imported}"
    assert ".env" not in source
    assert "OPENROUTER_API_KEY" not in source
    assert "CLOUDFLARE_API_TOKEN" not in source
