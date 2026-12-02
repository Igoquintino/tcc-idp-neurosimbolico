import copy
import json
from pathlib import Path
from typing import Optional

import pytest

from app.config import get_settings
from app.schemas import (
    Alert,
    BlockResult,
    CellCorrection,
    CellResult,
    CorrectionLogEntry,
    DocumentResponse,
    ProcessingStats,
    Provenance,
    ReviewMetrics,
    RowResult,
)
from app.services.storage import (
    CellNotFoundError,
    JobNotFoundError,
    JobStateError,
    append_correction,
    append_review_metrics,
    apply_cell_correction,
    create_job,
    get_input_image_path,
    get_job_force_rotation,
    get_job_status,
    list_corrections,
    list_review_metrics,
    load_result,
    save_normalized_image,
    save_result,
    update_job_status,
)


def _make_cell(
    cell_id: str,
    column: str,
    *,
    raw_value: Optional[str] = "7",
    parsed_value: Optional[int | float | str] = 7,
    human_value: Optional[int | float | str] = None,
    confidence: float = 0.72,
    needs_review: bool = True,
    alerts: Optional[list[Alert]] = None,
) -> CellResult:
    return CellResult(
        cell_id=cell_id,
        column=column,
        raw_value=raw_value,
        parsed_value=parsed_value,
        human_value=human_value,
        extractor_used="vlm_tally",
        confidence=confidence,
        extractor_confidence=0.80,
        needs_review=needs_review,
        reviewed=False,
        subgroups_detected=2,
        alerts=alerts
        or [
            Alert(
                rule_id="regra_teste",
                severity="warning",
                source="rule",
                message="Alerta sintético de teste.",
            )
        ],
        crop_coordinates=(10, 20, 60, 80),
    )


def _make_document_response(job_id: str) -> DocumentResponse:
    c1 = _make_cell("b1-r1-COL_A", "COL_A", raw_value="007", parsed_value=7, confidence=0.65)
    c2 = _make_cell(
        "b1-r1-COL_B",
        "COL_B",
        raw_value="raw_orig_b",
        parsed_value="12",
        confidence=0.95,
        needs_review=False,
        alerts=[],
    )
    meta_cell = _make_cell(
        "b1-meta-DATA",
        "DATA",
        raw_value="15/11/26",
        parsed_value="15/11/26",
        confidence=0.70,
        alerts=[
            Alert(
                rule_id="meta_check",
                severity="warning",
                source="regex",
                message="Data ambígua.",
            )
        ],
    )
    return DocumentResponse(
        job_id=job_id,
        profile_id="generic_profile_v1",
        document_title="Documento Sintético",
        export_mode="layout_papel",
        blocks=[
            BlockResult(
                block_index=1,
                metadata={"DATA": "15/11/26"},
                metadata_cells={"DATA": meta_cell},
                bbox=(0, 0, 400, 300),
                rows=[RowResult(row_index=1, cells={"COL_A": c1, "COL_B": c2})],
            )
        ],
        footer_notes={"OBS": "Nota teste"},
        document_alerts=[],
        stats=ProcessingStats(
            total_cells=3,
            empty_cells=0,
            ocr_cells=1,
            vlm_cells=2,
            vlm_calls=1,
            jev_calls=1,
            flagged_cells=2,
            rotation_applied=0,
            tables_detected=1,
            timings_ms={"vision": 12, "extraction": 30},
        ),
        provenance=Provenance(
            pipeline_version="0.1.0",
            profile_id="generic_profile_v1",
            profile_sha256="a" * 64,
            vlm_model="@cf/google/gemma-4-26b-a4b-it",
            jev_model="typesafe/jev-1.14",
            ocr_models_sha256={"det": "b" * 64},
            seed=42,
            temperature=0.0,
            mock_mode=True,
        ),
    )


