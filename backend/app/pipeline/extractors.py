"""Roteador de extração visual da Etapa 3 (Tasks T3.3 e T3.6 — empty_default / OCR ONNX / VLM lote)."""

from __future__ import annotations

import base64
import json
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import cv2
import numpy as np
from app.config import get_settings
from app.pipeline.ocr_onnx import get_ocr_engine
from app.pipeline.review_rules import compute_needs_review
from app.pipeline.vlm_client import CloudflareVlmClient, VlmCellOutcome, VlmTallyInput
from app.schemas import (
    Alert,
    BBox,
    BlockResult,
    CellResult,
    DetectedTable,
    GridCellCrop,
    GridRowCrops,
    LogicalBlockCrops,
    PeripheralZoneCrop,
    RowResult,
    Severity,
    VisionResult,
)
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

_CV2_ROTATE_FLAGS: dict[int, int] = {
    90: cv2.ROTATE_90_CLOCKWISE,
    180: cv2.ROTATE_180,
    270: cv2.ROTATE_90_COUNTERCLOCKWISE,
}
_SUPPORTED_EXTRACTORS = frozenset({"ppocr_onnx", "vlm_tally"})
_OCR_RECOVERABLE_ERRORS = (RuntimeError, ValueError, TypeError, OSError, cv2.error)


class ExtractionStats(BaseModel):
    """Contadores consolidados da Etapa 3 (extratores locais e em lote)."""

    total_cells: int = 0
    empty_cells: int = 0
    ocr_cells: int = 0
    vlm_cells: int = 0
    vlm_calls: int = 0
    flagged_cells: int = 0


class PeripheralTextExtraction(BaseModel):
    """Leitura local (OCR ONNX) de uma zona periférica do documento (INV-05)."""

    zone_name: Literal["top_header", "left_margin_vertical", "document_title_area"]
    bbox: BBox
    raw_text: str
    confidence: float = Field(ge=0.0, le=1.0)


class ExtractionResult(BaseModel):
    """Saída estruturada da Etapa 3 pronta para a camada simbólica (Etapa 4)."""

    blocks: list[BlockResult]
    title_extraction: PeripheralTextExtraction | None = None
    block_peripherals: dict[int, list[PeripheralTextExtraction]] = Field(default_factory=dict)
    footer_texts: list[tuple[int, str, float]] = Field(default_factory=list)
    alerts: list[Alert] = Field(default_factory=list)
    stats: ExtractionStats


@dataclass
class _PendingVlmCell:
    block_pos: int
    row_pos: int
    cell_id: str
    canonical_name: str
    crop_coords: BBox
    required: bool
    group_key: tuple[str | None, str]
    tally_rules: dict[str, Any] | None
    vlm_input: VlmTallyInput


def _clamp_confidence(raw_score: Any) -> float:
    try:
        val = float(raw_score)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(val):
        return 0.0
    return max(0.0, min(1.0, val))


