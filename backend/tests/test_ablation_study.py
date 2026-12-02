"""Testes TDD para estudo de ablation científico e auditoria de Provenance (T8.4)."""

from __future__ import annotations

import ast
import csv
import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from app.schemas import (
    Alert,
    BlockResult,
    CellResult,
    DocumentResponse,
    ProcessingStats,
    Provenance,
    RowResult,
)
from tests.ablation_study import (
    CANONICAL_ABLATION_VARIANTS,
    audit_variant_provenance,
    derive_ablation_variant,
    evaluate_ablation_variants,
    format_ablation_csv,
    format_ablation_markdown,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
PROTOCOL_DOC = REPO_ROOT / "docs" / "avaliacao" / "protocolo_ablation.md"
ABLATION_MODULE = BACKEND_DIR / "tests" / "ablation_study.py"


def _make_cell(
    cell_id: str,
    column: str,
    raw_value: str | None,
    parsed_value: float | str | None,
    *,
    extractor: str = "ppocr_onnx",
    confidence: float = 0.95,
    extractor_confidence: float | None = 0.95,
    needs_review: bool = False,
    alerts: list[Alert] | None = None,
) -> CellResult:
    return CellResult(
        cell_id=cell_id,
        column=column,
        raw_value=raw_value,
        parsed_value=parsed_value,
        human_value=None,
        extractor_used=extractor,  # type: ignore[arg-type]
        confidence=confidence,
        extractor_confidence=extractor_confidence,
        needs_review=needs_review,
        reviewed=False,
        alerts=alerts or [],
        crop_coordinates=(0, 0, 50, 25),
    )


def _make_provenance(
    *,
    profile_id: str = "ensaio_ablation_v1",
    profile_sha256: str = "a" * 64,
    vlm_model: str = "@cf/google/gemma-4-26b-a4b-it",
    jev_model: str = "typesafe/jev-1.14",
    seed: int = 42,
    temperature: float = 0.0,
    mock_mode: bool = True,
) -> Provenance:
    return Provenance(
        pipeline_version="0.9.0",
        profile_id=profile_id,
        profile_sha256=profile_sha256,
        vlm_model=vlm_model,
        jev_model=jev_model,
        ocr_models_sha256={"det": "1" * 64, "cls": "2" * 64, "rec": "3" * 64},
        seed=seed,
        temperature=temperature,
        mock_mode=mock_mode,
    )


def _build_gt_and_full_doc(
    job_id: str = "ablation_001",
    *,
    provenance: Provenance | None = None,
    include_none_extractor_conf: bool = False,
) -> tuple[DocumentResponse, DocumentResponse]:
    prov = provenance or _make_provenance()

    gt_doc = DocumentResponse(
        job_id=job_id,
        profile_id=prov.profile_id,
        document_title="Ficha Sintética Ablation",
        export_mode="layout_papel",
        blocks=[
            BlockResult(
                block_index=1,
                metadata={"lote": "10"},
                metadata_cells={
                    "lote": _make_cell(
                        "b1-meta-lote", "lote", "10", "10", confidence=1.0, extractor_confidence=1.0
                    )
                },
                bbox=(0, 0, 300, 200),
                rows=[
                    RowResult(
                        row_index=1,
                        cells={
                            "ID": _make_cell("b1-r1-ID", "ID", "1", 1, confidence=1.0, extractor_confidence=1.0),
                            "QTD": _make_cell(
                                "b1-r1-QTD",
                                "QTD",
                                "8",
                                8,
                                extractor="vlm_tally",
                                confidence=1.0,
                                extractor_confidence=1.0,
                            ),
                        },
                    ),
                    RowResult(
                        row_index=2,
                        cells={
                            "ID": _make_cell("b1-r2-ID", "ID", "2", 2, confidence=1.0, extractor_confidence=1.0),
                            "QTD": _make_cell(
                                "b1-r2-QTD",
                                "QTD",
                                "5",
                                5,
                                extractor="vlm_tally",
                                confidence=1.0,
                                extractor_confidence=1.0,
                            ),
                        },
                    ),
                    RowResult(
                        row_index=3,
                        cells={
                            "ID": _make_cell("b1-r3-ID", "ID", "3", 3, confidence=1.0, extractor_confidence=1.0),
                            "QTD": _make_cell(
                                "b1-r3-QTD",
                                "QTD",
                                "0",
                                0,
                                extractor="empty_default",
                                confidence=1.0,
                                extractor_confidence=1.0,
                            ),
                        },
                    ),
                ],
            )
        ],
        stats=ProcessingStats(
            total_cells=7,
            empty_cells=1,
            ocr_cells=4,
            vlm_cells=2,
            vlm_calls=0,
            jev_calls=0,
            flagged_cells=0,
            rotation_applied=0,
            tables_detected=1,
            timings_ms={},
        ),
        provenance=prov,
    )

    # Row 1: VLM errado ("12" vs GT "8"), extrator superconfiante (0.91 >= 0.85),
    # capturado SOMENTE porque a camada simbólica disparou alerta `rule`, acionando Jev (0.20).
    # Row 2: VLM errado ("6" vs GT "5"), extrator já com baixa confiança (0.70 < 0.85),
    # Jev recalibrou para 0.30 (sem alerta simbólico).
    # Row 3: Limpa (empty_default + OCR certo).
    rule_alert = Alert(
        rule_id="soma_acima_limite",
        severity="warning",
        source="rule",
        message="Soma excede limite configurado.",
    )
    jev_alert = Alert(
        rule_id="jev_low_confidence",
        severity="warning",
        source="jev",
        message="Probabilidade calibrada abaixo do limiar.",
    )
    full_doc = DocumentResponse(
        job_id=job_id,
        profile_id=prov.profile_id,
        document_title="Ficha Sintética Ablation",
        export_mode="layout_papel",
        blocks=[
            BlockResult(
                block_index=1,
                metadata={"lote": "10"},
                metadata_cells={
                    "lote": _make_cell(
                        "b1-meta-lote",
                        "lote",
                        "10",
                        "10",
                        confidence=0.96,
                        extractor_confidence=None if include_none_extractor_conf else 0.96,
                    )
                },
                bbox=(0, 0, 300, 200),
                rows=[
                    RowResult(
                        row_index=1,
                        cells={
                            "ID": _make_cell("b1-r1-ID", "ID", "1", 1, confidence=0.97, extractor_confidence=0.97),
                            "QTD": _make_cell(
                                "b1-r1-QTD",
                                "QTD",
                                "12",
                                12,
                                extractor="vlm_tally",
                                confidence=0.20,
                                extractor_confidence=0.91,
                                needs_review=True,
                                alerts=[rule_alert, jev_alert],
                            ),
                        },
                        alerts=[rule_alert],
                    ),
                    RowResult(
                        row_index=2,
                        cells={
                            "ID": _make_cell("b1-r2-ID", "ID", "2", 2, confidence=0.98, extractor_confidence=0.98),
                            "QTD": _make_cell(
                                "b1-r2-QTD",
                                "QTD",
                                "6",
                                6,
                                extractor="vlm_tally",
                                confidence=0.30,
                                extractor_confidence=0.70,
                                needs_review=True,
                                alerts=[jev_alert],
                            ),
                        },
                    ),
                    RowResult(
                        row_index=3,
                        cells={
                            "ID": _make_cell("b1-r3-ID", "ID", "3", 3, confidence=0.99, extractor_confidence=0.99),
                            "QTD": _make_cell(
                                "b1-r3-QTD",
                                "QTD",
                                "0",
                                0,
                                extractor="empty_default",
                                confidence=1.0,
                                extractor_confidence=1.0,
                            ),
                        },
                    ),
                ],
            )
        ],
        stats=ProcessingStats(
            total_cells=7,
            empty_cells=1,
            ocr_cells=4,
            vlm_cells=2,
            vlm_calls=1,
            jev_calls=2,
            flagged_cells=2,
            rotation_applied=0,
            tables_detected=1,
            timings_ms={"vision": 120, "extraction": 240, "symbolic": 8, "decision": 410},
        ),
        provenance=prov,
    )
    return gt_doc, full_doc


def _snapshot_raw_values(doc: DocumentResponse) -> dict[str, str | None]:
    snap: dict[str, str | None] = {}
    for block in doc.blocks:
        for cell in block.metadata_cells.values():
            snap[cell.cell_id] = cell.raw_value
        for row in block.rows:
            for cell in row.cells.values():
                snap[cell.cell_id] = cell.raw_value
    return snap


def test_derive_no_jev_reverts_confidence_preserves_raw_value_and_handles_none_extractor_conf() -> None:
    _, full_doc = _build_gt_and_full_doc(include_none_extractor_conf=True)
    raw_before = _snapshot_raw_values(full_doc)

    no_jev_doc = derive_ablation_variant(full_doc, "no_jev", confidence_threshold=0.85)

    # INV-01 / INV-02: original intacto e raw_value imutável
    assert _snapshot_raw_values(full_doc) == raw_before
    assert _snapshot_raw_values(no_jev_doc) == raw_before
    assert full_doc.stats.jev_calls == 2
    assert full_doc.provenance.jev_model == "typesafe/jev-1.14"

    # Sem Jev: confiança volta ao extrator, alertas source=='jev' removidos, jev_calls=0
    row1_qtd = no_jev_doc.blocks[0].rows[0].cells["QTD"]
    row2_qtd = no_jev_doc.blocks[0].rows[1].cells["QTD"]
    meta_lote = no_jev_doc.blocks[0].metadata_cells["lote"]

    assert row1_qtd.confidence == pytest.approx(0.91)
    assert row1_qtd.needs_review is True  # alerta simbólico `rule` mantido!
    assert [a.source for a in row1_qtd.alerts] == ["rule"]

    assert row2_qtd.confidence == pytest.approx(0.70)
    assert row2_qtd.needs_review is True  # abaixo de 0.85
    assert row2_qtd.alerts == []

    # Célula com extractor_confidence=None não quebra e preserva confidence atual
    assert meta_lote.confidence == pytest.approx(0.96)
    assert meta_lote.needs_review is False

    assert no_jev_doc.stats.jev_calls == 0
    assert no_jev_doc.stats.flagged_cells == 2
    assert "decision" not in no_jev_doc.stats.timings_ms
    assert no_jev_doc.provenance.jev_model == "disabled"


def test_derive_no_symbolic_removes_regex_rule_alerts_and_updates_jev_calls_accurately() -> None:
    _, full_doc = _build_gt_and_full_doc()
    raw_before = _snapshot_raw_values(full_doc)

    no_sym_doc = derive_ablation_variant(full_doc, "no_symbolic", confidence_threshold=0.85)

    assert _snapshot_raw_values(no_sym_doc) == raw_before
    assert _snapshot_raw_values(full_doc) == raw_before

    # Row 1: tinha alerta `rule` e extrator superconfiante (0.91 >= 0.85).
    # Sem camada simbólica, não entra no Jev e o erro escapa (needs_review=False).
    row1 = no_sym_doc.blocks[0].rows[0]
    assert row1.alerts == []
    assert row1.cells["QTD"].alerts == []
    assert row1.cells["QTD"].confidence == pytest.approx(0.91)
    assert row1.cells["QTD"].needs_review is False

    # Row 2: extrator tinha 0.70 (< 0.85), então continua elegível ao Jev (0.30).
    row2 = no_sym_doc.blocks[0].rows[1]
    assert row2.cells["QTD"].confidence == pytest.approx(0.30)
    assert row2.cells["QTD"].needs_review is True

    assert no_sym_doc.stats.jev_calls == 1
    assert no_sym_doc.stats.flagged_cells == 1
    assert "symbolic" not in no_sym_doc.stats.timings_ms


def test_evaluate_ablation_variants_computes_metrics_deltas_and_manifest_sha256() -> None:
    gt_doc, full_doc = _build_gt_and_full_doc("doc_01")
    no_sym_doc = derive_ablation_variant(full_doc, "no_symbolic", confidence_threshold=0.85)
    no_jev_doc = derive_ablation_variant(full_doc, "no_jev", confidence_threshold=0.85)

    # Variante (c) vlm_all simulando mais chamadas VLM, maior latência e menos OCR local
    vlm_all_doc = full_doc.model_copy(deep=True)
    vlm_all_doc.stats.ocr_cells = 0
    vlm_all_doc.stats.vlm_cells = 6
    vlm_all_doc.stats.vlm_calls = 4
    vlm_all_doc.stats.timings_ms["extraction"] = 1400

    report = evaluate_ablation_variants(
        {"doc_01": gt_doc},
        {
            "full": {"doc_01": full_doc},
            "no_symbolic": {"doc_01": no_sym_doc},
            "no_jev": {"doc_01": no_jev_doc},
            "vlm_all": {"doc_01": vlm_all_doc},
        },
        baseline_variant="full",
        derivation_modes={"no_symbolic": "derived_from_full", "no_jev": "derived_from_full"},
    )

    assert report.baseline_variant == "full"
    assert len(report.ablation_manifest_sha256) == 64
    assert report.provenance_consistent is True
    assert "cnn_light" in report.optional_variants_skipped
    assert "full" in CANONICAL_ABLATION_VARIANTS

    by_id = {item.variant_id: item for item in report.variants}
    assert set(by_id) == {"full", "no_symbolic", "no_jev", "vlm_all"}

    # Full captura 2/2 erros (missed_errors=0); sem simbólica perde 1 erro (missed_errors=1)
    assert by_id["full"].missed_errors == 0
    assert by_id["full"].error_capture_rate == pytest.approx(1.0)
    assert by_id["no_symbolic"].missed_errors == 1
    assert by_id["no_symbolic"].error_capture_rate == pytest.approx(0.5)
    assert by_id["no_symbolic"].delta_vs_baseline is not None
    assert by_id["no_symbolic"].delta_vs_baseline.delta_missed_errors == 1

    # Sem Jev piora Brier (extrator superconfiante 0.91 no erro vs 0.20 calibrado pelo Jev)
    assert by_id["no_jev"].brier_score > by_id["full"].brier_score
    assert by_id["no_jev"].delta_vs_baseline is not None
    assert by_id["no_jev"].delta_vs_baseline.delta_brier > 0.0
    assert by_id["no_jev"].mean_jev_calls_per_doc == 0.0

    # VLM-all consome mais Neurons/ficha e tem sinalização LGPD explícita
    assert by_id["vlm_all"].estimated_neurons_per_doc > by_id["full"].estimated_neurons_per_doc
    assert "alto" in by_id["vlm_all"].lgpd_exposure.lower() or "elevad" in by_id["vlm_all"].lgpd_exposure.lower()

    md = format_ablation_markdown(report)
    assert "Estudo de *Ablation*" in md or "Ablation" in md
    assert "`full`" in md and "`no_symbolic`" in md and "`no_jev`" in md and "`vlm_all`" in md
    assert report.ablation_manifest_sha256[:12] in md

    csv_text = format_ablation_csv(report)
    rows = list(csv.DictReader(io.StringIO(csv_text), delimiter=";"))
    assert [r["variant_id"] for r in rows] == ["full", "no_symbolic", "no_jev", "vlm_all"]
    assert rows[0]["profile_sha256"] == "a" * 64


def test_ablation_provenance_audit_flags_inconsistent_seed_profile_mock_and_unequal_coverage() -> None:
    gt_1, full_1 = _build_gt_and_full_doc("doc_01", provenance=_make_provenance(seed=42, mock_mode=True))
    gt_2, full_2 = _build_gt_and_full_doc(
        "doc_02",
        provenance=_make_provenance(seed=99, profile_sha256="b" * 64, mock_mode=False),
    )

    audit = audit_variant_provenance([full_1, full_2], variant_id="full")
    assert audit.consistent is False
    assert any("seed" in w for w in audit.warnings)
    assert any("profile_sha256" in w for w in audit.warnings)
    assert any("mock_mode" in w for w in audit.warnings)

    # Cobertura desigual: vlm_all só tem doc_01 enquanto gt tem doc_01 e doc_02
    vlm_only_1 = full_1.model_copy(deep=True)
    report = evaluate_ablation_variants(
        {"doc_01": gt_1, "doc_02": gt_2},
        {
            "full": {"doc_01": full_1, "doc_02": full_2},
            "vlm_all": {"doc_01": vlm_only_1},
        },
        baseline_variant="full",
    )
    assert report.provenance_consistent is False
    vlm_summary = next(v for v in report.variants if v.variant_id == "vlm_all")
    assert vlm_summary.missing_predictions == ["doc_02"]
    assert any("cobertura" in w.lower() or "ausentes" in w.lower() for w in report.warnings)


def test_ablation_supports_optional_cnn_light_and_custom_variants() -> None:
    gt_doc, full_doc = _build_gt_and_full_doc("doc_01")
    cnn_doc = full_doc.model_copy(deep=True)
    cnn_doc.stats.vlm_calls = 0
    cnn_doc.provenance.vlm_model = "cnn_tally_light_onnx"

    crops_doc = full_doc.model_copy(deep=True)

    report = evaluate_ablation_variants(
        {"doc_01": gt_doc},
        {
            "full": {"doc_01": full_doc},
            "cnn_light": {"doc_01": cnn_doc},
            "full_jev_crops": {"doc_01": crops_doc},
        },
    )
    assert "cnn_light" not in report.optional_variants_skipped
    ids = [v.variant_id for v in report.variants]
    assert ids == ["full", "cnn_light", "full_jev_crops"]


def test_ablation_cli_markdown_csv_json_and_invalid_variant_arg(tmp_path: Path) -> None:
    gt_doc, full_doc = _build_gt_and_full_doc("doc_cli")
    gt_dir = tmp_path / "gt"
    full_dir = tmp_path / "full"
    gt_dir.mkdir()
    full_dir.mkdir()
    (gt_dir / "doc_cli.json").write_text(
        json.dumps(gt_doc.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (full_dir / "doc_cli.json").write_text(
        json.dumps(full_doc.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    out_md = tmp_path / "ablation.md"
    proc_md = subprocess.run(
        [
            sys.executable,
            "-m",
            "tests.ablation_study",
            "--gt",
            str(gt_dir),
            "--variant",
            f"full={full_dir}",
            "--derive-missing",
            "--format",
            "markdown",
            "--out",
            str(out_md),
        ],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_md.returncode == 0, proc_md.stderr
    md_content = out_md.read_text(encoding="utf-8")
    assert "`full`" in md_content and "`no_symbolic`" in md_content and "`no_jev`" in md_content

    proc_json = subprocess.run(
        [
            sys.executable,
            "-m",
            "tests.ablation_study",
            "--gt",
            str(gt_dir),
            "--variant",
            f"full={full_dir}",
            "--derive-missing",
            "--format",
            "json",
        ],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_json.returncode == 0, proc_json.stderr
    payload: dict[str, Any] = json.loads(proc_json.stdout)
    assert [v["variant_id"] for v in payload["variants"]] == ["full", "no_symbolic", "no_jev"]
    assert len(payload["ablation_manifest_sha256"]) == 64

    proc_csv = subprocess.run(
        [
            sys.executable,
            "-m",
            "tests.ablation_study",
            "--gt",
            str(gt_dir),
            "--variant",
            f"full={full_dir}",
            "--derive-missing",
            "--format",
            "csv",
        ],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_csv.returncode == 0, proc_csv.stderr
    csv_rows = list(csv.DictReader(io.StringIO(proc_csv.stdout), delimiter=";"))
    assert [r["variant_id"] for r in csv_rows] == ["full", "no_symbolic", "no_jev"]

    # Arquivo único com stems diferentes (gt_synth_001.json vs pred_synth_001.json) casa por job_id
    proc_single = subprocess.run(
        [
            sys.executable,
            "-m",
            "tests.ablation_study",
            "--gt",
            str(BACKEND_DIR / "tests" / "fixtures" / "eval" / "gt_synth_001.json"),
            "--variant",
            f"full={BACKEND_DIR / 'tests' / 'fixtures' / 'eval' / 'pred_synth_001.json'}",
            "--derive-missing",
            "--format",
            "json",
        ],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_single.returncode == 0, proc_single.stderr
    single_payload: dict[str, Any] = json.loads(proc_single.stdout)
    assert single_payload["provenance_consistent"] is True
    assert all(v["documents_evaluated"] == 1 for v in single_payload["variants"])

    # Argumento `--variant` inválido deve retornar exit code != 0
    proc_bad = subprocess.run(
        [
            sys.executable,
            "-m",
            "tests.ablation_study",
            "--gt",
            str(gt_dir),
            "--variant",
            "sem_igual_aqui",
        ],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_bad.returncode != 0


def test_ablation_module_ast_hygiene_and_protocol_doc() -> None:
    source = ABLATION_MODULE.read_text(encoding="utf-8")
    tree = ast.parse(source)

    forbidden_imports = {"requests", "matplotlib", "scipy", "sklearn", "pandas", "paddlepaddle"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in forbidden_imports
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in forbidden_imports
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"eval", "exec"}

    # INV-04: zero literais de domínio hardcoded em ablation_study.py
    lowered = source.lower()
    for domain_term in ("zootecnia", "gaiola", "ovos_int", "ovos_queb", "n_aves", "aves_mortas"):
        assert domain_term not in lowered

    assert PROTOCOL_DOC.is_file(), "Protocolo de ablation ausente em docs/avaliacao/protocolo_ablation.md"
    doc_text = PROTOCOL_DOC.read_text(encoding="utf-8")
    for expected in ("no_symbolic", "no_jev", "vlm_all", "cnn_light", "INV-09", "LGPD"):
        assert expected in doc_text