def test_create_job_persists_input_and_queued_status(tmp_path: Path) -> None:
    image_bytes = b"\xff\xd8\xff\xe0fake-jpeg-payload"

    created = create_job(
        image_bytes=image_bytes,
        profile_id="generic_profile_v1",
        filename="foto_original.png",
        job_id="job-001",
        data_dir=tmp_path,
    )

    assert created.job_id == "job-001"
    assert created.status == "queued"

    img_path = get_input_image_path("job-001", data_dir=tmp_path)
    assert img_path == tmp_path / "jobs" / "job-001" / "input.jpg"
    assert img_path.read_bytes() == image_bytes

    status = get_job_status("job-001", data_dir=tmp_path)
    assert status.job_id == "job-001"
    assert status.status == "queued"
    assert status.stage is None
    assert status.progress == 0.0
    assert status.error is None
    assert status.result is None


def test_update_job_status_and_save_load_result(tmp_path: Path) -> None:
    create_job(b"img", "generic_profile_v1", job_id="job-002", data_dir=tmp_path)

    st1 = update_job_status(
        "job-002", status="processing", stage="vision", progress=0.25, data_dir=tmp_path
    )
    assert st1.status == "processing"
    assert st1.stage == "vision"
    assert st1.progress == 0.25
    assert st1.result is None

    doc = _make_document_response("job-002")
    save_result("job-002", doc, data_dir=tmp_path)
    st2 = update_job_status(
        "job-002", status="review_pending", stage="done", progress=1.0, data_dir=tmp_path
    )

    assert st2.status == "review_pending"
    assert st2.stage == "done"
    assert st2.progress == 1.0
    assert st2.result == doc
    assert load_result("job-002", data_dir=tmp_path) == doc


