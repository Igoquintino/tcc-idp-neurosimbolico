"""Wrapper local de OCR ONNX via rapidocr-onnxruntime (Task T3.2 — lazy singleton)."""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from app.config import get_settings

REQUIRED_MODEL_ROLES: tuple[str, ...] = ("det", "cls", "rec")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_HASH_CHUNK_SIZE = 65536
_DEFAULT_CONTAINER_MODELS_DIR = Path("/app/models")
_LOCAL_FALLBACK_MODELS_DIR = Path(__file__).resolve().parents[2] / "models"


class OcrModelError(RuntimeError):
    """Erro de manifesto inválido, peso ONNX ausente ou falha de integridade SHA-256."""


def _compute_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_HASH_CHUNK_SIZE):
            hasher.update(chunk)
    return hasher.hexdigest()


def _validate_manifest_filename(filename: Any, *, role: str) -> str:
    if not isinstance(filename, str) or not filename.strip():
        raise OcrModelError(f"filename inválido no manifesto para role '{role}'.")
    if "/" in filename or "\\" in filename or "\x00" in filename:
        raise OcrModelError(
            f"filename com separador de caminho proibido para '{role}': {filename!r}"
        )
    if filename in {".", ".."} or ".." in filename or Path(filename).name != filename:
        raise OcrModelError(f"filename inseguro (path traversal) para '{role}': {filename!r}")
    if not filename.endswith(".onnx"):
        raise OcrModelError(f"filename para '{role}' deve terminar com '.onnx': {filename!r}")
    return filename


