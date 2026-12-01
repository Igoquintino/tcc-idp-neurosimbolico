"""Classificador local de orientação de documento ONNX (Task T2.4 — PP-LCNet_x1_0_doc_ori)."""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import cv2
import numpy as np
from app.pipeline.ocr_onnx import OcrModelError, resolve_models_dir

DOC_ORI_ROLE = "doc_ori"
RotationDeg = Literal[0, 90, 180, 270]

_LABEL_ANGLES: tuple[RotationDeg, ...] = (0, 90, 180, 270)
_CORRECTION_CW_BY_DETECTED_ANGLE: dict[int, RotationDeg] = {
    0: 0,
    90: 270,
    180: 180,
    270: 90,
}
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_HASH_CHUNK_SIZE = 65536

_RESIZE_SHORT = 256
_CROP_SIZE = 224
_IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


class DocOrientationError(RuntimeError):
    """Erro de manifesto inválido, peso ONNX ausente ou falha de integridade SHA-256."""


def _compute_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_HASH_CHUNK_SIZE):
            hasher.update(chunk)
    return hasher.hexdigest()


def _validate_manifest_filename(filename: Any) -> str:
    if not isinstance(filename, str) or not filename.strip():
        raise DocOrientationError(f"filename inválido no manifesto para role '{DOC_ORI_ROLE}'.")
    if "/" in filename or "\\" in filename or "\x00" in filename:
        raise DocOrientationError(
            f"filename com separador de caminho proibido para '{DOC_ORI_ROLE}': {filename!r}"
        )
    if filename in {".", ".."} or ".." in filename or Path(filename).name != filename:
        raise DocOrientationError(
            f"filename inseguro (path traversal) para '{DOC_ORI_ROLE}': {filename!r}"
        )
    if not filename.endswith(".onnx"):
        raise DocOrientationError(
            f"filename para '{DOC_ORI_ROLE}' deve terminar com '.onnx': {filename!r}"
        )
    return filename


def _load_doc_ori_manifest_entry(manifest_path: Path) -> dict[str, Any]:
    if not manifest_path.is_file():
        raise DocOrientationError(f"Arquivo manifest.json não encontrado em {manifest_path}.")

    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DocOrientationError(f"JSON inválido no manifest {manifest_path}: {exc}") from exc

    if not isinstance(raw, dict) or not isinstance(raw.get("models"), dict):
        raise DocOrientationError("Campo 'models' ausente ou inválido no manifest.json.")

    entry = raw["models"].get(DOC_ORI_ROLE)
    if not isinstance(entry, dict):
        raise DocOrientationError(
            f"Role obrigatória '{DOC_ORI_ROLE}' ausente ou inválida no manifest.json."
        )

    filename = _validate_manifest_filename(entry.get("filename"))
    sha256 = entry.get("sha256")
    if not isinstance(sha256, str) or not _SHA256_RE.match(sha256):
        raise DocOrientationError(
            f"SHA-256 inválido no manifest para '{DOC_ORI_ROLE}': esperado 64 hex chars minúsculos."
        )

    size_bytes = entry.get("size_bytes")
    if size_bytes is not None and (
        isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or size_bytes <= 0
    ):
        raise DocOrientationError(
            f"size_bytes inválido no manifest para '{DOC_ORI_ROLE}': {size_bytes!r}"
        )

    return {
        "role": DOC_ORI_ROLE,
        "filename": filename,
        "sha256": sha256,
        "size_bytes": size_bytes,
    }


