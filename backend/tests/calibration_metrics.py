"""Métricas de calibração (ECE/Brier/MCE), eficiência HITL e gráfico SVG (T8.3).

Implementado exclusivamente em Python puro stdlib + Pydantic (zero `matplotlib`,
`scikit-learn` ou `scipy`, preservando INV-08), com SVG vetorial autocontido
sem recursos externos (INV-05).
"""

from __future__ import annotations

import html
import math
import os
import tempfile
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from app.schemas import CellResult, DocumentResponse


class CalibrationBin(BaseModel):
    """Intervalo de confiança do diagrama de confiabilidade."""

    bin_index: int = Field(ge=0)
    lower: float = Field(ge=0.0, le=1.0)
    upper: float = Field(ge=0.0, le=1.0)
    count: int = Field(default=0, ge=0)
    avg_confidence: float | None = None
    avg_accuracy: float | None = None
    gap: float = Field(default=0.0, ge=0.0, le=1.0)


class FlaggingEfficiency(BaseModel):
    """Eficiência da revisão seletiva HITL: células sinalizadas × erros capturados."""

    total_cells: int = Field(ge=0)
    total_errors: int = Field(ge=0)
    flagged_cells: int = Field(ge=0)
    errors_captured: int = Field(ge=0)
    missed_errors: int = Field(ge=0)
    flagged_rate: float = Field(ge=0.0, le=1.0)
    error_capture_rate: float = Field(ge=0.0, le=1.0)
    flag_precision: float = Field(ge=0.0, le=1.0)
    review_effort_saved: float = Field(ge=0.0, le=1.0)


class CalibrationReport(BaseModel):
    """Relatório de calibração (ECE/Brier/MCE) e revisão seletiva para o artigo (T8.3)."""

    n_cells: int = Field(ge=0)
    n_bins: int = Field(ge=1)
    brier_score: float = Field(ge=0.0, le=1.0)
    ece: float = Field(ge=0.0, le=1.0)
    mce: float = Field(ge=0.0, le=1.0)
    extractor_brier_score: float | None = None
    extractor_ece: float | None = None
    bins: list[CalibrationBin] = Field(default_factory=list)
    flagging: FlaggingEfficiency
    by_extractor: dict[str, dict[str, float | int]] = Field(default_factory=dict)


def _clamp_prob(raw: float) -> float:
    val = float(raw)
    if not math.isfinite(val):
        return 0.0
    return max(0.0, min(1.0, val))


def compute_brier_score(pairs: Sequence[tuple[float, int]]) -> float:
    """Calcula o Brier Score médio: `(1/N) * sum((p_i - y_i)^2)`."""
    if not pairs:
        return 0.0
    total = sum((_clamp_prob(prob) - float(int(label))) ** 2 for prob, label in pairs)
    return total / len(pairs)


def compute_calibration_bins(
    pairs: Sequence[tuple[float, int]],
    *,
    n_bins: int = 10,
) -> tuple[list[CalibrationBin], float, float]:
    """Agrupa pares `(confidence, is_correct)` em bins uniformes e calcula `(bins, ECE, MCE)`."""
    if n_bins < 1:
        raise ValueError("n_bins deve ser >= 1.")

    buckets: list[list[tuple[float, int]]] = [[] for _ in range(n_bins)]
    for prob, label in pairs:
        clamped = _clamp_prob(prob)
        idx = min(n_bins - 1, int(clamped * n_bins))
        buckets[idx].append((clamped, 1 if int(label) else 0))

    n_total = len(pairs)
    bins: list[CalibrationBin] = []
    ece = 0.0
    mce = 0.0

    for idx in range(n_bins):
        lower = round(idx / n_bins, 6)
        upper = round((idx + 1) / n_bins, 6)
        bucket = buckets[idx]
        if not bucket:
            bins.append(
                CalibrationBin(
                    bin_index=idx,
                    lower=lower,
                    upper=upper,
                    count=0,
                    avg_confidence=None,
                    avg_accuracy=None,
                    gap=0.0,
                )
            )
            continue

        avg_conf = sum(p for p, _ in bucket) / len(bucket)
        avg_acc = sum(y for _, y in bucket) / len(bucket)
        gap = abs(avg_acc - avg_conf)
        if n_total > 0:
            ece += (len(bucket) / n_total) * gap
        mce = max(mce, gap)
        bins.append(
            CalibrationBin(
                bin_index=idx,
                lower=lower,
                upper=upper,
                count=len(bucket),
                avg_confidence=round(avg_conf, 6),
                avg_accuracy=round(avg_acc, 6),
                gap=round(gap, 6),
            )
        )

    return bins, round(ece, 6), round(mce, 6)


