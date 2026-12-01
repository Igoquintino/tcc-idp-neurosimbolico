import base64
import json
import logging
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.config import Settings
from app.pipeline.vlm_client import (
    CloudflareVlmClient,
    VlmBatchCallResult,
    VlmCellOutcome,
    VlmTallyBatch,
    VlmTallyInput,
    VlmTallyItem,
    extract_json_payload,
)
from pydantic import ValidationError


def test_vlm_tally_item_and_batch_validation_contracts() -> None:
    """INV-02: VlmTallyItem exige total == sum(subgroups) quando legible=True."""
    ok_item = VlmTallyItem(cell_id="b1-r1-COL_A", total=7, subgroups=[4, 3], legible=True)
    assert ok_item.total == 7
    assert ok_item.subgroups == [4, 3]

    zero_item = VlmTallyItem(cell_id="b1-r1-COL_B", total=0, subgroups=[], legible=True)
    assert zero_item.total == 0

    illegible = VlmTallyItem(cell_id="b1-r1-COL_C", total=None, subgroups=[], legible=False)
    assert illegible.legible is False
    assert illegible.total is None

    batch = VlmTallyBatch(cells=[ok_item, zero_item, illegible])
    assert len(batch.cells) == 3

    # total != sum(subgroups) deve ser rejeitado (nunca auto-corrigir)
    with pytest.raises(ValidationError):
        VlmTallyItem(cell_id="b1-r1-COL_A", total=6, subgroups=[4, 3], legible=True)

    # legible=True com total=None deve ser rejeitado
    with pytest.raises(ValidationError):
        VlmTallyItem(cell_id="b1-r1-COL_A", total=None, subgroups=[4], legible=True)

    # subgrupo <= 0 deve ser rejeitado
    with pytest.raises(ValidationError):
        VlmTallyItem(cell_id="b1-r1-COL_A", total=4, subgroups=[4, 0], legible=True)

    with pytest.raises(ValidationError):
        VlmTallyItem(cell_id="b1-r1-COL_A", total=-1, subgroups=[], legible=True)

    with pytest.raises(ValidationError):
        VlmTallyItem.model_validate(
            {"cell_id": "b1-r1-COL_A", "total": True, "subgroups": [1], "legible": True}
        )

    with pytest.raises(ValidationError):
        VlmTallyItem.model_validate(
            {"cell_id": "b1-r1-COL_A", "total": 1, "subgroups": [True], "legible": True}
        )


def test_extract_json_payload_handles_raw_fenced_and_invalid_text() -> None:
    """Suporta JSON puro, cerca Markdown ```json``` e rejeita lixo com ValueError."""
    raw = '{"cells":[{"cell_id":"b1-r1-A","total":5,"subgroups":[5],"legible":true}]}'
    assert extract_json_payload(raw)["cells"][0]["total"] == 5

    fenced = 'Aqui está a resposta:\n```json\n{"cells": [{"cell_id": "c1", "total": 2, "subgroups": [2], "legible": true}]}\n```\n'
    assert extract_json_payload(fenced)["cells"][0]["cell_id"] == "c1"

    wrapped = 'Resultado: {"cells": []} fim.'
    assert extract_json_payload(wrapped) == {"cells": []}

    with pytest.raises(ValueError):
        extract_json_payload("resposta sem json nenhum")

    with pytest.raises(ValueError):
        extract_json_payload('{"cells": [quebrado')


def _live_settings(
    *,
    batch_size: int = 10,
    max_retries: int = 3,
    timeout_s: int = 30,
) -> Settings:
    return Settings(
        _env_file=None,
        MOCK_EXTERNAL_APIS=False,
        OPENROUTER_API_KEY="or-test-key-secret-value",
        CLOUDFLARE_ACCOUNT_ID="acct-secret-999888777",
        CLOUDFLARE_API_TOKEN="cf-token-secret-xyz123",
        CLOUDFLARE_VLM_MODEL="@cf/google/gemma-4-26b-a4b-it",
        VLM_TEMPERATURE=0.0,
        VLM_SEED=42,
        VLM_BATCH_SIZE=batch_size,
        VLM_TIMEOUT_S=timeout_s,
        HTTP_MAX_RETRIES=max_retries,
    )


