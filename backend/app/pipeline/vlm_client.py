import asyncio
import base64
import json
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

import httpx
from app.config import Settings
from app.pipeline.tally_mosaic import DEFAULT_TALLY_MOSAIC_PATH
from app.schemas import Alert
from app.services.mock_fixtures import load_vlm_fixture
from pydantic import BaseModel, Field, StrictInt, ValidationError, model_validator

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)
_CLOUDFLARE_CHAT_URL_TEMPLATE = (
    "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/chat/completions"
)
_DEFAULT_VLM_CONFIDENCE = 0.90
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_MAX_RETRY_AFTER_S = 60.0

_SYSTEM_PROMPT = (
    "Você analisa recortes isolados de células de tabela contendo marcas gráficas de "
    "contagem (tally marks). Para cada célula na ordem enviada, conte os subgrupos "
    "horizontais da esquerda para a direita e some-os. Responda APENAS um objeto JSON "
    'válido no formato {"cells":[{"cell_id":"b1-r1-C1","total":7,"subgroups":[4,3],"legible":true}]}. '
    "Para toda célula legível com total > 0, preencha 'subgroups' com o valor de cada "
    "subgrupo contado (mesmo se houver apenas 1 subgrupo, ex.: [4]), garantindo sempre "
    "sum(subgroups) == total; se total == 0, retorne subgroups=[]. "
    "Se uma célula estiver borrada ou ilegível, retorne total=null, subgroups=[] e legible=false. "
    "Nunca invente valores."
)

_DEFAULT_LEGEND = (
    "Legenda few-shot: | = 1, L/Γ = 2, ⊔/Π = 3, □ = 4, ⧄ ou □| = 5. "
    "Some todos os subgrupos horizontais da esquerda para a direita."
)

_MOSAIC_B64_CACHE: dict[Path, str] = {}


class VlmTallyInput(BaseModel):
    """Recorte isolado de célula `vlm_tally` enviado ao cliente VLM (INV-05)."""

    cell_id: str = Field(min_length=1)
    image_b64: str = Field(min_length=1)


class VlmTallyItem(BaseModel):
    """Item individual validado na saída JSON da VLM (doc 03 §4.1)."""

    cell_id: str = Field(min_length=1)
    total: StrictInt | None = Field(default=None, ge=0)
    subgroups: list[StrictInt] = Field(default_factory=list)
    legible: bool = True

    @model_validator(mode="after")
    def _validate_tally_consistency(self) -> "VlmTallyItem":
        if not self.legible:
            return self
        if self.total is None:
            raise ValueError("Item legível deve informar 'total' inteiro >= 0.")
        if any(isinstance(s, bool) or s <= 0 for s in self.subgroups):
            raise ValueError("Todos os subgrupos devem ser inteiros estritamente positivos.")
        if self.total != sum(self.subgroups):
            raise ValueError(
                f"Inconsistência aritmética: total={self.total} != "
                f"sum(subgroups)={sum(self.subgroups)} (INV-02)."
            )
        return self


class VlmTallyBatch(BaseModel):
    """Envelope JSON de resposta em lote da VLM (doc 03 §4.1)."""

    cells: list[VlmTallyItem]


class VlmCellOutcome(BaseModel):
    """Resultado normalizado por célula devolvido ao roteador de extratores."""

    cell_id: str
    raw_value: str | None = None
    total: int | None = None
    subgroups: list[int] = Field(default_factory=list)
    subgroups_detected: int | None = None
    legible: bool = False
    confidence: float = Field(ge=0.0, le=1.0)
    alerts: list[Alert] = Field(default_factory=list)


class VlmBatchCallResult(BaseModel):
    """Resultado consolidado de uma execução em lote da VLM com metadados de proveniência (INV-09)."""

    outcomes: dict[str, VlmCellOutcome] = Field(default_factory=dict)
    vlm_calls: int = Field(default=0, ge=0)
    model: str
    seed: int
    temperature: float
    mock_mode: bool


def extract_json_payload(raw_text: str) -> dict[str, Any]:
    """
    Extrai um objeto JSON de uma resposta textual da VLM, tolerando cercas Markdown
    (```json ... ```) ou texto envolvente caso `response_format` não seja respeitado (M12).
    """
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ValueError("Resposta vazia da VLM.")

    stripped = raw_text.strip()
    candidates: list[str] = [stripped]

    for match in _JSON_FENCE_RE.finditer(stripped):
        inner = match.group(1).strip()
        if inner:
            candidates.append(inner)

    first_brace = stripped.find("{")
    last_brace = stripped.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidates.append(stripped[first_brace : last_brace + 1])

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed

    raise ValueError("Não foi possível extrair um objeto JSON válido da resposta da VLM.")