def _extract_pred_cells_map(
    doc: DocumentResponse,
    *,
    include_metadata: bool = True,
) -> dict[tuple[Any, ...], CellResult]:
    cells: dict[tuple[Any, ...], CellResult] = {}
    for block in doc.blocks:
        if include_metadata:
            for field, meta_cell in block.metadata_cells.items():
                cells[("meta", block.block_index, str(field))] = meta_cell
        for row in block.rows:
            for col_name, cell in row.cells.items():
                cells[("cell", block.block_index, row.row_index, str(col_name))] = cell
    return cells


def evaluate_calibration(
    gt_docs: Mapping[str, DocumentResponse],
    pred_docs: Mapping[str, DocumentResponse],
    *,
    include_metadata: bool = True,
    n_bins: int = 10,
) -> CalibrationReport:
    """Avalia calibração de `confidence` (ECE/Brier/MCE) e eficiência de revisão HITL (T8.3)."""
    from tests.ground_truth import canonical_cell_value, extract_document_cells_map

    common_ids = sorted(set(gt_docs) & set(pred_docs))

    pairs_final: list[tuple[float, int]] = []
    pairs_extractor: list[tuple[float, int]] = []
    pairs_by_extractor: dict[str, list[tuple[float, int]]] = defaultdict(list)

    total_cells_flag = 0
    total_errors = 0
    flagged_cells = 0
    errors_captured = 0
    missed_errors = 0

    for doc_id in common_ids:
        gt_map = extract_document_cells_map(gt_docs[doc_id], include_metadata=include_metadata)
        pred_cells = _extract_pred_cells_map(pred_docs[doc_id], include_metadata=include_metadata)

        ordered_keys: list[tuple[Any, ...]] = list(gt_map.keys())
        for k in pred_cells:
            if k not in gt_map:
                ordered_keys.append(k)

        for key in ordered_keys:
            gt_entry = gt_map.get(key)
            pred_cell = pred_cells.get(key)
            gt_val = gt_entry[2] if gt_entry is not None else ""

            total_cells_flag += 1
            if pred_cell is None:
                # Célula esperada no GT mas ausente na predição -> erro não sinalizado (INV-03)
                if gt_val != "":
                    total_errors += 1
                    missed_errors += 1
                continue

            pred_val = canonical_cell_value(pred_cell)
            is_correct = 1 if pred_val == gt_val else 0

            pairs_final.append((pred_cell.confidence, is_correct))
            pairs_by_extractor[str(pred_cell.extractor_used)].append(
                (pred_cell.confidence, is_correct)
            )
            if pred_cell.extractor_confidence is not None:
                pairs_extractor.append((pred_cell.extractor_confidence, is_correct))

            if pred_cell.needs_review:
                flagged_cells += 1
            if not is_correct:
                total_errors += 1
                if pred_cell.needs_review:
                    errors_captured += 1
                else:
                    missed_errors += 1

    bins, ece, mce = compute_calibration_bins(pairs_final, n_bins=n_bins)
    brier = round(compute_brier_score(pairs_final), 6)

    ext_brier: float | None = None
    ext_ece: float | None = None
    if pairs_extractor:
        ext_brier = round(compute_brier_score(pairs_extractor), 6)
        _, ext_ece_val, _ = compute_calibration_bins(pairs_extractor, n_bins=n_bins)
        ext_ece = round(ext_ece_val, 6)

    by_extractor: dict[str, dict[str, float | int]] = {}
    for ext_name, ext_pairs in sorted(pairs_by_extractor.items()):
        _, e_ece, e_mce = compute_calibration_bins(ext_pairs, n_bins=n_bins)
        by_extractor[ext_name] = {
            "n_cells": len(ext_pairs),
            "brier_score": round(compute_brier_score(ext_pairs), 6),
            "ece": round(e_ece, 6),
            "mce": round(e_mce, 6),
        }

    flagged_rate = flagged_cells / total_cells_flag if total_cells_flag > 0 else 0.0
    error_capture_rate = errors_captured / total_errors if total_errors > 0 else 1.0
    if flagged_cells == 0:
        flag_precision = 1.0 if total_errors == 0 else 0.0
    else:
        flag_precision = errors_captured / flagged_cells

    flagging = FlaggingEfficiency(
        total_cells=total_cells_flag,
        total_errors=total_errors,
        flagged_cells=flagged_cells,
        errors_captured=errors_captured,
        missed_errors=missed_errors,
        flagged_rate=round(flagged_rate, 6),
        error_capture_rate=round(error_capture_rate, 6),
        flag_precision=round(flag_precision, 6),
        review_effort_saved=round(max(0.0, 1.0 - flagged_rate), 6),
    )

    return CalibrationReport(
        n_cells=len(pairs_final),
        n_bins=n_bins,
        brier_score=brier,
        ece=ece,
        mce=mce,
        extractor_brier_score=ext_brier,
        extractor_ece=ext_ece,
        bins=bins,
        flagging=flagging,
        by_extractor=by_extractor,
    )


