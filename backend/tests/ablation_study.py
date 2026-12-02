"""Estudo científico de Ablation (T8.4) com auditoria estrita de Provenance (INV-09).

Suporta avaliação comparativa de variantes nomeadas (`full`, `no_symbolic`,
`no_jev`, `vlm_all`, `cnn_light` opcional [Log #10] e variantes extensíveis como
`full_jev_crops` [Log #37]), derivação contrafactual determinística offline das
variantes `(a) no_symbolic` e `(b) no_jev` a partir de execuções `full` sem mutar
`raw_value` (INV-01/02) e emissão de relatórios Markdown/CSV/JSON.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

BACKEND_DIR = Path(__file__).resolve().parents[1]

if TYPE_CHECKING:
    from app.schemas import DocumentResponse
    from tests.evaluate_metrics import CostPricing

CANONICAL_ABLATION_VARIANTS: dict[str, dict[str, Any]] = {
    "full": {
        "label": "Pipeline Neuro-Simbólico Completo",
        "optional": False,
        "lgpd_exposure": "Baixa (apenas recortes anônimos vlm_tally)",
    },
    "no_symbolic": {
        "label": "(a) Sem camada simbólica",
        "optional": False,
        "lgpd_exposure": "Baixa (apenas recortes anônimos vlm_tally)",
    },
    "no_jev": {
        "label": "(b) Sem Jev 1.14",
        "optional": False,
        "lgpd_exposure": "Baixa (apenas recortes anônimos vlm_tally)",
    },
    "vlm_all": {
        "label": "(c) VLM para tudo",
        "optional": False,
        "lgpd_exposure": "Elevada (todas as células enviadas à VLM em nuvem; redigir PII)",
    },
    "cnn_light": {
        "label": "(d) CNN leve ONNX (Log #10, opcional)",
        "optional": True,
        "lgpd_exposure": "Mínima (inferência 100% local)",
    },
    "full_jev_crops": {
        "label": "Completo + recorte vlm_tally no Jev (Log #37)",
        "optional": True,
        "lgpd_exposure": "Baixa (recortes vlm_tally >=512px sem periféricos)",
    },
}

_SYMBOLIC_ALERT_SOURCES = frozenset({"regex", "rule"})


def _ensure_backend_on_path() -> None:
    backend_str = str(BACKEND_DIR)
    if backend_str not in sys.path:
        sys.path.insert(0, backend_str)


class ProvenanceAudit(BaseModel):
    """Auditoria consolidada de reprodutibilidade (`Provenance`) de uma variante (INV-09)."""

    variant_id: str
    documents: int = Field(ge=0)
    pipeline_versions: list[str] = Field(default_factory=list)
    profile_ids: list[str] = Field(default_factory=list)
    profile_sha256s: list[str] = Field(default_factory=list)
    vlm_models: list[str] = Field(default_factory=list)
    jev_models: list[str] = Field(default_factory=list)
    ocr_models_digests: list[str] = Field(default_factory=list)
    seeds: list[int] = Field(default_factory=list)
    temperatures: list[float] = Field(default_factory=list)
    mock_modes: list[bool] = Field(default_factory=list)
    consistent: bool = True
    warnings: list[str] = Field(default_factory=list)


class AblationDelta(BaseModel):
    """Diferença (`variante - baseline`) nas métricas científicas e operacionais."""

    baseline_variant: str
    delta_cer: float
    delta_tec: float
    delta_f1: float
    delta_brier: float
    delta_ece: float
    delta_flagged_rate: float
    delta_error_capture_rate: float
    delta_missed_errors: int
    delta_neurons_per_doc: float
    delta_jev_usd_per_doc: float
    delta_latency_ms: float


class AblationVariantSummary(BaseModel):
    """Resumo consolidado de uma variante no estudo de ablation (T8.4)."""

    variant_id: str
    label: str
    derivation_mode: str = "recorded"
    lgpd_exposure: str
    documents_evaluated: int = Field(ge=0)
    missing_predictions: list[str] = Field(default_factory=list)
    extra_predictions: list[str] = Field(default_factory=list)
    total_cells: int = Field(ge=0)
    overall_cer: float = Field(ge=0.0)
    overall_tec: float = Field(ge=0.0, le=1.0)
    overall_precision: float = Field(ge=0.0, le=1.0)
    overall_recall: float = Field(ge=0.0, le=1.0)
    overall_f1: float = Field(ge=0.0, le=1.0)
    brier_score: float = Field(ge=0.0, le=1.0)
    ece: float = Field(ge=0.0, le=1.0)
    mce: float = Field(ge=0.0, le=1.0)
    flagged_rate: float = Field(ge=0.0, le=1.0)
    error_capture_rate: float = Field(ge=0.0, le=1.0)
    missed_errors: int = Field(ge=0)
    review_effort_saved: float = Field(ge=0.0, le=1.0)
    mean_vlm_calls_per_doc: float = Field(ge=0.0)
    mean_jev_calls_per_doc: float = Field(ge=0.0)
    estimated_neurons_per_doc: float = Field(ge=0.0)
    estimated_jev_usd_per_doc: float = Field(ge=0.0)
    estimated_total_usd_per_doc_overage: float = Field(ge=0.0)
    mean_total_latency_ms: float = Field(ge=0.0)
    provenance: ProvenanceAudit
    delta_vs_baseline: AblationDelta | None = None


class AblationReport(BaseModel):
    """Relatório comparativo consolidado do estudo de ablation (T8.4 / INV-09)."""

    baseline_variant: str
    ablation_manifest_sha256: str
    variants: list[AblationVariantSummary] = Field(default_factory=list)
    optional_variants_skipped: list[str] = Field(default_factory=list)
    provenance_consistent: bool = True
    warnings: list[str] = Field(default_factory=list)


def _hash_canonical_json(payload: Any) -> str:
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def derive_ablation_variant(
    doc: DocumentResponse,
    variant: str,
    *,
    confidence_threshold: float = 0.85,
    required_columns: frozenset[str] = frozenset(),
) -> DocumentResponse:
    """Deriva deterministicamente `(a) no_symbolic` ou `(b) no_jev` a partir de `full`.

    Nunca muta o documento original nem altera `raw_value`, `parsed_value` ou
    `human_value` (INV-01 / INV-02).
    """
    _ensure_backend_on_path()
    from app.pipeline.review_rules import compute_needs_review, is_cell_extractor_failed

    if variant not in {"no_symbolic", "no_jev"}:
        raise ValueError(
            f"Derivação offline suporta apenas 'no_symbolic' ou 'no_jev'; recebido '{variant}'."
        )

    cloned = doc.model_copy(deep=True)
    threshold = float(confidence_threshold)

    if variant == "no_jev":
        cloned.document_alerts = [a for a in cloned.document_alerts if a.source != "jev"]
        flagged_cells = 0

        for block in cloned.blocks:
            for meta_cell in block.metadata_cells.values():
                if meta_cell.extractor_confidence is not None:
                    meta_cell.confidence = float(meta_cell.extractor_confidence)
                meta_cell.alerts = [a for a in meta_cell.alerts if a.source != "jev"]
                meta_cell.needs_review = compute_needs_review(
                    cell_confidence=meta_cell.confidence,
                    alerts=meta_cell.alerts,
                    required=False,
                    parsed_value=meta_cell.parsed_value,
                    threshold=threshold,
                    extractor_failed=is_cell_extractor_failed(meta_cell),
                )
                if meta_cell.needs_review:
                    flagged_cells += 1

            for row in block.rows:
                row.alerts = [a for a in row.alerts if a.source != "jev"]
                for col_name, cell in row.cells.items():
                    if cell.extractor_confidence is not None:
                        cell.confidence = float(cell.extractor_confidence)
                    cell.alerts = [a for a in cell.alerts if a.source != "jev"]
                    cell.needs_review = compute_needs_review(
                        cell_confidence=cell.confidence,
                        alerts=cell.alerts,
                        required=col_name in required_columns,
                        parsed_value=cell.parsed_value,
                        threshold=threshold,
                        extractor_failed=is_cell_extractor_failed(cell),
                    )
                    if cell.needs_review:
                        flagged_cells += 1

        cloned.stats.jev_calls = 0
        cloned.stats.flagged_cells = flagged_cells
        cloned.stats.timings_ms.pop("decision", None)
        cloned.provenance.jev_model = "disabled"
        return cloned

    # Variante `(a) no_symbolic`: remove alertas `regex`/`rule` antes da Etapa 5.
    cloned.document_alerts = [
        a for a in cloned.document_alerts if a.source not in _SYMBOLIC_ALERT_SOURCES
    ]
    flagged_cells = 0
    retained_jev_rows = 0

    for block in cloned.blocks:
        for meta_cell in block.metadata_cells.values():
            meta_cell.alerts = [
                a for a in meta_cell.alerts if a.source not in _SYMBOLIC_ALERT_SOURCES
            ]
            meta_cell.needs_review = compute_needs_review(
                cell_confidence=meta_cell.confidence,
                alerts=meta_cell.alerts,
                required=False,
                parsed_value=meta_cell.parsed_value,
                threshold=threshold,
                extractor_failed=is_cell_extractor_failed(meta_cell),
            )
            if meta_cell.needs_review:
                flagged_cells += 1

        for row in block.rows:
            row.alerts = [a for a in row.alerts if a.source not in _SYMBOLIC_ALERT_SOURCES]
            row_non_jev_alerts = [a for a in row.alerts if a.source != "jev"]

            # Determina se a linha ainda teria acionado o Jev sem a camada simbólica.
            row_would_call_jev = any(
                a.severity in {"warning", "error"} for a in row_non_jev_alerts
            )
            for col_name, cell in row.cells.items():
                cell.alerts = [
                    a for a in cell.alerts if a.source not in _SYMBOLIC_ALERT_SOURCES
                ]
                pre_jev_alerts = [a for a in cell.alerts if a.source != "jev"]
                pre_jev_conf = (
                    float(cell.extractor_confidence)
                    if cell.extractor_confidence is not None
                    else float(cell.confidence)
                )
                if compute_needs_review(
                    cell_confidence=pre_jev_conf,
                    alerts=pre_jev_alerts,
                    required=col_name in required_columns,
                    parsed_value=cell.parsed_value,
                    threshold=threshold,
                    extractor_failed=is_cell_extractor_failed(cell),
                ):
                    row_would_call_jev = True

            if row_would_call_jev:
                retained_jev_rows += 1
            else:
                row.alerts = row_non_jev_alerts
                for cell in row.cells.values():
                    if cell.extractor_confidence is not None:
                        cell.confidence = float(cell.extractor_confidence)
                    cell.alerts = [a for a in cell.alerts if a.source != "jev"]

            for col_name, cell in row.cells.items():
                cell.needs_review = compute_needs_review(
                    cell_confidence=cell.confidence,
                    alerts=cell.alerts,
                    required=col_name in required_columns,
                    parsed_value=cell.parsed_value,
                    threshold=threshold,
                    extractor_failed=is_cell_extractor_failed(cell),
                )
                if cell.needs_review:
                    flagged_cells += 1

    cloned.stats.jev_calls = min(cloned.stats.jev_calls, retained_jev_rows)
    cloned.stats.flagged_cells = flagged_cells
    cloned.stats.timings_ms.pop("symbolic", None)
    return cloned


def audit_variant_provenance(
    docs: Sequence[DocumentResponse],
    *,
    variant_id: str,
) -> ProvenanceAudit:
    """Consolida e audita consistência de `Provenance` dentro de uma variante (INV-09)."""
    if not docs:
        return ProvenanceAudit(
            variant_id=variant_id,
            documents=0,
            consistent=False,
            warnings=[f"Variante '{variant_id}' não possui documentos avaliados."],
        )

    pipeline_versions = sorted({str(d.provenance.pipeline_version) for d in docs})
    profile_ids = sorted({str(d.provenance.profile_id) for d in docs})
    profile_sha256s = sorted({str(d.provenance.profile_sha256) for d in docs})
    vlm_models = sorted({str(d.provenance.vlm_model) for d in docs})
    jev_models = sorted({str(d.provenance.jev_model) for d in docs})
    ocr_digests = sorted({_hash_canonical_json(d.provenance.ocr_models_sha256) for d in docs})
    seeds = sorted({int(d.provenance.seed) for d in docs})
    temperatures = sorted({float(d.provenance.temperature) for d in docs})
    mock_modes = sorted({bool(d.provenance.mock_mode) for d in docs})

    warnings: list[str] = []
    checks: list[tuple[str, Sequence[Any]]] = [
        ("pipeline_version", pipeline_versions),
        ("profile_id", profile_ids),
        ("profile_sha256", profile_sha256s),
        ("vlm_model", vlm_models),
        ("jev_model", jev_models),
        ("ocr_models_sha256", ocr_digests),
        ("seed", seeds),
        ("temperature", temperatures),
        ("mock_mode", mock_modes),
    ]
    for field_name, unique_values in checks:
        if len(unique_values) > 1:
            warnings.append(
                f"Variante '{variant_id}': divergência intra-variante em `{field_name}` "
                f"({list(unique_values)})."
            )

    return ProvenanceAudit(
        variant_id=variant_id,
        documents=len(docs),
        pipeline_versions=pipeline_versions,
        profile_ids=profile_ids,
        profile_sha256s=profile_sha256s,
        vlm_models=vlm_models,
        jev_models=jev_models,
        ocr_models_digests=ocr_digests,
        seeds=seeds,
        temperatures=temperatures,
        mock_modes=mock_modes,
        consistent=len(warnings) == 0,
        warnings=warnings,
    )


def _variant_metadata(variant_id: str) -> tuple[str, str]:
    info = CANONICAL_ABLATION_VARIANTS.get(variant_id)
    if info is not None:
        return str(info["label"]), str(info["lgpd_exposure"])
    return f"Variante customizada ({variant_id})", "A auditar conforme configuração do perfil"


def evaluate_ablation_variants(
    gt_docs: Mapping[str, DocumentResponse],
    variants: Mapping[str, Mapping[str, DocumentResponse]],
    *,
    baseline_variant: str = "full",
    derivation_modes: Mapping[str, str] | None = None,
    include_metadata: bool = True,
    calibration_bins: int = 10,
    pricing: CostPricing | None = None,
) -> AblationReport:
    """Avalia e compara variantes de ablation contra o mesmo ground truth (T8.4 / INV-09)."""
    _ensure_backend_on_path()
    from tests.evaluate_metrics import compute_cost_summary, evaluate_datasets

    if not variants:
        raise ValueError("É necessário fornecer ao menos uma variante para o estudo de ablation.")

    resolved_baseline = (
        baseline_variant if baseline_variant in variants else next(iter(variants.keys()))
    )
    modes = dict(derivation_modes or {})

    summaries: list[AblationVariantSummary] = []
    report_warnings: list[str] = []

    for variant_id, pred_docs in variants.items():
        eval_report = evaluate_datasets(
            gt_docs,
            pred_docs,
            include_metadata=include_metadata,
            calibration_bins=calibration_bins,
        )
        common_ids = sorted(set(gt_docs) & set(pred_docs))
        common_preds = [pred_docs[doc_id] for doc_id in common_ids]

        cost = (
            compute_cost_summary(common_preds, pricing=pricing)
            if pricing is not None
            else eval_report.cost_summary
        )
        assert cost is not None
        assert eval_report.calibration is not None
        cal = eval_report.calibration
        prov = audit_variant_provenance(common_preds, variant_id=variant_id)
        report_warnings.extend(prov.warnings)

        mean_total_latency = round(
            sum(stage.mean_ms for stage in eval_report.timings_by_stage.values()),
            2,
        )
        label, lgpd_exposure = _variant_metadata(variant_id)

        if eval_report.missing_predictions:
            report_warnings.append(
                f"Variante '{variant_id}': documentos ausentes em relação ao ground truth "
                f"({eval_report.missing_predictions})."
            )
        if eval_report.extra_predictions:
            report_warnings.append(
                f"Variante '{variant_id}': documentos extras sem ground truth "
                f"({eval_report.extra_predictions})."
            )

        summaries.append(
            AblationVariantSummary(
                variant_id=variant_id,
                label=label,
                derivation_mode=modes.get(variant_id, "recorded"),
                lgpd_exposure=lgpd_exposure,
                documents_evaluated=eval_report.documents_evaluated,
                missing_predictions=eval_report.missing_predictions,
                extra_predictions=eval_report.extra_predictions,
                total_cells=eval_report.total_cells,
                overall_cer=eval_report.overall_cer,
                overall_tec=eval_report.overall_tec,
                overall_precision=eval_report.overall_precision,
                overall_recall=eval_report.overall_recall,
                overall_f1=eval_report.overall_f1,
                brier_score=cal.brier_score,
                ece=cal.ece,
                mce=cal.mce,
                flagged_rate=cal.flagging.flagged_rate,
                error_capture_rate=cal.flagging.error_capture_rate,
                missed_errors=cal.flagging.missed_errors,
                review_effort_saved=cal.flagging.review_effort_saved,
                mean_vlm_calls_per_doc=cost.mean_vlm_calls_per_doc,
                mean_jev_calls_per_doc=cost.mean_jev_calls_per_doc,
                estimated_neurons_per_doc=cost.estimated_neurons_per_doc,
                estimated_jev_usd_per_doc=cost.estimated_jev_usd_per_doc,
                estimated_total_usd_per_doc_overage=cost.estimated_total_usd_per_doc_overage,
                mean_total_latency_ms=mean_total_latency,
                provenance=prov,
                delta_vs_baseline=None,
            )
        )

    baseline_summary = next(item for item in summaries if item.variant_id == resolved_baseline)

    # Auditoria inter-variante (cobertura + Provenance contra baseline)
    doc_counts = {item.documents_evaluated for item in summaries}
    if len(doc_counts) > 1:
        report_warnings.append(
            "Cobertura desigual de documentos entre variantes "
            f"({ {item.variant_id: item.documents_evaluated for item in summaries} })."
        )

    cross_prov_consistent = True
    for item in summaries:
        if item.variant_id == resolved_baseline:
            continue
        item.delta_vs_baseline = AblationDelta(
            baseline_variant=resolved_baseline,
            delta_cer=round(item.overall_cer - baseline_summary.overall_cer, 6),
            delta_tec=round(item.overall_tec - baseline_summary.overall_tec, 6),
            delta_f1=round(item.overall_f1 - baseline_summary.overall_f1, 6),
            delta_brier=round(item.brier_score - baseline_summary.brier_score, 6),
            delta_ece=round(item.ece - baseline_summary.ece, 6),
            delta_flagged_rate=round(item.flagged_rate - baseline_summary.flagged_rate, 6),
            delta_error_capture_rate=round(
                item.error_capture_rate - baseline_summary.error_capture_rate,
                6,
            ),
            delta_missed_errors=item.missed_errors - baseline_summary.missed_errors,
            delta_neurons_per_doc=round(
                item.estimated_neurons_per_doc - baseline_summary.estimated_neurons_per_doc,
                2,
            ),
            delta_jev_usd_per_doc=round(
                item.estimated_jev_usd_per_doc - baseline_summary.estimated_jev_usd_per_doc,
                6,
            ),
            delta_latency_ms=round(
                item.mean_total_latency_ms - baseline_summary.mean_total_latency_ms,
                2,
            ),
        )

        for field_name in ("profile_sha256s", "seeds", "temperatures", "mock_modes"):
            base_vals = getattr(baseline_summary.provenance, field_name)
            cur_vals = getattr(item.provenance, field_name)
            if base_vals != cur_vals:
                cross_prov_consistent = False
                report_warnings.append(
                    f"Divergência inter-variante em `{field_name}` entre "
                    f"'{resolved_baseline}' ({base_vals}) e '{item.variant_id}' ({cur_vals})."
                )

    optional_skipped = [
        var_id
        for var_id, meta in CANONICAL_ABLATION_VARIANTS.items()
        if bool(meta.get("optional")) and var_id not in variants
    ]

    all_prov_consistent = cross_prov_consistent and all(
        item.provenance.consistent for item in summaries
    )

    manifest_payload = {
        "baseline_variant": resolved_baseline,
        "gt_doc_ids": sorted(gt_docs.keys()),
        "include_metadata": include_metadata,
        "calibration_bins": calibration_bins,
        "variants": [
            {
                "variant_id": item.variant_id,
                "derivation_mode": item.derivation_mode,
                "documents_evaluated": item.documents_evaluated,
                "provenance": item.provenance.model_dump(),
            }
            for item in summaries
        ],
    }
    manifest_sha256 = _hash_canonical_json(manifest_payload)

    return AblationReport(
        baseline_variant=resolved_baseline,
        ablation_manifest_sha256=manifest_sha256,
        variants=summaries,
        optional_variants_skipped=optional_skipped,
        provenance_consistent=all_prov_consistent,
        warnings=report_warnings,
    )


def format_ablation_markdown(report: AblationReport) -> str:
    """Formata tabela comparativa e auditoria de Provenance em Markdown (T8.4)."""
    lines = [
        "## Estudo de *Ablation* — Etapa 8 (T8.4)",
        "",
        f"- Variante de referência (`baseline`): **`{report.baseline_variant}`**",
        f"- Manifesto reprodutível (`INV-09`): `{report.ablation_manifest_sha256}`",
        f"- Consistência de `Provenance`: **{'OK' if report.provenance_consistent else 'ALERTA (divergências detectadas)'}**",
        "",
        "| Variante | Origem | Docs | CER (↓) | TEC (↑) | F1 (↑) | Brier (↓) | ECE (↓) | Sinaliz. | Erros Capt. (↑) | Perdidos (↓) | VLM/doc | Jev/doc | Neurons/doc | Custo Jev (USD) | Latência (ms) | Exposição LGPD |",
        "|----------|--------|-----:|--------:|--------:|-------:|----------:|--------:|---------:|----------------:|-------------:|--------:|--------:|------------:|----------------:|--------------:|----------------|",
    ]
    for v in report.variants:
        lines.append(
            f"| `{v.variant_id}` | {v.derivation_mode} | {v.documents_evaluated} | "
            f"{v.overall_cer:.4f} | {v.overall_tec:.2%} | {v.overall_f1:.4f} | "
            f"{v.brier_score:.4f} | {v.ece:.4f} | {v.flagged_rate:.2%} | "
            f"{v.error_capture_rate:.2%} | {v.missed_errors} | "
            f"{v.mean_vlm_calls_per_doc:.2f} | {v.mean_jev_calls_per_doc:.2f} | "
            f"{v.estimated_neurons_per_doc:.1f} | ${v.estimated_jev_usd_per_doc:.5f} | "
            f"{v.mean_total_latency_ms:.1f} | {v.lgpd_exposure} |"
        )

    deltas = [v for v in report.variants if v.delta_vs_baseline is not None]
    if deltas:
        lines.extend(
            [
                "",
                f"### Deltas vs. `{report.baseline_variant}`",
                "",
                "| Variante | Δ CER | Δ F1 | Δ Brier | Δ ECE | Δ Erros Capt. | Δ Perdidos | Δ Neurons/doc | Δ Custo Jev (USD) | Δ Latência (ms) |",
                "|----------|------:|-----:|--------:|------:|--------------:|-----------:|--------------:|------------------:|----------------:|",
            ]
        )
        for v in deltas:
            d = v.delta_vs_baseline
            assert d is not None
            lines.append(
                f"| `{v.variant_id}` | {d.delta_cer:+.4f} | {d.delta_f1:+.4f} | "
                f"{d.delta_brier:+.4f} | {d.delta_ece:+.4f} | "
                f"{d.delta_error_capture_rate:+.2%} | {d.delta_missed_errors:+d} | "
                f"{d.delta_neurons_per_doc:+.1f} | ${d.delta_jev_usd_per_doc:+.5f} | "
                f"{d.delta_latency_ms:+.1f} |"
            )

    lines.extend(
        [
            "",
            "### Auditoria de `Provenance` (`INV-09`)",
            "",
            "| Variante | `pipeline_version` | `profile_id` | `profile_sha256` | `vlm_model` | `jev_model` | `seed` | `temp` | `mock_mode` | Consistente |",
            "|----------|--------------------|--------------|------------------|-------------|-------------|--------|--------|-------------|-------------|",
        ]
    )
    for v in report.variants:
        p = v.provenance
        sha_short = ", ".join(s[:12] for s in p.profile_sha256s) or "—"
        lines.append(
            f"| `{v.variant_id}` | {', '.join(p.pipeline_versions) or '—'} | "
            f"{', '.join(p.profile_ids) or '—'} | `{sha_short}` | "
            f"{', '.join(p.vlm_models) or '—'} | {', '.join(p.jev_models) or '—'} | "
            f"{', '.join(str(s) for s in p.seeds) or '—'} | "
            f"{', '.join(str(t) for t in p.temperatures) or '—'} | "
            f"{', '.join(str(m) for m in p.mock_modes) or '—'} | "
            f"{'Sim' if p.consistent else 'Não'} |"
        )

    if report.optional_variants_skipped:
        skipped = ", ".join(f"`{v}`" for v in report.optional_variants_skipped)
        lines.extend(["", f"- Variantes opcionais não executadas nesta rodada: {skipped}."])

    if report.warnings:
        lines.extend(["", "### Alertas de Auditoria (`INV-03` / `INV-09`)", ""])
        for warning in report.warnings:
            lines.append(f"- ⚠️ {warning}")

    return "\n".join(lines)


def format_ablation_csv(report: AblationReport, *, delimiter: str = ";") -> str:
    """Formata a tabela comparativa de ablation em CSV determinístico."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
    writer.writerow(
        [
            "variant_id",
            "derivation_mode",
            "documents_evaluated",
            "total_cells",
            "overall_cer",
            "overall_tec",
            "overall_precision",
            "overall_recall",
            "overall_f1",
            "brier_score",
            "ece",
            "mce",
            "flagged_rate",
            "error_capture_rate",
            "missed_errors",
            "review_effort_saved",
            "mean_vlm_calls_per_doc",
            "mean_jev_calls_per_doc",
            "estimated_neurons_per_doc",
            "estimated_jev_usd_per_doc",
            "estimated_total_usd_per_doc_overage",
            "mean_total_latency_ms",
            "profile_sha256",
            "vlm_model",
            "jev_model",
            "seed",
            "mock_mode",
            "provenance_consistent",
        ]
    )
    for v in report.variants:
        p = v.provenance
        writer.writerow(
            [
                v.variant_id,
                v.derivation_mode,
                v.documents_evaluated,
                v.total_cells,
                f"{v.overall_cer:.6f}",
                f"{v.overall_tec:.6f}",
                f"{v.overall_precision:.6f}",
                f"{v.overall_recall:.6f}",
                f"{v.overall_f1:.6f}",
                f"{v.brier_score:.6f}",
                f"{v.ece:.6f}",
                f"{v.mce:.6f}",
                f"{v.flagged_rate:.6f}",
                f"{v.error_capture_rate:.6f}",
                v.missed_errors,
                f"{v.review_effort_saved:.6f}",
                f"{v.mean_vlm_calls_per_doc:.4f}",
                f"{v.mean_jev_calls_per_doc:.4f}",
                f"{v.estimated_neurons_per_doc:.2f}",
                f"{v.estimated_jev_usd_per_doc:.6f}",
                f"{v.estimated_total_usd_per_doc_overage:.6f}",
                f"{v.mean_total_latency_ms:.2f}",
                "|".join(p.profile_sha256s),
                "|".join(p.vlm_models),
                "|".join(p.jev_models),
                "|".join(str(s) for s in p.seeds),
                "|".join(str(m) for m in p.mock_modes),
                str(p.consistent),
            ]
        )
    return buf.getvalue()