def _verify_doc_ori_model_file(
    models_dir: Path,
    entry: dict[str, Any],
    *,
    verify_integrity: bool,
) -> tuple[Path, str]:
    file_path = models_dir / entry["filename"]
    if not file_path.is_file():
        raise DocOrientationError(f"Modelo ONNX '{DOC_ORI_ROLE}' ausente em {file_path}.")

    expected_size = entry.get("size_bytes")
    if verify_integrity and expected_size is not None:
        actual_size = file_path.stat().st_size
        if actual_size != expected_size:
            raise DocOrientationError(
                f"Tamanho divergente para modelo '{DOC_ORI_ROLE}' ({file_path.name}): "
                f"esperado {expected_size} bytes, obtido {actual_size} bytes."
            )

    if verify_integrity:
        actual_sha = _compute_sha256(file_path)
        if actual_sha != entry["sha256"]:
            raise DocOrientationError(
                f"SHA-256 divergente para modelo '{DOC_ORI_ROLE}' ({file_path.name}): "
                f"esperado {entry['sha256']}, obtido {actual_sha}."
            )
        return file_path, actual_sha

    return file_path, entry["sha256"]


def preprocess_doc_orientation(img: np.ndarray | None) -> np.ndarray | None:
    """Pré-processa imagem BGR/gray/BGRA para tensor `(1, 3, 224, 224)` float32 (PP-LCNet)."""
    if img is None or not isinstance(img, np.ndarray):
        return None
    if img.size == 0 or img.ndim not in (2, 3):
        return None
    if img.shape[0] <= 0 or img.shape[1] <= 0:
        return None

    arr = img if img.dtype == np.uint8 else np.clip(img, 0, 255).astype(np.uint8)
    if arr.ndim == 2 or arr.shape[2] == 1:
        rgb = cv2.cvtColor(arr, cv2.COLOR_GRAY2RGB)
    elif arr.shape[2] == 3:
        rgb = cv2.cvtColor(arr, cv2.COLOR_BGR2RGB)
    elif arr.shape[2] == 4:
        rgb = cv2.cvtColor(arr, cv2.COLOR_BGRA2RGB)
    else:
        return None

    h, w = rgb.shape[:2]
    short_edge = min(h, w)
    scale = float(_RESIZE_SHORT) / float(short_edge)
    new_h = max(_CROP_SIZE, round(h * scale))
    new_w = max(_CROP_SIZE, round(w * scale))
    resized = cv2.resize(rgb, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

    y0 = max(0, (new_h - _CROP_SIZE) // 2)
    x0 = max(0, (new_w - _CROP_SIZE) // 2)
    cropped = resized[y0 : y0 + _CROP_SIZE, x0 : x0 + _CROP_SIZE]

    normalized = (cropped.astype(np.float32) / 255.0 - _IMAGENET_MEAN) / _IMAGENET_STD
    chw = np.transpose(normalized, (2, 0, 1))
    return np.ascontiguousarray(chw[np.newaxis, ...], dtype=np.float32)


def _to_probabilities(raw_scores: np.ndarray) -> np.ndarray:
    vec = np.asarray(raw_scores, dtype=np.float64).reshape(-1)
    if vec.size < len(_LABEL_ANGLES):
        raise DocOrientationError(
            f"Saída inesperada do classificador de orientação: shape={raw_scores.shape}."
        )
    vec = vec[: len(_LABEL_ANGLES)]
    if not np.all(np.isfinite(vec)):
        raise DocOrientationError("Saída não finita do classificador de orientação ONNX.")

    total = float(np.sum(vec))
    if np.all(vec >= 0.0) and np.all(vec <= 1.0) and abs(total - 1.0) <= 1e-2:
        return vec

    shifted = vec - float(np.max(vec))
    exps = np.exp(shifted)
    return exps / float(np.sum(exps))


def _default_ort_session_factory(
    model_path: str,
    *,
    intra_op_num_threads: int = 1,
    inter_op_num_threads: int = 1,
) -> Any:
    # Import estritamente lazy para preservar RAM quando classificação não é acionada (INV-08)
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = intra_op_num_threads
    opts.inter_op_num_threads = inter_op_num_threads
    opts.log_severity_level = 3
    return ort.InferenceSession(
        model_path,
        sess_options=opts,
        providers=["CPUExecutionProvider"],
    )


class DocOrientationClassifier:
    """Classificador ONNX local (0°/90°/180°/270°) com verificação SHA-256 e threads limitadas."""

    def __init__(
        self,
        models_dir: Path | None = None,
        *,
        manifest_path: Path | None = None,
        verify_integrity: bool = True,
        intra_op_num_threads: int = 1,
        inter_op_num_threads: int = 1,
        session_factory: Callable[..., Any] | None = None,
    ) -> None:
        try:
            resolved_dir = resolve_models_dir(models_dir)
        except OcrModelError as exc:
            raise DocOrientationError(str(exc)) from exc

        resolved_manifest = manifest_path or (resolved_dir / "manifest.json")
        entry = _load_doc_ori_manifest_entry(resolved_manifest)
        model_path, verified_sha = _verify_doc_ori_model_file(
            resolved_dir, entry, verify_integrity=verify_integrity
        )

        factory = session_factory or _default_ort_session_factory
        self._session = factory(
            str(model_path),
            intra_op_num_threads=intra_op_num_threads,
            inter_op_num_threads=inter_op_num_threads,
        )
        inputs = self._session.get_inputs()
        if not inputs:
            raise DocOrientationError("Sessão ONNX de orientação não expôs nenhum tensor de entrada.")
        self._input_name: str = str(inputs[0].name)
        self._models_dir = resolved_dir
        self._model_sha256 = verified_sha

    @property
    def models_dir(self) -> Path:
        return self._models_dir

    @property
    def model_sha256(self) -> str:
        return self._model_sha256

    def predict_correction_rotation(self, img: np.ndarray | None) -> tuple[RotationDeg, float]:
        """Retorna `(correction_deg_cw, confidence)` para restaurar a imagem à posição 0°."""
        tensor = preprocess_doc_orientation(img)
        if tensor is None:
            return (0, 0.0)

        outputs = self._session.run(None, {self._input_name: tensor})
        if not outputs:
            raise DocOrientationError("Sessão ONNX de orientação retornou saída vazia.")

        probs = _to_probabilities(outputs[0])
        best_idx = int(np.argmax(probs))
        detected_angle = _LABEL_ANGLES[best_idx]
        correction_cw = _CORRECTION_CW_BY_DETECTED_ANGLE[detected_angle]
        confidence = float(probs[best_idx])
        if not math.isfinite(confidence):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        return (correction_cw, confidence)

    def __call__(self, img: np.ndarray | None) -> tuple[RotationDeg, float]:
        return self.predict_correction_rotation(img)


_classifier_lock = threading.Lock()
_classifier_instance: DocOrientationClassifier | None = None


def get_doc_orientation_classifier(
    models_dir: Path | None = None,
    *,
    session_factory: Callable[..., Any] | None = None,
) -> DocOrientationClassifier:
    """Retorna o singleton lazy thread-safe do classificador de orientação ONNX (INV-08)."""
    global _classifier_instance
    if _classifier_instance is not None:
        return _classifier_instance

    with _classifier_lock:
        if _classifier_instance is None:
            _classifier_instance = DocOrientationClassifier(
                models_dir=models_dir,
                session_factory=session_factory,
            )
        return _classifier_instance


def is_doc_orientation_loaded() -> bool:
    """Indica se o singleton de orientação ONNX já foi inicializado (sem disparar carregamento)."""
    return _classifier_instance is not None


def get_doc_orientation_model_sha256() -> dict[str, str]:
    """Retorna `{doc_ori: sha256}` quando carregado para Provenance (INV-09)."""
    instance = _classifier_instance
    if instance is None:
        return {}
    return {DOC_ORI_ROLE: instance.model_sha256}


def reset_doc_orientation_classifier() -> None:
    """Descarta o singleton em memória (uso em testes de isolamento)."""
    global _classifier_instance
    with _classifier_lock:
        _classifier_instance = None