def render_reliability_diagram_svg(
    report: CalibrationReport,
    *,
    title: str = "Diagrama de Confiabilidade",
    width: int = 680,
    height: int = 440,
) -> str:
    """Renderiza gráfico vetorial SVG 1.1 autocontido (zero `matplotlib` / zero CDNs)."""
    safe_title = html.escape(title)
    margin_left = 68
    margin_right = 28
    margin_top = 64
    plot_h = 230
    hist_top = margin_top + plot_h + 44
    hist_h = 62
    plot_w = max(200, width - margin_left - margin_right)
    n_bins = max(1, len(report.bins) or report.n_bins)
    bar_slot = plot_w / n_bins
    max_count = max((b.count for b in report.bins), default=1) or 1

    subtitle = (
        f"N={report.n_cells} | ECE={report.ece:.4f} | Brier={report.brier_score:.4f} | "
        f"MCE={report.mce:.4f} | Sinalizadas={report.flagging.flagged_rate:.1%} | "
        f"Erros capturados={report.flagging.error_capture_rate:.1%}"
    )

    parts: list[str] = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-label="{safe_title}">'
        ),
        (
            "<style>"
            "text { font-family: 'Fira Sans', system-ui, -apple-system, sans-serif; fill: #1f2937; }"
            ".mono { font-family: 'Fira Code', monospace; }"
            ".grid { stroke: #e5e7eb; stroke-width: 1; }"
            ".axis { stroke: #374151; stroke-width: 1.5; }"
            ".diag { stroke: #6b7280; stroke-width: 1.5; stroke-dasharray: 6 4; }"
            ".bar-acc { fill: #2563eb; fill-opacity: 0.78; stroke: #1d4ed8; stroke-width: 1; }"
            ".bar-gap { fill: #ef4444; fill-opacity: 0.25; stroke: #dc2626; stroke-width: 1; stroke-dasharray: 3 2; }"
            ".bar-hist { fill: #0f766e; fill-opacity: 0.7; }"
            "</style>"
        ),
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{margin_left}" y="28" font-size="16" font-weight="700">{safe_title}</text>',
        f'<text x="{margin_left}" y="47" font-size="11" class="mono" fill="#4b5563">{html.escape(subtitle)}</text>',
    ]

    # Grade e ticks (0.0 .. 1.0)
    for step in range(6):
        frac = step / 5.0
        y = margin_top + plot_h - frac * plot_h
        x = margin_left + frac * plot_w
        parts.append(
            f'<line x1="{margin_left}" y1="{y:.1f}" x2="{margin_left + plot_w}" y2="{y:.1f}" class="grid"/>'
        )
        parts.append(
            f'<text x="{margin_left - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="10" class="mono">{frac:.1f}</text>'
        )
        parts.append(
            f'<text x="{x:.1f}" y="{margin_top + plot_h + 16}" text-anchor="middle" font-size="10" class="mono">{frac:.1f}</text>'
        )

    # Eixos principais e diagonal perfeita y=x
    parts.append(
        f'<line x1="{margin_left}" y1="{margin_top}" x2="{margin_left}" y2="{margin_top + plot_h}" class="axis"/>'
    )
    parts.append(
        f'<line x1="{margin_left}" y1="{margin_top + plot_h}" x2="{margin_left + plot_w}" y2="{margin_top + plot_h}" class="axis"/>'
    )
    parts.append(
        f'<line x1="{margin_left}" y1="{margin_top + plot_h}" x2="{margin_left + plot_w}" y2="{margin_top}" class="diag"/>'
    )

    # Barras de acurácia, gap de calibração e histograma inferior
    for b in report.bins:
        bx = margin_left + b.bin_index * bar_slot + 2.0
        bw = max(2.0, bar_slot - 4.0)
        if b.count > 0 and b.avg_accuracy is not None and b.avg_confidence is not None:
            acc_h = b.avg_accuracy * plot_h
            acc_y = margin_top + plot_h - acc_h
            parts.append(
                f'<rect x="{bx:.1f}" y="{acc_y:.1f}" width="{bw:.1f}" height="{acc_h:.1f}" class="bar-acc">'
                f"<title>Bin [{b.lower:.1f}, {b.upper:.1f}]: n={b.count}, conf={b.avg_confidence:.3f}, acc={b.avg_accuracy:.3f}</title>"
                "</rect>"
            )
            low_y_val = min(b.avg_accuracy, b.avg_confidence)
            high_y_val = max(b.avg_accuracy, b.avg_confidence)
            gap_h = (high_y_val - low_y_val) * plot_h
            if gap_h >= 0.5:
                gap_y = margin_top + plot_h - high_y_val * plot_h
                parts.append(
                    f'<rect x="{bx:.1f}" y="{gap_y:.1f}" width="{bw:.1f}" height="{gap_h:.1f}" class="bar-gap"/>'
                )

            h_bar = (b.count / max_count) * hist_h
            h_y = hist_top + hist_h - h_bar
            parts.append(
                f'<rect x="{bx:.1f}" y="{h_y:.1f}" width="{bw:.1f}" height="{h_bar:.1f}" class="bar-hist"/>'
            )

    # Eixos do histograma e rótulos
    parts.append(
        f'<line x1="{margin_left}" y1="{hist_top + hist_h}" x2="{margin_left + plot_w}" y2="{hist_top + hist_h}" class="axis"/>'
    )
    parts.append(
        f'<text x="{margin_left + plot_w / 2:.1f}" y="{margin_top + plot_h + 32}" text-anchor="middle" font-size="11">Confiança prevista (confidence)</text>'
    )
    parts.append(
        f'<text x="18" y="{margin_top + plot_h / 2:.1f}" text-anchor="middle" font-size="11" '
        f'transform="rotate(-90 18 {margin_top + plot_h / 2:.1f})">Acurácia observada</text>'
    )
    parts.append(
        f'<text x="{margin_left}" y="{hist_top - 6}" font-size="10" fill="#4b5563">Distribuição de amostras por bin (máx={max_count})</text>'
    )
    parts.append("</svg>\n")
    return "\n".join(parts)


