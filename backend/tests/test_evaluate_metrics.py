"""Testes TDD da Etapa 8 — `ground_truth.py` (T8.1) e `evaluate_metrics.py` (T8.2)."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from app.schemas import (
    BlockResult,
    CellResult,
    DocumentResponse,
    ProcessingStats,
    Provenance,
    RowResult,
)
from tests.evaluate_metrics import (
    BaselineMethodSummary,
    ColumnMetrics,
    CostPricing,
    CostSummary,
    EvaluationReport,
    StageTimingSummary,
    compute_cost_summary,
    compute_safe_cer,
    evaluate_datasets,
    evaluate_document_pair,
    format_baseline_markdown,
    format_cost_markdown,
    format_report_csv,
    format_report_markdown,
    load_documents_from_path,
    summarize_baseline_csv,
)
from tests.ground_truth import (
    DEFAULT_GROUND_TRUTH_DIR,
    AnnotatorDisagreement,
    ColumnAgreement,
    GroundTruthValidationError,
    InterAnnotatorReport,
    build_ground_truth_from_job,
    canonical_cell_value,
    compute_cohen_kappa,
    compute_inter_annotator_agreement,
    ensure_ground_truth_dir,
    format_agreement_markdown,
    load_ground_truth_file,
    save_ground_truth_file,
    validate_ground_truth_document,
)

_BBOX = (10, 10, 60, 40)


def _make_cell(
    cell_id: str,
    column: str,
    *,
    raw_value: str | None = "5",
    parsed_value: float | str | None = 5,
    human_value: float | str | None = None,
    extractor_used: str = "ppocr_onnx",
    confidence: float = 0.95,
) -> CellResult:
    return CellResult(
        cell_id=cell_id,
        column=column,
        raw_value=raw_value,
        parsed_value=parsed_value,
        human_value=human_value,
        extractor_used=extractor_used,  # type: ignore[arg-type]
        confidence=confidence,
        extractor_confidence=confidence,
        needs_review=False,
        reviewed=human_value is not None,
        alerts=[],
        crop_coordinates=_BBOX,
    )


def _make_doc(
    job_id: str = "gt_ficha_001",
    *,
    meta_lot: str = "12",
    rows_data: list[tuple[str, str, float | str | None, float | str | None]] | None = None,
    footer_notes: dict[str, str] | None = None,
    timings_ms: dict[str, int] | None = None,
) -> DocumentResponse:
    if rows_data is None:
        rows_data = [
            ("1", "10", 1, 10),
            ("2", "20", 2, 20),
        ]

    rows: list[RowResult] = []
    for idx, (raw_a, raw_b, parsed_a, parsed_b) in enumerate(rows_data, start=1):
        rows.append(
            RowResult(
                row_index=idx,
                cells={
                    "CODIGO": _make_cell(
                        f"b1-r{idx}-CODIGO",
                        "CODIGO",
                        raw_value=raw_a,
                        parsed_value=parsed_a,
                    ),
                    "MEDIDA": _make_cell(
                        f"b1-r{idx}-MEDIDA",
                        "MEDIDA",
                        raw_value=raw_b,
                        parsed_value=parsed_b,
                    ),
                },
                alerts=[],
            )
        )

    return DocumentResponse(
        job_id=job_id,
        profile_id="ensaio_eval_v1",
        document_title="Ficha Sintética de Avaliação",
        export_mode="layout_papel",
        blocks=[
            BlockResult(
                block_index=1,
                metadata={"lote": meta_lot},
                metadata_cells={
                    "lote": _make_cell(
                        "b1-meta-lote",
                        "lote",
                        raw_value=meta_lot,
                        parsed_value=meta_lot,
                    )
                },
                bbox=(0, 0, 400, 300),
                rows=rows,
            )
        ],
        footer_notes=dict(footer_notes or {}),
        document_alerts=[],
        stats=ProcessingStats(
            total_cells=len(rows) * 2 + 1,
            empty_cells=0,
            ocr_cells=len(rows) * 2 + 1,
            vlm_cells=0,
            vlm_calls=0,
            jev_calls=0,
            flagged_cells=0,
            rotation_applied=0,
            tables_detected=1,
            timings_ms=dict(
                timings_ms
                or {
                    "vision": 120,
                    "extraction": 240,
                    "symbolic": 15,
                    "decision": 5,
                }
            ),
        ),
        provenance=Provenance(
            pipeline_version="0.1.0",
            profile_id="ensaio_eval_v1",
            profile_sha256="a" * 64,
            vlm_model="mock-vlm",
            jev_model="typesafe/jev-1.14",
            ocr_models_sha256={},
            seed=42,
            temperature=0.0,
            mock_mode=True,
        ),
    )


def test_ground_truth_validation_and_lgpd_pii_rejection_t8_1() -> None:
    """T8.1 / INV-05: Valida schema DocumentResponse e rejeita PII direta (e-mail, CPF, path)."""
    assert DEFAULT_GROUND_TRUTH_DIR.name == "ground_truth"
    valid_doc = _make_doc(job_id="gt_lote_001")
    validated = validate_ground_truth_document(valid_doc)
    assert validated.job_id == "gt_lote_001"

    # Rejeita blocks vazios
    empty_doc = valid_doc.model_copy(deep=True)
    empty_doc.blocks = []
    with pytest.raises(GroundTruthValidationError):
        validate_ground_truth_document(empty_doc)

    # Rejeita e-mail em metadata
    email_doc = _make_doc(meta_lot="pesquisador@ufopa.edu.br")
    with pytest.raises(GroundTruthValidationError):
        validate_ground_truth_document(email_doc)

    # Rejeita CPF em footer_notes
    cpf_doc = _make_doc(footer_notes={"OBS": "Responsável 123.456.789-00"})
    with pytest.raises(GroundTruthValidationError):
        validate_ground_truth_document(cpf_doc)

    # Rejeita path absoluto de usuário no job_id ou metadata
    path_doc = _make_doc(job_id="/home/usuario/ficha_01")
    with pytest.raises(GroundTruthValidationError):
        validate_ground_truth_document(path_doc)

    win_path_doc = _make_doc(footer_notes={"OBS": r"C:\Users\aluno\ficha.jpg"})
    with pytest.raises(GroundTruthValidationError):
        validate_ground_truth_document(win_path_doc)


def test_build_and_save_ground_truth_preserves_raw_value_t8_1(tmp_path: Path) -> None:
    """T8.1 / INV-01: Anonimiza job_id, grava atomicamente e mantém precedência human ?? parsed."""
    doc = _make_doc(job_id="job-real-999")
    doc.blocks[0].rows[0].cells["MEDIDA"].raw_value = "1O"  # erro OCR imutável
    doc.blocks[0].rows[0].cells["MEDIDA"].parsed_value = None
    doc.blocks[0].rows[0].cells["MEDIDA"].human_value = 10
    doc.blocks[0].rows[1].cells["MEDIDA"].parsed_value = 5.0
    doc.blocks[0].rows[1].cells["MEDIDA"].human_value = None

    snapshot_before = doc.model_dump()
    gt_doc = build_ground_truth_from_job(doc, gt_id="gt_ficha_099")
    assert doc.model_dump() == snapshot_before
    assert gt_doc.job_id == "gt_ficha_099"
    assert gt_doc.blocks[0].rows[0].cells["MEDIDA"].raw_value == "1O"
    assert canonical_cell_value(gt_doc.blocks[0].rows[0].cells["MEDIDA"]) == "10"
    assert canonical_cell_value(gt_doc.blocks[0].rows[1].cells["MEDIDA"]) == "5"

    gt_dir = ensure_ground_truth_dir(tmp_path / "gt")
    target = save_ground_truth_file(gt_doc, gt_dir / "gt_ficha_099.json")
    assert target.is_file()
    loaded = load_ground_truth_file(target)
    assert loaded.job_id == "gt_ficha_099"
    assert loaded.blocks[0].rows[0].cells["MEDIDA"].raw_value == "1O"


def test_cohen_kappa_and_inter_annotator_agreement_t8_1() -> None:
    """T8.1 / INV-03: Cohen's Kappa trata caso degenerado e lista divergências explicitamente."""
    assert compute_cohen_kappa([], []) == 1.0
    assert compute_cohen_kappa(["0", "0"], ["0", "0"]) == 1.0
    assert compute_cohen_kappa(["1", "2", "3"], ["1", "2", "3"]) == pytest.approx(1.0)

    # Discordância controlada: 4 acertos em 5 células (p_o=0.8)
    kappa = compute_cohen_kappa(["1", "2", "3", "4", "5"], ["1", "2", "3", "4", "9"])
    assert 0.0 < kappa < 1.0

    doc_a = _make_doc(job_id="ficha_001")
    doc_b = _make_doc(job_id="ficha_001")
    # Anotador B diverge em 1 célula (b1-r2-MEDIDA: 20 vs 21) via human_value
    doc_b.blocks[0].rows[1].cells["MEDIDA"].human_value = 21

    report = compute_inter_annotator_agreement(
        {"ficha_001": doc_a},
        {"ficha_001": doc_b},
        include_metadata=True,
    )
    assert isinstance(report, InterAnnotatorReport)
    assert report.documents_compared == 1
    assert report.total_cells == 5  # 1 meta + 4 células de dados
    assert report.exact_matches == 4
    assert report.overall_agreement == pytest.approx(0.8)
    assert len(report.disagreements) == 1
    disagreement = report.disagreements[0]
    assert isinstance(disagreement, AnnotatorDisagreement)
    assert disagreement.cell_id == "b1-r2-MEDIDA"
    assert disagreement.annotator_a == "20"
    assert disagreement.annotator_b == "21"
    assert isinstance(report.by_column["MEDIDA"], ColumnAgreement)
    assert report.by_column["MEDIDA"].agreement_rate == pytest.approx(0.5)

    md = format_agreement_markdown(report)
    assert "b1-r2-MEDIDA" in md
    assert "Cohen" in md


