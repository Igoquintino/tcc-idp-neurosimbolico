"""Camada simbólica determinística da Etapa 4 (Tasks T4.2, T4.4, T4.5).

Aplica validação tipada por regex e sanitização de unidades apenas em
`parsed_value` (T4.2), avalia regras de faixa, subgrupos e regras de linha via
AST whitelist sem bloquear nem auto-corrigir (T4.4) e propaga/valida metadados
periféricos locais por bloco (T4.5).
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from app.pipeline.extractors import ExtractionResult, PeripheralTextExtraction
from app.pipeline.header_matcher import (
    DEFAULT_HEADER_MATCH_THRESHOLD,
    is_anchor_match,
    match_header_to_column,
)
from app.pipeline.review_rules import compute_needs_review
from app.pipeline.rule_engine import (
    CompiledRule,
    evaluate_row_rules,
    validate_rule_expression,
)
from app.pipeline.tfidf_notes import FooterNotesAnalysis, analyze_footer_notes
from app.schemas import Alert, BlockResult, CellResult, RowResult
from pydantic import BaseModel, Field

_UNIT_SUFFIX_RE = re.compile(
    r"^([+-]?\d[\d.,]*)\s*(kg|mg|ml|cm|mm|und|un|g|l|m|%)\s*$",
    re.IGNORECASE,
)
_INTEGER_RE = re.compile(r"^[+-]?\d+$")
_DATE_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{2}|\d{4})$")
_THOUSANDS_COMMA_DEC_RE = re.compile(r"^[+-]?\d+(?:\.\d{3})*,\d+$")
_THOUSANDS_DOT_DEC_RE = re.compile(r"^[+-]?\d+(?:,\d{3})*\.\d+$")
_COMMA_DEC_RE = re.compile(r"^[+-]?\d+,\d+$")
_DOT_DEC_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_META_TOKEN_SPLIT_RE = re.compile(r"[\s:;,–—]+")
_META_HYPHEN_SPLIT_RE = re.compile(r"[\s:;,\-–—]+")


class SymbolicFilterResult(BaseModel):
    """Saída estruturada da Etapa 4 pronta para decisão/revisão (Etapa 5/6)."""

    blocks: list[BlockResult]
    footer_notes: dict[str, str] = Field(default_factory=dict)
    footer_notes_analysis: FooterNotesAnalysis | None = None
    alerts: list[Alert] = Field(default_factory=list)
    flagged_cells: int = 0


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _dedupe_alerts(*alert_groups: Sequence[Alert]) -> list[Alert]:
    seen: set[tuple[str, str, str, str]] = set()
    merged: list[Alert] = []
    for group in alert_groups:
        for alert in group:
            key = (alert.rule_id, alert.severity, alert.source, alert.message)
            if key not in seen:
                seen.add(key)
                merged.append(alert)
    return merged


def strip_numeric_unit(raw_text: str) -> tuple[str, str | None]:
    """Separa unidade comum ao final de valor numérico sem converter escala (T4.2 / INV-02)."""
    cleaned = raw_text.strip()
    if not cleaned:
        return ("", None)
    match = _UNIT_SUFFIX_RE.match(cleaned)
    if match is None:
        return (cleaned, None)
    return (match.group(1).strip(), match.group(2))


def _parse_decimal_string(text: str) -> float | None:
    normalized: str | None = None
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind(".") and _THOUSANDS_COMMA_DEC_RE.fullmatch(text):
            normalized = text.replace(".", "").replace(",", ".")
        elif text.rfind(".") > text.rfind(",") and _THOUSANDS_DOT_DEC_RE.fullmatch(text):
            normalized = text.replace(",", "")
    elif "," in text and _COMMA_DEC_RE.fullmatch(text):
        normalized = text.replace(",", ".")
    elif _DOT_DEC_RE.fullmatch(text):
        normalized = text

    if normalized is None:
        return None
    try:
        parsed = float(normalized)
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) else None


def _parse_date_string(text: str) -> str | None:
    match = _DATE_RE.fullmatch(text)
    if match is None:
        return None
    fmt = "%d/%m/%y" if len(match.group(3)) == 2 else "%d/%m/%Y"
    try:
        datetime.strptime(text, fmt)
    except ValueError:
        return None
    return text


def _check_column_regex(
    target: str,
    col_spec: Mapping[str, Any],
    *,
    cell_id: str,
) -> Alert | None:
    pattern = col_spec.get("regex")
    if not isinstance(pattern, str) or not pattern:
        return None
    if re.search(pattern, target) is not None:
        return None
    return Alert(
        rule_id="regex_mismatch",
        severity="warning",
        source="regex",
        message=(
            f"Valor '{target}' da célula {cell_id} (coluna '{col_spec.get('canonical_name', '')}') "
            f"não corresponde ao padrão '{pattern}'."
        ),
    )


def _parse_vlm_tally_cell(
    cell: CellResult,
    col_spec: Mapping[str, Any],
) -> tuple[int | float | str | None, list[Alert]]:
    alerts: list[Alert] = []
    parsed: int | float | str | None = cell.parsed_value
    if isinstance(parsed, bool):
        parsed = None
    elif isinstance(parsed, str):
        cleaned = parsed.strip()
        if _INTEGER_RE.fullmatch(cleaned):
            parsed = int(cleaned)
        else:
            parsed = None
            alerts.append(
                Alert(
                    rule_id="invalid_data_type",
                    severity="warning",
                    source="regex",
                    message=(
                        f"Valor '{cleaned}' inválido para tipo 'tally_square_sum' na célula {cell.cell_id}."
                    ),
                )
            )
    elif isinstance(parsed, float):
        if parsed.is_integer() and math.isfinite(parsed):
            parsed = int(parsed)
        else:
            parsed = None

    if parsed is not None:
        regex_alert = _check_column_regex(str(parsed), col_spec, cell_id=cell.cell_id)
        if regex_alert is not None:
            alerts.append(regex_alert)
    return parsed, alerts


def parse_cell_value(
    cell: CellResult,
    col_spec: Mapping[str, Any],
) -> tuple[int | float | str | None, list[Alert]]:
    """Normaliza e valida `parsed_value` pelo `data_type`/regex sem tocar em `raw_value` (INV-01/02)."""
    if cell.extractor_used == "empty_default":
        return cell.parsed_value, []

    if cell.extractor_used == "vlm_tally":
        return _parse_vlm_tally_cell(cell, col_spec)

    if cell.raw_value is None:
        return None, []

    cleaned = str(cell.raw_value).strip()
    if not cleaned:
        return None, []

    data_type = str(col_spec.get("data_type") or "text")
    alerts: list[Alert] = []
    parsed_value: int | float | str | None = None
    regex_target: str | None = None

    if data_type in {"integer", "tally_square_sum"}:
        numeric_str, unit = strip_numeric_unit(cleaned)
        if unit is not None:
            alerts.append(
                Alert(
                    rule_id="unit_detected",
                    severity="warning",
                    source="regex",
                    message=(
                        f"Unidade '{unit}' detectada na célula {cell.cell_id} ('{cleaned}'); "
                        "valor mantido sem conversão de escala."
                    ),
                )
            )
        if _INTEGER_RE.fullmatch(numeric_str):
            parsed_value = int(numeric_str)
            regex_target = numeric_str
        else:
            alerts.append(
                Alert(
                    rule_id="invalid_data_type",
                    severity="warning",
                    source="regex",
                    message=(
                        f"Valor '{cleaned}' inválido para tipo '{data_type}' na célula {cell.cell_id}."
                    ),
                )
            )
    elif data_type == "decimal":
        numeric_str, unit = strip_numeric_unit(cleaned)
        if unit is not None:
            alerts.append(
                Alert(
                    rule_id="unit_detected",
                    severity="warning",
                    source="regex",
                    message=(
                        f"Unidade '{unit}' detectada na célula {cell.cell_id} ('{cleaned}'); "
                        "valor mantido sem conversão de escala."
                    ),
                )
            )
        dec_val = _parse_decimal_string(numeric_str)
        if dec_val is not None:
            parsed_value = dec_val
            regex_target = numeric_str
        else:
            alerts.append(
                Alert(
                    rule_id="invalid_data_type",
                    severity="warning",
                    source="regex",
                    message=(
                        f"Valor '{cleaned}' inválido para tipo 'decimal' na célula {cell.cell_id}."
                    ),
                )
            )
    elif data_type == "date":
        date_val = _parse_date_string(cleaned)
        if date_val is not None:
            parsed_value = date_val
            regex_target = date_val
        else:
            alerts.append(
                Alert(
                    rule_id="invalid_data_type",
                    severity="warning",
                    source="regex",
                    message=(
                        f"Data '{cleaned}' inválida na célula {cell.cell_id} (esperado DD/MM/AA ou DD/MM/AAAA)."
                    ),
                )
            )
    else:
        parsed_value = cleaned
        regex_target = cleaned

    if parsed_value is not None and regex_target is not None:
        regex_alert = _check_column_regex(regex_target, col_spec, cell_id=cell.cell_id)
        if regex_alert is not None:
            alerts.append(regex_alert)

    return parsed_value, alerts


def validate_cell_range(
    parsed_value: Any,
    col_spec: Mapping[str, Any],
    *,
    cell_id: str,
) -> list[Alert]:
    """Valida limites `range.min` e `range.max` emitindo apenas `warning` sem clamp (T4.4 / INV-02)."""
    range_spec = col_spec.get("range")
    if not isinstance(range_spec, Mapping) or not _is_finite_number(parsed_value):
        return []

    alerts: list[Alert] = []
    min_val = range_spec.get("min")
    if _is_finite_number(min_val) and parsed_value < min_val:
        alerts.append(
            Alert(
                rule_id="range_below_min",
                severity="warning",
                source="rule",
                message=f"Valor {parsed_value} da célula {cell_id} abaixo do mínimo ({min_val}).",
            )
        )

    max_val = range_spec.get("max")
    if _is_finite_number(max_val) and parsed_value > max_val:
        alerts.append(
            Alert(
                rule_id="range_above_max",
                severity="warning",
                source="rule",
                message=f"Valor {parsed_value} da célula {cell_id} acima do máximo ({max_val}).",
            )
        )

    return alerts


def _match_metadata_candidate(
    raw_text: str,
    pattern_str: str,
    compiled_pattern: re.Pattern[str],
) -> str | None:
    text = raw_text.strip()
    if not text:
        return None
    if compiled_pattern.fullmatch(text) is not None:
        return text

    for raw_token in _META_TOKEN_SPLIT_RE.split(text):
        token = raw_token.strip("-")
        if token and compiled_pattern.fullmatch(token) is not None:
            return token

    for token in _META_HYPHEN_SPLIT_RE.split(text):
        if token and compiled_pattern.fullmatch(token) is not None:
            return token

    if not pattern_str.startswith("^") and not pattern_str.endswith("$"):
        search_match = compiled_pattern.search(text)
        if search_match is not None:
            return search_match.group(0)

    return None


def _collect_zone_candidates(
    search_zones: Sequence[str],
    block_peripherals: Sequence[PeripheralTextExtraction],
    title_extraction: PeripheralTextExtraction | None,
) -> list[PeripheralTextExtraction]:
    candidates: list[PeripheralTextExtraction] = []
    for zone_name in search_zones:
        if zone_name == "document_title_area":
            if title_extraction is not None:
                candidates.append(title_extraction)
        else:
            for item in block_peripherals:
                if item.zone_name == zone_name:
                    candidates.append(item)
    return candidates


def extract_block_metadata(
    block: BlockResult,
    *,
    meta_specs: Sequence[Mapping[str, Any]],
    block_peripherals: Sequence[PeripheralTextExtraction],
    title_extraction: PeripheralTextExtraction | None,
    confidence_threshold: float,
) -> tuple[dict[str, Any], dict[str, CellResult], list[Alert]]:
    """Extrai, valida por regex e transforma metadados periféricos do bloco em `metadata_cells` revisáveis (T4.5)."""
    metadata: dict[str, Any] = dict(block.metadata)
    metadata_cells: dict[str, CellResult] = dict(block.metadata_cells)
    alerts: list[Alert] = []

    for meta_spec in meta_specs:
        field = str(meta_spec["field"])
        search_zones = list(meta_spec.get("search_zones") or [])
        pattern_str = str(meta_spec.get("regex") or "")
        compiled_pattern = re.compile(pattern_str) if pattern_str else None
        cell_id = f"b{block.block_index}-meta-{field}"

        candidates = _collect_zone_candidates(
            search_zones, block_peripherals, title_extraction
        )
        matched_entries: list[tuple[float, int, PeripheralTextExtraction, str]] = []
        non_empty_entries: list[tuple[float, int, PeripheralTextExtraction]] = []

        for order_idx, cand in enumerate(candidates):
            cleaned = cand.raw_text.strip()
            if not cleaned:
                continue
            non_empty_entries.append((cand.confidence, order_idx, cand))
            if compiled_pattern is None:
                matched_entries.append((cand.confidence, order_idx, cand, cleaned))
            else:
                matched_val = _match_metadata_candidate(
                    cleaned, pattern_str, compiled_pattern
                )
                if matched_val is not None:
                    matched_entries.append((cand.confidence, order_idx, cand, matched_val))

        if matched_entries:
            # Maior confiança vence; empate preserva prioridade de `search_zones`
            _, _, winner, matched_value = min(
                matched_entries, key=lambda entry: (-entry[0], entry[1])
            )
            m_conf = winner.confidence
            m_needs_review = compute_needs_review(
                cell_confidence=m_conf,
                alerts=[],
                required=True,
                parsed_value=matched_value,
                threshold=confidence_threshold,
            )
            metadata[field] = matched_value
            metadata_cells[field] = CellResult(
                cell_id=cell_id,
                column=field,
                raw_value=winner.raw_text,
                parsed_value=matched_value,
                extractor_used="ppocr_onnx",
                confidence=m_conf,
                extractor_confidence=m_conf,
                needs_review=m_needs_review,
                reviewed=False,
                alerts=[],
                crop_coordinates=winner.bbox,
            )
            continue

        metadata.pop(field, None)
        if non_empty_entries:
            _, _, best_cand = min(
                non_empty_entries, key=lambda entry: (-entry[0], entry[1])
            )
            mismatch_alert = Alert(
                rule_id="metadata_regex_mismatch",
                severity="warning",
                source="regex",
                message=(
                    f"Metadado '{field}' no bloco {block.block_index} ('{best_cand.raw_text.strip()}') "
                    f"não corresponde ao padrão '{pattern_str}'."
                ),
            )
            alerts.append(mismatch_alert)
            metadata_cells[field] = CellResult(
                cell_id=cell_id,
                column=field,
                raw_value=best_cand.raw_text,
                parsed_value=None,
                extractor_used="ppocr_onnx",
                confidence=best_cand.confidence,
                extractor_confidence=best_cand.confidence,
                needs_review=True,
                reviewed=False,
                alerts=[mismatch_alert],
                crop_coordinates=best_cand.bbox,
            )
            continue

        fallback_bbox = candidates[0].bbox if candidates else block.bbox
        missing_alert = Alert(
            rule_id="missing_block_metadata",
            severity="warning",
            source="regex",
            message=(
                f"Metadado '{field}' ausente ou ilegível no bloco {block.block_index}."
            ),
        )
        alerts.append(missing_alert)
        metadata_cells[field] = CellResult(
            cell_id=cell_id,
            column=field,
            raw_value=None,
            parsed_value=None,
            extractor_used="ppocr_onnx",
            confidence=0.0,
            extractor_confidence=0.0,
            needs_review=True,
            reviewed=False,
            alerts=[missing_alert],
            crop_coordinates=fallback_bbox,
        )

    return metadata, metadata_cells, alerts


def resolve_column_alias(
    observed_header: str,
    profile: Mapping[str, Any],
    *,
    threshold: float | None = None,
) -> tuple[str | None, float]:
    """Resolve um texto de cabeçalho observado para `canonical_name` via Jaro-Winkler (T4.3 / INV-04)."""
    columns = list(profile.get("columns") or [])
    vision_cfg = (profile.get("layout") or {}).get("vision") or {}
    resolved_threshold = (
        float(threshold)
        if threshold is not None
        else float(
            vision_cfg.get("header_match_threshold", DEFAULT_HEADER_MATCH_THRESHOLD)
        )
    )
    return match_header_to_column(
        observed_header,
        columns,
        threshold=resolved_threshold,
    )


def extract_footer_notes(
    footer_texts: Sequence[tuple[int, str, float]],
    *,
    footer_anchors: Sequence[str],
    header_match_threshold: float = DEFAULT_HEADER_MATCH_THRESHOLD,
) -> dict[str, str]:
    """Agrupa textos locais de rodapé preservando conteúdo verbatim sem auto-correção (T4.6 / INV-01..05)."""
    notes: dict[str, str] = {}
    for row_idx, raw_text, _ in footer_texts:
        if not raw_text or not raw_text.strip():
            continue

        prefix = raw_text.split(":", 1)[0].strip()
        base_key: str | None = None
        for anchor in footer_anchors:
            if is_anchor_match(prefix, anchor, threshold=header_match_threshold):
                base_key = anchor
                break

        if base_key is None:
            base_key = f"footer_row_{row_idx}"

        key = base_key
        if key in notes:
            suffix = 2
            while f"{base_key}_{suffix}" in notes:
                suffix += 1
            key = f"{base_key}_{suffix}"

        notes[key] = raw_text

    return notes


class SymbolicFilter:
    """Executor determinístico da camada simbólica (Etapa 4) guiado pelo perfil JSON (INV-04)."""

    def __init__(self, profile: Mapping[str, Any]) -> None:
        self._profile = profile
        self._confidence_threshold = float(profile.get("confidence_threshold", 0.85))
        self._columns: list[Mapping[str, Any]] = list(profile.get("columns") or [])
        self._columns_by_name: dict[str, Mapping[str, Any]] = {
            str(col["canonical_name"]): col for col in self._columns
        }
        self._allowed_columns = frozenset(self._columns_by_name.keys())

        layout = profile.get("layout") or {}
        vision_cfg = layout.get("vision") or {}
        self._header_match_threshold = float(
            vision_cfg.get("header_match_threshold", DEFAULT_HEADER_MATCH_THRESHOLD)
        )
        self._footer_anchors: list[str] = list(layout.get("footer_anchors") or [])
        self._meta_specs: list[Mapping[str, Any]] = list(
            layout.get("peripheral_metadata") or []
        )

        self._compiled_rules: list[tuple[Mapping[str, Any], CompiledRule]] = []
        for rule in profile.get("validation_rules") or []:
            if rule.get("auto_correct", False) is not False:
                raise ValueError(
                    f"Regra {rule.get('rule_id')!r} com auto_correct != False viola INV-02."
                )
            compiled = validate_rule_expression(
                str(rule["expression"]),
                allowed_columns=self._allowed_columns,
            )
            self._compiled_rules.append((rule, compiled))

    def resolve_column_alias(self, observed_header: str) -> tuple[str | None, float]:
        """Resolve um cabeçalho observado contra as colunas do perfil (T4.3)."""
        return resolve_column_alias(
            observed_header,
            self._profile,
            threshold=self._header_match_threshold,
        )

    def _transform_row_cell(
        self,
        cell: CellResult,
        col_spec: Mapping[str, Any],
    ) -> tuple[CellResult, bool, bool]:
        parsed_value, parse_alerts = parse_cell_value(cell, col_spec)
        range_alerts = validate_cell_range(parsed_value, col_spec, cell_id=cell.cell_id)

        extra_alerts: list[Alert] = [*parse_alerts, *range_alerts]
        tally_rules = col_spec.get("tally_rules")
        if isinstance(tally_rules, Mapping):
            flag_gte = tally_rules.get("flag_if_subgroups_gte")
            if (
                isinstance(flag_gte, int)
                and not isinstance(flag_gte, bool)
                and cell.subgroups_detected is not None
                and not isinstance(cell.subgroups_detected, bool)
                and cell.subgroups_detected >= flag_gte
            ):
                extra_alerts.append(
                    Alert(
                        rule_id="subgroups_threshold_exceeded",
                        severity="warning",
                        source="rule",
                        message=(
                            f"Célula {cell.cell_id} possui {cell.subgroups_detected} subgrupos "
                            f"(>= {flag_gte})."
                        ),
                    )
                )

        combined_alerts = _dedupe_alerts(cell.alerts, extra_alerts)
        required = bool(col_spec.get("required", False))
        extractor_failed = any(
            alert.rule_id in {"ocr_extractor_error", "vlm_invalid_output"}
            or alert.severity == "error"
            for alert in combined_alerts
        )
        updated = cell.model_copy(
            update={
                "parsed_value": parsed_value,
                "alerts": combined_alerts,
            }
        )
        return updated, required, extractor_failed

    def _apply_row(self, row: RowResult) -> RowResult:
        parsed_cells: dict[str, CellResult] = {}
        required_map: dict[str, bool] = {}
        extractor_failed_map: dict[str, bool] = {}

        for col_name, cell in row.cells.items():
            col_spec = self._columns_by_name.get(col_name, {"canonical_name": col_name})
            parsed_cell, required, extractor_failed = self._transform_row_cell(
                cell, col_spec
            )
            parsed_cells[col_name] = parsed_cell
            required_map[col_name] = required
            extractor_failed_map[col_name] = extractor_failed

        parsed_row = RowResult(
            row_index=row.row_index,
            cells=parsed_cells,
            alerts=list(row.alerts),
        )

        new_row_alerts: list[Alert] = []
        flagged_cols: set[str] = set()
        for rule_dict, compiled in self._compiled_rules:
            outcome_alerts = evaluate_row_rules(
                parsed_row,
                [rule_dict],
                allowed_columns=self._allowed_columns,
            )
            if outcome_alerts:
                new_row_alerts.extend(outcome_alerts)
                for ident in compiled.referenced_identifiers:
                    flagged_cols.add(ident.removesuffix("_subgroups"))

        row_alerts = _dedupe_alerts(row.alerts, new_row_alerts)
        final_cells: dict[str, CellResult] = {}
        for col_name, cell in parsed_cells.items():
            needs_review = compute_needs_review(
                cell_confidence=cell.confidence,
                alerts=cell.alerts,
                required=required_map[col_name],
                parsed_value=cell.parsed_value,
                threshold=self._confidence_threshold,
                extractor_failed=extractor_failed_map[col_name],
            ) or (col_name in flagged_cols)
            final_cells[col_name] = cell.model_copy(update={"needs_review": needs_review})

        return RowResult(
            row_index=row.row_index,
            cells=final_cells,
            alerts=row_alerts,
        )

    def apply(self, extraction: ExtractionResult) -> SymbolicFilterResult:
        """Aplica filtro simbólico completo sem mutar o `ExtractionResult` de entrada (INV-01..10)."""
        doc_alerts: list[Alert] = list(extraction.alerts)
        blocks_out: list[BlockResult] = []

        for block in extraction.blocks:
            block_peripherals = extraction.block_peripherals.get(block.block_index, ())
            metadata, metadata_cells, meta_alerts = extract_block_metadata(
                block,
                meta_specs=self._meta_specs,
                block_peripherals=block_peripherals,
                title_extraction=extraction.title_extraction,
                confidence_threshold=self._confidence_threshold,
            )
            doc_alerts.extend(meta_alerts)

            rows_out = [self._apply_row(row) for row in block.rows]
            blocks_out.append(
                BlockResult(
                    block_index=block.block_index,
                    metadata=metadata,
                    metadata_cells=metadata_cells,
                    bbox=block.bbox,
                    rows=rows_out,
                )
            )

        deduped_doc_alerts = _dedupe_alerts(doc_alerts)
        footer_notes = extract_footer_notes(
            extraction.footer_texts,
            footer_anchors=self._footer_anchors,
            header_match_threshold=self._header_match_threshold,
        )
        footer_notes_analysis = (
            analyze_footer_notes(footer_notes) if footer_notes else None
        )
        flagged_cells = sum(
            1
            for block in blocks_out
            for cell in (
                *block.metadata_cells.values(),
                *(c for row in block.rows for c in row.cells.values()),
            )
            if cell.needs_review
        )
        return SymbolicFilterResult(
            blocks=blocks_out,
            footer_notes=footer_notes,
            footer_notes_analysis=footer_notes_analysis,
            alerts=deduped_doc_alerts,
            flagged_cells=flagged_cells,
        )


def apply_symbolic_filter(
    extraction: ExtractionResult,
    profile: Mapping[str, Any],
) -> SymbolicFilterResult:
    """Função de conveniência para executar a Etapa 4 (`SymbolicFilter`)."""
    return SymbolicFilter(profile).apply(extraction)