def _to_data_url(image_b64: str) -> str:
    cleaned = image_b64.strip()
    if cleaned.startswith("data:image/"):
        return cleaned
    return f"data:image/png;base64,{cleaned}"


def _load_mosaic_b64(tally_rules: dict[str, Any] | None) -> str:
    rel_path = (tally_rules or {}).get("few_shot_mosaic_path")
    if isinstance(rel_path, str) and rel_path.strip():
        candidate = (BACKEND_DIR / rel_path.strip()).resolve()
        if not candidate.is_relative_to(BACKEND_DIR.resolve()):
            raise ValueError("Caminho de mosaico few-shot fora do diretório permitido.")
        mosaic_path = candidate
    else:
        mosaic_path = DEFAULT_TALLY_MOSAIC_PATH.resolve()

    if mosaic_path not in _MOSAIC_B64_CACHE:
        if not mosaic_path.is_file():
            raise FileNotFoundError(f"Mosaico few-shot não encontrado: '{mosaic_path.name}'.")
        _MOSAIC_B64_CACHE[mosaic_path] = base64.b64encode(mosaic_path.read_bytes()).decode("ascii")
    return _MOSAIC_B64_CACHE[mosaic_path]


def _build_legend_text(tally_rules: dict[str, Any] | None) -> str:
    if not tally_rules:
        return _DEFAULT_LEGEND
    stroke_values = tally_rules.get("stroke_values")
    if isinstance(stroke_values, dict) and stroke_values:
        rules_desc = ", ".join(f"{k}={v}" for k, v in stroke_values.items())
        return (
            f"{_DEFAULT_LEGEND} Regras configuradas do perfil: {rules_desc}."
        )
    return _DEFAULT_LEGEND


def _parse_retry_after(response: httpx.Response, default_delay: float) -> float:
    raw = response.headers.get("retry-after")
    if raw is None:
        return default_delay
    try:
        parsed = float(raw.strip())
    except ValueError:
        return default_delay
    if parsed < 0:
        return default_delay
    return min(parsed, _MAX_RETRY_AFTER_S)


def _invalid_outcome(cell_id: str, message: str) -> VlmCellOutcome:
    return VlmCellOutcome(
        cell_id=cell_id,
        raw_value=None,
        total=None,
        subgroups=[],
        subgroups_detected=None,
        legible=False,
        confidence=0.0,
        alerts=[
            Alert(
                rule_id="vlm_invalid_output",
                severity="warning",
                source="extractor",
                message=message,
            )
        ],
    )


def _upstream_error_outcome(cell_id: str, message: str) -> VlmCellOutcome:
    return VlmCellOutcome(
        cell_id=cell_id,
        raw_value=None,
        total=None,
        subgroups=[],
        subgroups_detected=None,
        legible=False,
        confidence=0.0,
        alerts=[
            Alert(
                rule_id="vlm_upstream_error",
                severity="error",
                source="extractor",
                message=message,
            )
        ],
    )


def _illegible_outcome(cell_id: str) -> VlmCellOutcome:
    return VlmCellOutcome(
        cell_id=cell_id,
        raw_value=None,
        total=None,
        subgroups=[],
        subgroups_detected=0,
        legible=False,
        confidence=0.0,
        alerts=[
            Alert(
                rule_id="vlm_illegible",
                severity="warning",
                source="extractor",
                message=f"Célula {cell_id} marcada como ilegível pela VLM.",
            )
        ],
    )


