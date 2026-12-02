"""Avaliação científica da Etapa 8: CER (jiwer), TEC, Precisão, Revocação, F1 e latência (T8.2)."""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import jiwer
from pydantic import BaseModel, Field
from tests.calibration_metrics import (
    CalibrationReport,
    evaluate_calibration,
    format_calibration_markdown,
    save_reliability_diagram_svg,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]

if TYPE_CHECKING:
    from app.schemas import DocumentResponse


def _ensure_backend_on_path() -> None:
    backend_str = str(BACKEND_DIR)
    if backend_str not in sys.path:
        sys.path.insert(0, backend_str)


class ColumnMetrics(BaseModel):
    """Métricas de extração agregadas para uma coluna canônica (ou metadado)."""

    column: str
    total_cells: int = Field(ge=0)
    exact_matches: int = Field(ge=0)
    tp: int = Field(ge=0)
    fp: int = Field(ge=0)
    fn: int = Field(ge=0)
    cer: float = Field(ge=0.0)
    tec: float = Field(ge=0.0, le=1.0)
    precision: float = Field(ge=0.0, le=1.0)
    recall: float = Field(ge=0.0, le=1.0)
    f1: float = Field(ge=0.0, le=1.0)


class StageTimingSummary(BaseModel):
    """Resumo estatístico de latência por etapa do pipeline (`timings_ms`)."""

    stage: str
    samples: int = Field(ge=0)
    mean_ms: float = Field(ge=0.0)
    min_ms: float = Field(ge=0.0)
    max_ms: float = Field(ge=0.0)
    total_ms: float = Field(ge=0.0)


class BaselineMethodSummary(BaseModel):
    """Estatísticas agregadas de um método na planilha de baseline (T8.5)."""

    method: str
    samples: int = Field(ge=0)
    mean_duration_s: float = Field(ge=0.0)
    total_duration_s: float = Field(ge=0.0)
    mean_error_rate: float = Field(ge=0.0, le=1.0)
    mean_cer: float | None = None
    mean_f1: float | None = None
    mean_cost_usd: float = Field(default=0.0, ge=0.0)


class CostPricing(BaseModel):
    """Parâmetros configuráveis de custo (Cloudflare Neurons + OpenRouter Jev 1.14) (T8.6 / INV-04)."""

    neurons_per_vlm_call: float = Field(default=150.0, ge=0.0)
    free_daily_neurons: float = Field(default=10000.0, gt=0.0)
    usd_per_1k_neurons_overage: float = Field(default=0.011, ge=0.0)
    usd_per_jev_call: float = Field(default=0.00005, ge=0.0)


class CostSummary(BaseModel):
    """Resumo agregado de consumo e custo por ficha (T8.6)."""

    documents: int = Field(ge=0)
    total_vlm_calls: int = Field(ge=0)
    total_vlm_cells: int = Field(ge=0)
    total_jev_calls: int = Field(ge=0)
    mean_vlm_calls_per_doc: float = Field(ge=0.0)
    mean_jev_calls_per_doc: float = Field(ge=0.0)
    estimated_neurons_per_doc: float = Field(ge=0.0)
    estimated_docs_per_free_day: float | None = None
    estimated_jev_usd_per_doc: float = Field(ge=0.0)
    estimated_total_usd_per_doc_overage: float = Field(ge=0.0)


class EvaluationReport(BaseModel):
    """Relatório científico consolidado para o TCC / artigo CSBC 2027 (T8.2)."""

    documents_evaluated: int = Field(ge=0)
    total_cells: int = Field(ge=0)
    exact_matches: int = Field(ge=0)
    missing_predictions: list[str] = Field(default_factory=list)
    extra_predictions: list[str] = Field(default_factory=list)
    overall_cer: float = Field(ge=0.0)
    overall_tec: float = Field(ge=0.0, le=1.0)
    overall_precision: float = Field(ge=0.0, le=1.0)
    overall_recall: float = Field(ge=0.0, le=1.0)
    overall_f1: float = Field(ge=0.0, le=1.0)
    by_column: dict[str, ColumnMetrics] = Field(default_factory=dict)
    timings_by_stage: dict[str, StageTimingSummary] = Field(default_factory=dict)
    cost_summary: CostSummary | None = None
    calibration: CalibrationReport | None = None


