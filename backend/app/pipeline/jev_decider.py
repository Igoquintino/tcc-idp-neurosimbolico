"""Etapa 5 — Decisão calibrada via OpenRouter Decisions API / Jev 1.14 (T5.1 e T5.3).

Consulta o modelo `typesafe/jev-1.14` com perguntas `noul` agrupadas por linha (D6)
exclusivamente para linhas que tenham alertas ou células com confiança abaixo do
limiar do perfil. Nunca altera `raw_value`, `parsed_value` ou `human_value` (INV-01/02)
e recalcula `needs_review` pela regra única (`review_rules.py`).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import math
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import httpx
from app.config import Settings, get_settings
from app.pipeline.review_rules import (
    compute_needs_review,
    is_cell_extractor_failed,
    recompute_document_needs_review,
    select_flagged_columns_for_row,
)
from app.schemas import Alert, BlockResult, CellResult, RowResult
from app.services.mock_fixtures import load_jev_fixture
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    ValidationError,
)

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_MAX_RETRY_AFTER_S = 60.0
_DEFAULT_MOCK_FIXTURE = "row_warning_low_conf"
_SAFE_PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")
_NON_ALNUM_RE = re.compile(r"[^a-zA-Z0-9_]+")
_SAFE_DATA_URL_RE = re.compile(
    r"^data:image/(?:png|jpeg|jpg|webp);base64,[A-Za-z0-9+/=\s]+$",
    re.IGNORECASE,
)
_RAW_BASE64_RE = re.compile(r"^[A-Za-z0-9+/=\s]+$")

JEV_QUESTION_TEMPLATE_CATALOG: dict[str, dict[str, Any]] = {
    "value_plausible": {
        "suffix": "plausivel",
        "instructions": (
            "O valor extraído {column}={parsed_value} "
            "(raw={raw_value}, extrator={extractor}, tipo={data_type}) é plausível "
            "como leitura fiel do documento '{document_title}' ({domain}) considerando "
            "o contexto e os alertas da linha?"
        ),
        "criteria": {
            "true": "Leitura plausível e consistente com o contexto estruturado da linha.",
            "false": "Provável erro de leitura ou inconsistência que exige revisão humana.",
        },
    },
    "column_consistent": {
        "suffix": "consistente",
        "instructions": (
            "O valor {column}={parsed_value} (tipo={data_type}) é coerente com as "
            "demais colunas da linha e os metadados do bloco em '{document_title}' ({domain})?"
        ),
        "criteria": {
            "true": "Valor coerente com as outras colunas e metadados da linha.",
            "false": "Valor discrepante em relação ao restante da linha.",
        },
    },
    "format_valid": {
        "suffix": "formato_valido",
        "instructions": (
            "A leitura {column}={parsed_value} (raw={raw_value}) está compatível com "
            "o formato esperado ({data_type}) da coluna '{column}' em '{document_title}'?"
        ),
        "criteria": {
            "true": "Formato e representação compatíveis com a definição da coluna.",
            "false": "Formato anômalo ou sintaxe incompatível com a coluna.",
        },
    },
}


class JevAnswerItem(BaseModel):
    """Resposta individual retornada pela OpenRouter Decisions API."""

    model_config = ConfigDict(extra="allow")

    noul: StrictFloat | StrictInt | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        allow_inf_nan=False,
    )


class JevDecisionResponse(BaseModel):
    """Envelope JSON retornado por `POST /api/alpha/decisions`."""

    model_config = ConfigDict(extra="allow")

    id: str | None = None
    model: str | None = None
    answers: dict[str, JevAnswerItem] = Field(default_factory=dict)


class JevDecisionResult(BaseModel):
    """Saída estruturada da Etapa 5 pronta para revisão HITL (Etapa 6)."""

    blocks: list[BlockResult]
    jev_calls: int = Field(default=0, ge=0)
    crops_sent: int = Field(default=0, ge=0)
    flagged_cells: int = Field(default=0, ge=0)
    alerts: list[Alert] = Field(default_factory=list)
    model: str
    mock_mode: bool


def _parse_retry_after(response: httpx.Response, default_delay: float) -> float:
    raw = response.headers.get("retry-after")
    if raw is None:
        return default_delay
    try:
        parsed = float(raw.strip())
    except ValueError:
        return default_delay
    if parsed < 0 or not math.isfinite(parsed):
        return default_delay
    return min(parsed, _MAX_RETRY_AFTER_S)


def _append_unique_alert(target: list[Alert], alert: Alert) -> None:
    if alert.source == "jev" and alert.rule_id in {"jev_unavailable", "jev_invalid_output"}:
        for existing in target:
            if existing.rule_id == alert.rule_id and existing.source == alert.source:
                return
    key = (alert.rule_id, alert.severity, alert.source, alert.message)
    for existing in target:
        if (existing.rule_id, existing.severity, existing.source, existing.message) == key:
            return
    target.append(alert)


def _row_has_jev_unavailable(row: RowResult, flagged_cols: Sequence[str]) -> bool:
    for col_name in flagged_cols:
        cell = row.cells.get(col_name)
        if cell is None:
            continue
        if any(a.rule_id == "jev_unavailable" and a.source == "jev" for a in cell.alerts):
            return True
    return False


def resolve_question_templates(profile: Mapping[str, Any]) -> list[str]:
    """Extrai `jev.question_templates` do perfil preservando ordem e deduplicando (T5.2 / INV-04)."""
    jev_cfg = profile.get("jev") or {}
    raw_templates = jev_cfg.get("question_templates")
    if not isinstance(raw_templates, Sequence) or isinstance(raw_templates, (str, bytes)):
        return ["value_plausible"]
    resolved: list[str] = []
    seen: set[str] = set()
    for item in raw_templates:
        if isinstance(item, str):
            cleaned = item.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                resolved.append(cleaned)
    return resolved or ["value_plausible"]


def question_key_for_template(col_name: str, template_name: str) -> str:
    """Resolve a chave da pergunta `noul` combinando nome canônico da coluna e template (T5.2)."""
    entry = JEV_QUESTION_TEMPLATE_CATALOG.get(template_name)
    if entry is not None:
        return f"{col_name}_{entry['suffix']}"
    slug = _NON_ALNUM_RE.sub("_", template_name).strip("_").lower()[:40] or "custom"
    return f"{col_name}_{slug}"


def _render_safe_template(text: str, context: Mapping[str, str]) -> str:
    """Substitui placeholders simples `{chave}` sem usar `str.format()` nem `eval` (INV-06)."""
    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in context:
            return context[key]
        return match.group(0)

    return _SAFE_PLACEHOLDER_RE.sub(_replace, text)


def build_row_state(
    block: BlockResult,
    row: RowResult,
    profile: Mapping[str, Any],
) -> str:
    """Monta o resumo textual estruturado da linha para `state` (INV-04 / INV-05)."""
    title = str(profile.get("document_title", "Documento"))
    domain = str(profile.get("domain", "Geral"))

    meta_parts = [
        f"{key}={value}"
        for key, value in sorted(block.metadata.items(), key=lambda item: str(item[0]))
        if value is not None and str(value).strip() != ""
    ]
    meta_desc = f", metadados: {', '.join(meta_parts)}" if meta_parts else ""

    cell_parts: list[str] = []
    collected_alerts: list[str] = []
    seen_alerts: set[tuple[str, str, str]] = set()

    for alert in row.alerts:
        sig = (alert.rule_id, alert.severity, alert.message)
        if sig not in seen_alerts:
            seen_alerts.add(sig)
            collected_alerts.append(f"{alert.rule_id} ({alert.severity}): {alert.message}")

    for col_name, cell in row.cells.items():
        base_conf = (
            cell.extractor_confidence
            if cell.extractor_confidence is not None
            else cell.confidence
        )
        details = [
            f"raw={cell.raw_value!r}",
            f"extrator={cell.extractor_used}",
            f"conf={base_conf:.2f}",
        ]
        if cell.subgroups_detected is not None:
            details.append(f"subgrupos={cell.subgroups_detected}")
        cell_parts.append(f"{col_name}={cell.parsed_value!r} ({', '.join(details)})")

        for alert in cell.alerts:
            sig = (alert.rule_id, alert.severity, alert.message)
            if sig not in seen_alerts:
                seen_alerts.add(sig)
                collected_alerts.append(f"{alert.rule_id} ({alert.severity}): {alert.message}")

    alerts_desc = (
        f" Alertas ativos: {'; '.join(collected_alerts)}."
        if collected_alerts
        else " Alertas ativos: nenhum."
    )
    return (
        f"Documento '{title}' ({domain}). "
        f"Bloco {block.block_index}{meta_desc}, linha {row.row_index}. "
        f"Valores extraídos: {'; '.join(cell_parts)}."
        f"{alerts_desc}"
    )


def _to_safe_image_data_url(raw_crop: str) -> str | None:
    """Normaliza base64/data-URL de imagem rejeitando URLs externas ou payloads inválidos (INV-05)."""
    if not isinstance(raw_crop, str):
        return None
    cleaned = raw_crop.strip()
    if not cleaned:
        return None
    if _SAFE_DATA_URL_RE.fullmatch(cleaned):
        header, payload = cleaned.split(",", 1)
        compact_payload = "".join(payload.split())
        try:
            decoded = base64.b64decode(compact_payload, validate=True)
        except (binascii.Error, ValueError):
            return None
        if not decoded:
            return None
        return f"{header},{compact_payload}"
    if ":" in cleaned or "://" in cleaned:
        return None
    if not _RAW_BASE64_RE.fullmatch(cleaned):
        return None
    compact = "".join(cleaned.split())
    try:
        decoded = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not decoded:
        return None
    return f"data:image/png;base64,{compact}"


def filter_lgpd_allowed_crops(
    row: RowResult,
    flagged_columns: Sequence[str],
    profile: Mapping[str, Any],
    cell_crops_b64: Mapping[str, str] | None,
) -> list[tuple[str, str, str]]:
    """Guarda LGPD (INV-05 / T5.4): permite apenas recortes isolados de células `vlm_tally`."""
    if not cell_crops_b64:
        return []
    vlm_tally_columns = {
        str(col["canonical_name"])
        for col in profile.get("columns", [])
        if isinstance(col, Mapping) and col.get("extractor") == "vlm_tally"
    }
    allowed: list[tuple[str, str, str]] = []
    for col_name in flagged_columns:
        if col_name not in vlm_tally_columns:
            continue
        cell = row.cells.get(col_name)
        if cell is None or cell.extractor_used != "vlm_tally":
            continue
        raw_crop = cell_crops_b64.get(cell.cell_id)
        if raw_crop is None:
            continue
        data_url = _to_safe_image_data_url(raw_crop)
        if data_url is None:
            continue
        allowed.append((col_name, cell.cell_id, data_url))
    return allowed


def build_row_state_payload(
    block: BlockResult,
    row: RowResult,
    profile: Mapping[str, Any],
    *,
    flagged_columns: Sequence[str] | None = None,
    cell_crops_b64: Mapping[str, str] | None = None,
    include_cell_crops: bool | None = None,
) -> tuple[str | list[dict[str, Any]], int]:
    """Constrói `state` textual ou multimodal (com recortes `vlm_tally` filtrados por INV-05)."""
    state_text = build_row_state(block, row, profile)
    enabled = (
        include_cell_crops
        if include_cell_crops is not None
        else bool((profile.get("jev") or {}).get("include_cell_crops", False))
    )
    if not enabled:
        return state_text, 0

    cols = list(flagged_columns) if flagged_columns is not None else list(row.cells.keys())
    allowed_crops = filter_lgpd_allowed_crops(row, cols, profile, cell_crops_b64)
    if not allowed_crops:
        return state_text, 0

    parts: list[dict[str, Any]] = [{"type": "text", "text": state_text}]
    for col_name, cell_id, data_url in allowed_crops:
        parts.append(
            {
                "type": "text",
                "text": f"Recorte isolado da célula {cell_id} (coluna {col_name}):",
            }
        )
        parts.append({"type": "image_url", "image_url": {"url": data_url}})
    return parts, len(allowed_crops)


def build_row_questions(
    row: RowResult,
    flagged_columns: Sequence[str],
    profile: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    """Constrói perguntas `noul` por coluna sinalizada da linha via `profile.jev.question_templates` (D6 / T5.2 / INV-04)."""
    templates = resolve_question_templates(profile)
    col_specs = {
        str(col["canonical_name"]): col
        for col in profile.get("columns", [])
        if isinstance(col, Mapping) and "canonical_name" in col
    }
    doc_title = str(profile.get("document_title", "Documento"))
    domain = str(profile.get("domain", "Geral"))

    questions: dict[str, dict[str, Any]] = {}
    for col_name in flagged_columns:
        cell = row.cells.get(col_name)
        if cell is None:
            continue
        col_spec = col_specs.get(col_name, {})
        context = {
            "column": col_name,
            "parsed_value": repr(cell.parsed_value) if isinstance(cell.parsed_value, str) else str(cell.parsed_value),
            "raw_value": repr(cell.raw_value) if cell.raw_value is not None else "None",
            "extractor": str(cell.extractor_used),
            "data_type": str(col_spec.get("data_type", "text")),
            "document_title": doc_title,
            "domain": domain,
        }
        for tpl_name in templates:
            q_key = question_key_for_template(col_name, tpl_name)
            catalog_entry = JEV_QUESTION_TEMPLATE_CATALOG.get(tpl_name)
            if catalog_entry is not None:
                instructions = _render_safe_template(catalog_entry["instructions"], context)
                criteria = dict(catalog_entry["criteria"])
            else:
                if " " in tpl_name or "{" in tpl_name:
                    instructions = _render_safe_template(tpl_name, context)
                else:
                    instructions = (
                        f"Avalie o critério '{tpl_name}' para o valor {col_name}={context['parsed_value']} "
                        f"(raw={context['raw_value']}, extrator={context['extractor']}) no contexto da linha."
                    )
                criteria = {
                    "true": "Critério atendido considerando os valores e metadados da linha.",
                    "false": "Critério não atendido ou leitura suspeita que requer revisão humana.",
                }
            questions[q_key] = {
                "type": "noul",
                "instructions": instructions,
                "criteria": criteria,
            }
    return questions


def _conservative_mock_fallback(answers: Mapping[str, JevAnswerItem]) -> float | None:
    valid_scores = [item.noul for item in answers.values() if item.noul is not None]
    if not valid_scores:
        return None
    return min(valid_scores)


def _apply_decision_to_row(
    row: RowResult,
    flagged_columns: Sequence[str],
    decision: JevDecisionResponse | None,
    *,
    error_rule_id: str | None,
    error_message: str | None,
    profile: Mapping[str, Any],
    is_mock: bool,
) -> RowResult:
    updated_row = row.model_copy(deep=True)
    threshold = float(profile["confidence_threshold"])
    required_by_column = {
        str(col["canonical_name"]): bool(col.get("required", False))
        for col in profile.get("columns", [])
    }

    templates = resolve_question_templates(profile)
    fallback_mock_score = (
        _conservative_mock_fallback(decision.answers)
        if (is_mock and decision is not None)
        else None
    )

    for col_name in flagged_columns:
        cell: CellResult | None = updated_row.cells.get(col_name)
        if cell is None:
            continue

        if cell.extractor_confidence is None:
            cell.extractor_confidence = cell.confidence

        if decision is None:
            _append_unique_alert(
                cell.alerts,
                Alert(
                    rule_id=error_rule_id or "jev_unavailable",
                    severity="warning",
                    source="jev",
                    message=error_message or "Falha ao consultar serviço de decisão Jev.",
                ),
            )
            continue

        expected_keys = [question_key_for_template(col_name, tpl) for tpl in templates]
        matched_scores: list[float] = []
        missing_keys: list[str] = []
        for q_key in expected_keys:
            answer = decision.answers.get(q_key)
            if answer is not None and answer.noul is not None:
                matched_scores.append(float(answer.noul))
            else:
                missing_keys.append(q_key)

        if is_mock:
            if matched_scores:
                cell.confidence = float(min(matched_scores))
            elif fallback_mock_score is not None:
                cell.confidence = float(fallback_mock_score)
            else:
                _append_unique_alert(
                    cell.alerts,
                    Alert(
                        rule_id="jev_invalid_output",
                        severity="warning",
                        source="jev",
                        message=(
                            "Fixture mock do Jev não retornou nenhuma probabilidade 'noul' "
                            f"válida para {col_name}."
                        ),
                    ),
                )
            continue

        if matched_scores:
            cell.confidence = float(min(matched_scores))

        if missing_keys:
            missing_desc = ", ".join(f"'{k}'" for k in missing_keys)
            _append_unique_alert(
                cell.alerts,
                Alert(
                    rule_id="jev_invalid_output",
                    severity="warning",
                    source="jev",
                    message=(
                        f"Resposta do Jev omitiu ou invalidou a probabilidade 'noul' "
                        f"para a(s) pergunta(s) {missing_desc}."
                    ),
                ),
            )

    for col_name, cell in updated_row.cells.items():
        cell.needs_review = compute_needs_review(
            cell_confidence=cell.confidence,
            alerts=cell.alerts,
            required=bool(required_by_column.get(col_name, False)),
            parsed_value=cell.parsed_value,
            threshold=threshold,
            extractor_failed=is_cell_extractor_failed(cell),
        )

    return updated_row


class JevDecider:
    """Cliente assíncrono da OpenRouter Decisions API (Jev 1.14) via `httpx.AsyncClient`."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        fixtures_dir: Path | None = None,
        mock_fixture: str | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._transport = transport
        self._sleep = sleep_fn
        self._fixtures_dir = fixtures_dir
        self._mock_fixture = mock_fixture

    def _build_headers(self) -> dict[str, str]:
        if self._settings.OPENROUTER_API_KEY is None:
            raise ValueError(
                "Credencial OPENROUTER_API_KEY ausente em Settings para chamada Jev real (INV-11)."
            )
        api_key = self._settings.OPENROUTER_API_KEY.get_secret_value().strip()
        if not api_key:
            raise ValueError(
                "Credencial OPENROUTER_API_KEY vazia em Settings para chamada Jev real (INV-11)."
            )
        return {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

    def _load_mock_decision(self) -> tuple[JevDecisionResponse | None, str | None, str | None]:
        fixture_name = self._mock_fixture or _DEFAULT_MOCK_FIXTURE
        try:
            raw = load_jev_fixture(fixture_name, fixtures_dir=self._fixtures_dir)
            parsed = JevDecisionResponse.model_validate(raw)
            return parsed, None, None
        except (OSError, ValueError, ValidationError) as exc:
            return (
                None,
                "jev_invalid_output",
                f"Fixture mock Jev '{fixture_name}' inválida ou indisponível: {type(exc).__name__}.",
            )

    async def _send_row_decision_with_retries(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
    ) -> tuple[JevDecisionResponse | None, str | None, str | None]:
        max_attempts = max(1, int(self._settings.HTTP_MAX_RETRIES))
        last_reason = "falha desconhecida no serviço Jev"

        for attempt in range(max_attempts):
            try:
                response = await client.post(url, headers=headers, json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_reason = f"erro de rede/timeout ({type(exc).__name__})"
                logger.warning(
                    "Falha transitória na chamada Jev (tentativa %d/%d): %s",
                    attempt + 1,
                    max_attempts,
                    type(exc).__name__,
                )
                if attempt < max_attempts - 1:
                    await self._sleep(float(2**attempt))
                    continue
                break

            status = response.status_code
            if status == 200:
                try:
                    raw = response.json()
                except ValueError:
                    return (
                        None,
                        "jev_invalid_output",
                        "Resposta HTTP 200 do Jev não contém JSON válido.",
                    )
                if not isinstance(raw, dict):
                    return (
                        None,
                        "jev_invalid_output",
                        "Envelope JSON inesperado na resposta HTTP 200 do Jev.",
                    )
                try:
                    return JevDecisionResponse.model_validate(raw), None, None
                except ValidationError as exc:
                    return (
                        None,
                        "jev_invalid_output",
                        f"Saída do Jev rejeitada na validação de contrato ({exc.error_count()} erro(s)).",
                    )

            last_reason = f"HTTP {status}"
            logger.warning(
                "Resposta HTTP %d da Decisions API Jev (tentativa %d/%d).",
                status,
                attempt + 1,
                max_attempts,
            )
            if status in _RETRYABLE_STATUS_CODES and attempt < max_attempts - 1:
                delay = _parse_retry_after(response, float(2**attempt))
                await self._sleep(delay)
                continue
            break

        return (
            None,
            "jev_unavailable",
            f"Serviço de decisão Jev indisponível após {max_attempts} tentativa(s): {last_reason}.",
        )

    async def _decide_row_with_metrics(
        self,
        block: BlockResult,
        row: RowResult,
        profile: Mapping[str, Any],
        *,
        flagged_columns: Sequence[str] | None = None,
        client: httpx.AsyncClient | None = None,
        cell_crops_b64: Mapping[str, str] | None = None,
    ) -> tuple[RowResult, bool, int]:
        """Avalia uma linha via Jev 1.14. Retorna `(row_atualizada, chamou_jev, crops_enviados)`."""
        threshold = float(profile["confidence_threshold"])
        required_by_column = {
            str(col["canonical_name"]): bool(col.get("required", False))
            for col in profile.get("columns", [])
        }
        selected = (
            list(flagged_columns)
            if flagged_columns is not None
            else select_flagged_columns_for_row(
                row,
                threshold=threshold,
                required_by_column=required_by_column,
            )
        )
        if not selected:
            clean_copy = row.model_copy(deep=True)
            for col_name, cell in clean_copy.cells.items():
                cell.needs_review = compute_needs_review(
                    cell_confidence=cell.confidence,
                    alerts=cell.alerts,
                    required=bool(required_by_column.get(col_name, False)),
                    parsed_value=cell.parsed_value,
                    threshold=threshold,
                    extractor_failed=is_cell_extractor_failed(cell),
                )
            return clean_copy, False, 0

        questions = build_row_questions(row, selected, profile)
        if not questions:
            return row.model_copy(deep=True), False, 0

        state_payload, crops_count = build_row_state_payload(
            block,
            row,
            profile,
            flagged_columns=selected,
            cell_crops_b64=cell_crops_b64,
        )

        if self._settings.mock_mode:
            decision, err_rule, err_msg = self._load_mock_decision()
            updated = _apply_decision_to_row(
                row,
                selected,
                decision,
                error_rule_id=err_rule,
                error_message=err_msg,
                profile=profile,
                is_mock=True,
            )
            return updated, True, crops_count

        payload = {
            "model": self._settings.JEV_MODEL_ID,
            "state": state_payload,
            "questions": questions,
        }
        headers = self._build_headers()
        url = self._settings.OPENROUTER_DECISIONS_URL

        if client is not None:
            decision, err_rule, err_msg = await self._send_row_decision_with_retries(
                client, url, headers, payload
            )
        else:
            async with httpx.AsyncClient(
                timeout=float(self._settings.JEV_TIMEOUT_S),
                transport=self._transport,
            ) as owned_client:
                decision, err_rule, err_msg = await self._send_row_decision_with_retries(
                    owned_client, url, headers, payload
                )

        updated = _apply_decision_to_row(
            row,
            selected,
            decision,
            error_rule_id=err_rule,
            error_message=err_msg,
            profile=profile,
            is_mock=False,
        )
        return updated, True, crops_count

    async def decide_row(
        self,
        block: BlockResult,
        row: RowResult,
        profile: Mapping[str, Any],
        *,
        flagged_columns: Sequence[str] | None = None,
        client: httpx.AsyncClient | None = None,
        cell_crops_b64: Mapping[str, str] | None = None,
    ) -> tuple[RowResult, bool]:
        """Avalia uma linha via Jev 1.14. Retorna `(row_atualizada, chamou_jev)`."""
        updated, called, _ = await self._decide_row_with_metrics(
            block,
            row,
            profile,
            flagged_columns=flagged_columns,
            client=client,
            cell_crops_b64=cell_crops_b64,
        )
        return updated, called

    async def decide_blocks(
        self,
        blocks: Sequence[BlockResult],
        profile: Mapping[str, Any],
        *,
        cell_crops_b64: Mapping[str, str] | None = None,
    ) -> JevDecisionResult:
        """Executa a Etapa 5 sobre todos os blocos, consultando o Jev só em linhas sinalizadas."""
        work_blocks = [block.model_copy(deep=True) for block in blocks]
        jev_cfg = profile.get("jev") or {}
        jev_enabled = bool(jev_cfg.get("enabled", False))

        if not jev_enabled:
            flagged_cells = recompute_document_needs_review(work_blocks, profile)
            return JevDecisionResult(
                blocks=work_blocks,
                jev_calls=0,
                crops_sent=0,
                flagged_cells=flagged_cells,
                alerts=[],
                model=self._settings.JEV_MODEL_ID,
                mock_mode=self._settings.mock_mode,
            )

        threshold = float(profile["confidence_threshold"])
        required_by_column = {
            str(col["canonical_name"]): bool(col.get("required", False))
            for col in profile.get("columns", [])
        }

        targets: list[tuple[int, int, list[str]]] = []
        for b_idx, block in enumerate(work_blocks):
            for r_idx, row in enumerate(block.rows):
                flagged_cols = select_flagged_columns_for_row(
                    row,
                    threshold=threshold,
                    required_by_column=required_by_column,
                )
                if flagged_cols:
                    targets.append((b_idx, r_idx, flagged_cols))

        if not targets:
            flagged_cells = recompute_document_needs_review(work_blocks, profile)
            return JevDecisionResult(
                blocks=work_blocks,
                jev_calls=0,
                crops_sent=0,
                flagged_cells=flagged_cells,
                alerts=[],
                model=self._settings.JEV_MODEL_ID,
                mock_mode=self._settings.mock_mode,
            )

        jev_calls = 0
        total_crops_sent = 0
        unavailable_rows = 0
        if self._settings.mock_mode:
            for b_idx, r_idx, flagged_cols in targets:
                block = work_blocks[b_idx]
                updated_row, called, crops_count = await self._decide_row_with_metrics(
                    block,
                    block.rows[r_idx],
                    profile,
                    flagged_columns=flagged_cols,
                    cell_crops_b64=cell_crops_b64,
                )
                block.rows[r_idx] = updated_row
                if called:
                    jev_calls += 1
                    total_crops_sent += crops_count
                    if _row_has_jev_unavailable(updated_row, flagged_cols):
                        unavailable_rows += 1
        else:
            # Valida credencial antes de abrir cliente HTTP
            self._build_headers()
            async with httpx.AsyncClient(
                timeout=float(self._settings.JEV_TIMEOUT_S),
                transport=self._transport,
            ) as client:
                for b_idx, r_idx, flagged_cols in targets:
                    block = work_blocks[b_idx]
                    updated_row, called, crops_count = await self._decide_row_with_metrics(
                        block,
                        block.rows[r_idx],
                        profile,
                        flagged_columns=flagged_cols,
                        client=client,
                        cell_crops_b64=cell_crops_b64,
                    )
                    block.rows[r_idx] = updated_row
                    if called:
                        jev_calls += 1
                        total_crops_sent += crops_count
                        if _row_has_jev_unavailable(updated_row, flagged_cols):
                            unavailable_rows += 1

        doc_alerts: list[Alert] = []
        if unavailable_rows > 0:
            doc_alerts.append(
                Alert(
                    rule_id="jev_unavailable",
                    severity="warning",
                    source="jev",
                    message=(
                        f"Serviço de decisão Jev indisponível em {unavailable_rows} linha(s); "
                        "células afetadas mantidas para revisão humana."
                    ),
                )
            )

        flagged_cells = recompute_document_needs_review(work_blocks, profile)
        return JevDecisionResult(
            blocks=work_blocks,
            jev_calls=jev_calls,
            crops_sent=total_crops_sent,
            flagged_cells=flagged_cells,
            alerts=doc_alerts,
            model=self._settings.JEV_MODEL_ID,
            mock_mode=self._settings.mock_mode,
        )


async def decide_document(
    blocks: Sequence[BlockResult],
    profile: Mapping[str, Any],
    *,
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    fixtures_dir: Path | None = None,
    mock_fixture: str | None = None,
    cell_crops_b64: Mapping[str, str] | None = None,
) -> JevDecisionResult:
    """Helper funcional da Etapa 5 (espelha `extract_document` e `apply_symbolic_filter`)."""
    decider = JevDecider(
        settings=settings,
        transport=transport,
        sleep_fn=sleep_fn,
        fixtures_dir=fixtures_dir,
        mock_fixture=mock_fixture,
    )
    return await decider.decide_blocks(blocks, profile, cell_crops_b64=cell_crops_b64)
