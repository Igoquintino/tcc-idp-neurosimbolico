import json
import time
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from app.config import get_settings
from app.pipeline.vision_grid import VisionGridProcessor
from app.schemas import (
    Alert,
    BBox,
    BlockResult,
    CellResult,
    DocumentResponse,
    ProcessingStats,
    Provenance,
    RowResult,
    Stage,
)
from app.services import mock_fixtures, profile_loader, storage

STAGE_PROGRESS: dict[Stage, float] = {
    "vision": 0.25,
    "extraction": 0.50,
    "symbolic": 0.75,
    "decision": 0.90,
    "done": 1.0,
}

PIPELINE_STAGES: tuple[Stage, ...] = ("vision", "extraction", "symbolic", "decision")


def compute_needs_review(
    cell_confidence: float,
    alerts: list[Alert],
    required: bool,
    parsed_value: Any,
    threshold: float,
    extractor_failed: bool = False,
) -> bool:
    """Regra única de `needs_review` (doc 03 §2 / agente.md §4.3)."""
    return (
        cell_confidence < threshold
        or any(alert.severity in {"warning", "error"} for alert in alerts)
        or (required and parsed_value is None)
        or extractor_failed
    )


def _clamp_bbox(x1: int, y1: int, x2: int, y2: int, width: int, height: int) -> BBox:
    safe_w = max(1, width)
    safe_h = max(1, height)
    cx1 = max(0, min(x1, safe_w - 1))
    cy1 = max(0, min(y1, safe_h - 1))
    cx2 = max(cx1 + 1, min(x2, safe_w))
    cy2 = max(cy1 + 1, min(y2, safe_h))
    return (cx1, cy1, cx2, cy2)


def _stub_metadata_value(meta_spec: dict[str, Any], block_index: int) -> str:
    regex = str(meta_spec.get("regex", ""))
    if "/" in regex:
        return f"{13 + block_index:02d}/11/26"
    if r"\d" in regex:
        return str(block_index)
    return f"meta-{block_index}"


def _stub_column_value(
    col: dict[str, Any], block_index: int, row_index: int
) -> tuple[str, int | float | str]:
    data_type = col.get("data_type", "text")
    col_range = col.get("range") or {}

    if data_type == "integer":
        val = row_index
        if "min" in col_range:
            val = max(int(col_range["min"]), val)
        if "max" in col_range:
            val = min(int(col_range["max"]), val)
        return str(val), val

    if data_type == "decimal":
        val_f = float(row_index)
        if "min" in col_range:
            val_f = max(float(col_range["min"]), val_f)
        if "max" in col_range:
            val_f = min(float(col_range["max"]), val_f)
        return str(val_f), val_f

    if data_type == "date":
        date_str = f"{13 + block_index:02d}/11/26"
        return date_str, date_str

    if data_type == "tally_square_sum":
        return str(row_index), row_index

    text_val = str(row_index)
    return text_val, text_val


def _load_stub_vlm_cells() -> dict[str, dict[str, Any]]:
    payload = mock_fixtures.load_vlm_fixture("tally_batch_ok")
    choices = payload.get("choices") or []
    if not choices:
        return {}
    raw_content = choices[0].get("message", {}).get("content", "{}")
    parsed = json.loads(raw_content) if isinstance(raw_content, str) else raw_content
    return {
        item["cell_id"]: item
        for item in parsed.get("cells", [])
        if isinstance(item, dict) and "cell_id" in item
    }


def _find_subgroups_rule(profile: dict[str, Any]) -> tuple[str, str]:
    for rule in profile.get("validation_rules", []):
        if "subgroups" in str(rule.get("expression", "")):
            return str(rule["rule_id"]), str(rule["message"])
    return (
        "subgroups_threshold",
        "Número de subgrupos de contagem atingiu o limiar configurado no perfil.",
    )