def _decode_b64_to_bgr(image_b64: str) -> np.ndarray | None:
    cleaned = image_b64.strip()
    if not cleaned:
        return None
    if cleaned.startswith("data:") and "," in cleaned:
        cleaned = cleaned.split(",", 1)[1]
    raw_bytes = base64.b64decode(cleaned)
    arr = np.frombuffer(raw_bytes, np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def _encode_bgr_to_png_b64(crop: np.ndarray) -> str:
    ok, buffer = cv2.imencode(".png", crop)
    if not ok:
        raise ValueError("Falha ao codificar recorte PNG para VLM.")
    return base64.b64encode(buffer.tobytes()).decode("ascii")


def _slice_crop_from_canvas(canvas: np.ndarray | None, bbox: BBox) -> np.ndarray | None:
    if canvas is None or canvas.size == 0:
        return None
    h, w = canvas.shape[:2]
    x1 = max(0, min(int(bbox[0]), w - 1))
    y1 = max(0, min(int(bbox[1]), h - 1))
    x2 = max(x1 + 1, min(int(bbox[2]), w))
    y2 = max(y1 + 1, min(int(bbox[3]), h))
    cropped = canvas[y1:y2, x1:x2]
    if cropped.size == 0:
        return None
    return cropped.copy()


def _rotate_crop(img: np.ndarray, degrees: int) -> np.ndarray:
    flag = _CV2_ROTATE_FLAGS.get(int(degrees))
    if flag is None:
        return img
    return cv2.rotate(img, flag)


def _resolve_normalized_canvas(
    vision_result: VisionResult,
    normalized_img: np.ndarray | None,
) -> np.ndarray | None:
    if normalized_img is not None and normalized_img.size > 0:
        return normalized_img
    if vision_result.normalized_image_jpeg:
        arr = np.frombuffer(vision_result.normalized_image_jpeg, np.uint8)
        decoded = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if decoded is not None and decoded.size > 0:
            return decoded
    return None


def _extract_grid_cell_bgr(cell: GridCellCrop, canvas: np.ndarray | None) -> np.ndarray | None:
    if cell.image_b64:
        decoded = _decode_b64_to_bgr(cell.image_b64)
        if decoded is not None and decoded.size > 0:
            return decoded
    return _slice_crop_from_canvas(canvas, cell.crop_bbox or cell.bbox)


def _extract_peripheral_bgr(
    zone: PeripheralZoneCrop, canvas: np.ndarray | None
) -> np.ndarray | None:
    if zone.image_b64:
        decoded = _decode_b64_to_bgr(zone.image_b64)
        if decoded is not None and decoded.size > 0:
            return decoded
    sliced = _slice_crop_from_canvas(canvas, zone.bbox)
    if sliced is None:
        return None
    return _rotate_crop(sliced, zone.rotated_degrees)


def _tally_group_key(tally_rules: dict[str, Any] | None) -> tuple[str | None, str]:
    if not isinstance(tally_rules, dict):
        return (None, "{}")
    mosaic_raw = tally_rules.get("few_shot_mosaic_path")
    mosaic_path = mosaic_raw.strip() if isinstance(mosaic_raw, str) and mosaic_raw.strip() else None
    stroke_values = tally_rules.get("stroke_values")
    stroke_json = json.dumps(
        stroke_values if isinstance(stroke_values, dict) else {},
        sort_keys=True,
        ensure_ascii=True,
    )
    return (mosaic_path, stroke_json)


def _vlm_tally_rules_subset(tally_rules: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(tally_rules, dict):
        return None
    subset: dict[str, Any] = {}
    for key in ("few_shot_mosaic_path", "stroke_values"):
        if key in tally_rules:
            subset[key] = tally_rules[key]
    return subset or None


def _resolve_block_bbox(
    block: LogicalBlockCrops,
    tables_by_idx: dict[int, DetectedTable],
    image_width: int,
) -> BBox:
    if block.bbox is not None:
        return block.bbox
    table = tables_by_idx.get(block.table_index)
    if table is not None:
        return (table.bbox[0], block.y_range[0], table.bbox[2], block.y_range[1])
    return (0, block.y_range[0], max(1, image_width), block.y_range[1])


def _default_ocr_reader(crop: np.ndarray) -> tuple[str, float]:
    return get_ocr_engine().read(crop)


class DocumentExtractor:
    """
    Roteador da Etapa 3 conforme perfil JSON:
    - Células vazias (`is_empty=True`) -> `empty_default` (custo zero, sem IA)
    - Colunas `ppocr_onnx` e todas as zonas periféricas / rodapé -> OCR ONNX local (INV-05)
    - Colunas `vlm_tally` não vazias -> VLM em lote via CloudflareVlmClient (INV-05/INV-07)
    """

    def __init__(
        self,
        profile: dict[str, Any],
        *,
        ocr_reader: Callable[[np.ndarray], tuple[str, float]] | None = None,
        vlm_client: CloudflareVlmClient | None = None,
    ) -> None:
        self._profile = profile
        self._columns_by_name: dict[str, dict[str, Any]] = {
            str(col["canonical_name"]): col for col in (profile.get("columns") or [])
        }
        self._confidence_threshold = float(profile.get("confidence_threshold", 0.85))
        self._ocr_reader = ocr_reader
        self._vlm_client = vlm_client

    def _get_ocr_reader(self) -> Callable[[np.ndarray], tuple[str, float]]:
        return self._ocr_reader or _default_ocr_reader

    def _get_vlm_client(self) -> CloudflareVlmClient:
        if self._vlm_client is None:
            self._vlm_client = CloudflareVlmClient(get_settings())
        return self._vlm_client

    def _invoke_ocr_safe(
        self,
        crop_bgr: np.ndarray | None,
        *,
        context_label: str,
        severity: Severity,
        alerts_out: list[Alert],
    ) -> tuple[str | None, float, bool]:
        """Executa o leitor OCR local capturando falhas operacionais sem abortar o documento (INV-03)."""
        try:
            if crop_bgr is None:
                raise ValueError(f"Recorte indisponível ({context_label}).")
            text, raw_score = self._get_ocr_reader()(crop_bgr)
            resolved_text = text if isinstance(text, str) else str(text or "")
            return (resolved_text, _clamp_confidence(raw_score), False)
        except _OCR_RECOVERABLE_ERRORS as exc:
            logger.warning("Falha no OCR local (%s): %s", context_label, exc)
            alerts_out.append(
                Alert(
                    rule_id="ocr_extractor_error",
                    severity=severity,
                    source="extractor",
                    message=f"Falha ao executar OCR local ({context_label}): {type(exc).__name__}.",
                )
            )
            return (None, 0.0, True)

    def _read_peripheral_zone(
        self,
        zone: PeripheralZoneCrop,
        canvas: np.ndarray | None,
        doc_alerts: list[Alert],
    ) -> PeripheralTextExtraction:
        if zone.ocr_text is not None:
            return PeripheralTextExtraction(
                zone_name=zone.zone_name,
                bbox=zone.bbox,
                raw_text=zone.ocr_text,
                confidence=_clamp_confidence(
                    0.0 if zone.ocr_confidence is None else zone.ocr_confidence
                ),
            )

        crop_bgr = _extract_peripheral_bgr(zone, canvas)
        if crop_bgr is None:
            return PeripheralTextExtraction(
                zone_name=zone.zone_name,
                bbox=zone.bbox,
                raw_text="",
                confidence=0.0,
            )

        raw_text, conf, failed = self._invoke_ocr_safe(
            crop_bgr,
            context_label=f"zona periférica '{zone.zone_name}'",
            severity="warning",
            alerts_out=doc_alerts,
        )
        return PeripheralTextExtraction(
            zone_name=zone.zone_name,
            bbox=zone.bbox,
            raw_text="" if (failed or raw_text is None) else raw_text,
            confidence=conf,
        )

    def _read_footer_row(
        self,
        footer_row: GridRowCrops,
        canvas: np.ndarray | None,
        doc_alerts: list[Alert],
    ) -> tuple[int, str, float] | None:
        texts: list[str] = []
        weights: list[int] = []
        scores: list[float] = []

        for cell in footer_row.cells:
            if cell.is_empty:
                continue
            crop_bgr = _extract_grid_cell_bgr(cell, canvas)
            if crop_bgr is None:
                continue
            raw_text, conf, failed = self._invoke_ocr_safe(
                crop_bgr,
                context_label=f"rodapé linha {footer_row.row_idx}",
                severity="warning",
                alerts_out=doc_alerts,
            )
            if failed:
                continue

            text_str = str(raw_text or "").strip()
            if text_str:
                texts.append(text_str)
                weights.append(max(1, len(text_str)))
                scores.append(conf)

        if not texts:
            return None

        if len(scores) == 1:
            return (footer_row.row_idx, texts[0], _clamp_confidence(scores[0]))

        total_w = sum(weights)
        weighted_conf = round(sum(s * w for s, w in zip(scores, weights)) / total_w, 6)
        return (footer_row.row_idx, " ".join(texts), _clamp_confidence(weighted_conf))

    def _build_empty_cell(
        self,
        *,
        cell_id: str,
        canonical_name: str,
        col_spec: dict[str, Any],
        crop_coords: BBox,
    ) -> CellResult:
        has_default = "empty_default" in col_spec
        parsed_value = col_spec["empty_default"] if has_default else None
        required = bool(col_spec.get("required", False))
        alerts: list[Alert] = []
        if required and parsed_value is None:
            alerts.append(
                Alert(
                    rule_id="required_cell_empty",
                    severity="warning",
                    source="extractor",
                    message=(
                        f"Célula obrigatória {cell_id} (coluna '{canonical_name}') "
                        "está vazia e sem valor padrão."
                    ),
                )
            )

        needs_review = compute_needs_review(
            cell_confidence=1.0,
            alerts=alerts,
            required=required,
            parsed_value=parsed_value,
            threshold=self._confidence_threshold,
            extractor_failed=False,
        )
        return CellResult(
            cell_id=cell_id,
            column=canonical_name,
            raw_value=None,
            parsed_value=parsed_value,
            extractor_used="empty_default",
            confidence=1.0,
            extractor_confidence=1.0,
            needs_review=needs_review,
            reviewed=False,
            alerts=alerts,
            crop_coordinates=crop_coords,
        )

    def _build_ocr_cell(
        self,
        *,
        cell_id: str,
        canonical_name: str,
        col_spec: dict[str, Any],
        grid_cell: GridCellCrop,
        crop_coords: BBox,
        canvas: np.ndarray | None,
    ) -> CellResult:
        required = bool(col_spec.get("required", False))
        alerts: list[Alert] = []
        try:
            crop_bgr = _extract_grid_cell_bgr(grid_cell, canvas)
        except _OCR_RECOVERABLE_ERRORS:
            crop_bgr = None

        text, confidence, extractor_failed = self._invoke_ocr_safe(
            crop_bgr,
            context_label=f"célula {cell_id}",
            severity="error",
            alerts_out=alerts,
        )
        raw_value: str | None = None
        parsed_value: str | None = None
        if not extractor_failed and isinstance(text, str) and text.strip():
            # INV-01: preserva exatamente a string retornada pelo extrator
            raw_value = text
            parsed_value = text

        needs_review = compute_needs_review(
            cell_confidence=confidence,
            alerts=alerts,
            required=required,
            parsed_value=parsed_value,
            threshold=self._confidence_threshold,
            extractor_failed=extractor_failed,
        )
        return CellResult(
            cell_id=cell_id,
            column=canonical_name,
            raw_value=raw_value,
            parsed_value=parsed_value,
            extractor_used="ppocr_onnx",
            confidence=confidence,
            extractor_confidence=confidence,
            needs_review=needs_review,
            reviewed=False,
            alerts=alerts,
            crop_coordinates=crop_coords,
        )

    def _build_vlm_cell_from_outcome(
        self,
        pending: _PendingVlmCell,
        outcome: VlmCellOutcome | None,
    ) -> CellResult:
        if outcome is None:
            alerts = [
                Alert(
                    rule_id="vlm_invalid_output",
                    severity="warning",
                    source="extractor",
                    message=f"Célula {pending.cell_id} sem resposta retornada pelo cliente VLM.",
                )
            ]
            return CellResult(
                cell_id=pending.cell_id,
                column=pending.canonical_name,
                raw_value=None,
                parsed_value=None,
                extractor_used="vlm_tally",
                confidence=0.0,
                extractor_confidence=0.0,
                needs_review=True,
                reviewed=False,
                subgroups_detected=None,
                alerts=alerts,
                crop_coordinates=pending.crop_coords,
            )

        alerts = list(outcome.alerts)
        parsed_value = outcome.total if outcome.legible else None
        extractor_failed = (
            (not outcome.legible)
            or (parsed_value is None)
            or any(alert.severity == "error" for alert in alerts)
        )
        needs_review = compute_needs_review(
            cell_confidence=outcome.confidence,
            alerts=alerts,
            required=pending.required,
            parsed_value=parsed_value,
            threshold=self._confidence_threshold,
            extractor_failed=extractor_failed,
        )
        return CellResult(
            cell_id=pending.cell_id,
            column=pending.canonical_name,
            raw_value=outcome.raw_value,
            parsed_value=parsed_value,
            extractor_used="vlm_tally",
            confidence=outcome.confidence,
            extractor_confidence=outcome.confidence,
            needs_review=needs_review,
            reviewed=False,
            subgroups_detected=outcome.subgroups_detected,
            alerts=alerts,
            crop_coordinates=pending.crop_coords,
        )

    async def extract(
        self,
        vision_result: VisionResult,
        *,
        normalized_img: np.ndarray | None = None,
        mock_fixture: str | None = None,
    ) -> ExtractionResult:
        """Executa a extração roteada sobre blocos, periféricos e rodapé retornados pela Etapa 2."""
        canvas = _resolve_normalized_canvas(vision_result, normalized_img)
        doc_alerts: list[Alert] = []
        tables_by_idx = {table.table_index: table for table in vision_result.tables}

        # Zonas periféricas e rodapés: SEMPRE OCR local (INV-05)
        title_extraction: PeripheralTextExtraction | None = None
        if vision_result.title_crop is not None:
            title_extraction = self._read_peripheral_zone(
                vision_result.title_crop, canvas, doc_alerts
            )

        block_peripherals: dict[int, list[PeripheralTextExtraction]] = {}
        footer_texts: list[tuple[int, str, float]] = []
        for footer_row in vision_result.footer_rows:
            footer_entry = self._read_footer_row(footer_row, canvas, doc_alerts)
            if footer_entry is not None:
                footer_texts.append(footer_entry)

        empty_cells = 0
        ocr_cells = 0
        vlm_cells = 0
        vlm_calls = 0

        blocks_out: list[BlockResult] = []
        pending_vlm: list[_PendingVlmCell] = []
        vlm_groups: dict[tuple[str | None, str], list[_PendingVlmCell]] = {}
        unmapped_cols_with_ink: set[int] = set()

        for block in vision_result.blocks:
            block_pos = len(blocks_out)
            block_peripherals[block.block_index] = [
                self._read_peripheral_zone(zone, canvas, doc_alerts)
                for zone in block.peripheral_crops
            ]

            rows_out: list[RowResult] = []
            for row_number, grid_row in enumerate(block.data_rows, start=1):
                row_pos = len(rows_out)
                row_cells: dict[str, Any] = {}

                for grid_cell in grid_row.cells:
                    canonical_name = vision_result.column_map.get(grid_cell.col_idx)
                    if canonical_name is None or canonical_name not in self._columns_by_name:
                        if not grid_cell.is_empty:
                            unmapped_cols_with_ink.add(grid_cell.col_idx)
                        continue

                    col_spec = self._columns_by_name[canonical_name]
                    cell_id = f"b{block.block_index}-r{row_number}-{canonical_name}"
                    crop_coords = grid_cell.crop_bbox or grid_cell.bbox

                    if grid_cell.is_empty:
                        row_cells[canonical_name] = self._build_empty_cell(
                            cell_id=cell_id,
                            canonical_name=canonical_name,
                            col_spec=col_spec,
                            crop_coords=crop_coords,
                        )
                        empty_cells += 1
                        continue

                    extractor_name = str(col_spec.get("extractor") or "")
                    if extractor_name not in _SUPPORTED_EXTRACTORS:
                        raise ValueError(
                            f"Extrator não suportado para coluna '{canonical_name}': {extractor_name!r}"
                        )

                    if extractor_name == "ppocr_onnx":
                        row_cells[canonical_name] = self._build_ocr_cell(
                            cell_id=cell_id,
                            canonical_name=canonical_name,
                            col_spec=col_spec,
                            grid_cell=grid_cell,
                            crop_coords=crop_coords,
                            canvas=canvas,
                        )
                        ocr_cells += 1
                        continue

                    # extractor_name == "vlm_tally": enfileira APENAS o recorte isolado da célula
                    if grid_cell.image_b64:
                        crop_b64 = grid_cell.image_b64
                    else:
                        crop_bgr = _extract_grid_cell_bgr(grid_cell, canvas)
                        if crop_bgr is None:
                            raise ValueError(
                                f"Recorte indisponível para célula VLM {cell_id}."
                            )
                        crop_b64 = _encode_bgr_to_png_b64(crop_bgr)

                    tally_rules = col_spec.get("tally_rules")
                    group_key = _tally_group_key(tally_rules)
                    # Reserva chave em row_cells para preservar a ordem das colunas
                    row_cells[canonical_name] = None
                    item = _PendingVlmCell(
                        block_pos=block_pos,
                        row_pos=row_pos,
                        cell_id=cell_id,
                        canonical_name=canonical_name,
                        crop_coords=crop_coords,
                        required=bool(col_spec.get("required", False)),
                        group_key=group_key,
                        tally_rules=tally_rules if isinstance(tally_rules, dict) else None,
                        vlm_input=VlmTallyInput(cell_id=cell_id, image_b64=crop_b64),
                    )
                    pending_vlm.append(item)
                    vlm_groups.setdefault(group_key, []).append(item)

                rows_out.append(RowResult.model_construct(row_index=row_number, cells=row_cells, alerts=[]))

            block_bbox = _resolve_block_bbox(block, tables_by_idx, vision_result.image_width)
            blocks_out.append(
                BlockResult.model_construct(
                    block_index=block.block_index,
                    metadata={},
                    metadata_cells={},
                    bbox=block_bbox,
                    rows=rows_out,
                )
            )

        for col_idx in sorted(unmapped_cols_with_ink):
            doc_alerts.append(
                Alert(
                    rule_id="unmapped_column_skipped",
                    severity="warning",
                    source="extractor",
                    message=(
                        f"Coluna col_idx={col_idx} possui células preenchidas sem mapeamento em "
                        "column_map e não pôde ser extraída."
                    ),
                )
            )

        if pending_vlm:
            vlm_client = self._get_vlm_client()
            outcomes_by_id: dict[str, VlmCellOutcome] = {}
            for group_items in vlm_groups.values():
                rules_arg = _vlm_tally_rules_subset(group_items[0].tally_rules)
                batch_result = await vlm_client.extract_batch(
                    [item.vlm_input for item in group_items],
                    tally_rules=rules_arg,
                    mock_fixture=mock_fixture,
                )
                vlm_calls += batch_result.vlm_calls
                outcomes_by_id.update(batch_result.outcomes)

            for item in pending_vlm:
                cell_result = self._build_vlm_cell_from_outcome(
                    item, outcomes_by_id.get(item.cell_id)
                )
                blocks_out[item.block_pos].rows[item.row_pos].cells[item.canonical_name] = cell_result
                vlm_cells += 1

        # Valida BlockResult/RowResult finais após preencher os placeholders VLM
        validated_blocks = [
            BlockResult(
                block_index=b.block_index,
                metadata=b.metadata,
                metadata_cells=b.metadata_cells,
                bbox=b.bbox,
                rows=[
                    RowResult(row_index=r.row_index, cells=r.cells, alerts=r.alerts)
                    for r in b.rows
                ],
            )
            for b in blocks_out
        ]

        flagged_cells = sum(
            1
            for b in validated_blocks
            for r in b.rows
            for c in r.cells.values()
            if c.needs_review
        )
        total_cells = empty_cells + ocr_cells + vlm_cells

        return ExtractionResult(
            blocks=validated_blocks,
            title_extraction=title_extraction,
            block_peripherals=block_peripherals,
            footer_texts=footer_texts,
            alerts=doc_alerts,
            stats=ExtractionStats(
                total_cells=total_cells,
                empty_cells=empty_cells,
                ocr_cells=ocr_cells,
                vlm_cells=vlm_cells,
                vlm_calls=vlm_calls,
                flagged_cells=flagged_cells,
            ),
        )


async def extract_document(
    vision_result: VisionResult,
    profile: dict[str, Any],
    *,
    ocr_reader: Callable[[np.ndarray], tuple[str, float]] | None = None,
    vlm_client: CloudflareVlmClient | None = None,
    normalized_img: np.ndarray | None = None,
    mock_fixture: str | None = None,
) -> ExtractionResult:
    """Função de conveniência para executar o roteador da Etapa 3 (`DocumentExtractor`)."""
    extractor = DocumentExtractor(
        profile,
        ocr_reader=ocr_reader,
        vlm_client=vlm_client,
    )
    return await extractor.extract(
        vision_result,
        normalized_img=normalized_img,
        mock_fixture=mock_fixture,
    )