def _mock_settings(*, batch_size: int = 10) -> Settings:
    return Settings(
        _env_file=None,
        MOCK_EXTERNAL_APIS=True,
        VLM_BATCH_SIZE=batch_size,
    )


def _fake_crop_b64(tag: str) -> str:
    return base64.b64encode(f"fake-png-cell-{tag}".encode()).decode("ascii")


def _chat_completion_json(content: str) -> dict[str, Any]:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "model": "@cf/google/gemma-4-26b-a4b-it",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
    }


@pytest.mark.asyncio
async def test_vlm_client_payload_contract_lgpd_and_reproducibility() -> None:
    """INV-04 / INV-05 / INV-07 / INV-09: URL, auth, seed/temp, mosaico + só recortes isolados."""
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        body = json.dumps(
            {
                "cells": [
                    {"cell_id": "b1-r1-COL_A", "total": 7, "subgroups": [4, 3], "legible": True},
                    {"cell_id": "b1-r1-COL_B", "total": 5, "subgroups": [5], "legible": True},
                ]
            }
        )
        return httpx.Response(200, json=_chat_completion_json(body))

    settings = _live_settings()
    client = CloudflareVlmClient(settings, transport=httpx.MockTransport(handler))
    items = [
        VlmTallyInput(cell_id="b1-r1-COL_A", image_b64=_fake_crop_b64("A")),
        VlmTallyInput(cell_id="b1-r1-COL_B", image_b64=_fake_crop_b64("B")),
    ]
    tally_rules = {
        "stroke_values": {
            "1_side": 1,
            "2_sides": 2,
            "3_sides": 3,
            "closed_square": 4,
            "square_with_diagonal": 5,
            "square_plus_stroke": 5,
        },
        "sum_horizontal_subgroups": True,
        "few_shot_mosaic_path": "profiles/assets/tally_few_shot_v1.png",
    }

    result = await client.extract_batch(items, tally_rules=tally_rules)

    assert isinstance(result, VlmBatchCallResult)
    assert result.vlm_calls == 1
    assert result.model == "@cf/google/gemma-4-26b-a4b-it"
    assert result.seed == 42
    assert result.temperature == 0.0
    assert result.mock_mode is False

    assert len(captured) == 1
    req = captured[0]
    assert req.method == "POST"
    assert (
        str(req.url)
        == "https://api.cloudflare.com/client/v4/accounts/acct-secret-999888777/ai/v1/chat/completions"
    )
    assert req.headers["authorization"] == "Bearer cf-token-secret-xyz123"

    payload = json.loads(req.content.decode("utf-8"))
    assert payload["model"] == "@cf/google/gemma-4-26b-a4b-it"
    assert payload["temperature"] == 0.0
    assert payload["seed"] == 42
    assert payload["response_format"] == {"type": "json_object"}

    # Nenhum literal de domínio no prompt (INV-04) e apenas mosaico + 2 recortes (INV-05)
    serialized_prompt = json.dumps(payload["messages"], ensure_ascii=False).upper()
    for forbidden_domain_word in ("GAIOLA", "OVOS_INT", "OVOS_QUEB", "AVES", "ZOOTECNIA"):
        assert forbidden_domain_word not in serialized_prompt

    user_parts = payload["messages"][1]["content"]
    image_urls = [p["image_url"]["url"] for p in user_parts if p.get("type") == "image_url"]
    assert len(image_urls) == 3  # 1 mosaico few-shot + 2 recortes isolados
    assert all(url.startswith("data:image/png;base64,") for url in image_urls)
    assert image_urls[1].endswith(_fake_crop_b64("A"))
    assert image_urls[2].endswith(_fake_crop_b64("B"))

    # Outcomes validados
    out_a = result.outcomes["b1-r1-COL_A"]
    assert isinstance(out_a, VlmCellOutcome)
    assert out_a.raw_value == "7"
    assert out_a.total == 7
    assert out_a.subgroups == [4, 3]
    assert out_a.subgroups_detected == 2
    assert out_a.legible is True
    assert out_a.confidence >= 0.85
    assert out_a.alerts == []


