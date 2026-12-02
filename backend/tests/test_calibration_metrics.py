"""Testes TDD da Task T8.3 — Calibração (ECE/Brier/MCE), eficiência HITL e gráfico SVG."""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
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
from tests.calibration_metrics import (
    CalibrationBin,
    CalibrationReport,
    FlaggingEfficiency,
    compute_brier_score,
    compute_calibration_bins,
    evaluate_calibration,
    format_calibration_markdown,
    render_reliability_diagram_svg,
    save_reliability_diagram_svg,
)

_BBOX = (10, 10, 80, 50)


def _make_cell(
    cell_id: str,
    column: str,
    *,
    raw_value: str | None = "5",
    parsed_value: float | str | None = 5,
    human_value: float | str | None = None,
    extractor_used: str = "ppocr_onnx",
    confidence: float = 0.95,
    extractor_confidence: float | None = 0.95,
    needs_review: bool = False,
) -> CellResult:
    return CellResult(
        cell_id=cell_id,
        column=column,
        raw_value=raw_value,
        parsed_value=parsed_value,
        human_value=human_value,
        extractor_used=extractor_used,  # type: ignore[arg-type]
        confidence=confidence,
        extractor_confidence=extractor_confidence,
        needs_review=needs_review,
        reviewed=human_value is not None,
        alerts=[],
        crop_coordinates=_BBOX,
    )


def _make_doc(job_id: str, cells_by_row: list[dict[str, CellResult]]) -> DocumentResponse:
    rows = [
        RowResult(row_index=idx, cells=row_cells, alerts=[])
        for idx, row_cells in enumerate(cells_by_row, start=1)
    ]
    total_cells = sum(len(r.cells) for r in rows)
    return DocumentResponse(
        job_id=job_id,
        profile_id="ensaio_calib_v1",
        document_title="Ficha de Calibração Sintética",
        export_mode="layout_papel",
        blocks=[
            BlockResult(
                block_index=1,
                metadata={"lote": "01"},
                metadata_cells={},
                bbox=(0, 0, 400, 300),
                rows=rows,
            )
        ],
        footer_notes={},
        document_alerts=[],
        stats=ProcessingStats(
            total_cells=total_cells,
            empty_cells=0,
            ocr_cells=total_cells,
            vlm_cells=0,
            vlm_calls=0,
            jev_calls=1,
            flagged_cells=sum(
                1 for r in rows for c in r.cells.values() if c.needs_review
            ),
            rotation_applied=0,
            tables_detected=1,
            timings_ms={"vision": 50, "extraction": 100, "symbolic": 10, "decision": 40},
        ),
        provenance=Provenance(
            pipeline_version="0.1.0",
            profile_id="ensaio_calib_v1",
            profile_sha256="b" * 64,
            vlm_model="mock-vlm",
            jev_model="typesafe/jev-1.14",
            ocr_models_sha256={},
            seed=42,
            temperature=0.0,
            mock_mode=True,
        ),
    )


def test_brier_ece_mce_and_bins_math_and_edge_cases_t8_3() -> None:
    """T8.3: Brier, ECE, MCE e bins tratam lista vazia, 0.0, 1.0 e múltiplos bins."""
    assert compute_brier_score([]) == 0.0
    bins_empty, ece_empty, mce_empty = compute_calibration_bins([], n_bins=10)
    assert len(bins_empty) == 10
    assert ece_empty == 0.0
    assert mce_empty == 0.0

    # Perfeito nos extremos 0.0 e 1.0
    perfect = [(0.0, 0), (1.0, 1), (1.0, 1)]
    assert compute_brier_score(perfect) == pytest.approx(0.0)
    bins_p, ece_p, mce_p = compute_calibration_bins(perfect, n_bins=10)
    assert bins_p[0].count == 1
    assert bins_p[9].count == 2  # 1.0 entra no último bin sem IndexError
    assert ece_p == pytest.approx(0.0)
    assert mce_p == pytest.approx(0.0)

    # Dois bins com gap distinto:
    # Bin [0.2, 0.3): [(0.25, 0), (0.25, 0)] -> acc=0.0, conf=0.25, gap=0.25
    # Bin [0.8, 0.9): [(0.85, 1), (0.85, 0)] -> acc=0.5, conf=0.85, gap=0.35
    pairs = [(0.25, 0), (0.25, 0), (0.85, 1), (0.85, 0)]
    bins_m, ece_m, mce_m = compute_calibration_bins(pairs, n_bins=10)
    assert isinstance(bins_m[2], CalibrationBin)
    assert bins_m[2].gap == pytest.approx(0.25)
    assert bins_m[8].gap == pytest.approx(0.35)
    assert ece_m == pytest.approx(0.5 * 0.25 + 0.5 * 0.35)
    assert mce_m == pytest.approx(0.35)