def _load_and_validate_manifest(manifest_path: Path) -> dict[str, dict[str, Any]]:
    if not manifest_path.is_file():
        raise OcrModelError(f"Arquivo manifest.json não encontrado em {manifest_path}.")

    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise OcrModelError(f"JSON inválido no manifest {manifest_path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise OcrModelError("Manifesto ONNX deve ser um objeto JSON na raiz.")

    raw_models = raw.get("models")
    if not isinstance(raw_models, dict):
        raise OcrModelError("Campo 'models' ausente ou inválido no manifest.json.")

    missing = [role for role in REQUIRED_MODEL_ROLES if role not in raw_models]
    if missing:
        raise OcrModelError(
            f"Roles obrigatórias ausentes no manifest.json: {', '.join(missing)}."
        )

    entries: dict[str, dict[str, Any]] = {}
    for role in REQUIRED_MODEL_ROLES:
        entry = raw_models[role]
        if not isinstance(entry, dict):
            raise OcrModelError(f"Entrada do modelo '{role}' no manifest deve ser um objeto.")

        filename = _validate_manifest_filename(entry.get("filename"), role=role)
        sha256 = entry.get("sha256")
        if not isinstance(sha256, str) or not _SHA256_RE.match(sha256):
            raise OcrModelError(
                f"SHA-256 inválido no manifest para '{role}': esperado 64 hex chars minúsculos."
            )

        size_bytes = entry.get("size_bytes")
        if size_bytes is not None and (
            isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or size_bytes <= 0
        ):
            raise OcrModelError(f"size_bytes inválido no manifest para '{role}': {size_bytes!r}")

        entries[role] = {
            "role": role,
            "filename": filename,
            "sha256": sha256,
            "size_bytes": size_bytes,
        }

    return entries


def _verify_model_files(
    models_dir: Path,
    entries: dict[str, dict[str, Any]],
    *,
    verify_integrity: bool,
) -> tuple[dict[str, Path], dict[str, str]]:
    model_paths: dict[str, Path] = {}
    verified_hashes: dict[str, str] = {}

    for role in REQUIRED_MODEL_ROLES:
        entry = entries[role]
        file_path = models_dir / entry["filename"]
        if not file_path.is_file():
            raise OcrModelError(f"Modelo ONNX '{role}' ausente em {file_path}.")

        expected_size = entry.get("size_bytes")
        if verify_integrity and expected_size is not None:
            actual_size = file_path.stat().st_size
            if actual_size != expected_size:
                raise OcrModelError(
                    f"Tamanho divergente para modelo '{role}' ({file_path.name}): "
                    f"esperado {expected_size} bytes, obtido {actual_size} bytes."
                )

        if verify_integrity:
            actual_sha = _compute_sha256(file_path)
            if actual_sha != entry["sha256"]:
                raise OcrModelError(
                    f"SHA-256 divergente para modelo '{role}' ({file_path.name}): "
                    f"esperado {entry['sha256']}, obtido {actual_sha}."
                )
            verified_hashes[role] = actual_sha
        else:
            verified_hashes[role] = entry["sha256"]

        model_paths[role] = file_path

    return model_paths, verified_hashes


def _clamp_score(raw_score: Any) -> float:
    try:
        val = float(raw_score)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(val):
        return 0.0
    if val < 0.0:
        return 0.0
    if val > 1.0:
        return 1.0
    return val


def _normalize_crop(crop: np.ndarray | None) -> np.ndarray | None:
    if crop is None or not isinstance(crop, np.ndarray):
        return None
    if crop.size == 0 or crop.ndim not in (2, 3):
        return None
    if crop.shape[0] <= 0 or crop.shape[1] <= 0:
        return None

    img = crop if crop.dtype == np.uint8 else np.clip(crop, 0, 255).astype(np.uint8)
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    channels = img.shape[2]
    if channels == 1:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if channels == 4:
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    if channels == 3:
        return img
    return None


def _sort_detected_items(
    items: list[tuple[list[list[float]], str, float]],
) -> list[tuple[str, float]]:
    if not items:
        return []

    records: list[tuple[float, float, float, str, float]] = []
    for box, text, score in items:
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        y_min, y_max = min(ys), max(ys)
        y_center = (y_min + y_max) * 0.5
        height = max(1.0, y_max - y_min)
        x_left = min(xs)
        records.append((y_center, height, x_left, text, score))

    records.sort(key=lambda r: (r[0], r[2]))

    lines: list[list[tuple[float, float, float, str, float]]] = []
    for rec in records:
        y_center, height, _, _, _ = rec
        placed = False
        for line in lines:
            line_y = sum(item[0] for item in line) / len(line)
            line_h = max(item[1] for item in line)
            if abs(y_center - line_y) <= 0.5 * max(height, line_h):
                line.append(rec)
                placed = True
                break
        if not placed:
            lines.append([rec])

    lines.sort(key=lambda line: sum(item[0] for item in line) / len(line))

    ordered: list[tuple[str, float]] = []
    for line in lines:
        line.sort(key=lambda item: item[2])
        for _, _, _, text, score in line:
            ordered.append((text, score))
    return ordered


def _parse_rapidocr_output(raw_result: Any) -> list[tuple[str, float]]:
    if not raw_result:
        return []

    detected_with_boxes: list[tuple[list[list[float]], str, float]] = []
    plain_items: list[tuple[str, float]] = []

    for entry in raw_result:
        if not isinstance(entry, (list, tuple)):
            continue
        if len(entry) >= 3 and isinstance(entry[0], (list, tuple)) and isinstance(entry[1], str):
            text = entry[1].strip()
            if text:
                detected_with_boxes.append((entry[0], text, _clamp_score(entry[2])))
        elif len(entry) >= 2 and isinstance(entry[0], str):
            text = entry[0].strip()
            if text:
                plain_items.append((text, _clamp_score(entry[1])))

    if detected_with_boxes:
        return _sort_detected_items(detected_with_boxes)
    return plain_items


def _default_rapidocr_factory(**kwargs: Any) -> Any:
    # Import estritamente lazy para preservar RAM quando OCR não é acionado (INV-08)
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(**kwargs)


def resolve_models_dir(models_dir: Path | None = None) -> Path:
    """Resolve o diretório de pesos ONNX a partir do argumento explícito ou de Settings (INV-11)."""
    if models_dir is not None:
        resolved = Path(models_dir)
        if not resolved.is_dir():
            raise OcrModelError(f"Diretório MODELS_DIR informado não existe: {resolved}")
        return resolved

    configured = Path(get_settings().MODELS_DIR)
    if configured.is_dir():
        return configured

    if configured == _DEFAULT_CONTAINER_MODELS_DIR and _LOCAL_FALLBACK_MODELS_DIR.is_dir():
        return _LOCAL_FALLBACK_MODELS_DIR

    raise OcrModelError(
        f"Diretório MODELS_DIR configurado em Settings não existe: {configured}"
    )


class OcrOnnxEngine:
    """Wrapper local sobre rapidocr-onnxruntime com verificação SHA-256 e threads limitadas."""

    def __init__(
        self,
        models_dir: Path | None = None,
        *,
        manifest_path: Path | None = None,
        verify_integrity: bool = True,
        intra_op_num_threads: int = 1,
        inter_op_num_threads: int = 1,
        engine_factory: Callable[..., Any] | None = None,
    ) -> None:
        resolved_dir = resolve_models_dir(models_dir)
        resolved_manifest = manifest_path or (resolved_dir / "manifest.json")

        entries = _load_and_validate_manifest(resolved_manifest)
        model_paths, verified_hashes = _verify_model_files(
            resolved_dir, entries, verify_integrity=verify_integrity
        )

        factory = engine_factory or _default_rapidocr_factory
        self._engine = factory(
            det_model_path=str(model_paths["det"]),
            cls_model_path=str(model_paths["cls"]),
            rec_model_path=str(model_paths["rec"]),
            intra_op_num_threads=intra_op_num_threads,
            inter_op_num_threads=inter_op_num_threads,
        )
        self._models_dir = resolved_dir
        self._models_sha256 = verified_hashes

    @property
    def models_dir(self) -> Path:
        return self._models_dir

    @property
    def models_sha256(self) -> dict[str, str]:
        return dict(self._models_sha256)

    def read_lines(
        self,
        crop: np.ndarray | None,
        *,
        use_det: bool = True,
        use_cls: bool = True,
        use_rec: bool = True,
        fallback_rec_only: bool = True,
    ) -> list[tuple[str, float]]:
        """Extrai linhas `(texto, score)` ordenadas em ordem natural de leitura."""
        img = _normalize_crop(crop)
        if img is None:
            return []

        raw_result, _ = self._engine(
            img,
            use_det=use_det,
            use_cls=use_cls,
            use_rec=use_rec,
        )
        lines = _parse_rapidocr_output(raw_result)

        if not lines and use_det and use_rec and fallback_rec_only:
            fallback_result, _ = self._engine(
                img,
                use_det=False,
                use_cls=False,
                use_rec=True,
            )
            lines = _parse_rapidocr_output(fallback_result)

        return lines

    def read(
        self,
        crop: np.ndarray | None,
        *,
        use_det: bool = True,
        use_cls: bool = True,
        use_rec: bool = True,
        fallback_rec_only: bool = True,
    ) -> tuple[str, float]:
        """Lê um recorte e retorna `(texto, score)` com `score` garantido em `[0.0, 1.0]`."""
        lines = self.read_lines(
            crop,
            use_det=use_det,
            use_cls=use_cls,
            use_rec=use_rec,
            fallback_rec_only=fallback_rec_only,
        )
        if not lines:
            return ("", 0.0)
        if len(lines) == 1:
            return lines[0]

        combined_text = " ".join(text for text, _ in lines)
        total_weight = sum(max(1, len(text)) for text, _ in lines)
        weighted_score = sum(score * max(1, len(text)) for text, score in lines) / total_weight
        return (combined_text, _clamp_score(weighted_score))


_engine_lock = threading.Lock()
_engine_instance: OcrOnnxEngine | None = None


def get_ocr_engine(
    models_dir: Path | None = None,
    *,
    engine_factory: Callable[..., Any] | None = None,
) -> OcrOnnxEngine:
    """Retorna o singleton lazy thread-safe do motor OCR ONNX (INV-08)."""
    global _engine_instance
    if _engine_instance is not None:
        return _engine_instance

    with _engine_lock:
        if _engine_instance is None:
            _engine_instance = OcrOnnxEngine(
                models_dir=models_dir,
                engine_factory=engine_factory,
            )
        return _engine_instance


def is_ocr_loaded() -> bool:
    """Indica se o singleton OCR ONNX já foi inicializado (sem disparar carregamento)."""
    return _engine_instance is not None


def get_ocr_models_sha256() -> dict[str, str]:
    """Retorna os hashes SHA-256 dos pesos ONNX carregados para Provenance (INV-09)."""
    engine = _engine_instance
    if engine is None:
        return {}
    return engine.models_sha256


def reset_ocr_engine() -> None:
    """Descarta o singleton em memória (uso em testes de isolamento)."""
    global _engine_instance
    with _engine_lock:
        _engine_instance = None
