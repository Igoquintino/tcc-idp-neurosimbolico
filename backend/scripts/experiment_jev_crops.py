"""Experimento comparativo T5.4 (P2): Jev 1.14 `text_only` vs `multimodal_crop` (`image_url`).

Avalia impacto do envio de recortes isolados e anônimos `vlm_tally` no campo `state`
da OpenRouter Decisions API (`typesafe/jev-1.14`) medindo Brier Score, ECE e taxa de
detecção de erros (recall). Usa apenas recortes sintéticos gerados em memória (INV-05)
e métricas em Python puro stdlib (INV-08), sem dependência de `requests` (INV-07).

Uso:
    .venv/bin/python backend/scripts/experiment_jev_crops.py --mock
    .venv/bin/python backend/scripts/experiment_jev_crops.py --live
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import cv2
import httpx
import numpy as np
from pydantic import BaseModel, Field

BACKEND_DIR = Path(__file__).resolve().parents[1]
_CELL_BBOX = (10, 10, 170, 80)


def _ensure_backend_on_path() -> None:
    backend_str = str(BACKEND_DIR)
    if backend_str not in sys.path:
        sys.path.insert(0, backend_str)


class ExperimentCase(BaseModel):
    """Caso sintético anônimo do mini-benchmark de calibração (INV-05)."""

    sample_code: str
    ground_truth_value: int
    extracted_value: int
    subgroups_drawn: list[int]
    extracted_subgroups: int
    reference_limit: int
    is_correct: bool
    tally_crop_b64: str
    ppocr_sentinel_b64: str


class CaseEvaluation(BaseModel):
    """Resultado de um único caso em um braço do experimento."""

    sample_code: str
    is_correct: bool
    ground_truth_value: int
    extracted_value: int
    calibrated_confidence: float = Field(ge=0.0, le=1.0)
    needs_review: bool
    jev_unavailable: bool = False
    latency_ms: float = Field(ge=0.0)


class CalibrationMetrics(BaseModel):
    """Métricas agregadas de calibração (Brier Score, ECE e detecção de erros)."""

    arm_name: str
    n_samples: int = Field(ge=0)
    brier_score: float = Field(ge=0.0, le=1.0)
    ece: float = Field(ge=0.0, le=1.0)
    mean_conf_correct: float = Field(ge=0.0, le=1.0)
    mean_conf_error: float = Field(ge=0.0, le=1.0)
    error_recall_at_threshold: float = Field(ge=0.0, le=1.0)
    jev_calls: int = Field(ge=0)
    crops_sent: int = Field(ge=0)
    unavailable_count: int = Field(default=0, ge=0)
    avg_latency_ms: float = Field(ge=0.0)
    cases: list[CaseEvaluation] = Field(default_factory=list)


class ExperimentReport(BaseModel):
    """Relatório consolidado comparando `text_only` vs `multimodal_crop` (T5.4)."""

    model: str
    mock_mode: bool
    confidence_threshold: float
    text_only: CalibrationMetrics
    multimodal_crop: CalibrationMetrics
    delta_brier: float
    delta_ece: float


def compute_brier_score(pairs: Sequence[tuple[float, int]]) -> float:
    """Calcula o Brier Score médio: (1/N) * sum((p_i - y_i)^2) em stdlib pura."""
    if not pairs:
        return 0.0
    total = sum((float(prob) - float(label)) ** 2 for prob, label in pairs)
    return total / len(pairs)


def compute_ece(pairs: Sequence[tuple[float, int]], *, n_bins: int = 10) -> float:
    """Calcula o Expected Calibration Error (ECE) em bins uniformes sobre [0.0, 1.0]."""
    if not pairs or n_bins <= 0:
        return 0.0

    bins: list[list[tuple[float, int]]] = [[] for _ in range(n_bins)]
    for prob, label in pairs:
        clamped = max(0.0, min(1.0, float(prob)))
        idx = min(n_bins - 1, int(clamped * n_bins))
        bins[idx].append((clamped, int(label)))

    n_total = len(pairs)
    ece = 0.0
    for bucket in bins:
        if not bucket:
            continue
        avg_conf = sum(p for p, _ in bucket) / len(bucket)
        avg_acc = sum(y for _, y in bucket) / len(bucket)
        ece += (len(bucket) / n_total) * abs(avg_acc - avg_conf)
    return ece


def _draw_tally_group(
    canvas: np.ndarray,
    value: int,
    x0: int,
    y0: int,
    size: int = 36,
    thickness: int = 3,
) -> int:
    """Desenha um subgrupo de contagem (1..5) no canvas OpenCV e retorna a largura usada."""
    color = (15, 15, 15)
    x1 = x0 + size
    y1 = y0 + size
    if value >= 1:
        cv2.line(canvas, (x0, y0), (x0, y1), color, thickness, cv2.LINE_AA)
    if value >= 2:
        cv2.line(canvas, (x0, y1), (x1, y1), color, thickness, cv2.LINE_AA)
    if value >= 3:
        cv2.line(canvas, (x1, y1), (x1, y0), color, thickness, cv2.LINE_AA)
    if value >= 4:
        cv2.line(canvas, (x1, y0), (x0, y0), color, thickness, cv2.LINE_AA)
    if value >= 5:
        cv2.line(canvas, (x0, y0), (x1, y1), color, thickness, cv2.LINE_AA)
    return size


def _render_synthetic_tally_png_b64(
    subgroups: Sequence[int],
    *,
    canvas_size: int = 512,
) -> str:
    """Gera recorte PNG sintético anônimo (512x512 px, dimensão mínima aceita pelo Jev 1.14)."""
    size = max(512, int(canvas_size))
    canvas = np.full((size, size, 3), 255, dtype=np.uint8)
    n_groups = max(1, len(subgroups))
    group_size = min(110, (size - 80) // n_groups - 24)
    gap = 28
    total_w = n_groups * group_size + max(0, n_groups - 1) * gap
    cursor_x = (size - total_w) // 2
    y0 = (size - group_size) // 2
    for val in subgroups:
        used_w = _draw_tally_group(canvas, int(val), cursor_x, y0, size=group_size, thickness=6)
        cursor_x += used_w + gap
    ok, encoded = cv2.imencode(".png", canvas)
    if not ok:
        raise RuntimeError("Falha ao codificar PNG sintético para o benchmark T5.4.")
    return base64.b64encode(encoded.tobytes()).decode("ascii")


def build_synthetic_tally_benchmark() -> list[ExperimentCase]:
    """Constrói 8 casos sintéticos anônimos e cegos (4 acertos reais + 4 erros de leitura)."""
    specs: list[tuple[str, list[int], int, int, int, bool]] = [
        # (sample_code, subgroups_drawn, extracted_value, extracted_subgroups, reference_limit, is_correct)
        ("S01", [4], 4, 1, 6, True),
        ("S02", [5], 5, 1, 6, True),
        ("S03", [4, 3], 7, 2, 6, True),
        ("S04", [4, 4, 1], 9, 3, 6, True),
        ("S05", [1], 4, 1, 6, False),
        ("S06", [2], 8, 2, 6, False),
        ("S07", [4], 9, 3, 6, False),
        ("S08", [3], 7, 2, 6, False),
    ]
    cases: list[ExperimentCase] = []
    for sample_code, drawn, extracted, ext_subgroups, ref_limit, is_correct in specs:
        tally_b64 = _render_synthetic_tally_png_b64(drawn)
        ppocr_sentinel = base64.b64encode(
            f"PPOCR-SENTINEL-{sample_code}".encode()
        ).decode("ascii")
        cases.append(
            ExperimentCase(
                sample_code=sample_code,
                ground_truth_value=sum(drawn),
                extracted_value=extracted,
                subgroups_drawn=list(drawn),
                extracted_subgroups=ext_subgroups,
                reference_limit=ref_limit,
                is_correct=is_correct,
                tally_crop_b64=tally_b64,
                ppocr_sentinel_b64=ppocr_sentinel,
            )
        )
    return cases


def _build_experiment_profile(*, include_cell_crops: bool, threshold: float = 0.85) -> dict[str, Any]:
    return {
        "profile_id": "experimento_tally_jev_v1",
        "schema_version": "1.0",
        "domain": "Avaliação de marcas de contagem (| = 1, L = 2, U = 3, quadrado = 4, quadrado com diagonal = 5)",
        "document_title": "Benchmark Sintético de Contagem",
        "layout": {
            "multi_block": False,
            "row_mode": "dynamic",
            "expected_rows_per_block": None,
            "block_anchor_header": "ID_ITEM",
            "footer_anchors": ["OBS"],
        },
        "columns": [
            {
                "canonical_name": "ID_ITEM",
                "aliases": ["ID_ITEM"],
                "data_type": "integer",
                "extractor": "ppocr_onnx",
                "required": True,
            },
            {
                "canonical_name": "REFERENCIA",
                "aliases": ["REFERENCIA"],
                "data_type": "integer",
                "extractor": "ppocr_onnx",
                "required": True,
            },
            {
                "canonical_name": "MARCAS",
                "aliases": ["MARCAS"],
                "data_type": "tally_square_sum",
                "extractor": "vlm_tally",
                "required": False,
                "empty_default": 0,
            },
        ],
        "validation_rules": [],
        "jev": {
            "enabled": True,
            "granularity": "row",
            "question_templates": [
                "O valor extraído {column}={parsed_value} (contagem de marcas: |=1, L=2, 3 lados=3, quadrado=4, quadrado+diagonal=5) corresponde fielmente à marcação desta célula?"
            ],
            "include_cell_crops": include_cell_crops,
        },
        "confidence_threshold": threshold,
        "export_mode": "layout_papel",
    }


def _case_to_block(case: ExperimentCase, row_idx: int) -> tuple[Any, dict[str, str]]:
    _ensure_backend_on_path()
    from app.schemas import Alert, BlockResult, CellResult, RowResult

    item_cell_id = f"b1-r{row_idx}-ID_ITEM"
    ref_cell_id = f"b1-r{row_idx}-REFERENCIA"
    marcas_cell_id = f"b1-r{row_idx}-MARCAS"

    alerts: list[Alert] = []
    if case.extracted_value > case.reference_limit:
        alerts.append(
            Alert(
                rule_id="contagem_acima_referencia",
                severity="warning",
                source="rule",
                message="Contagem extraída excede o limite de referência da linha.",
            )
        )
    if case.extracted_subgroups >= 3:
        alerts.append(
            Alert(
                rule_id="multiplos_subgrupos",
                severity="warning",
                source="rule",
                message="3 ou mais subgrupos horizontais detectados.",
            )
        )

    row = RowResult(
        row_index=row_idx,
        cells={
            "ID_ITEM": CellResult(
                cell_id=item_cell_id,
                column="ID_ITEM",
                raw_value=str(row_idx),
                parsed_value=row_idx,
                extractor_used="ppocr_onnx",
                confidence=0.97,
                extractor_confidence=0.97,
                needs_review=False,
                crop_coordinates=_CELL_BBOX,
            ),
            "REFERENCIA": CellResult(
                cell_id=ref_cell_id,
                column="REFERENCIA",
                raw_value=str(case.reference_limit),
                parsed_value=case.reference_limit,
                extractor_used="ppocr_onnx",
                confidence=0.96,
                extractor_confidence=0.96,
                needs_review=False,
                crop_coordinates=_CELL_BBOX,
            ),
            "MARCAS": CellResult(
                cell_id=marcas_cell_id,
                column="MARCAS",
                raw_value=str(case.extracted_value),
                parsed_value=case.extracted_value,
                extractor_used="vlm_tally",
                confidence=0.78,
                extractor_confidence=0.78,
                needs_review=True,
                subgroups_detected=case.extracted_subgroups,
                alerts=list(alerts),
                crop_coordinates=_CELL_BBOX,
            ),
        },
        alerts=list(alerts),
    )
    block = BlockResult(
        block_index=1,
        metadata={"amostra": case.sample_code},
        metadata_cells={},
        bbox=(0, 0, 400, 120),
        rows=[row],
    )
    crops_map = {
        item_cell_id: case.ppocr_sentinel_b64,
        ref_cell_id: case.ppocr_sentinel_b64,
        marcas_cell_id: case.tally_crop_b64,
    }
    return block, crops_map


async def _evaluate_arm(
    arm_name: str,
    cases: Sequence[ExperimentCase],
    *,
    include_cell_crops: bool,
    settings: Any,
    transport: httpx.AsyncBaseTransport | None = None,
    threshold: float = 0.85,
) -> CalibrationMetrics:
    _ensure_backend_on_path()
    from app.pipeline.jev_decider import decide_document

    profile = _build_experiment_profile(
        include_cell_crops=include_cell_crops,
        threshold=threshold,
    )
    evaluations: list[CaseEvaluation] = []
    total_jev_calls = 0
    total_crops_sent = 0
    unavailable_count = 0

    for idx, case in enumerate(cases, start=1):
        block, crops_map = _case_to_block(case, row_idx=idx)
        t0 = time.perf_counter()
        result = await decide_document(
            [block],
            profile,
            settings=settings,
            transport=transport,
            cell_crops_b64=crops_map,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        total_jev_calls += result.jev_calls
        total_crops_sent += result.crops_sent

        marcas_cell = result.blocks[0].rows[0].cells["MARCAS"]
        is_unavail = any(
            a.rule_id == "jev_unavailable" and a.source == "jev"
            for a in marcas_cell.alerts
        )
        if is_unavail:
            unavailable_count += 1

        evaluations.append(
            CaseEvaluation(
                sample_code=case.sample_code,
                is_correct=case.is_correct,
                ground_truth_value=case.ground_truth_value,
                extracted_value=case.extracted_value,
                calibrated_confidence=marcas_cell.confidence,
                needs_review=marcas_cell.needs_review,
                jev_unavailable=is_unavail,
                latency_ms=round(elapsed_ms, 2),
            )
        )

    pairs = [(ev.calibrated_confidence, 1 if ev.is_correct else 0) for ev in evaluations]
    correct_confs = [ev.calibrated_confidence for ev in evaluations if ev.is_correct]
    error_confs = [ev.calibrated_confidence for ev in evaluations if not ev.is_correct]
    error_cases = [ev for ev in evaluations if not ev.is_correct]
    detected_errors = sum(1 for ev in error_cases if ev.calibrated_confidence < threshold)

    return CalibrationMetrics(
        arm_name=arm_name,
        n_samples=len(evaluations),
        brier_score=round(compute_brier_score(pairs), 4),
        ece=round(compute_ece(pairs, n_bins=10), 4),
        mean_conf_correct=round(
            sum(correct_confs) / len(correct_confs) if correct_confs else 0.0, 4
        ),
        mean_conf_error=round(
            sum(error_confs) / len(error_confs) if error_confs else 0.0, 4
        ),
        error_recall_at_threshold=round(
            detected_errors / len(error_cases) if error_cases else 0.0, 4
        ),
        jev_calls=total_jev_calls,
        crops_sent=total_crops_sent,
        unavailable_count=unavailable_count,
        avg_latency_ms=round(
            sum(ev.latency_ms for ev in evaluations) / len(evaluations) if evaluations else 0.0,
            2,
        ),
        cases=evaluations,
    )


async def run_experiment(
    *,
    live: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
    settings: Any = None,
    threshold: float = 0.85,
) -> ExperimentReport:
    """Executa o experimento A/B (`text_only` vs `multimodal_crop`) sobre o benchmark sintético."""
    _ensure_backend_on_path()
    from app.config import Settings

    if settings is None:
        resolved_settings = Settings(MOCK_EXTERNAL_APIS=not live)
    else:
        resolved_settings = settings

    cases = build_synthetic_tally_benchmark()
    text_metrics = await _evaluate_arm(
        "text_only",
        cases,
        include_cell_crops=False,
        settings=resolved_settings,
        transport=transport,
        threshold=threshold,
    )
    mm_metrics = await _evaluate_arm(
        "multimodal_crop",
        cases,
        include_cell_crops=True,
        settings=resolved_settings,
        transport=transport,
        threshold=threshold,
    )
    return ExperimentReport(
        model=resolved_settings.JEV_MODEL_ID,
        mock_mode=resolved_settings.mock_mode,
        confidence_threshold=threshold,
        text_only=text_metrics,
        multimodal_crop=mm_metrics,
        delta_brier=round(mm_metrics.brier_score - text_metrics.brier_score, 4),
        delta_ece=round(mm_metrics.ece - text_metrics.ece, 4),
    )


def format_markdown_report(report: ExperimentReport) -> str:
    """Formata tabela Markdown reprodutível pronta para o artigo CSBC 2027 / Log de auditoria."""
    lines = [
        f"## Experimento T5.4 — `{report.model}` (mock_mode={report.mock_mode})",
        "",
        "| Braço | N | Brier Score (↓) | ECE (↓) | Conf. média (acertos) | Conf. média (erros) | Recall de erro (< limiar) | `jev_calls` | `crops_sent` | Latência média (ms) |",
        "|-------|--:|----------------:|--------:|----------------------:|--------------------:|--------------------------:|------------:|-------------:|--------------------:|",
    ]
    for arm in (report.text_only, report.multimodal_crop):
        lines.append(
            f"| `{arm.arm_name}` | {arm.n_samples} | {arm.brier_score:.4f} | {arm.ece:.4f} | "
            f"{arm.mean_conf_correct:.4f} | {arm.mean_conf_error:.4f} | "
            f"{arm.error_recall_at_threshold:.2%} | {arm.jev_calls} | {arm.crops_sent} | "
            f"{arm.avg_latency_ms:.1f} |"
        )
    lines.extend(
        [
            "",
            f"- **Δ Brier (`multimodal_crop - text_only`):** `{report.delta_brier:+.4f}`",
            f"- **Δ ECE (`multimodal_crop - text_only`):** `{report.delta_ece:+.4f}`",
        ]
    )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Experimento T5.4: compara Jev 1.14 text_only vs multimodal_crop (INV-05)."
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--mock", action="store_true", help="Executa 100% offline (padrão).")
    mode_group.add_argument(
        "--live",
        action="store_true",
        help="Executa contra OpenRouter Decisions API usando OPENROUTER_API_KEY do Settings.",
    )
    parser.add_argument(
        "--out-json",
        type=Path,
        default=None,
        help="Opcional: grava o relatório JSON completo no caminho informado.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    report = asyncio.run(run_experiment(live=bool(args.live)))
    print(format_markdown_report(report))
    if args.out_json is not None:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(
            json.dumps(report.model_dump(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