def compute_safe_cer(references: Sequence[str], hypotheses: Sequence[str]) -> float:
    """Calcula Character Error Rate via `jiwer.cer`, tratando listas/referências vazias."""
    if len(references) != len(hypotheses):
        raise ValueError("Referências e hipóteses devem ter o mesmo tamanho para cálculo de CER.")
    if not references:
        return 0.0
    refs = [str(item) for item in references]
    hyps = [str(item) for item in hypotheses]
    if all(r == "" for r in refs):
        return 0.0 if all(h == "" for h in hyps) else 1.0
    return float(jiwer.cer(refs, hyps))


def _compute_prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    precision = 1.0 if (tp + fp == 0 and fn == 0) else (tp / (tp + fp) if (tp + fp) > 0 else 0.0)
    recall = 1.0 if (tp + fn == 0 and fp == 0) else (tp / (tp + fn) if (tp + fn) > 0 else 0.0)
    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0.0 else 0.0
    return precision, recall, f1


def _score_bucket(
    column: str,
    refs: Sequence[str],
    hyps: Sequence[str],
) -> ColumnMetrics:
    total = len(refs)
    exact_matches = 0
    tp = 0
    fp = 0
    fn = 0

    for gt_val, pred_val in zip(refs, hyps, strict=True):
        if gt_val == pred_val:
            exact_matches += 1
            if gt_val != "":
                tp += 1
        else:
            if pred_val != "" and gt_val == "":
                fp += 1
            elif pred_val == "" and gt_val != "":
                fn += 1
            else:
                fp += 1
                fn += 1

    tec = exact_matches / total if total > 0 else 1.0
    precision, recall, f1 = _compute_prf(tp, fp, fn)
    cer = compute_safe_cer(refs, hyps)
    return ColumnMetrics(
        column=column,
        total_cells=total,
        exact_matches=exact_matches,
        tp=tp,
        fp=fp,
        fn=fn,
        cer=round(cer, 6),
        tec=round(tec, 6),
        precision=round(precision, 6),
        recall=round(recall, 6),
        f1=round(f1, 6),
    )


def compute_cost_summary(
    pred_docs: Sequence[DocumentResponse],
    *,
    pricing: CostPricing | None = None,
) -> CostSummary:
    """Calcula consumo médio de Neurons (Cloudflare) e USD/ficha (OpenRouter Jev 1.14) (T8.6)."""
    rates = pricing or CostPricing()
    n_docs = len(pred_docs)
    if n_docs == 0:
        return CostSummary(
            documents=0,
            total_vlm_calls=0,
            total_vlm_cells=0,
            total_jev_calls=0,
            mean_vlm_calls_per_doc=0.0,
            mean_jev_calls_per_doc=0.0,
            estimated_neurons_per_doc=0.0,
            estimated_docs_per_free_day=None,
            estimated_jev_usd_per_doc=0.0,
            estimated_total_usd_per_doc_overage=0.0,
        )

    total_vlm_calls = sum(int(doc.stats.vlm_calls) for doc in pred_docs)
    total_vlm_cells = sum(int(doc.stats.vlm_cells) for doc in pred_docs)
    total_jev_calls = sum(int(doc.stats.jev_calls) for doc in pred_docs)

    mean_vlm_calls = total_vlm_calls / n_docs
    mean_jev_calls = total_jev_calls / n_docs
    neurons_per_doc = mean_vlm_calls * rates.neurons_per_vlm_call
    docs_free_day = (
        round(rates.free_daily_neurons / neurons_per_doc, 2)
        if neurons_per_doc > 0.0
        else None
    )
    jev_usd_per_doc = mean_jev_calls * rates.usd_per_jev_call
    overage_vlm_usd = (neurons_per_doc / 1000.0) * rates.usd_per_1k_neurons_overage
    total_usd_overage = jev_usd_per_doc + overage_vlm_usd

    return CostSummary(
        documents=n_docs,
        total_vlm_calls=total_vlm_calls,
        total_vlm_cells=total_vlm_cells,
        total_jev_calls=total_jev_calls,
        mean_vlm_calls_per_doc=round(mean_vlm_calls, 4),
        mean_jev_calls_per_doc=round(mean_jev_calls, 4),
        estimated_neurons_per_doc=round(neurons_per_doc, 2),
        estimated_docs_per_free_day=docs_free_day,
        estimated_jev_usd_per_doc=round(jev_usd_per_doc, 6),
        estimated_total_usd_per_doc_overage=round(total_usd_overage, 6),
    )