# --- Testes de evaluate_metrics.py (T8.2) ---


def test_compute_safe_cer_handles_exact_errors_and_empty_refs_t8_2() -> None:
    """T8.2: CER via jiwer trata listas vazias e referências inteiramente vazias sem divisão por zero."""
    assert compute_safe_cer([], []) == 0.0
    assert compute_safe_cer(["", ""], ["", ""]) == 0.0
    assert compute_safe_cer(["", ""], ["1", ""]) == 1.0
    assert compute_safe_cer(["15", "4"], ["15", "4"]) == pytest.approx(0.0)
    # "15" vs "16" (1 edição em "154" = 1/3)
    assert compute_safe_cer(["15", "4"], ["16", "4"]) == pytest.approx(1.0 / 3.0)


def test_evaluate_document_pair_perfect_and_partial_errors_t8_2() -> None:
    """T8.2 / INV-01: Calcula CER, TEC, Precisão, Revocação, F1, timings_ms e preserva raw_value."""
    gt_doc = _make_doc(
        job_id="gt_001",
        rows_data=[("1", "15", 1, 15), ("2", "4", 2, 4)],
        timings_ms={"vision": 0, "extraction": 0, "symbolic": 0, "decision": 0},
    )
    pred_doc = _make_doc(
        job_id="pred_001",
        rows_data=[("1", "16", 1, 16), ("2", "4", 2, 4)],
        timings_ms={"vision": 100, "extraction": 200, "symbolic": 10, "decision": 50},
    )
    # Precedência INV-01: GT usa human_value sobre parsed_value; pred não usa raw_value direto
    pred_doc.blocks[0].rows[0].cells["MEDIDA"].raw_value = "1X"
    pred_doc.blocks[0].rows[0].cells["MEDIDA"].parsed_value = 16
    pred_snapshot = pred_doc.model_dump()
    gt_snapshot = gt_doc.model_dump()

    # Caso perfeito primeiro
    perfect = evaluate_document_pair(gt_doc, gt_doc)
    assert isinstance(perfect, EvaluationReport)
    assert perfect.overall_cer == pytest.approx(0.0)
    assert perfect.overall_tec == pytest.approx(1.0)
    assert perfect.overall_precision == pytest.approx(1.0)
    assert perfect.overall_recall == pytest.approx(1.0)
    assert perfect.overall_f1 == pytest.approx(1.0)

    # Caso com erro controlado em MEDIDA (1 acerto "4", 1 erro "15"->"16")
    report = evaluate_document_pair(gt_doc, pred_doc, include_metadata=True)
    assert pred_doc.model_dump() == pred_snapshot
    assert gt_doc.model_dump() == gt_snapshot
    assert report.documents_evaluated == 1
    assert report.total_cells == 5  # meta:lote + 2*CODIGO + 2*MEDIDA
    assert report.exact_matches == 4
    assert report.overall_tec == pytest.approx(0.8)

    med_metrics = report.by_column["MEDIDA"]
    assert isinstance(med_metrics, ColumnMetrics)
    assert med_metrics.total_cells == 2
    assert med_metrics.exact_matches == 1
    assert med_metrics.tp == 1
    assert med_metrics.fp == 1
    assert med_metrics.fn == 1
    assert med_metrics.cer == pytest.approx(1.0 / 3.0)
    assert med_metrics.tec == pytest.approx(0.5)
    assert med_metrics.precision == pytest.approx(0.5)
    assert med_metrics.recall == pytest.approx(0.5)
    assert med_metrics.f1 == pytest.approx(0.5)

    assert "extraction" in report.timings_by_stage
    ext_timing = report.timings_by_stage["extraction"]
    assert isinstance(ext_timing, StageTimingSummary)
    assert ext_timing.mean_ms == pytest.approx(200.0)
    assert ext_timing.samples == 1


