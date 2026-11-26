import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from app.config import get_settings
from app.schemas import Alert, DocumentResponse, Stage
from app.services import profile_loader, storage
from app.services.orchestrator import (
    STAGE_PROGRESS,
    build_stub_document_response,
    compute_needs_review,
    run_pipeline_job,
)

VALID_ALERT_SOURCES = frozenset({"vision", "extractor", "regex", "rule", "jev", "human"})


def _make_jpeg_bytes(size: tuple[int, int] = (320, 240)) -> bytes:
    from io import BytesIO

    buf = BytesIO()
    Image.new("RGB", size, color=(245, 245, 245)).save(buf, format="JPEG")
    return buf.getvalue()


def test_stage_progress_mapping() -> None:
    assert STAGE_PROGRESS == {
        "vision": 0.25,
        "extraction": 0.50,
        "symbolic": 0.75,
        "decision": 0.90,
        "done": 1.0,
    }


@pytest.mark.parametrize(
    ("confidence", "alerts", "required", "parsed_value", "threshold", "extractor_failed", "expected"),
    [
        (0.95, [], False, 5, 0.85, False, False),
        (1.0, [], False, 0, 0.85, False, False),
        (0.849, [], False, 5, 0.85, False, True),
        (
            0.99,
            [Alert(rule_id="r1", severity="warning", source="rule", message="warn")],
            False,
            5,
            0.85,
            False,
            True,
        ),
        (
            0.99,
            [Alert(rule_id="r2", severity="error", source="regex", message="err")],
            False,
            5,
            0.85,
            False,
            True,
        ),
        (0.99, [], True, None, 0.85, False, True),
        (0.99, [], False, None, 0.85, False, False),
        (0.99, [], False, 5, 0.85, True, True),
    ],
)
def test_compute_needs_review_rule(
    confidence: float,
    alerts: list[Alert],
    required: bool,
    parsed_value: Any,
    threshold: float,
    extractor_failed: bool,
    expected: bool,
) -> None:
    assert (
        compute_needs_review(
            cell_confidence=confidence,
            alerts=alerts,
            required=required,
            parsed_value=parsed_value,
            threshold=threshold,
            extractor_failed=extractor_failed,
        )
        is expected
    )


def test_build_stub_document_response_uses_profile_fixtures_and_provenance() -> None:
    profile, expected_sha = profile_loader.get_profile_with_hash("zootecnia_controle_semanal_v1")
    settings = get_settings()

    doc = build_stub_document_response(
        job_id="job-stub-001",
        profile_id="zootecnia_controle_semanal_v1",
        image_size=(800, 600),
    )

    assert isinstance(doc, DocumentResponse)
    assert doc.job_id == "job-stub-001"
    assert doc.profile_id == "zootecnia_controle_semanal_v1"
    assert doc.document_title == profile["document_title"]
    assert doc.export_mode == profile["export_mode"]
    assert len(doc.blocks) >= 2

    expected_cols = [c["canonical_name"] for c in profile["columns"]]
    expected_meta_fields = [
        m["field"] for m in profile.get("layout", {}).get("peripheral_metadata", [])
    ]

    all_cells = []
    for block in doc.blocks:
        assert set(block.metadata.keys()) == set(expected_meta_fields)
        assert set(block.metadata_cells.keys()) == set(expected_meta_fields)
        for field, mcell in block.metadata_cells.items():
            assert mcell.cell_id == f"b{block.block_index}-meta-{field}"
            x1, y1, x2, y2 = mcell.crop_coordinates
            assert 0 <= x1 < x2 <= 800
            assert 0 <= y1 < y2 <= 600
            all_cells.append(mcell)

        assert block.rows
        for row in block.rows:
            assert list(row.cells.keys()) == expected_cols
            for col_name, cell in row.cells.items():
                assert cell.cell_id == f"b{block.block_index}-r{row.row_index}-{col_name}"
                x1, y1, x2, y2 = cell.crop_coordinates
                assert 0 <= x1 < x2 <= 800
                assert 0 <= y1 < y2 <= 600
                for alert in cell.alerts:
                    assert alert.source in VALID_ALERT_SOURCES
                all_cells.append(cell)
            for alert in row.alerts:
                assert alert.source in VALID_ALERT_SOURCES

    for alert in doc.document_alerts:
        assert alert.source in VALID_ALERT_SOURCES

    # Valores da fixture VLM tally_batch_ok e Jev row_warning_low_conf
    b1_r1_ovos = doc.blocks[0].rows[0].cells["OVOS_INT"]
    assert b1_r1_ovos.raw_value == "7"
    assert b1_r1_ovos.parsed_value == 7
    assert b1_r1_ovos.subgroups_detected == 2
    assert b1_r1_ovos.extractor_used == "vlm_tally"

    b2_r5_ovos = doc.blocks[1].rows[4].cells["OVOS_INT"]
    assert b2_r5_ovos.raw_value == "9"
    assert b2_r5_ovos.parsed_value == 9
    assert b2_r5_ovos.subgroups_detected == 3
    assert b2_r5_ovos.confidence == pytest.approx(0.62)
    assert b2_r5_ovos.needs_review is True

    # Proveniência (INV-09)
    assert doc.provenance.pipeline_version == settings.version
    assert doc.provenance.profile_id == "zootecnia_controle_semanal_v1"
    assert doc.provenance.profile_sha256 == expected_sha
    assert doc.provenance.vlm_model == settings.CLOUDFLARE_VLM_MODEL
    assert doc.provenance.jev_model == settings.JEV_MODEL_ID
    assert doc.provenance.ocr_models_sha256 == {}
    assert doc.provenance.seed == settings.VLM_SEED
    assert doc.provenance.temperature == pytest.approx(float(settings.VLM_TEMPERATURE))
    assert doc.provenance.mock_mode is settings.mock_mode

    # Estatísticas coerentes
    assert doc.stats.total_cells == len(all_cells)
    assert (
        doc.stats.total_cells
        == doc.stats.empty_cells + doc.stats.ocr_cells + doc.stats.vlm_cells
    )
    assert doc.stats.tables_detected == len(doc.blocks)
    assert doc.stats.flagged_cells == sum(1 for c in all_cells if c.needs_review)


