"""Casamento fuzzy Jaro-Winkler para cabeçalhos, âncoras e aliases do perfil (Tasks T2.6 / T4.3)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.schemas import Alert
from rapidfuzz.distance import JaroWinkler

DEFAULT_HEADER_MATCH_THRESHOLD = 0.80
_NON_ALNUM_RE = re.compile(r"[^A-Z0-9]+")
_MULTI_SPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class ColumnMatchDetail:
    """Detalhe de um mapeamento bem-sucedido `col_idx -> canonical_name`."""

    col_idx: int
    canonical_name: str
    observed_text: str
    score: float


@dataclass(frozen=True)
class ColumnMapResult:
    """Resultado completo do mapeamento de cabeçalhos, incluindo alertas `source='vision'`."""

    column_map: dict[int, str]
    matches: dict[int, ColumnMatchDetail]
    unmapped_columns: dict[int, str]
    missing_required_columns: list[str]
    alerts: list[Alert]


def normalize_header_text(text: str) -> str:
    """Normaliza texto de cabeçalho: remove acentos, ordinais (º/°/ª), pontuação e espaços extras."""
    if not text:
        return ""
    cleaned = text.replace("º", " ").replace("°", " ").replace("ª", " ")
    decomposed = unicodedata.normalize("NFKD", cleaned)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    upper = ascii_only.upper()
    alnum = _NON_ALNUM_RE.sub(" ", upper)
    return _MULTI_SPACE_RE.sub(" ", alnum).strip()


def jaro_winkler_header_similarity(observed: str, target: str) -> float:
    """Similaridade Jaro-Winkler normalizada em [0, 1], tolerando espaços suprimidos pelo OCR."""
    norm_obs = normalize_header_text(observed)
    norm_target = normalize_header_text(target)
    if not norm_obs or not norm_target:
        return 0.0

    spaced = float(JaroWinkler.normalized_similarity(norm_obs, norm_target))
    compact = float(
        JaroWinkler.normalized_similarity(
            norm_obs.replace(" ", ""),
            norm_target.replace(" ", ""),
        )
    )
    return max(spaced, compact)


def is_anchor_match(
    observed: str,
    anchor: str,
    *,
    threshold: float = DEFAULT_HEADER_MATCH_THRESHOLD,
) -> bool:
    """Verifica se o texto observado casa com uma âncora de bloco ou rodapé (exato ou fuzzy)."""
    norm_obs = normalize_header_text(observed)
    norm_anchor = normalize_header_text(anchor)
    if not norm_obs or not norm_anchor:
        return False

    if norm_obs == norm_anchor or norm_obs.startswith(norm_anchor):
        return True
    if len(norm_anchor) >= 2 and re.search(
        rf"(?:^|\s){re.escape(norm_anchor)}(?:\s|$)", norm_obs
    ):
        return True

    return jaro_winkler_header_similarity(norm_obs, norm_anchor) >= threshold


def _column_candidates(col: dict[str, Any]) -> list[str]:
    canonical = str(col.get("canonical_name") or "").strip()
    aliases = [str(alias) for alias in (col.get("aliases") or []) if str(alias).strip()]
    return [canonical, *aliases] if canonical else aliases


def _best_similarity_for_column(observed: str, col: dict[str, Any]) -> float:
    candidates = _column_candidates(col)
    if not candidates:
        return 0.0
    return max(jaro_winkler_header_similarity(observed, cand) for cand in candidates)


def match_header_to_column(
    header_text: str,
    columns: Sequence[dict[str, Any]],
    *,
    threshold: float = DEFAULT_HEADER_MATCH_THRESHOLD,
) -> tuple[str | None, float]:
    """Retorna `(canonical_name, score)` da melhor coluna acima de `threshold`, ou `(None, best_score)`."""
    if not normalize_header_text(header_text) or not columns:
        return (None, 0.0)

    best_name: str | None = None
    best_score = 0.0
    for col in columns:
        canonical = str(col.get("canonical_name") or "").strip()
        if not canonical:
            continue
        score = _best_similarity_for_column(header_text, col)
        if score > best_score:
            best_score = score
            best_name = canonical

    if best_name is not None and best_score >= threshold:
        return (best_name, best_score)
    return (None, best_score)


def build_column_map(
    header_rows: Sequence[dict[int, str]],
    columns: Sequence[dict[str, Any]],
    *,
    threshold: float = DEFAULT_HEADER_MATCH_THRESHOLD,
) -> ColumnMapResult:
    """
    Constrói o mapeamento global 1-para-1 `{col_idx: canonical_name}` a partir de uma ou mais
    linhas candidatas de cabeçalho, emitindo alertas `source='vision'` para colunas sem match
    e colunas obrigatórias ausentes (INV-03, INV-04, INV-10).
    """
    alerts: list[Alert] = []
    col_order: dict[str, int] = {}
    required_columns: list[str] = []
    for idx, col in enumerate(columns):
        canonical = str(col.get("canonical_name") or "").strip()
        if not canonical:
            continue
        col_order[canonical] = idx
        if bool(col.get("required", False)):
            required_columns.append(canonical)

    # Coleta melhor texto não-vazio por col_idx e melhor score por par (col_idx, canonical_name)
    observed_non_empty: dict[int, str] = {}
    pair_best: dict[tuple[int, str], tuple[float, str]] = {}

    for row_map in header_rows:
        for col_idx, raw_text in row_map.items():
            cleaned = str(raw_text or "").strip()
            if not cleaned:
                continue
            prev_text = observed_non_empty.get(col_idx)
            if prev_text is None or len(normalize_header_text(cleaned)) > len(
                normalize_header_text(prev_text)
            ):
                observed_non_empty[col_idx] = cleaned

            if not normalize_header_text(cleaned):
                continue

            for col in columns:
                canonical = str(col.get("canonical_name") or "").strip()
                if not canonical:
                    continue
                score = _best_similarity_for_column(cleaned, col)
                key = (col_idx, canonical)
                prev_pair = pair_best.get(key)
                if prev_pair is None or score > prev_pair[0]:
                    pair_best[key] = (score, cleaned)

    if not observed_non_empty:
        alerts.append(
            Alert(
                rule_id="header_not_detected",
                severity="warning",
                source="vision",
                message="Nenhum texto de cabeçalho foi detectado para montar o column_map.",
            )
        )
        for req_name in required_columns:
            alerts.append(
                Alert(
                    rule_id="missing_required_column",
                    severity="warning",
                    source="vision",
                    message=(
                        f"Coluna obrigatória '{req_name}' do perfil não foi mapeada no cabeçalho."
                    ),
                )
            )
        return ColumnMapResult(
            column_map={},
            matches={},
            unmapped_columns={},
            missing_required_columns=list(required_columns),
            alerts=alerts,
        )

    # Atribuição global 1-para-1 ordenada por score decrescente (desempate determinístico)
    ranked_candidates = [
        (score, col_idx, col_order[canonical], canonical, text)
        for (col_idx, canonical), (score, text) in pair_best.items()
        if score >= threshold
    ]
    ranked_candidates.sort(key=lambda item: (-item[0], item[1], item[2]))

    assigned_cols: set[int] = set()
    assigned_names: set[str] = set()
    matches: dict[int, ColumnMatchDetail] = {}

    for score, col_idx, _, canonical, text in ranked_candidates:
        if col_idx in assigned_cols or canonical in assigned_names:
            continue
        assigned_cols.add(col_idx)
        assigned_names.add(canonical)
        matches[col_idx] = ColumnMatchDetail(
            col_idx=col_idx,
            canonical_name=canonical,
            observed_text=text,
            score=score,
        )

    column_map = {col_idx: matches[col_idx].canonical_name for col_idx in sorted(matches)}

    unmapped_columns: dict[int, str] = {}
    for col_idx in sorted(observed_non_empty):
        if col_idx not in column_map:
            text = observed_non_empty[col_idx]
            unmapped_columns[col_idx] = text
            alerts.append(
                Alert(
                    rule_id="unmapped_header_column",
                    severity="warning",
                    source="vision",
                    message=(
                        f"Coluna col_idx={col_idx} (cabeçalho lido: {text!r}) não correspondeu "
                        f"a nenhuma coluna disponível do perfil (threshold={threshold:.2f})."
                    ),
                )
            )

    missing_required = [name for name in required_columns if name not in assigned_names]
    for req_name in missing_required:
        alerts.append(
            Alert(
                rule_id="missing_required_column",
                severity="warning",
                source="vision",
                message=(
                    f"Coluna obrigatória '{req_name}' do perfil não foi mapeada no cabeçalho."
                ),
            )
        )

    return ColumnMapResult(
        column_map=column_map,
        matches=matches,
        unmapped_columns=unmapped_columns,
        missing_required_columns=missing_required,
        alerts=alerts,
    )