def test_evaluate_datasets_reports_missing_and_extra_docs_and_cells_t8_2() -> None:
    """T8.2 / INV-03: Células e documentos ausentes são reportados sem descarte silencioso."""
    gt_1 = _make_doc(job_id="doc_1", rows_data=[("1", "10", 1, 10)])
    gt_2 = _make_doc(job_id="doc_2", rows_data=[("1", "20", 1, 20)])

    # Predição 1 sem a coluna MEDIDA na linha 1; doc_2 ausente; doc_3 extra
    pred_1 = _make_doc(job_id="doc_1", rows_data=[("1", "10", 1, 10)])
    pred_1.blocks[0].rows[0].cells.pop("MEDIDA")
    pred_3 = _make_doc(job_id="doc_3", rows_data=[("1", "30", 1, 30)])

    report = evaluate_datasets(
        {"doc_1": gt_1, "doc_2": gt_2},
        {"doc_1": pred_1, "doc_3": pred_3},
        include_metadata=False,
    )
    assert report.documents_evaluated == 1
    assert report.missing_predictions == ["doc_2"]
    assert report.extra_predictions == ["doc_3"]
    med = report.by_column["MEDIDA"]
    assert med.fn == 1
    assert med.tp == 0
    assert med.tec == pytest.approx(0.0)
    assert med.recall == pytest.approx(0.0)