def test_evaluate_calibration_flagging_efficiency_and_missed_errors_t8_3() -> None:
    """T8.3 / INV-03: Mede Brier/ECE antes vs depois do Jev e captura de erros incl. célula ausente."""
    gt_doc = _make_doc(
        "doc_1",
        [
            {
                "CODIGO": _make_cell("b1-r1-CODIGO", "CODIGO", parsed_value=1, human_value=1),
                "VALOR": _make_cell("b1-r1-VALOR", "VALOR", parsed_value=10, human_value=10),
                "EXTRA": _make_cell("b1-r1-EXTRA", "EXTRA", parsed_value=7, human_value=7),
            },
            {
                "CODIGO": _make_cell("b1-r2-CODIGO", "CODIGO", parsed_value=2, human_value=2),
                "VALOR": _make_cell("b1-r2-VALOR", "VALOR", parsed_value=5, human_value=5),
            },
        ],
    )
    # Predição:
    # - r1-CODIGO: acerto (1), conf=0.96, needs_review=False
    # - r1-VALOR: erro (19 vs 10), extractor_conf=0.90 (superconfiante!), Jev conf=0.25, needs_review=True -> capturado!
    # - r1-EXTRA: AUSENTE na predição -> erro silencioso (missed_errors += 1)!
    # - r2-CODIGO: acerto (2), conf=0.94, needs_review=False
    # - r2-VALOR: erro (9 vs 5), conf=0.88, needs_review=False -> erro silencioso (missed_errors += 1)!
    pred_doc = _make_doc(
        "doc_1",
        [
            {
                "CODIGO": _make_cell("b1-r1-CODIGO", "CODIGO", parsed_value=1, confidence=0.96, extractor_confidence=0.96, needs_review=False),
                "VALOR": _make_cell("b1-r1-VALOR", "VALOR", parsed_value=19, extractor_used="vlm_tally", confidence=0.25, extractor_confidence=0.90, needs_review=True),
            },
            {
                "CODIGO": _make_cell("b1-r2-CODIGO", "CODIGO", parsed_value=2, confidence=0.94, extractor_confidence=0.94, needs_review=False),
                "VALOR": _make_cell("b1-r2-VALOR", "VALOR", parsed_value=9, extractor_used="vlm_tally", confidence=0.88, extractor_confidence=0.88, needs_review=False),
            },
        ],
    )

    report = evaluate_calibration({"doc_1": gt_doc}, {"doc_1": pred_doc}, include_metadata=False, n_bins=10)
    assert isinstance(report, CalibrationReport)
    assert report.n_cells == 4  # 4 células preditas com confidence
    assert report.extractor_brier_score is not None
    assert report.extractor_ece is not None
    # Jev derrubou r1-VALOR de 0.90 -> 0.25 no erro -> Brier final melhor que Brier do extrator!
    assert report.brier_score < report.extractor_brier_score

    flag = report.flagging
    assert isinstance(flag, FlaggingEfficiency)
    assert flag.total_cells == 5  # inclui r1-EXTRA ausente
    assert flag.total_errors == 3  # r1-VALOR, r1-EXTRA (ausente), r2-VALOR
    assert flag.flagged_cells == 1  # só r1-VALOR
    assert flag.errors_captured == 1
    assert flag.missed_errors == 2
    assert flag.flagged_rate == pytest.approx(1 / 5)
    assert flag.error_capture_rate == pytest.approx(1 / 3, rel=1e-3)
    assert flag.flag_precision == pytest.approx(1.0)
    assert flag.review_effort_saved == pytest.approx(0.8)

    assert "ppocr_onnx" in report.by_extractor
    assert "vlm_tally" in report.by_extractor
    md = format_calibration_markdown(report)
    assert "ECE" in md
    assert "Brier" in md
    assert "Erros capturados" in md


