"""Regra única de `needs_review` e seleção de linhas elegíveis para o Jev (T5.3).

Módulo folha sem dependências de `services/` ou outros módulos de `pipeline/`,
eliminando ciclos de importação entre `orchestrator.py` e o pipeline (Etapas 3-5).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from app.schemas import Alert, BlockResult, CellResult, RowResult

_EXTRACTOR_FAILURE_RULE_IDS = frozenset(
    {
        "vlm_upstream_error",
        "vlm_invalid_output",
        "vlm_illegible",
        "ocr_error",
        "extractor_error",
        "unsupported_extractor",
    }
)


def compute_needs_review(
    cell_confidence: float,
    alerts: Sequence[Alert],
    required: bool,
    parsed_value: Any,
    threshold: float,
    extractor_failed: bool = False,
) -> bool:
    """Regra única de `needs_review` (doc 03 §2 / agente.md §4.3 / T5.3)."""
    low_confidence = (not math.isfinite(cell_confidence)) or cell_confidence < threshold
    return (
        low_confidence
        or any(alert.severity in {"warning", "error"} for alert in alerts)
        or (required and parsed_value is None)
        or extractor_failed
    )


def is_cell_extractor_failed(cell: CellResult) -> bool:
    """Detecta se o extrator falhou nesta célula sem depender de literais de domínio."""
    for alert in cell.alerts:
        if alert.source == "extractor" and alert.severity == "error":
            return True
        if alert.rule_id in _EXTRACTOR_FAILURE_RULE_IDS:
            return True
    return cell.extractor_used == "vlm_tally" and cell.parsed_value is None


def cell_requires_jev(
    cell: CellResult,
    *,
    threshold: float,
    required: bool = False,
) -> bool:
    """Retorna True se a célula precisa de avaliação calibrada pelo Jev (D6 / T5.3)."""
    return compute_needs_review(
        cell_confidence=cell.confidence,
        alerts=cell.alerts,
        required=required,
        parsed_value=cell.parsed_value,
        threshold=threshold,
        extractor_failed=is_cell_extractor_failed(cell),
    )


def select_flagged_columns_for_row(
    row: RowResult,
    *,
    threshold: float,
    required_by_column: Mapping[str, bool] | None = None,
) -> list[str]:
    """Seleciona colunas sinalizadas na linha em ordem determinística (0 chamadas se limpa)."""
    req_map = required_by_column or {}
    flagged = [
        col_name
        for col_name, cell in row.cells.items()
        if cell_requires_jev(
            cell,
            threshold=threshold,
            required=bool(req_map.get(col_name, False)),
        )
    ]
    if flagged:
        return flagged

    has_row_alert = any(alert.severity in {"warning", "error"} for alert in row.alerts)
    if not has_row_alert:
        return []

    non_empty = [
        col_name
        for col_name, cell in row.cells.items()
        if cell.extractor_used != "empty_default"
    ]
    if non_empty:
        return non_empty
    return list(row.cells.keys())


def row_requires_jev(
    row: RowResult,
    *,
    threshold: float,
    required_by_column: Mapping[str, bool] | None = None,
) -> bool:
    """Retorna True somente se a linha tiver ao menos uma coluna elegível para o Jev."""
    return bool(
        select_flagged_columns_for_row(
            row,
            threshold=threshold,
            required_by_column=required_by_column,
        )
    )


def recompute_document_needs_review(
    blocks: Sequence[BlockResult],
    profile: Mapping[str, Any],
) -> int:
    """Recalcula `needs_review` em células de dados e metadados e retorna `flagged_cells`."""
    threshold = float(profile["confidence_threshold"])
    required_by_column = {
        str(col["canonical_name"]): bool(col.get("required", False))
        for col in profile.get("columns", [])
    }

    flagged_cells = 0
    for block in blocks:
        for meta_cell in block.metadata_cells.values():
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
            for col_name, cell in row.cells.items():
                cell.needs_review = compute_needs_review(
                    cell_confidence=cell.confidence,
                    alerts=cell.alerts,
                    required=bool(required_by_column.get(col_name, False)),
                    parsed_value=cell.parsed_value,
                    threshold=threshold,
                    extractor_failed=is_cell_extractor_failed(cell),
                )
                if cell.needs_review:
                    flagged_cells += 1

    return flagged_cells