def test_cli_module_execution_markdown_csv_and_json_t8_2(tmp_path: Path) -> None:
    """T8.2: `python -m tests.evaluate_metrics --gt ... --pred ...` gera Markdown, CSV e JSON."""
    backend_dir = Path(__file__).resolve().parents[1]
    gt_fixture = backend_dir / "tests" / "fixtures" / "eval" / "gt_synth_001.json"
    pred_fixture = backend_dir / "tests" / "fixtures" / "eval" / "pred_synth_001.json"

    loaded_gt = load_documents_from_path(gt_fixture)
    assert "gt_synth_001" in loaded_gt

    env = dict(os.environ)
    env["PYTHONPATH"] = str(backend_dir)
    env["MOCK_EXTERNAL_APIS"] = "true"

    # Markdown stdout
    proc_md = subprocess.run(
        [
            sys.executable,
            "-m",
            "tests.evaluate_metrics",
            "--gt",
            str(gt_fixture),
            "--pred",
            str(pred_fixture),
            "--format",
            "markdown",
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc_md.returncode == 0, proc_md.stderr
    assert "MEDIDA" in proc_md.stdout
    assert "CER" in proc_md.stdout
    assert "F1" in proc_md.stdout

    # CSV em arquivo (--out) e JSON em arquivo
    out_csv = tmp_path / "metrics.csv"
    proc_csv = subprocess.run(
        [
            sys.executable,
            "-m",
            "tests.evaluate_metrics",
            "--gt",
            str(gt_fixture),
            "--pred",
            str(pred_fixture),
            "--format",
            "csv",
            "--out",
            str(out_csv),
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc_csv.returncode == 0, proc_csv.stderr
    csv_text = out_csv.read_text(encoding="utf-8")
    assert "column;total_cells;exact_matches;tp;fp;fn;cer;tec;precision;recall;f1" in csv_text
    assert "MEDIDA;" in csv_text

    # Helpers diretos de formatação
    pair_report = evaluate_document_pair(
        load_documents_from_path(gt_fixture)["gt_synth_001"],
        load_documents_from_path(pred_fixture)["pred_synth_001"],
    )
    assert "Avaliação Científica" in format_report_markdown(pair_report)
    assert "ALL;" in format_report_csv(pair_report)
    parsed_json = json.loads(pair_report.model_dump_json())
    assert parsed_json["documents_evaluated"] == 1


def test_evaluation_modules_are_domain_agnostic_and_safe_ast_t8_2() -> None:
    """INV-04 / INV-06 / INV-07: ground_truth.py e evaluate_metrics.py sem domínio, requests ou eval/exec."""
    tests_dir = Path(__file__).resolve().parent
    forbidden_domain = (
        "zootecnia",
        "avicultura",
        "gaiola",
        "ovos_int",
        "ovos_queb",
        "n_aves",
        "aves_mortas",
        "data_coleta",
    )
    for filename in ("ground_truth.py", "evaluate_metrics.py"):
        source = (tests_dir / filename).read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "requests"
            elif isinstance(node, ast.ImportFrom):
                assert node.module != "requests"
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"eval", "exec"}
        lowered = source.lower()
        for term in forbidden_domain:
            assert re.search(rf"\b{re.escape(term)}\b", lowered) is None, (
                f"Termo de domínio {term!r} encontrado em {filename}"
            )


def test_baseline_template_and_summarize_baseline_csv_t8_5(tmp_path: Path) -> None:
    """T8.5 / INV-05: Template CSV pt-BR com BOM, sem PII, e summarize_baseline_csv preciso."""
    repo_root = Path(__file__).resolve().parents[2]
    template_path = repo_root / "docs" / "avaliacao" / "baseline_tempos_template.csv"
    protocol_path = repo_root / "docs" / "avaliacao" / "baseline_manual_chatgpt.md"
    assert template_path.is_file(), f"Template ausente: {template_path}"
    assert protocol_path.is_file(), f"Protocolo ausente: {protocol_path}"

    raw_bytes = template_path.read_bytes()
    assert raw_bytes.startswith(b"\xef\xbb\xbf")
    text = raw_bytes.decode("utf-8-sig")
    assert text.splitlines()[0] == (
        "ficha_id;metodo;duracao_s;total_celulas;erros_celulas;cer;f1;custo_usd;observacoes"
    )
    assert "@" not in text
    assert "/home/" not in text

    # Verifica agregação sobre template oficial
    template_summary = summarize_baseline_csv(template_path)
    assert set(template_summary.keys()) == {"manual", "chatgpt", "pipeline_hitl"}

    # Verifica cálculo exato com vírgula decimal pt-BR e linhas ignoradas (#)
    csv_sample = tmp_path / "baseline.csv"
    csv_sample.write_text(
        "\ufeff"
        "ficha_id;metodo;duracao_s;total_celulas;erros_celulas;cer;f1;custo_usd;observacoes\n"
        "# linha comentada\n"
        "ficha_001;manual;120,0;100;2;0,0100;0,9800;0,0000;digitacao manual\n"
        "ficha_002;manual;140,0;100;4;0,0300;0,9600;0,0000;fadiga\n"
        "ficha_001;chatgpt;45,0;100;10;0,1200;0,8800;0,0200;deslocou coluna\n",
        encoding="utf-8",
    )
    summary = summarize_baseline_csv(csv_sample)
    manual = summary["manual"]
    assert isinstance(manual, BaselineMethodSummary)
    assert manual.samples == 2
    assert manual.mean_duration_s == pytest.approx(130.0)
    assert manual.total_duration_s == pytest.approx(260.0)
    assert manual.mean_error_rate == pytest.approx(0.03)
    assert manual.mean_cer == pytest.approx(0.02)
    assert manual.mean_f1 == pytest.approx(0.97)
    assert manual.mean_cost_usd == pytest.approx(0.0)

    chatgpt = summary["chatgpt"]
    assert chatgpt.samples == 1
    assert chatgpt.mean_duration_s == pytest.approx(45.0)
    assert chatgpt.mean_error_rate == pytest.approx(0.10)
    assert chatgpt.mean_cost_usd == pytest.approx(0.02)

    md = format_baseline_markdown(summary)
    assert "manual" in md
    assert "chatgpt" in md
    assert "130.0" in md or "130,0" in md or "130" in md


def test_cost_summary_per_document_and_markdown_section_t8_6() -> None:
    """T8.6 / INV-01: Calcula custo por ficha (Neurons + OpenRouter Jev) e integra no relatório."""
    empty_cost = compute_cost_summary([])
    assert isinstance(empty_cost, CostSummary)
    assert empty_cost.documents == 0
    assert empty_cost.estimated_neurons_per_doc == 0.0
    assert empty_cost.estimated_docs_per_free_day is None
    assert empty_cost.estimated_jev_usd_per_doc == 0.0

    # Caso com vlm_calls=0 -> estimated_docs_per_free_day is None
    doc_zero_vlm = _make_doc(job_id="pred_zero")
    doc_zero_vlm.stats.vlm_calls = 0
    doc_zero_vlm.stats.jev_calls = 2
    zero_vlm_cost = compute_cost_summary([doc_zero_vlm])
    assert zero_vlm_cost.estimated_neurons_per_doc == 0.0
    assert zero_vlm_cost.estimated_docs_per_free_day is None
    assert zero_vlm_cost.estimated_jev_usd_per_doc == pytest.approx(0.0001)

    # Caso com vlm_calls=2, vlm_cells=6, jev_calls=3
    doc_1 = _make_doc(job_id="pred_1")
    doc_1.stats.vlm_calls = 2
    doc_1.stats.vlm_cells = 6
    doc_1.stats.jev_calls = 3
    snapshot = doc_1.model_dump()

    pricing = CostPricing(
        neurons_per_vlm_call=150.0,
        free_daily_neurons=10000.0,
        usd_per_1k_neurons_overage=0.011,
        usd_per_jev_call=0.00005,
    )
    cost = compute_cost_summary([doc_1], pricing=pricing)
    assert doc_1.model_dump() == snapshot
    assert cost.documents == 1
    assert cost.total_vlm_calls == 2
    assert cost.total_vlm_cells == 6
    assert cost.total_jev_calls == 3
    assert cost.mean_vlm_calls_per_doc == pytest.approx(2.0)
    assert cost.mean_jev_calls_per_doc == pytest.approx(3.0)
    assert cost.estimated_neurons_per_doc == pytest.approx(300.0)
    assert cost.estimated_docs_per_free_day == pytest.approx(10000.0 / 300.0, rel=1e-3)
    assert cost.estimated_jev_usd_per_doc == pytest.approx(0.00015)
    assert cost.estimated_total_usd_per_doc_overage == pytest.approx(
        0.00015 + (300.0 / 1000.0) * 0.011
    )

    # Integração automática em evaluate_datasets + format_report_markdown + JSON
    gt_doc = _make_doc(job_id="pred_1")
    report = evaluate_datasets({"pred_1": gt_doc}, {"pred_1": doc_1})
    assert report.cost_summary is not None
    assert report.cost_summary.total_vlm_calls == 2
    assert report.cost_summary.total_jev_calls == 3

    md = format_report_markdown(report)
    assert "Custo por Ficha (T8.6)" in md
    assert "Neurons" in md
    assert "USD" in md
    assert "Custo por Ficha" in format_cost_markdown(cost)