@pytest.mark.asyncio
async def test_vlm_client_batches_by_vlm_batch_size_and_handles_empty() -> None:
    """Divide em lotes de no máximo VLM_BATCH_SIZE; lista vazia faz 0 chamadas."""
    chunk_sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        user_parts = payload["messages"][1]["content"]
        # Subtrai 1 imagem do mosaico few-shot
        img_count = sum(1 for p in user_parts if p.get("type") == "image_url") - 1
        chunk_sizes.append(img_count)
        text_parts = [p["text"] for p in user_parts if p.get("type") == "text"]
        id_line = text_parts[-1]
        ids_str = id_line.split(":", 1)[1].strip()
        cell_ids = [cid.strip() for cid in ids_str.split(",") if cid.strip()]
        resp_cells = [
            {"cell_id": cid, "total": 1, "subgroups": [1], "legible": True}
            for cid in cell_ids
        ]
        return httpx.Response(200, json=_chat_completion_json(json.dumps({"cells": resp_cells})))

    client = CloudflareVlmClient(_live_settings(batch_size=10), transport=httpx.MockTransport(handler))

    empty_res = await client.extract_batch([])
    assert empty_res.vlm_calls == 0
    assert empty_res.outcomes == {}
    assert chunk_sizes == []

    items = [VlmTallyInput(cell_id=f"b1-r{i}-C", image_b64=_fake_crop_b64(str(i))) for i in range(1, 24)]
    res = await client.extract_batch(items)
    assert res.vlm_calls == 3
    assert chunk_sizes == [10, 10, 3]
    assert len(res.outcomes) == 23
    assert all(o.raw_value == "1" for o in res.outcomes.values())


@pytest.mark.asyncio
async def test_vlm_client_retries_429_5xx_and_timeout_with_exponential_backoff() -> None:
    """429 (Retry-After), 503 e TimeoutException disparam retry com backoff exponencial."""
    attempts = 0
    delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    def handler_429_503(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "1.5"}, text="rate limited")
        if attempts == 2:
            return httpx.Response(503, text="service unavailable")
        body = json.dumps({"cells": [{"cell_id": "b1-r1-C", "total": 4, "subgroups": [4], "legible": True}]})
        return httpx.Response(200, json=_chat_completion_json(body))

    client = CloudflareVlmClient(
        _live_settings(max_retries=3),
        transport=httpx.MockTransport(handler_429_503),
        sleep_fn=fake_sleep,
    )
    res = await client.extract_batch([VlmTallyInput(cell_id="b1-r1-C", image_b64=_fake_crop_b64("1"))])
    assert attempts == 3
    assert delays == [1.5, 2.0]
    assert res.vlm_calls == 1
    assert res.outcomes["b1-r1-C"].raw_value == "4"

    # Timeout na 1ª tentativa, sucesso na 2ª
    timeout_attempts = 0
    timeout_delays: list[float] = []

    async def fake_sleep_2(delay: float) -> None:
        timeout_delays.append(delay)

    def handler_timeout(request: httpx.Request) -> httpx.Response:
        nonlocal timeout_attempts
        timeout_attempts += 1
        if timeout_attempts == 1:
            raise httpx.ReadTimeout("timed out")
        body = json.dumps({"cells": [{"cell_id": "b1-r1-C", "total": 3, "subgroups": [3], "legible": True}]})
        return httpx.Response(200, json=_chat_completion_json(body))

    client2 = CloudflareVlmClient(
        _live_settings(max_retries=3),
        transport=httpx.MockTransport(handler_timeout),
        sleep_fn=fake_sleep_2,
    )
    res2 = await client2.extract_batch([VlmTallyInput(cell_id="b1-r1-C", image_b64=_fake_crop_b64("1"))])
    assert timeout_attempts == 2
    assert timeout_delays == [1.0]
    assert res2.outcomes["b1-r1-C"].raw_value == "3"


