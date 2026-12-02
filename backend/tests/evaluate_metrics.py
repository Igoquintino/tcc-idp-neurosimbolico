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


def evaluate_datasets(
    gt_docs: Mapping[str, DocumentResponse],
    pred_docs: Mapping[str, DocumentResponse],
    *,
    include_metadata: bool = True,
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
    )


def evaluate_document_pair(
    gt_doc: DocumentResponse,
    pred_doc: DocumentResponse,
    *,
    include_metadata: bool = True,
) -> EvaluationReport:
    """Atalho para avaliar um único par `(ground_truth, prediction)`."""
    doc_key = gt_doc.job_id
    return evaluate_datasets(
        {doc_key: gt_doc},
        {doc_key: pred_doc},
        include_metadata=include_metadata,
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
    args = parser.parse_args(list(argv) if argv is not None else None)

    include_metadata = not bool(args.no_metadata)
    if args.gt.is_file() and args.pred.is_file():
        gt_doc = load_ground_truth_file(args.gt)
        pred_doc = load_ground_truth_file(args.pred)
        report = evaluate_document_pair(gt_doc, pred_doc, include_metadata=include_metadata)
    else:
        gt_docs = load_documents_from_path(args.gt)
        pred_docs = load_documents_from_path(args.pred)
        report = evaluate_datasets(gt_docs, pred_docs, include_metadata=include_metadata)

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


if __name__ == "__main__":
    raise SystemExit(main())