def format_cost_markdown(cost: CostSummary) -> str:
    """Formata seção Markdown de custo operacional por ficha (T8.6)."""
    free_cap = (
        f"{cost.estimated_docs_per_free_day:.1f} fichas/dia"
        if cost.estimated_docs_per_free_day is not None
        else "ilimitado (0 chamadas VLM)"
    )
    lines = [
        "### Custo por Ficha (T8.6)",
        "",
        "| Métrica | Valor |",
        "|---------|------:|",
        f"| Fichas avaliadas | {cost.documents} |",
        f"| Chamadas VLM (`vlm_calls`/ficha) | {cost.mean_vlm_calls_per_doc:.2f} (total {cost.total_vlm_calls}, {cost.total_vlm_cells} células) |",
        f"| Neurons estimados / ficha (Cloudflare) | {cost.estimated_neurons_per_doc:.1f} |",
        f"| Capacidade no tier gratuito (10k Neurons/dia) | {free_cap} |",
        f"| Chamadas Jev (`jev_calls`/ficha) | {cost.mean_jev_calls_per_doc:.2f} (total {cost.total_jev_calls}) |",
        f"| Custo Jev / ficha (OpenRouter USD) | ${cost.estimated_jev_usd_per_doc:.5f} |",
        f"| Custo total / ficha (se exceder tier gratuito) | ${cost.estimated_total_usd_per_doc_overage:.5f} |",
    ]
    return "\n".join(lines)


def evaluate_datasets(
    gt_docs: Mapping[str, DocumentResponse],
    pred_docs: Mapping[str, DocumentResponse],
    *,
    include_metadata: bool = True,
    calibration_bins: int = 10,
) -> EvaluationReport:
    """Avalia conjuntos alinhados de ground truth vs predições do pipeline (INV-01/03/04)."""
    _ensure_backend_on_path()
    from tests.ground_truth import extract_document_cells_map

    gt_ids = set(gt_docs)
    pred_ids = set(pred_docs)
    common_ids = sorted(gt_ids & pred_ids)
    missing_predictions = sorted(gt_ids - pred_ids)
    extra_predictions = sorted(pred_ids - gt_ids)

    all_refs: list[str] = []
    all_hyps: list[str] = []
    col_refs: dict[str, list[str]] = defaultdict(list)
    col_hyps: dict[str, list[str]] = defaultdict(list)
    stage_samples: dict[str, list[float]] = defaultdict(list)

    for doc_id in common_ids:
        gt_doc = gt_docs[doc_id]
        pred_doc = pred_docs[doc_id]

        gt_map = extract_document_cells_map(gt_doc, include_metadata=include_metadata)
        pred_map = extract_document_cells_map(pred_doc, include_metadata=include_metadata)

        ordered_keys: list[tuple[Any, ...]] = list(gt_map.keys())
        for k in pred_map:
            if k not in gt_map:
                ordered_keys.append(k)

        for key in ordered_keys:
            gt_entry = gt_map.get(key)
            pred_entry = pred_map.get(key)
            col_name = (gt_entry or pred_entry)[0]  # type: ignore[index]
            gt_val = gt_entry[2] if gt_entry is not None else ""
            pred_val = pred_entry[2] if pred_entry is not None else ""

            all_refs.append(gt_val)
            all_hyps.append(pred_val)
            col_refs[col_name].append(gt_val)
            col_hyps[col_name].append(pred_val)

        for stage, raw_ms in pred_doc.stats.timings_ms.items():
            stage_samples[str(stage)].append(float(raw_ms))

    by_column: dict[str, ColumnMetrics] = {}
    for col_name, refs_list in col_refs.items():
        by_column[col_name] = _score_bucket(col_name, refs_list, col_hyps[col_name])

    overall = _score_bucket("ALL", all_refs, all_hyps)

    timings_by_stage: dict[str, StageTimingSummary] = {}
    for stage, values in stage_samples.items():
        total_ms = sum(values)
        count = len(values)
        timings_by_stage[stage] = StageTimingSummary(
            stage=stage,
            samples=count,
            mean_ms=round(total_ms / count, 2) if count > 0 else 0.0,
            min_ms=round(min(values), 2) if count > 0 else 0.0,
            max_ms=round(max(values), 2) if count > 0 else 0.0,
            total_ms=round(total_ms, 2),
        )

    evaluated_pred_docs = [pred_docs[doc_id] for doc_id in common_ids]
    cost_summary = compute_cost_summary(evaluated_pred_docs)
    calibration = evaluate_calibration(
        gt_docs,
        pred_docs,
        include_metadata=include_metadata,
        n_bins=calibration_bins,
    )

    return EvaluationReport(
        documents_evaluated=len(common_ids),
        total_cells=overall.total_cells,
        exact_matches=overall.exact_matches,
        missing_predictions=missing_predictions,
        extra_predictions=extra_predictions,
        overall_cer=overall.cer,
        overall_tec=overall.tec,
        overall_precision=overall.precision,
        overall_recall=overall.recall,
        overall_f1=overall.f1,
        by_column=by_column,
        timings_by_stage=timings_by_stage,
        cost_summary=cost_summary,
        calibration=calibration,
    )


