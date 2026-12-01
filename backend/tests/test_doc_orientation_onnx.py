"""Testes TDD do classificador local de orientação ONNX (Task T2.4 — PP-LCNet_x1_0_doc_ori)."""

from __future__ import annotations

import ast
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from app.config import get_settings
from app.pipeline.doc_orientation_onnx import (
    DOC_ORI_ROLE,
    DocOrientationClassifier,
    DocOrientationError,
    get_doc_orientation_classifier,
    get_doc_orientation_model_sha256,
    is_doc_orientation_loaded,
    preprocess_doc_orientation,
    reset_doc_orientation_classifier,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
REAL_OUTRA_FICHA = BACKEND_DIR / "docs" / "image" / "Outra_ficha_de_controle_semanal.jpeg"
REAL_MODELS_DIR = BACKEND_DIR / "models"


@pytest.fixture(autouse=True)
def _clean_doc_ori_singleton():
    reset_doc_orientation_classifier()
    get_settings.cache_clear()
    yield
    reset_doc_orientation_classifier()
    get_settings.cache_clear()


def _create_fake_doc_ori_models_dir(base_dir: Path) -> tuple[Path, str]:
    models_dir = base_dir / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    payload = b"fake-pp-lcnet-doc-ori-onnx-weights"
    filename = "doc_ori.onnx"
    (models_dir / filename).write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()

    manifest = {
        "schema_version": "1.0",
        "runtime": "rapidocr-onnxruntime==1.4.4",
        "models": {
            DOC_ORI_ROLE: {
                "role": DOC_ORI_ROLE,
                "filename": filename,
                "url": f"https://example.org/{filename}",
                "sha256": digest,
                "size_bytes": len(payload),
            }
        },
    }
    (models_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return models_dir, digest


class _FakeInputMeta:
    def __init__(self, name: str = "x") -> None:
        self.name = name


class _FakeOrtSession:
    def __init__(self, output_vector: list[float]) -> None:
        self.output_vector = np.array([output_vector], dtype=np.float32)
        self.calls: list[dict[str, Any]] = []

    def get_inputs(self) -> list[_FakeInputMeta]:
        return [_FakeInputMeta("x")]

    def run(self, output_names: Any, feed: dict[str, np.ndarray]) -> list[np.ndarray]:
        tensor = feed["x"]
        self.calls.append({"shape": tensor.shape, "dtype": str(tensor.dtype)})
        return [self.output_vector]


def test_lazy_singleton_starts_unloaded_and_is_thread_safe(tmp_path: Path) -> None:
    """INV-08: singleton inicia descarregado e instancia apenas 1 sessão sob concorrência."""
    models_dir, expected_sha = _create_fake_doc_ori_models_dir(tmp_path)
    assert is_doc_orientation_loaded() is False
    assert get_doc_orientation_model_sha256() == {}

    created_sessions: list[_FakeOrtSession] = []

    def factory(model_path: str, **kwargs: Any) -> _FakeOrtSession:
        assert Path(model_path).name == "doc_ori.onnx"
        assert kwargs["intra_op_num_threads"] == 1
        assert kwargs["inter_op_num_threads"] == 1
        sess = _FakeOrtSession([0.95, 0.02, 0.02, 0.01])
        created_sessions.append(sess)
        return sess

    with ThreadPoolExecutor(max_workers=6) as pool:
        instances = list(
            pool.map(
                lambda _: get_doc_orientation_classifier(models_dir, session_factory=factory),
                range(6),
            )
        )

    assert len(created_sessions) == 1
    assert len({id(inst) for inst in instances}) == 1
    assert is_doc_orientation_loaded() is True
    assert get_doc_orientation_model_sha256() == {DOC_ORI_ROLE: expected_sha}


def test_manifest_and_integrity_validation_rejects_tampered_or_missing(tmp_path: Path) -> None:
    """INV-09: rejeita role ausente, path traversal, size_bytes ou SHA-256 divergentes."""
    models_dir, _ = _create_fake_doc_ori_models_dir(tmp_path)
    def fake_factory(*_args: Any, **_kwargs: Any) -> _FakeOrtSession:
        return _FakeOrtSession([1.0, 0.0, 0.0, 0.0])

    # Arquivo adulterado com mesmo tamanho -> SHA-256 divergente
    target = models_dir / "doc_ori.onnx"
    original = target.read_bytes()
    target.write_bytes(b"X" * len(original))
    with pytest.raises(DocOrientationError, match="SHA-256"):
        DocOrientationClassifier(models_dir, session_factory=fake_factory)

    # Tamanho divergente
    target.write_bytes(b"short")
    with pytest.raises(DocOrientationError, match="Tamanho"):
        DocOrientationClassifier(models_dir, session_factory=fake_factory)

    # Path traversal no manifesto
    target.write_bytes(original)
    manifest_path = models_dir / "manifest.json"
    bad_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    bad_manifest["models"][DOC_ORI_ROLE]["filename"] = "../escape.onnx"
    manifest_path.write_text(json.dumps(bad_manifest), encoding="utf-8")
    with pytest.raises(DocOrientationError, match="separador|path traversal"):
        DocOrientationClassifier(models_dir, session_factory=fake_factory)

    # Role doc_ori ausente
    bad_manifest["models"].pop(DOC_ORI_ROLE)
    manifest_path.write_text(json.dumps(bad_manifest), encoding="utf-8")
    with pytest.raises(DocOrientationError, match="doc_ori"):
        DocOrientationClassifier(models_dir, session_factory=fake_factory)


def test_preprocess_doc_orientation_handles_shapes_and_empty_inputs() -> None:
    """Pré-processamento gera tensor (1, 3, 224, 224) float32 para BGR, grayscale e BGRA."""
    bgr = np.full((600, 400, 3), 128, dtype=np.uint8)
    gray = np.full((300, 500), 200, dtype=np.uint8)
    bgra = np.full((400, 400, 4), 100, dtype=np.uint8)

    for sample in (bgr, gray, bgra):
        tensor = preprocess_doc_orientation(sample)
        assert tensor is not None
        assert tensor.shape == (1, 3, 224, 224)
        assert tensor.dtype == np.float32
        assert np.all(np.isfinite(tensor))

    assert preprocess_doc_orientation(None) is None
    assert preprocess_doc_orientation(np.empty((0, 0, 3), dtype=np.uint8)) is None


@pytest.mark.parametrize(
    ("raw_output", "expected_correction_cw", "expected_min_conf"),
    [
        ([0.92, 0.03, 0.03, 0.02], 0, 0.90),
        ([0.02, 0.91, 0.04, 0.03], 270, 0.90),
        ([0.03, 0.02, 0.93, 0.02], 180, 0.90),
        ([0.01, 0.02, 0.03, 0.94], 90, 0.90),
        # Logits brutos fora de [0, 1] -> softmax estável
        ([-2.0, 0.5, 4.5, -1.0], 180, 0.95),
        ([1.0, 6.0, 0.0, -3.0], 270, 0.95),
    ],
)
def test_predict_correction_rotation_maps_labels_and_handles_logits(
    tmp_path: Path,
    raw_output: list[float],
    expected_correction_cw: int,
    expected_min_conf: float,
) -> None:
    """Mapeia rótulos [0, 90, 180, 270] para rotação CW corretiva e normaliza logits brutos."""
    models_dir, _ = _create_fake_doc_ori_models_dir(tmp_path)
    fake_sess = _FakeOrtSession(raw_output)
    clf = DocOrientationClassifier(models_dir, session_factory=lambda *_a, **_kw: fake_sess)

    img = np.full((320, 240, 3), 240, dtype=np.uint8)
    correction_deg, conf = clf(img)

    assert correction_deg == expected_correction_cw
    assert expected_min_conf <= conf <= 1.0
    assert len(fake_sess.calls) == 1
    assert fake_sess.calls[0]["shape"] == (1, 3, 224, 224)


def test_real_onnx_model_detects_all_4_rotations_on_real_sheet() -> None:
    """PP-LCNet_x1_0_doc_ori.onnx real identifica 0°, 90° CW, 180° e 270° CW em ficha real."""
    model_file = REAL_MODELS_DIR / "PP-LCNet_x1_0_doc_ori.onnx"
    if not model_file.is_file() or not REAL_OUTRA_FICHA.is_file():
        pytest.skip("Modelo real PP-LCNet_x1_0_doc_ori.onnx ou imagem real ausente.")

    clf = DocOrientationClassifier(models_dir=REAL_MODELS_DIR)
    img0 = cv2.imread(str(REAL_OUTRA_FICHA))
    assert img0 is not None

    cases = [
        (img0, 0),
        (cv2.rotate(img0, cv2.ROTATE_90_CLOCKWISE), 270),
        (cv2.rotate(img0, cv2.ROTATE_180), 180),
        (cv2.rotate(img0, cv2.ROTATE_90_COUNTERCLOCKWISE), 90),
    ]
    for rotated_input, expected_correction_cw in cases:
        correction_deg, conf = clf.predict_correction_rotation(rotated_input)
        assert correction_deg == expected_correction_cw
        assert conf >= 0.80


def test_doc_orientation_module_has_no_network_imports_or_secrets() -> None:
    """INV-04 / INV-05 / INV-11: sem cliente HTTP, sem segredos e sem texto de domínio."""
    source_path = BACKEND_DIR / "app" / "pipeline" / "doc_orientation_onnx.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    imported_roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_roots.add(node.module.split(".")[0])

    for forbidden_net in ("httpx", "requests", "urllib", "aiohttp", "paddle", "paddleocr"):
        assert forbidden_net not in imported_roots

    for forbidden_literal in ("GAIOLA", "OVOS_INT", "OPENROUTER_API_KEY", "CLOUDFLARE_API_TOKEN"):
        assert forbidden_literal not in source