def test_evaluate_calibration_preserves_raw_value_and_input_immutability_inv01() -> None:
    """INV-01: evaluate_calibration nunca altera raw_value nem muta documentos de entrada."""
    gt_doc = _make_doc(
        "doc_inv",
        [{"CODIGO": _make_cell("b1-r1-CODIGO", "CODIGO", raw_value="1", parsed_value=1, human_value=1)}],
    )
    pred_doc = _make_doc(
        "doc_inv",
        [{"CODIGO": _make_cell("b1-r1-CODIGO", "CODIGO", raw_value="l", parsed_value=1, confidence=0.92)}],
    )
    gt_snap = gt_doc.model_dump()
    pred_snap = pred_doc.model_dump()

    report = evaluate_calibration({"doc_inv": gt_doc}, {"doc_inv": pred_doc}, include_metadata=False)
    assert report.flagging.total_errors == 0
    assert report.flagging.error_capture_rate == pytest.approx(1.0)
    assert report.flagging.flag_precision == pytest.approx(1.0)
    assert gt_doc.model_dump() == gt_snap
    assert pred_doc.model_dump() == pred_snap


def test_render_and_save_reliability_diagram_svg_valid_xml_no_external_urls_t8_3(
    tmp_path: Path,
) -> None:
    """T8.3 / INV-05: SVG é XML válido, escapa caracteres especiais, funciona vazio e sem CDNs."""
    empty_report = evaluate_calibration({}, {}, include_metadata=False)
    svg_empty = render_reliability_diagram_svg(empty_report, title="Confiabilidade <A & B>")
    root_empty = ET.fromstring(svg_empty)
    assert root_empty.tag.endswith("svg")
    assert "Confiabilidade &lt;A &amp; B&gt;" in svg_empty

    gt_doc = _make_doc(
        "d1",
        [
            {"A": _make_cell("c1", "A", parsed_value=1, human_value=1)},
            {"A": _make_cell("c2", "A", parsed_value=2, human_value=2)},
        ],
    )
    pred_doc = _make_doc(
        "d1",
        [
            {"A": _make_cell("c1", "A", parsed_value=1, confidence=0.95, needs_review=False)},
            {"A": _make_cell("c2", "A", parsed_value=9, confidence=0.35, needs_review=True)},
        ],
    )
    report = evaluate_calibration({"d1": gt_doc}, {"d1": pred_doc}, include_metadata=False)
    svg = render_reliability_diagram_svg(report)
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    assert "ECE=" in svg
    assert "Brier=" in svg

    # Sem URLs externas além do namespace SVG padrão
    urls = re.findall(r"https?://[^\s\"'<>]+", svg)
    assert all(url == "http://www.w3.org/2000/svg" for url in urls)

    out_svg = save_reliability_diagram_svg(report, tmp_path / "reliability.svg")
    assert out_svg.is_file()
    ET.fromstring(out_svg.read_text(encoding="utf-8"))


def test_evaluate_metrics_cli_generates_calibration_and_svg_t8_3(tmp_path: Path) -> None:
    """T8.3: `python -m tests.evaluate_metrics --reliability-svg ...` gera tabela de calibração e SVG."""
    backend_dir = Path(__file__).resolve().parents[1]
    gt_fixture = backend_dir / "tests" / "fixtures" / "eval" / "gt_synth_001.json"
    pred_fixture = backend_dir / "tests" / "fixtures" / "eval" / "pred_synth_001.json"
    svg_path = tmp_path / "reliability.svg"

    env = dict(os.environ)
    env["PYTHONPATH"] = str(backend_dir)
    env["MOCK_EXTERNAL_APIS"] = "true"

    proc = subprocess.run(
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
            "--reliability-svg",
            str(svg_path),
            "--calibration-bins",
            "5",
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Calibração e Revisão Seletiva (T8.3)" in proc.stdout
    assert "Brier Score final" in proc.stdout
    assert "Erros capturados" in proc.stdout
    assert svg_path.is_file()
    svg_content = svg_path.read_text(encoding="utf-8")
    root = ET.fromstring(svg_content)
    assert root.tag.endswith("svg")
    assert "ECE=" in svg_content


def test_calibration_module_ast_no_heavy_deps_or_domain_literals_t8_3() -> None:
    """INV-04 / INV-06 / INV-07 / INV-08: Zero matplotlib/sklearn/scipy/requests/eval/domínio."""
    source = (Path(__file__).resolve().parent / "calibration_metrics.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(source)
    forbidden_pkgs = {"matplotlib", "sklearn", "scipy", "requests", "pandas"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in forbidden_pkgs
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] not in forbidden_pkgs
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"eval", "exec"}

    lowered = source.lower()
    for term in (
        "zootecnia",
        "avicultura",
        "gaiola",
        "ovos_int",
        "ovos_queb",
        "n_aves",
        "aves_mortas",
        "data_coleta",
    ):
        assert re.search(rf"\b{re.escape(term)}\b", lowered) is None