@pytest.mark.asyncio
async def test_vlm_client_exhausted_retries_and_401_emit_upstream_error_without_leaking_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """INV-03 / INV-10 / INV-11: falha upstream não derruba job e nunca vaza credenciais."""
    caplog.set_level(logging.WARNING)
    attempts_503 = 0
    delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    def handler_always_503(request: httpx.Request) -> httpx.Response:
        nonlocal attempts_503
        attempts_503 += 1
        return httpx.Response(503, text="upstream down")

    settings = _live_settings(max_retries=3)
    client_503 = CloudflareVlmClient(
        settings, transport=httpx.MockTransport(handler_always_503), sleep_fn=fake_sleep
    )
    res_503 = await client_503.extract_batch(
        [VlmTallyInput(cell_id="b1-r1-C", image_b64=_fake_crop_b64("1"))]
    )
    assert attempts_503 == 3
    assert delays == [1.0, 2.0]
    out_503 = res_503.outcomes["b1-r1-C"]
    assert out_503.raw_value is None
    assert out_503.total is None
    assert out_503.confidence == 0.0
    assert any(
        a.rule_id == "vlm_upstream_error" and a.severity == "error" and a.source == "extractor"
        for a in out_503.alerts
    )

    # HTTP 401 não deve desperdiçar retries
    attempts_401 = 0

    def handler_401(request: httpx.Request) -> httpx.Response:
        nonlocal attempts_401
        attempts_401 += 1
        return httpx.Response(401, text="unauthorized")

    client_401 = CloudflareVlmClient(
        settings, transport=httpx.MockTransport(handler_401), sleep_fn=fake_sleep
    )
    res_401 = await client_401.extract_batch(
        [VlmTallyInput(cell_id="b1-r2-C", image_b64=_fake_crop_b64("2"))]
    )
    assert attempts_401 == 1
    out_401 = res_401.outcomes["b1-r2-C"]
    assert out_401.raw_value is None
    assert any(a.rule_id == "vlm_upstream_error" and a.source == "extractor" for a in out_401.alerts)

    # Nenhum segredo (token ou account_id) aparece em alertas ou logs (INV-11)
    all_messages = " ".join(
        [a.message for a in out_503.alerts + out_401.alerts] + [rec.getMessage() for rec in caplog.records]
    )
    assert "cf-token-secret-xyz123" not in all_messages
    assert "acct-secret-999888777" not in all_messages


@pytest.mark.asyncio
async def test_vlm_client_handles_markdown_fenced_json_invalid_json_missing_duplicate_and_mismatch_cells() -> None:
    """INV-02 / INV-03 / INV-10: parse tolerante e validação rigorosa célula a célula sem auto-correção."""
    # 1) Resposta cercada por Markdown ```json ... ``` com casos mistos
    mixed_content = (
        "```json\n"
        + json.dumps(
            {
                "cells": [
                    {"cell_id": "c-ok", "total": 7, "subgroups": [4, 3], "legible": True},
                    {"cell_id": "c-mismatch", "total": 6, "subgroups": [4, 3], "legible": True},
                    {"cell_id": "c-illegible", "total": None, "subgroups": [], "legible": False},
                    {"cell_id": "c-dup", "total": 2, "subgroups": [2], "legible": True},
                    {"cell_id": "c-dup", "total": 3, "subgroups": [3], "legible": True},
                    {"cell_id": "c-hallucinated", "total": 9, "subgroups": [5, 4], "legible": True},
                ]
            }
        )
        + "\n```"
    )

    client_mixed = CloudflareVlmClient(
        _live_settings(),
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=_chat_completion_json(mixed_content))),
    )
    items = [
        VlmTallyInput(cell_id="c-ok", image_b64=_fake_crop_b64("ok")),
        VlmTallyInput(cell_id="c-mismatch", image_b64=_fake_crop_b64("mm")),
        VlmTallyInput(cell_id="c-illegible", image_b64=_fake_crop_b64("il")),
        VlmTallyInput(cell_id="c-missing", image_b64=_fake_crop_b64("ms")),
        VlmTallyInput(cell_id="c-dup", image_b64=_fake_crop_b64("dp")),
    ]
    res = await client_mixed.extract_batch(items)

    assert set(res.outcomes.keys()) == {"c-ok", "c-mismatch", "c-illegible", "c-missing", "c-dup"}
    assert "c-hallucinated" not in res.outcomes

    assert res.outcomes["c-ok"].raw_value == "7"
    assert res.outcomes["c-ok"].alerts == []

    # Divergência total != sum(subgroups) NUNCA é corrigida para 7 (INV-02)
    mm = res.outcomes["c-mismatch"]
    assert mm.raw_value is None and mm.total is None and mm.confidence == 0.0
    assert any(a.rule_id == "vlm_invalid_output" and a.source == "extractor" for a in mm.alerts)

    # Ilegível
    il = res.outcomes["c-illegible"]
    assert il.raw_value is None and il.legible is False and il.confidence == 0.0
    assert any(a.rule_id == "vlm_illegible" and a.source == "extractor" for a in il.alerts)

    # Ausente na resposta
    ms = res.outcomes["c-missing"]
    assert ms.raw_value is None and ms.confidence == 0.0
    assert any(a.rule_id == "vlm_invalid_output" and a.source == "extractor" for a in ms.alerts)

    # Duplicada no mesmo lote -> ambiguidade -> vlm_invalid_output
    dp = res.outcomes["c-dup"]
    assert dp.raw_value is None and dp.confidence == 0.0
    assert any(a.rule_id == "vlm_invalid_output" and a.source == "extractor" for a in dp.alerts)

    # 2) JSON completamente quebrado -> todas as células do lote recebem vlm_invalid_output
    client_bad = CloudflareVlmClient(
        _live_settings(),
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json=_chat_completion_json("não é json válido!"))
        ),
    )
    res_bad = await client_bad.extract_batch([VlmTallyInput(cell_id="c-1", image_b64=_fake_crop_b64("1"))])
    assert res_bad.outcomes["c-1"].raw_value is None
    assert any(a.rule_id == "vlm_invalid_output" and a.source == "extractor" for a in res_bad.outcomes["c-1"].alerts)