class CloudflareVlmClient:
    """
    Cliente assíncrono em lote para Cloudflare Workers AI (`vlm_tally`) via `httpx.AsyncClient`.
    Garante LGPD (somente mosaico few-shot + recortes isolados), retries com backoff exponencial,
    validação estrita `VlmTallyBatch` sem auto-correção e modo mock determinístico offline.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        fixtures_dir: Path | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._sleep = sleep_fn
        self._fixtures_dir = fixtures_dir

    def _build_payload(
        self,
        chunk: Sequence[VlmTallyInput],
        tally_rules: dict[str, Any] | None,
    ) -> dict[str, Any]:
        mosaic_b64 = _load_mosaic_b64(tally_rules)
        legend_text = _build_legend_text(tally_rules)
        ordered_ids = ", ".join(item.cell_id for item in chunk)

        user_content: list[dict[str, Any]] = [
            {"type": "text", "text": legend_text},
            {"type": "image_url", "image_url": {"url": _to_data_url(mosaic_b64)}},
            {"type": "text", "text": f"Células (ids na ordem): {ordered_ids}"},
        ]
        for item in chunk:
            user_content.append(
                {"type": "image_url", "image_url": {"url": _to_data_url(item.image_b64)}}
            )

        return {
            "model": self._settings.CLOUDFLARE_VLM_MODEL,
            "temperature": self._settings.VLM_TEMPERATURE,
            "seed": self._settings.VLM_SEED,
            "max_tokens": 1200,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
        }

    @staticmethod
    def _has_empty_choice_content(envelope: dict[str, Any]) -> bool:
        choices = envelope.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return False
        message = choices[0].get("message")
        if not isinstance(message, dict):
            return False
        content = message.get("content")
        return isinstance(content, str) and not content.strip()

    def _evaluate_response_envelope(
        self,
        chunk: Sequence[VlmTallyInput],
        envelope: dict[str, Any],
    ) -> dict[str, VlmCellOutcome]:
        try:
            choices = envelope.get("choices")
            if not isinstance(choices, list) or not choices:
                raise ValueError("Campo 'choices' ausente ou vazio na resposta da VLM.")
            message = choices[0].get("message") if isinstance(choices[0], dict) else None
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, str):
                raise TypeError("Conteúdo textual ausente na resposta da VLM.")
            parsed_obj = extract_json_payload(content)
            raw_cells = parsed_obj.get("cells")
            if not isinstance(raw_cells, list):
                raise TypeError("Campo 'cells' ausente ou não é lista na resposta da VLM.")
        except (TypeError, ValueError) as exc:
            msg = f"Saída inválida da VLM no lote: {exc}"
            return {item.cell_id: _invalid_outcome(item.cell_id, msg) for item in chunk}

        grouped: dict[str, list[dict[str, Any]]] = {}
        for entry in raw_cells:
            if not isinstance(entry, dict):
                continue
            cid = entry.get("cell_id")
            if isinstance(cid, str) and cid:
                grouped.setdefault(cid, []).append(entry)

        outcomes: dict[str, VlmCellOutcome] = {}
        for item in chunk:
            entries = grouped.get(item.cell_id)
            if not entries:
                outcomes[item.cell_id] = _invalid_outcome(
                    item.cell_id,
                    f"Célula {item.cell_id} ausente na resposta em lote da VLM.",
                )
                continue
            if len(entries) > 1:
                outcomes[item.cell_id] = _invalid_outcome(
                    item.cell_id,
                    f"Célula {item.cell_id} duplicada ({len(entries)}x) na resposta da VLM.",
                )
                continue

            try:
                validated = VlmTallyItem.model_validate(entries[0])
            except ValidationError as exc:
                outcomes[item.cell_id] = _invalid_outcome(
                    item.cell_id,
                    f"Célula {item.cell_id} rejeitada na validação VlmTallyItem: {exc.error_count()} erro(s).",
                )
                continue

            if not validated.legible:
                outcomes[item.cell_id] = _illegible_outcome(item.cell_id)
                continue

            outcomes[item.cell_id] = VlmCellOutcome(
                cell_id=item.cell_id,
                raw_value=str(validated.total),
                total=validated.total,
                subgroups=list(validated.subgroups),
                subgroups_detected=len(validated.subgroups),
                legible=True,
                confidence=_DEFAULT_VLM_CONFIDENCE,
                alerts=[],
            )

        return outcomes

    async def _send_chunk_with_retries(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: dict[str, str],
        chunk: Sequence[VlmTallyInput],
        tally_rules: dict[str, Any] | None,
    ) -> dict[str, VlmCellOutcome]:
        payload = self._build_payload(chunk, tally_rules)
        max_attempts = max(1, int(self._settings.HTTP_MAX_RETRIES))
        last_reason = "falha desconhecida no provedor VLM"

        for attempt in range(max_attempts):
            try:
                response = await client.post(url, headers=headers, json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_reason = f"erro de rede/timeout ({type(exc).__name__})"
                logger.warning(
                    "Falha transitória na chamada VLM (tentativa %d/%d): %s",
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
                    envelope = response.json()
                except ValueError:
                    return {
                        item.cell_id: _invalid_outcome(
                            item.cell_id,
                            "Resposta HTTP 200 da VLM não contém JSON válido.",
                        )
                        for item in chunk
                    }
                if not isinstance(envelope, dict):
                    return {
                        item.cell_id: _invalid_outcome(
                            item.cell_id,
                            "Envelope JSON inesperado na resposta HTTP 200 da VLM.",
                        )
                        for item in chunk
                    }
                if self._has_empty_choice_content(envelope):
                    last_reason = "HTTP 200 com conteúdo vazio"
                    logger.warning(
                        "Resposta HTTP 200 da VLM com conteúdo vazio (tentativa %d/%d).",
                        attempt + 1,
                        max_attempts,
                    )
                    if attempt < max_attempts - 1:
                        await self._sleep(float(2**attempt))
                        continue
                    return {
                        item.cell_id: _invalid_outcome(
                            item.cell_id,
                            f"Resposta HTTP 200 da VLM retornou conteúdo vazio após {max_attempts} tentativa(s).",
                        )
                        for item in chunk
                    }
                return self._evaluate_response_envelope(chunk, envelope)

            last_reason = f"HTTP {status}"
            logger.warning(
                "Resposta HTTP %d da VLM (tentativa %d/%d).",
                status,
                attempt + 1,
                max_attempts,
            )
            if status in _RETRYABLE_STATUS_CODES and attempt < max_attempts - 1:
                delay = _parse_retry_after(response, float(2**attempt))
                await self._sleep(delay)
                continue
            break

        err_msg = f"Falha ao consultar VLM após {max_attempts} tentativa(s): {last_reason}."
        return {
            item.cell_id: _upstream_error_outcome(item.cell_id, err_msg)
            for item in chunk
        }

    def _load_mock_envelope(self, mock_fixture: str | None) -> dict[str, Any]:
        if mock_fixture is not None:
            return load_vlm_fixture(mock_fixture, fixtures_dir=self._fixtures_dir)

        merged_cells: list[dict[str, Any]] = []
        for name in ("tally_batch_ok", "tally_batch_illegible"):
            env = load_vlm_fixture(name, fixtures_dir=self._fixtures_dir)
            content = env["choices"][0]["message"]["content"]
            parsed = extract_json_payload(content)
            raw_cells = parsed.get("cells")
            if isinstance(raw_cells, list):
                merged_cells.extend(c for c in raw_cells if isinstance(c, dict))
        return {
            "id": "chatcmpl-mock-merged",
            "object": "chat.completion",
            "model": self._settings.CLOUDFLARE_VLM_MODEL,
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": json.dumps({"cells": merged_cells}),
                    },
                    "finish_reason": "stop",
                }
            ],
        }

    async def extract_batch(
        self,
        items: Sequence[VlmTallyInput],
        *,
        tally_rules: dict[str, Any] | None = None,
        mock_fixture: str | None = None,
    ) -> VlmBatchCallResult:
        """
        Processa uma sequência de células `vlm_tally` em lotes de `VLM_BATCH_SIZE`.
        Em `MOCK_EXTERNAL_APIS=true`, opera 100% offline via fixtures locais.
        """
        if not items:
            return VlmBatchCallResult(
                outcomes={},
                vlm_calls=0,
                model=self._settings.CLOUDFLARE_VLM_MODEL,
                seed=self._settings.VLM_SEED,
                temperature=self._settings.VLM_TEMPERATURE,
                mock_mode=self._settings.mock_mode,
            )

        batch_size = max(1, int(self._settings.VLM_BATCH_SIZE))
        chunks = [items[i : i + batch_size] for i in range(0, len(items), batch_size)]
        outcomes: dict[str, VlmCellOutcome] = {}

        if self._settings.mock_mode:
            envelope = self._load_mock_envelope(mock_fixture)
            for chunk in chunks:
                outcomes.update(self._evaluate_response_envelope(chunk, envelope))
            return VlmBatchCallResult(
                outcomes=outcomes,
                vlm_calls=len(chunks),
                model=self._settings.CLOUDFLARE_VLM_MODEL,
                seed=self._settings.VLM_SEED,
                temperature=self._settings.VLM_TEMPERATURE,
                mock_mode=True,
            )

        if self._settings.CLOUDFLARE_ACCOUNT_ID is None or self._settings.CLOUDFLARE_API_TOKEN is None:
            raise ValueError(
                "Credenciais Cloudflare ausentes em Settings para chamada VLM real (INV-11)."
            )

        account_id = self._settings.CLOUDFLARE_ACCOUNT_ID.get_secret_value().strip()
        api_token = self._settings.CLOUDFLARE_API_TOKEN.get_secret_value().strip()
        url = _CLOUDFLARE_CHAT_URL_TEMPLATE.format(account_id=account_id)
        headers = {
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(
            timeout=float(self._settings.VLM_TIMEOUT_S),
            transport=self._transport,
        ) as client:
            for chunk in chunks:
                chunk_outcomes = await self._send_chunk_with_retries(
                    client, url, headers, chunk, tally_rules
                )
                outcomes.update(chunk_outcomes)

        return VlmBatchCallResult(
            outcomes=outcomes,
            vlm_calls=len(chunks),
            model=self._settings.CLOUDFLARE_VLM_MODEL,
            seed=self._settings.VLM_SEED,
            temperature=self._settings.VLM_TEMPERATURE,
            mock_mode=False,
        )