def build_stub_document_response(
    job_id: str,
    profile_id: str,
    image_size: tuple[int, int] = (800, 600),
    profiles_dir: Path | None = None,
    timings_ms: dict[str, int] | None = None,
    rotation_applied: int = 0,
) -> DocumentResponse:
    """Constrói um `DocumentResponse` stub guiado pelo perfil (INV-04/09/10) usando fixtures mock."""
    settings = get_settings()
    resolved_profiles_dir = profiles_dir or settings.PROFILES_DIR
    profile, profile_sha256 = profile_loader.get_profile_with_hash(
        profile_id, profiles_dir=resolved_profiles_dir
    )

    vlm_by_cell_id = _load_stub_vlm_cells()
    jev_payload = mock_fixtures.load_jev_fixture("row_warning_low_conf")
    jev_answers: dict[str, Any] = jev_payload.get("answers", {})

    width, height = max(1, image_size[0]), max(1, image_size[1])
    layout = profile.get("layout", {})
    columns: list[dict[str, Any]] = profile["columns"]
    peripheral_metadata: list[dict[str, Any]] = layout.get("peripheral_metadata", [])
    threshold = float(profile["confidence_threshold"])
    jev_enabled = bool(profile.get("jev", {}).get("enabled", False))
    subgroups_rule_id, subgroups_rule_msg = _find_subgroups_rule(profile)

    num_blocks = 2 if layout.get("multi_block", False) else 1
    num_rows = int(layout.get("expected_rows_per_block") or 5)
    num_cols = max(1, len(columns))

    blocks: list[BlockResult] = []
    total_cells = 0
    empty_cells = 0
    ocr_cells = 0
    vlm_cells = 0
    flagged_cells = 0
    jev_calls = 0

    for b_idx in range(num_blocks):
        block_number = b_idx + 1
        block_y1 = int(b_idx * height / num_blocks)
        block_y2 = int((b_idx + 1) * height / num_blocks)
        block_bbox = _clamp_bbox(0, block_y1, width, block_y2, width, height)

        metadata: dict[str, Any] = {}
        metadata_cells: dict[str, CellResult] = {}
        meta_count = max(1, len(peripheral_metadata))
        meta_band_h = max(1, (block_bbox[3] - block_bbox[1]) // 5)

        for m_idx, meta_spec in enumerate(peripheral_metadata):
            field = str(meta_spec["field"])
            val = _stub_metadata_value(meta_spec, block_number)
            metadata[field] = val
            mx1 = int(m_idx * width / meta_count)
            mx2 = int((m_idx + 1) * width / meta_count)
            meta_bbox = _clamp_bbox(
                mx1,
                block_bbox[1],
                mx2,
                block_bbox[1] + meta_band_h,
                width,
                height,
            )
            m_conf = 0.96
            m_needs_review = compute_needs_review(
                cell_confidence=m_conf,
                alerts=[],
                required=False,
                parsed_value=val,
                threshold=threshold,
            )
            m_cell = CellResult(
                cell_id=f"b{block_number}-meta-{field}",
                column=field,
                raw_value=val,
                parsed_value=val,
                extractor_used="ppocr_onnx",
                confidence=m_conf,
                extractor_confidence=m_conf,
                needs_review=m_needs_review,
                reviewed=False,
                alerts=[],
                crop_coordinates=meta_bbox,
            )
            metadata_cells[field] = m_cell
            total_cells += 1
            ocr_cells += 1
            if m_needs_review:
                flagged_cells += 1

        rows: list[RowResult] = []
        rows_top = block_bbox[1] + (meta_band_h if peripheral_metadata and (block_bbox[3] - block_bbox[1]) > num_rows else 0)
        rows_span = max(1, block_bbox[3] - rows_top)

        for r_idx in range(num_rows):
            row_number = r_idx + 1
            ry1 = rows_top + int(r_idx * rows_span / num_rows)
            ry2 = rows_top + int((r_idx + 1) * rows_span / num_rows)

            row_cells: dict[str, CellResult] = {}
            row_required_map: dict[str, bool] = {}

            for c_idx, col in enumerate(columns):
                col_name = str(col["canonical_name"])
                cell_id = f"b{block_number}-r{row_number}-{col_name}"
                cx1 = int(c_idx * width / num_cols)
                cx2 = int((c_idx + 1) * width / num_cols)
                cell_bbox = _clamp_bbox(cx1, ry1, cx2, ry2, width, height)

                alerts: list[Alert] = []
                subgroups_detected: int | None = None
                extractor_failed = False

                if cell_id in vlm_by_cell_id:
                    entry = vlm_by_cell_id[cell_id]
                    total = entry.get("total")
                    subgroups = entry.get("subgroups") or []
                    legible = bool(entry.get("legible", True))
                    raw_value = str(total) if total is not None else None
                    parsed_value: int | float | str | None = (
                        total if legible and total is not None else None
                    )
                    subgroups_detected = len(subgroups) if subgroups else None
                    extractor_used = col["extractor"]
                    extractor_confidence = 0.88 if legible else 0.35
                    extractor_failed = not legible or parsed_value is None

                    flag_gte = (col.get("tally_rules") or {}).get("flag_if_subgroups_gte")
                    if (
                        subgroups_detected is not None
                        and flag_gte is not None
                        and subgroups_detected >= int(flag_gte)
                    ):
                        alerts.append(
                            Alert(
                                rule_id=subgroups_rule_id,
                                severity="warning",
                                source="rule",
                                message=subgroups_rule_msg,
                            )
                        )
                    vlm_cells += 1
                elif "empty_default" in col:
                    extractor_used = "empty_default"
                    raw_value = None
                    parsed_value = col["empty_default"]
                    extractor_confidence = 1.0
                    empty_cells += 1
                else:
                    extractor_used = col["extractor"]
                    raw_value, parsed_value = _stub_column_value(
                        col, block_number, row_number
                    )
                    extractor_confidence = 0.94 if extractor_used == "ppocr_onnx" else 0.90
                    if extractor_used == "vlm_tally":
                        subgroups_detected = 1
                        vlm_cells += 1
                    else:
                        ocr_cells += 1

                cell = CellResult(
                    cell_id=cell_id,
                    column=col_name,
                    raw_value=raw_value,
                    parsed_value=parsed_value,
                    extractor_used=extractor_used,
                    confidence=extractor_confidence,
                    extractor_confidence=extractor_confidence,
                    needs_review=False,
                    reviewed=False,
                    subgroups_detected=subgroups_detected,
                    alerts=alerts,
                    crop_coordinates=cell_bbox,
                )
                row_cells[col_name] = cell
                row_required_map[col_name] = bool(col.get("required", False))
                total_cells += 1

            has_row_alert = any(cell.alerts for cell in row_cells.values())
            if has_row_alert and jev_enabled:
                jev_calls += 1
                for col_name, cell in row_cells.items():
                    answer = jev_answers.get(f"{col_name}_plausivel")
                    if isinstance(answer, dict) and "noul" in answer:
                        cell.confidence = float(answer["noul"])

            for col_name, cell in row_cells.items():
                extractor_failed = (
                    cell.extractor_used == "vlm_tally" and cell.parsed_value is None
                )
                cell.needs_review = compute_needs_review(
                    cell_confidence=cell.confidence,
                    alerts=cell.alerts,
                    required=row_required_map[col_name],
                    parsed_value=cell.parsed_value,
                    threshold=threshold,
                    extractor_failed=extractor_failed,
                )
                if cell.needs_review:
                    flagged_cells += 1

            rows.append(RowResult(row_index=row_number, cells=row_cells, alerts=[]))

        blocks.append(
            BlockResult(
                block_index=block_number,
                metadata=metadata,
                metadata_cells=metadata_cells,
                bbox=block_bbox,
                rows=rows,
            )
        )

    resolved_timings = (
        dict(timings_ms)
        if timings_ms is not None
        else {stage: 1 for stage in PIPELINE_STAGES}
    )

    return DocumentResponse(
        job_id=job_id,
        profile_id=profile["profile_id"],
        document_title=profile["document_title"],
        export_mode=profile["export_mode"],
        blocks=blocks,
        footer_notes={},
        document_alerts=[],
        stats=ProcessingStats(
            total_cells=total_cells,
            empty_cells=empty_cells,
            ocr_cells=ocr_cells,
            vlm_cells=vlm_cells,
            vlm_calls=1 if vlm_cells > 0 else 0,
            jev_calls=jev_calls,
            flagged_cells=flagged_cells,
            rotation_applied=rotation_applied,
            tables_detected=len(blocks),
            timings_ms=resolved_timings,
        ),
        provenance=Provenance(
            pipeline_version=settings.version,
            profile_id=profile["profile_id"],
            profile_sha256=profile_sha256,
            vlm_model=settings.CLOUDFLARE_VLM_MODEL,
            jev_model=settings.JEV_MODEL_ID,
            ocr_models_sha256={},
            seed=settings.VLM_SEED,
            temperature=float(settings.VLM_TEMPERATURE),
            mock_mode=settings.mock_mode,
        ),
    )


def run_pipeline_job(
    job_id: str,
    *,
    data_dir: Path | None = None,
    profiles_dir: Path | None = None,
    stage_hook: Callable[[Stage, float], None] | None = None,
) -> DocumentResponse:
    """Executa o pipeline stub assíncrono para o `job_id`, atualizando estágios e `result.json`."""
    try:
        profile_id = storage.get_job_profile_id(job_id, data_dir=data_dir)
        force_rotation = storage.get_job_force_rotation(job_id, data_dir=data_dir)
        image_path = storage.get_input_image_path(job_id, data_dir=data_dir)
        raw_bytes = image_path.read_bytes()
        with Image.open(BytesIO(raw_bytes)) as img:
            orig_format = (img.format or "").upper()
            img.load()
            orig_size = img.size

        resolved_profiles_dir = profiles_dir or get_settings().PROFILES_DIR
        if force_rotation == 0 and orig_format == "JPEG" and max(orig_size) <= 2500:
            image_size = orig_size
            rotation_applied = 0
        else:
            profile, _ = profile_loader.get_profile_with_hash(
                profile_id, profiles_dir=resolved_profiles_dir
            )
            processor = VisionGridProcessor(profile)
            norm_img, rotation_applied, _ = processor.normalize_image(
                raw_bytes, force_rotate_deg=force_rotation
            )
            jpeg_bytes = processor.encode_jpeg_bytes(norm_img)
            storage.save_normalized_image(job_id, jpeg_bytes, data_dir=data_dir)
            image_size = (norm_img.shape[1], norm_img.shape[0])
            del norm_img

        timings_ms: dict[str, int] = {}
        for stage in PIPELINE_STAGES:
            t0 = time.perf_counter()
            progress = STAGE_PROGRESS[stage]
            storage.update_job_status(
                job_id,
                status="processing",
                stage=stage,
                progress=progress,
                data_dir=data_dir,
            )
            if stage_hook is not None:
                stage_hook(stage, progress)
            timings_ms[stage] = max(1, int((time.perf_counter() - t0) * 1000))

        doc = build_stub_document_response(
            job_id=job_id,
            profile_id=profile_id,
            image_size=image_size,
            profiles_dir=profiles_dir,
            timings_ms=timings_ms,
            rotation_applied=rotation_applied,
        )
        storage.save_result(job_id, doc, data_dir=data_dir)
        storage.update_job_status(
            job_id,
            status="review_pending",
            stage="done",
            progress=STAGE_PROGRESS["done"],
            data_dir=data_dir,
        )
        return doc
    except Exception as exc:
        try:
            storage.update_job_status(
                job_id,
                status="failed",
                error=str(exc),
                data_dir=data_dir,
            )
        except Exception:
            pass
        raise