def evaluate_document_pair(
    gt_doc: DocumentResponse,
    pred_doc: DocumentResponse,
    *,
    include_metadata: bool = True,
    calibration_bins: int = 10,
) -> EvaluationReport:
    """Atalho para avaliar um único par `(ground_truth, prediction)`."""
    doc_key = gt_doc.job_id
    return evaluate_datasets(
        {doc_key: gt_doc},
        {doc_key: pred_doc},
        include_metadata=include_metadata,
        calibration_bins=calibration_bins,
    )


def load_documents_from_path(path: Path) -> dict[str, DocumentResponse]:
    """Carrega um único arquivo JSON ou diretório de arquivos `*.json` indexados pelo stem."""
    _ensure_backend_on_path()
    from tests.ground_truth import load_ground_truth_file

    if path.is_file():
        return {path.stem: load_ground_truth_file(path)}
    if path.is_dir():
        docs: dict[str, DocumentResponse] = {}
        for json_file in sorted(path.glob("*.json")):
            docs[json_file.stem] = load_ground_truth_file(json_file)
        return docs
    raise FileNotFoundError(f"Caminho de avaliação não encontrado: {path}")


def format_report_markdown(report: EvaluationReport) -> str:
    """Formata o relatório científico em Markdown (métricas por coluna + tempo por etapa)."""
    lines = [
        "## Avaliação Científica — Etapa 8 (T8.2)",
        "",
        f"- Documentos avaliados: **{report.documents_evaluated}** (ausentes: {len(report.missing_predictions)}, extras: {len(report.extra_predictions)})",
        f"- Células totais: **{report.total_cells}** (acertos exatos: **{report.exact_matches}**)",
        f"- Global: **CER={report.overall_cer:.4f}** · **TEC={report.overall_tec:.2%}** · **Precisão={report.overall_precision:.4f}** · **Revocação={report.overall_recall:.4f}** · **F1={report.overall_f1:.4f}**",
        "",
        "| Coluna | Células | Exatos | CER (↓) | TEC (↑) | Precisão | Revocação | F1 (↑) |",
        "|--------|--------:|-------:|--------:|--------:|---------:|----------:|-------:|",
    ]
    for col_name, m in report.by_column.items():
        lines.append(
            f"| `{col_name}` | {m.total_cells} | {m.exact_matches} | "
            f"{m.cer:.4f} | {m.tec:.2%} | {m.precision:.4f} | {m.recall:.4f} | {m.f1:.4f} |"
        )
    lines.append(
        f"| **ALL** | **{report.total_cells}** | **{report.exact_matches}** | "
        f"**{report.overall_cer:.4f}** | **{report.overall_tec:.2%}** | "
        f"**{report.overall_precision:.4f}** | **{report.overall_recall:.4f}** | **{report.overall_f1:.4f}** |"
    )

    if report.timings_by_stage:
        lines.extend(
            [
                "",
                "### Tempo por Etapa (`timings_ms`)",
                "",
                "| Etapa | Amostras | Média (ms) | Mín (ms) | Máx (ms) |",
                "|-------|---------:|-----------:|---------:|---------:|",
            ]
        )
        for stage, t in report.timings_by_stage.items():
            lines.append(
                f"| `{stage}` | {t.samples} | {t.mean_ms:.2f} | {t.min_ms:.2f} | {t.max_ms:.2f} |"
            )

    if report.cost_summary is not None:
        lines.extend(["", format_cost_markdown(report.cost_summary)])

    if report.calibration is not None:
        lines.extend(["", format_calibration_markdown(report.calibration)])

    return "\n".join(lines)