def test_build_stub_document_response_is_schema_driven_for_custom_profile(
    tmp_path: Path,
) -> None:
    """Propriedade INV-04: orchestrator não hardcoda colunas nem metadados de domínio."""
    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir(parents=True, exist_ok=True)
    custom_profile = {
        "profile_id": "ensaio_custom_v1",
        "schema_version": "1.0",
        "domain": "Agronomia",
        "document_title": "Planilha de Parcelas",
        "layout": {
            "multi_block": False,
            "row_mode": "fixed",
            "expected_rows_per_block": 3,
            "block_anchor_header": "PARCELA",
            "footer_anchors": ["OBS"],
            "peripheral_metadata": [
                {
                    "field": "talhao",
                    "search_zones": ["top_header"],
                    "regex": "\\d+",
                    "propagate_to_rows": True,
                }
            ],
        },
        "columns": [
            {
                "canonical_name": "PARCELA",
                "aliases": ["PARCELA"],
                "data_type": "integer",
                "extractor": "ppocr_onnx",
                "required": True,
            },
            {
                "canonical_name": "PESO_KG",
                "aliases": ["PESO"],
                "data_type": "decimal",
                "extractor": "ppocr_onnx",
                "required": False,
            },
            {
                "canonical_name": "CONTAGEM",
                "aliases": ["CONT"],
                "data_type": "tally_square_sum",
                "extractor": "vlm_tally",
                "empty_default": 0,
            },
        ],
        "confidence_threshold": 0.85,
        "export_mode": "tabular_tidy",
    }
    (profiles_dir / "ensaio_custom_v1.json").write_text(
        json.dumps(custom_profile), encoding="utf-8"
    )

    doc = build_stub_document_response(
        job_id="job-custom-1",
        profile_id="ensaio_custom_v1",
        image_size=(64, 48),
        profiles_dir=profiles_dir,
    )

    assert len(doc.blocks) == 1
    block = doc.blocks[0]
    assert len(block.rows) == 3
    assert set(block.metadata.keys()) == {"talhao"}
    assert set(block.metadata_cells.keys()) == {"talhao"}
    assert block.metadata_cells["talhao"].cell_id == "b1-meta-talhao"

    for row in block.rows:
        assert list(row.cells.keys()) == ["PARCELA", "PESO_KG", "CONTAGEM"]
        for cell in row.cells.values():
            x1, y1, x2, y2 = cell.crop_coordinates
            assert 0 <= x1 < x2 <= 64
            assert 0 <= y1 < y2 <= 48


def test_run_pipeline_job_transitions_stages_and_persists_result(tmp_path: Path) -> None:
    img_bytes = _make_jpeg_bytes((400, 300))
    created = storage.create_job(
        img_bytes,
        profile_id="zootecnia_controle_semanal_v1",
        filename="ficha.jpg",
        job_id="job-pipe-001",
        data_dir=tmp_path,
    )
    assert storage.get_job_profile_id(created.job_id, data_dir=tmp_path) == (
        "zootecnia_controle_semanal_v1"
    )
    assert storage.get_job_status(created.job_id, data_dir=tmp_path).status == "queued"

    observed_stages: list[tuple[Stage, float, str]] = []

    def _hook(stage: Stage, progress: float) -> None:
        current = storage.get_job_status(created.job_id, data_dir=tmp_path)
        observed_stages.append((stage, progress, current.status))

    doc = run_pipeline_job(created.job_id, data_dir=tmp_path, stage_hook=_hook)

    assert observed_stages == [
        ("vision", 0.25, "processing"),
        ("extraction", 0.50, "processing"),
        ("symbolic", 0.75, "processing"),
        ("decision", 0.90, "processing"),
    ]

    final_status = storage.get_job_status(created.job_id, data_dir=tmp_path)
    assert final_status.status == "review_pending"
    assert final_status.stage == "done"
    assert final_status.progress == pytest.approx(1.0)
    assert final_status.error is None
    assert final_status.result is not None
    assert final_status.result.model_dump() == doc.model_dump()


def test_run_pipeline_job_marks_failed_on_error(tmp_path: Path) -> None:
    created = storage.create_job(
        b"not-a-valid-image",
        profile_id="zootecnia_controle_semanal_v1",
        filename="broken.jpg",
        job_id="job-fail-001",
        data_dir=tmp_path,
    )

    with pytest.raises(Exception):
        run_pipeline_job(created.job_id, data_dir=tmp_path)

    status = storage.get_job_status(created.job_id, data_dir=tmp_path)
    assert status.status == "failed"
    assert status.error