def _parse_variant_arg(raw: str) -> tuple[str, Path]:
    if "=" not in raw:
        raise ValueError(
            f"Argumento --variant inválido ('{raw}'): use o formato NOME=CAMINHO."
        )
    name, path_str = raw.split("=", 1)
    clean_name = name.strip()
    clean_path = path_str.strip()
    if not clean_name or not clean_path:
        raise ValueError(
            f"Argumento --variant inválido ('{raw}'): nome e caminho são obrigatórios."
        )
    return clean_name, Path(clean_path)


def _load_cli_documents(path: Path) -> dict[str, DocumentResponse]:
    """Carrega diretório (por stem) ou arquivo único (indexado por `job_id`)."""
    _ensure_backend_on_path()
    from tests.evaluate_metrics import load_documents_from_path
    from tests.ground_truth import load_ground_truth_file

    if path.is_file():
        doc = load_ground_truth_file(path)
        return {doc.job_id: doc}
    return load_documents_from_path(path)


def main(argv: Sequence[str] | None = None) -> int:
    _ensure_backend_on_path()

    parser = argparse.ArgumentParser(
        description="CLI de estudo de ablation científico com auditoria de Provenance (T8.4)."
    )
    parser.add_argument(
        "--gt",
        type=Path,
        required=True,
        help="Arquivo ou diretório de ground truth.",
    )
    parser.add_argument(
        "--variant",
        action="append",
        required=True,
        help="Par NOME=CAMINHO (repetível, ex.: --variant full=preds/full --variant vlm_all=preds/vlm).",
    )
    parser.add_argument(
        "--derive-missing",
        action="store_true",
        help="Deriva deterministicamente `no_symbolic` e `no_jev` a partir de `full` quando ausentes.",
    )
    parser.add_argument(
        "--confidence-threshold",
        type=float,
        default=0.85,
        help="Limiar de confiança usado na derivação offline (padrão: 0.85).",
    )
    parser.add_argument(
        "--baseline",
        default="full",
        help="Nome da variante de referência para cálculo de deltas (padrão: full).",
    )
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
        help="Ignora `metadata_cells` na avaliação.",
    )
    parser.add_argument(
        "--calibration-bins",
        type=int,
        default=10,
        help="Número de bins para ECE (padrão: 10).",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    gt_docs = _load_cli_documents(args.gt)
    variants: dict[str, dict[str, DocumentResponse]] = {}
    derivation_modes: dict[str, str] = {}

    for raw_spec in args.variant:
        try:
            name, path = _parse_variant_arg(raw_spec)
        except ValueError as exc:
            parser.error(str(exc))
        variants[name] = _load_cli_documents(path)
        derivation_modes[name] = "recorded"

    if args.derive_missing and "full" in variants:
        full_docs = variants["full"]
        for derived_name in ("no_symbolic", "no_jev"):
            if derived_name not in variants:
                variants[derived_name] = {
                    doc_id: derive_ablation_variant(
                        doc,
                        derived_name,
                        confidence_threshold=float(args.confidence_threshold),
                    )
                    for doc_id, doc in full_docs.items()
                }
                derivation_modes[derived_name] = "derived_from_full"

    report = evaluate_ablation_variants(
        gt_docs,
        variants,
        baseline_variant=str(args.baseline),
        derivation_modes=derivation_modes,
        include_metadata=not bool(args.no_metadata),
        calibration_bins=max(1, int(args.calibration_bins)),
    )

    if args.format == "csv":
        rendered = format_ablation_csv(report)
    elif args.format == "json":
        rendered = json.dumps(report.model_dump(), ensure_ascii=False, indent=2) + "\n"
    else:
        rendered = format_ablation_markdown(report) + "\n"

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