def test_storage_uses_data_dir_from_settings_when_omitted_inv11(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """INV-11: storage obtém data_dir via get_settings().data_dir e nunca grava segredos."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "custom_data"))
    secret_val = "sk-or-v1-supersecret-should-never-hit-disk"
    monkeypatch.setenv("OPENROUTER_API_KEY", secret_val)
    get_settings.cache_clear()

    created = create_job(b"img-bytes", "generic_profile_v1", job_id="job-settings")
    assert get_settings().data_dir == tmp_path / "custom_data"
    assert (tmp_path / "custom_data" / "jobs" / "job-settings" / "status.json").is_file()
    assert get_job_status(created.job_id).job_id == "job-settings"

    for artifact in (tmp_path / "custom_data" / "jobs" / "job-settings").rglob("*"):
        if artifact.is_file() and artifact.suffix in {".json", ".jsonl"}:
            assert secret_val not in artifact.read_text(encoding="utf-8")


def test_corrections_jsonl_is_strictly_append_only(tmp_path: Path) -> None:
    create_job(b"img", "generic_profile_v1", job_id="job-append", data_dir=tmp_path)
    corrections_file = tmp_path / "jobs" / "job-append" / "corrections.jsonl"

    assert list_corrections("job-append", data_dir=tmp_path) == []

    e1 = CorrectionLogEntry(
        timestamp="2026-11-26T16:00:00Z",
        job_id="job-append",
        cell_id="b1-r1-COL_A",
        raw_value="007",
        previous_value=7,
        new_value=8,
        action="edit",
        confidence_before=0.65,
        alerts_before=["regra_teste"],
    )
    append_correction("job-append", e1, data_dir=tmp_path)
    prefix1 = corrections_file.read_bytes()

    e2 = CorrectionLogEntry(
        timestamp="2026-11-26T16:01:00Z",
        job_id="job-append",
        cell_id="b1-r1-COL_B",
        raw_value="raw_orig_b",
        previous_value="12",
        new_value="12",
        action="confirm",
        confidence_before=0.95,
        alerts_before=[],
    )
    append_correction("job-append", e2, data_dir=tmp_path)
    prefix2 = corrections_file.read_bytes()
    assert prefix2.startswith(prefix1)
    assert len(prefix2) > len(prefix1)

    e3 = CorrectionLogEntry(
        timestamp="2026-11-26T16:02:00Z",
        job_id="job-append",
        cell_id="b1-meta-DATA",
        raw_value="15/11/26",
        previous_value="15/11/26",
        new_value="16/11/26",
        action="edit",
        confidence_before=0.70,
        alerts_before=["meta_check"],
    )
    append_correction("job-append", e3, data_dir=tmp_path)
    prefix3 = corrections_file.read_bytes()
    assert prefix3.startswith(prefix2)
    assert len(prefix3.decode("utf-8").splitlines()) == 3

    listed = list_corrections("job-append", data_dir=tmp_path)
    assert listed == [e1, e2, e3]


def test_apply_cell_correction_edit_confirm_and_metadata_cell(tmp_path: Path) -> None:
    create_job(b"img", "generic_profile_v1", job_id="job-corr", data_dir=tmp_path)
    save_result("job-corr", _make_document_response("job-corr"), data_dir=tmp_path)
    update_job_status(
        "job-corr", status="review_pending", stage="done", progress=1.0, data_dir=tmp_path
    )

    cell_edited, entry1 = apply_cell_correction(
        "job-corr",
        "b1-r1-COL_A",
        CellCorrection(action="edit", value=9, note="contagem real"),
        timestamp="2026-11-26T16:10:00Z",
        data_dir=tmp_path,
    )
    assert cell_edited.raw_value == "007"
    assert cell_edited.parsed_value == 7
    assert cell_edited.human_value == 9
    assert cell_edited.reviewed is True
    assert cell_edited.needs_review is False
    assert entry1.previous_value == 7
    assert entry1.new_value == 9
    assert entry1.raw_value == "007"
    assert entry1.alerts_before == ["regra_teste"]

    # Confirming metadata cell preserves human_value (None) and sets reviewed=True
    meta_confirmed, entry2 = apply_cell_correction(
        "job-corr",
        "b1-meta-DATA",
        CellCorrection(action="confirm"),
        timestamp="2026-11-26T16:11:00Z",
        data_dir=tmp_path,
    )
    assert meta_confirmed.raw_value == "15/11/26"
    assert meta_confirmed.parsed_value == "15/11/26"
    assert meta_confirmed.human_value is None
    assert meta_confirmed.reviewed is True
    assert meta_confirmed.needs_review is False
    assert entry2.previous_value == "15/11/26"
    assert entry2.new_value == "15/11/26"

    # Second edit on COL_A records previous_value from previous human_value (9),
    # and falsy edit value 0 must still be accepted cleanly.
    cell_edited_again, entry3 = apply_cell_correction(
        "job-corr",
        "b1-r1-COL_A",
        CellCorrection(action="edit", value=0),
        timestamp="2026-11-26T16:12:00Z",
        data_dir=tmp_path,
    )
    assert cell_edited_again.human_value == 0
    assert entry3.previous_value == 9
    assert entry3.new_value == 0
    assert len(list_corrections("job-corr", data_dir=tmp_path)) == 3


def test_create_job_generates_valid_job_id_when_omitted(tmp_path: Path) -> None:
    created = create_job(b"img", "generic_profile_v1", data_dir=tmp_path)

    assert created.job_id
    assert created.status == "queued"
    assert get_job_status(created.job_id, data_dir=tmp_path).job_id == created.job_id


def test_apply_cell_correction_preserves_none_raw_value_with_falsy_parsed_zero(
    tmp_path: Path,
) -> None:
    create_job(b"img", "generic_profile_v1", job_id="job-zero", data_dir=tmp_path)
    doc = _make_document_response("job-zero")
    empty_cell = _make_cell(
        "b1-r1-COL_EMPTY",
        "COL_EMPTY",
        raw_value=None,
        parsed_value=0,
        confidence=1.0,
        needs_review=False,
        alerts=[],
    )
    doc.blocks[0].rows[0].cells["COL_EMPTY"] = empty_cell
    save_result("job-zero", doc, data_dir=tmp_path)
    update_job_status("job-zero", status="review_pending", data_dir=tmp_path)

    updated, entry = apply_cell_correction(
        "job-zero",
        "b1-r1-COL_EMPTY",
        CellCorrection(action="edit", value=3),
        timestamp="2026-11-26T16:15:00Z",
        data_dir=tmp_path,
    )
    assert updated.raw_value is None
    assert updated.parsed_value == 0
    assert updated.human_value == 3
    assert entry.raw_value is None
    assert entry.previous_value == 0
    assert entry.new_value == 3


def test_apply_cell_correction_preserves_raw_value_and_parsed_value_property(
    tmp_path: Path,
) -> None:
    """Propriedade INV-01: raw_value e parsed_value de TODAS as células ficam imutáveis."""
    create_job(b"img", "generic_profile_v1", job_id="job-inv01", data_dir=tmp_path)
    doc = _make_document_response("job-inv01")
    save_result("job-inv01", doc, data_dir=tmp_path)
    update_job_status(
        "job-inv01", status="review_pending", stage="done", progress=1.0, data_dir=tmp_path
    )

    def _snapshot(document: DocumentResponse) -> dict[str, tuple[Optional[str], object]]:
        snap: dict[str, tuple[Optional[str], object]] = {}
        for block in document.blocks:
            for cell in block.metadata_cells.values():
                snap[cell.cell_id] = (copy.deepcopy(cell.raw_value), copy.deepcopy(cell.parsed_value))
            for row in block.rows:
                for cell in row.cells.values():
                    snap[cell.cell_id] = (
                        copy.deepcopy(cell.raw_value),
                        copy.deepcopy(cell.parsed_value),
                    )
        return snap

    before_snap = _snapshot(load_result("job-inv01", data_dir=tmp_path))

    apply_cell_correction(
        "job-inv01",
        "b1-r1-COL_A",
        CellCorrection(action="edit", value=99),
        data_dir=tmp_path,
    )
    apply_cell_correction(
        "job-inv01",
        "b1-r1-COL_B",
        CellCorrection(action="confirm"),
        data_dir=tmp_path,
    )
    apply_cell_correction(
        "job-inv01",
        "b1-meta-DATA",
        CellCorrection(action="edit", value="01/12/26"),
        data_dir=tmp_path,
    )

    after_snap = _snapshot(load_result("job-inv01", data_dir=tmp_path))
    assert after_snap == before_snap


def test_apply_cell_correction_errors_for_state_and_missing_cell(tmp_path: Path) -> None:
    create_job(b"img", "generic_profile_v1", job_id="job-err", data_dir=tmp_path)

    # Queued / without result.json -> job_not_ready
    with pytest.raises(JobStateError) as exc_not_ready:
        apply_cell_correction(
            "job-err", "b1-r1-COL_A", CellCorrection(action="confirm"), data_dir=tmp_path
        )
    assert exc_not_ready.value.code == "job_not_ready"

    save_result("job-err", _make_document_response("job-err"), data_dir=tmp_path)
    update_job_status("job-err", status="review_pending", data_dir=tmp_path)

    # edit without value -> ValueError
    with pytest.raises(ValueError):
        apply_cell_correction(
            "job-err", "b1-r1-COL_A", CellCorrection(action="edit", value=None), data_dir=tmp_path
        )

    # unknown cell_id -> CellNotFoundError
    with pytest.raises(CellNotFoundError):
        apply_cell_correction(
            "job-err", "b99-r99-NOPE", CellCorrection(action="confirm"), data_dir=tmp_path
        )

    # approved -> job_locked
    update_job_status("job-err", status="approved", data_dir=tmp_path)
    with pytest.raises(JobStateError) as exc_locked:
        apply_cell_correction(
            "job-err", "b1-r1-COL_A", CellCorrection(action="confirm"), data_dir=tmp_path
        )
    assert exc_locked.value.code == "job_locked"


def test_missing_job_raises_job_not_found(tmp_path: Path) -> None:
    with pytest.raises(JobNotFoundError):
        get_job_status("missing-job", data_dir=tmp_path)
    with pytest.raises(JobNotFoundError):
        get_input_image_path("missing-job", data_dir=tmp_path)
    with pytest.raises(JobNotFoundError):
        load_result("missing-job", data_dir=tmp_path)


@pytest.mark.parametrize(
    "malicious_id",
    ["../etc", "../../passwd", "foo/bar", "foo\\bar", "..", "", "bad id", "a.b"],
)
def test_rejects_malicious_job_id_path_traversal(malicious_id: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        create_job(b"img", "generic_profile_v1", job_id=malicious_id, data_dir=tmp_path)
    with pytest.raises(ValueError):
        get_job_status(malicious_id, data_dir=tmp_path)
    with pytest.raises(ValueError):
        get_input_image_path(malicious_id, data_dir=tmp_path)
    with pytest.raises(ValueError):
        list_corrections(malicious_id, data_dir=tmp_path)


def test_create_job_persists_force_rotation_and_save_normalized_image(tmp_path: Path) -> None:
    create_job(
        b"raw-png-bytes",
        "generic_profile_v1",
        filename="ficha.png",
        job_id="job-norm-01",
        data_dir=tmp_path,
        force_rotation=90,
    )
    assert get_job_force_rotation("job-norm-01", data_dir=tmp_path) == 90

    create_job(
        b"raw-jpg-bytes",
        "generic_profile_v1",
        filename="ficha.jpg",
        job_id="job-norm-00",
        data_dir=tmp_path,
    )
    assert get_job_force_rotation("job-norm-00", data_dir=tmp_path) == 0

    normalized_jpeg = b"\xff\xd8\xff\xe0normalized-jpeg"
    saved_path = save_normalized_image("job-norm-01", normalized_jpeg, data_dir=tmp_path)
    assert saved_path == tmp_path / "jobs" / "job-norm-01" / "input.jpg"
    assert saved_path.read_bytes() == normalized_jpeg


def test_append_and_list_review_metrics_append_only_and_isolated(tmp_path: Path) -> None:
    create_job(b"img", "generic_profile_v1", job_id="job-metrics-01", data_dir=tmp_path)
    assert list_review_metrics("job-metrics-01", data_dir=tmp_path) == []

    metrics_1 = ReviewMetrics(
        review_started_at="2026-12-02T12:00:00Z",
        review_finished_at="2026-12-02T12:01:30Z",
        duration_ms=90000,
        cells_flagged=4,
        cells_confirmed=3,
        cells_edited=1,
        keyboard_actions=5,
        mouse_actions=1,
        keyboard_vs_mouse_ratio=0.8333,
    )
    entry_1 = append_review_metrics(
        "job-metrics-01",
        metrics_1,
        reviewer="Mestrando",
        timestamp="2026-12-02T12:01:30Z",
        data_dir=tmp_path,
    )
    metrics_path = tmp_path / "jobs" / "job-metrics-01" / "review_metrics.jsonl"
    assert metrics_path.is_file()
    prefix_bytes = metrics_path.read_bytes()

    metrics_2 = ReviewMetrics(
        review_started_at="2026-12-02T12:02:00Z",
        review_finished_at="2026-12-02T12:02:10Z",
        duration_ms=10000,
        cells_flagged=0,
        cells_confirmed=0,
        cells_edited=0,
        keyboard_actions=0,
        mouse_actions=0,
        keyboard_vs_mouse_ratio=None,
    )
    entry_2 = append_review_metrics(
        "job-metrics-01",
        metrics_2,
        timestamp="2026-12-02T12:02:10Z",
        data_dir=tmp_path,
    )

    full_bytes = metrics_path.read_bytes()
    assert full_bytes.startswith(prefix_bytes)
    assert len(full_bytes) > len(prefix_bytes)

    loaded = list_review_metrics("job-metrics-01", data_dir=tmp_path)
    assert loaded == [entry_1, entry_2]
    assert loaded[0].reviewer == "Mestrando"
    assert loaded[0].keyboard_vs_mouse_ratio == pytest.approx(0.8333)
    assert list_corrections("job-metrics-01", data_dir=tmp_path) == []

    # Proteção contra path traversal / job ausente
    with pytest.raises(ValueError):
        append_review_metrics("../etc", metrics_1, data_dir=tmp_path)
    with pytest.raises(ValueError):
        list_review_metrics("../etc", data_dir=tmp_path)
    with pytest.raises(JobNotFoundError):
        list_review_metrics("job-inexistente", data_dir=tmp_path)