def save_reliability_diagram_svg(
    report: CalibrationReport,
    path: Path,
    **kwargs: Any,
) -> Path:
    """Salva atomicamente o diagrama de confiabilidade SVG em UTF-8."""
    svg_text = render_reliability_diagram_svg(report, **kwargs)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".rel_", suffix=".svg.tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(svg_text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return path


def format_calibration_markdown(report: CalibrationReport) -> str:
    """Formata métricas de calibração e eficiência de revisão seletiva em Markdown (T8.3)."""
    f = report.flagging
    ext_brier_str = f"{report.extractor_brier_score:.4f}" if report.extractor_brier_score is not None else "—"
    ext_ece_str = f"{report.extractor_ece:.4f}" if report.extractor_ece is not None else "—"

    lines = [
        "### Calibração e Revisão Seletiva (T8.3)",
        "",
        "| Métrica | Valor |",
        "|---------|------:|",
        f"| Células calibradas (`n_cells`) | {report.n_cells} |",
        f"| Brier Score final (↓) | {report.brier_score:.4f} |",
        f"| ECE final (↓) | {report.ece:.4f} |",
        f"| MCE final (↓) | {report.mce:.4f} |",
        f"| Brier Score extrator (pré-Jev) | {ext_brier_str} |",
        f"| ECE extrator (pré-Jev) | {ext_ece_str} |",
        f"| Taxa de células sinalizadas (`needs_review`) | {f.flagged_rate:.2%} ({f.flagged_cells}/{f.total_cells}) |",
        f"| Erros capturados na revisão seletiva | {f.error_capture_rate:.2%} ({f.errors_captured}/{f.total_errors}) |",
        f"| Erros silenciosos não sinalizados (`missed_errors`) | {f.missed_errors} |",
        f"| Precisão da sinalização (`flag_precision`) | {f.flag_precision:.2%} |",
        f"| Esforço de revisão poupado | {f.review_effort_saved:.2%} |",
    ]
    return "\n".join(lines)