def format_report_csv(report: EvaluationReport, *, delimiter: str = ";") -> str:
    """Formata métricas por coluna e agregado global em CSV determinístico."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
    writer.writerow(
        [
            "column",
            "total_cells",
            "exact_matches",
            "tp",
            "fp",
            "fn",
            "cer",
            "tec",
            "precision",
            "recall",
            "f1",
        ]
    )
    for col_name, m in report.by_column.items():
        writer.writerow(
            [
                col_name,
                m.total_cells,
                m.exact_matches,
                m.tp,
                m.fp,
                m.fn,
                f"{m.cer:.6f}",
                f"{m.tec:.6f}",
                f"{m.precision:.6f}",
                f"{m.recall:.6f}",
                f"{m.f1:.6f}",
            ]
        )
    tp_all = sum(m.tp for m in report.by_column.values())
    fp_all = sum(m.fp for m in report.by_column.values())
    fn_all = sum(m.fn for m in report.by_column.values())
    writer.writerow(
        [
            "ALL",
            report.total_cells,
            report.exact_matches,
            tp_all,
            fp_all,
            fn_all,
            f"{report.overall_cer:.6f}",
            f"{report.overall_tec:.6f}",
            f"{report.overall_precision:.6f}",
            f"{report.overall_recall:.6f}",
            f"{report.overall_f1:.6f}",
        ]
    )
    return buf.getvalue()


def main(argv: Sequence[str] | None = None) -> int:
    _ensure_backend_on_path()
    from tests.ground_truth import load_ground_truth_file

    parser = argparse.ArgumentParser(
        description="CLI de avaliação científica (CER/TEC/Precisão/Revocação/F1 e tempo por etapa)."
    )
    parser.add_argument("--gt", type=Path, required=True, help="Arquivo ou diretório de ground truth.")
    parser.add_argument("--pred", type=Path, required=True, help="Arquivo ou diretório de predições.")
    parser.add_argument(
        "--format",
        choices=("markdown", "csv", "json"),
        default="markdown",
        help="Formato de saída (padrão: markdown).",
    )
    parser.add_argument("--out", type=Path, default=None, help="Opcional: grava saída em arquivo.")
    parser.add_argument(
        "--no-metadata",
        action="store_true",
        help="Ignora `metadata_cells` na comparação.",
    )
    parser.add_argument(
        "--reliability-svg",
        type=Path,
        default=None,
        help="Opcional: grava o gráfico SVG do diagrama de confiabilidade (T8.3).",
    )
    parser.add_argument(
        "--calibration-bins",
        type=int,
        default=10,
        help="Número de bins para ECE/diagrama de confiabilidade (padrão: 10).",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    include_metadata = not bool(args.no_metadata)
    cal_bins = max(1, int(args.calibration_bins))
    if args.gt.is_file() and args.pred.is_file():
        gt_doc = load_ground_truth_file(args.gt)
        pred_doc = load_ground_truth_file(args.pred)
        report = evaluate_document_pair(
            gt_doc,
            pred_doc,
            include_metadata=include_metadata,
            calibration_bins=cal_bins,
        )
    else:
        gt_docs = load_documents_from_path(args.gt)
        pred_docs = load_documents_from_path(args.pred)
        report = evaluate_datasets(
            gt_docs,
            pred_docs,
            include_metadata=include_metadata,
            calibration_bins=cal_bins,
        )

    if args.reliability_svg is not None and report.calibration is not None:
        save_reliability_diagram_svg(report.calibration, args.reliability_svg)

    if args.format == "csv":
        rendered = format_report_csv(report)
    elif args.format == "json":
        rendered = json.dumps(report.model_dump(), ensure_ascii=False, indent=2) + "\n"
    else:
        rendered = format_report_markdown(report) + "\n"

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


def _parse_ptbr_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    return float(cleaned.replace(",", "."))


def summarize_baseline_csv(
    path: Path,
    *,
    delimiter: str = ";",
) -> dict[str, BaselineMethodSummary]:
    """Lê a planilha de baseline (UTF-8/BOM, `;`, decimal `,` ou `.`) e agrega por método (T8.5)."""
    raw_text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(io.StringIO(raw_text), delimiter=delimiter)
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)

    for row in reader:
        ficha_id = str(row.get("ficha_id") or "").strip()
        method = str(row.get("metodo") or "").strip()
        if not ficha_id or ficha_id.startswith("#") or not method:
            continue
        grouped[method].append(row)

    summaries: dict[str, BaselineMethodSummary] = {}
    for method, rows in grouped.items():
        durations: list[float] = []
        error_rates: list[float] = []
        cers: list[float] = []
        f1s: list[float] = []
        costs: list[float] = []

        for row in rows:
            dur = _parse_ptbr_float(row.get("duracao_s"))
            if dur is not None:
                durations.append(dur)

            total_cells = _parse_ptbr_float(row.get("total_celulas"))
            err_cells = _parse_ptbr_float(row.get("erros_celulas"))
            if total_cells is not None and total_cells > 0 and err_cells is not None:
                error_rates.append(err_cells / total_cells)

            cer_val = _parse_ptbr_float(row.get("cer"))
            if cer_val is not None:
                cers.append(cer_val)

            f1_val = _parse_ptbr_float(row.get("f1"))
            if f1_val is not None:
                f1s.append(f1_val)

            cost_val = _parse_ptbr_float(row.get("custo_usd"))
            costs.append(cost_val if cost_val is not None else 0.0)

        n = len(rows)
        total_dur = sum(durations)
        summaries[method] = BaselineMethodSummary(
            method=method,
            samples=n,
            mean_duration_s=round(total_dur / len(durations), 4) if durations else 0.0,
            total_duration_s=round(total_dur, 4),
            mean_error_rate=round(sum(error_rates) / len(error_rates), 4) if error_rates else 0.0,
            mean_cer=round(sum(cers) / len(cers), 4) if cers else None,
            mean_f1=round(sum(f1s) / len(f1s), 4) if f1s else None,
            mean_cost_usd=round(sum(costs) / len(costs), 6) if costs else 0.0,
        )

    return summaries


def format_baseline_markdown(summary: Mapping[str, BaselineMethodSummary]) -> str:
    """Formata tabela Markdown comparativa de baseline operacional (T8.5)."""
    lines = [
        "## Baseline Comparativo — Manual + ChatGPT vs. Pipeline (T8.5)",
        "",
        "| Método | Fichas | Tempo médio (s) | Taxa erro média | CER médio | F1 médio | Custo médio (USD) |",
        "|--------|-------:|----------------:|----------------:|----------:|---------:|------------------:|",
    ]
    for method, m in summary.items():
        cer_str = f"{m.mean_cer:.4f}" if m.mean_cer is not None else "—"
        f1_str = f"{m.mean_f1:.4f}" if m.mean_f1 is not None else "—"
        lines.append(
            f"| `{method}` | {m.samples} | {m.mean_duration_s:.1f} | "
            f"{m.mean_error_rate:.2%} | {cer_str} | {f1_str} | ${m.mean_cost_usd:.5f} |"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