@pytest.mark.asyncio
async def test_vlm_client_mock_mode_offline_uses_fixtures_without_network() -> None:
    """T3.8 / INV-05: MOCK_EXTERNAL_APIS=true lê fixtures locais sem abrir rede."""
    def forbid_network(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Modo mock não pode fazer requisições HTTP reais!")

    fixtures_dir = Path(__file__).resolve().parent / "fixtures"
    client = CloudflareVlmClient(
        _mock_settings(batch_size=2),
        transport=httpx.MockTransport(forbid_network),
        fixtures_dir=fixtures_dir,
    )

    items_ok = [
        VlmTallyInput(cell_id="b1-r1-OVOS_INT", image_b64=_fake_crop_b64("1")),
        VlmTallyInput(cell_id="b1-r1-OVOS_QUEB", image_b64=_fake_crop_b64("2")),
        VlmTallyInput(cell_id="b2-r5-OVOS_INT", image_b64=_fake_crop_b64("3")),
    ]
    res_ok = await client.extract_batch(items_ok, mock_fixture="tally_batch_ok")
    assert res_ok.mock_mode is True
    assert res_ok.vlm_calls == 2  # 3 células com batch_size=2 -> 2 lotes
    assert res_ok.outcomes["b1-r1-OVOS_INT"].raw_value == "7"
    assert res_ok.outcomes["b1-r1-OVOS_INT"].subgroups == [4, 3]
    assert res_ok.outcomes["b1-r1-OVOS_QUEB"].raw_value == "1"
    assert res_ok.outcomes["b2-r5-OVOS_INT"].raw_value == "9"
    assert res_ok.outcomes["b2-r5-OVOS_INT"].subgroups_detected == 3

    items_il = [
        VlmTallyInput(cell_id="b1-r2-OVOS_INT", image_b64=_fake_crop_b64("4")),
        VlmTallyInput(cell_id="b1-r2-OVOS_QUEB", image_b64=_fake_crop_b64("5")),
    ]
    res_il = await client.extract_batch(items_il, mock_fixture="tally_batch_illegible")
    assert res_il.mock_mode is True
    assert res_il.vlm_calls == 1
    assert res_il.outcomes["b1-r2-OVOS_INT"].raw_value == "5"
    assert res_il.outcomes["b1-r2-OVOS_QUEB"].raw_value is None
    assert res_il.outcomes["b1-r2-OVOS_QUEB"].legible is False
    assert any(
        a.rule_id == "vlm_illegible" and a.source == "extractor"
        for a in res_il.outcomes["b1-r2-OVOS_QUEB"].alerts
    )

    # Sem mock_fixture explícito, combina tally_batch_ok + tally_batch_illegible
    res_merged = await client.extract_batch(
        [
            VlmTallyInput(cell_id="b1-r1-OVOS_INT", image_b64=_fake_crop_b64("m1")),
            VlmTallyInput(cell_id="b1-r2-OVOS_QUEB", image_b64=_fake_crop_b64("m2")),
        ]
    )
    assert res_merged.outcomes["b1-r1-OVOS_INT"].raw_value == "7"
    assert res_merged.outcomes["b1-r2-OVOS_QUEB"].legible is False

    # Path traversal no few_shot_mosaic_path deve ser bloqueado antes de qualquer HTTP
    live_client = CloudflareVlmClient(
        _live_settings(), transport=httpx.MockTransport(forbid_network)
    )
    with pytest.raises(ValueError, match="fora do diretório permitido"):
        await live_client.extract_batch(
            [VlmTallyInput(cell_id="b1-r1-C", image_b64=_fake_crop_b64("t"))],
            tally_rules={"few_shot_mosaic_path": "../../etc/passwd"},
        )


@pytest.mark.asyncio
async def test_vlm_client_retries_empty_http_200_and_enforces_subgroups_prompt_t3_7() -> None:
    """T3.7 / INV-02 / INV-03 / INV-04: max_tokens=1200, exemplo de subgroups e retry em HTTP 200 vazio."""
    attempts = 0
    delays: list[float] = []
    captured_payloads: list[dict[str, Any]] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    def handler_empty_then_ok(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        captured_payloads.append(json.loads(request.content.decode("utf-8")))
        if attempts == 1:
            return httpx.Response(200, json=_chat_completion_json("   "))
        body = json.dumps(
            {"cells": [{"cell_id": "b1-r1-C1", "total": 4, "subgroups": [4], "legible": True}]}
        )
        return httpx.Response(200, json=_chat_completion_json(body))

    client_ok = CloudflareVlmClient(
        _live_settings(max_retries=3),
        transport=httpx.MockTransport(handler_empty_then_ok),
        sleep_fn=fake_sleep,
    )
    res_ok = await client_ok.extract_batch(
        [VlmTallyInput(cell_id="b1-r1-C1", image_b64=_fake_crop_b64("1"))]
    )
    assert attempts == 2
    assert delays == [1.0]
    assert res_ok.outcomes["b1-r1-C1"].raw_value == "4"
    assert res_ok.outcomes["b1-r1-C1"].subgroups == [4]
    assert res_ok.outcomes["b1-r1-C1"].alerts == []

    payload = captured_payloads[0]
    assert payload["max_tokens"] == 1200
    system_prompt = payload["messages"][0]["content"]
    assert '"subgroups":[4,3]' in system_prompt
    assert "sum(subgroups) == total" in system_prompt
    for forbidden_domain in ("GAIOLA", "OVOS_INT", "OVOS_QUEB", "AVES", "ZOOTECNIA"):
        assert forbidden_domain not in system_prompt.upper()

    # Se todas as tentativas retornarem HTTP 200 com content vazio -> vlm_invalid_output sem auto-correção
    all_empty_attempts = 0
    all_empty_delays: list[float] = []

    async def fake_sleep_2(delay: float) -> None:
        all_empty_delays.append(delay)

    def handler_always_empty(request: httpx.Request) -> httpx.Response:
        nonlocal all_empty_attempts
        all_empty_attempts += 1
        return httpx.Response(200, json=_chat_completion_json(""))

    client_fail = CloudflareVlmClient(
        _live_settings(max_retries=3),
        transport=httpx.MockTransport(handler_always_empty),
        sleep_fn=fake_sleep_2,
    )
    res_fail = await client_fail.extract_batch(
        [VlmTallyInput(cell_id="b1-r1-C1", image_b64=_fake_crop_b64("1"))]
    )
    assert all_empty_attempts == 3
    assert all_empty_delays == [1.0, 2.0]
    outcome_fail = res_fail.outcomes["b1-r1-C1"]
    assert outcome_fail.raw_value is None
    assert outcome_fail.total is None
    assert outcome_fail.confidence == 0.0
    assert any(
        a.rule_id == "vlm_invalid_output" and a.source == "extractor"
        for a in outcome_fail.alerts
    )

