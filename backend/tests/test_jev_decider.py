"""Testes da Etapa 5 — `review_rules.py` (T5.3) e `jev_decider.py` (T5.1/T5.3)."""

from __future__ import annotations

import math
from typing import Any

from app.pipeline.review_rules import (
    cell_requires_jev,
    compute_needs_review,
    is_cell_extractor_failed,
    recompute_document_needs_review,
    row_requires_jev,
    select_flagged_columns_for_row,
)
from app.schemas import Alert, BlockResult, CellResult, RowResult

_BBOX = (10, 10, 60, 40)


def _make_cell(
    cell_id: str,
    column: str,
    *,
    raw_value: str | None = "5",
    parsed_value: float | str | None = 5,
    human_value: float | str | None = None,
    extractor_used: str = "ppocr_onnx",
    confidence: float = 0.95,
    extractor_confidence: float | None = 0.95,
    needs_review: bool = False,
    subgroups_detected: int | None = None,
    alerts: list[Alert] | None = None,
) -> CellResult:
    return CellResult(
        cell_id=cell_id,
        column=column,
        raw_value=raw_value,
        parsed_value=parsed_value,
        human_value=human_value,
        extractor_used=extractor_used,  # type: ignore[arg-type]
        confidence=confidence,
        extractor_confidence=extractor_confidence,
        needs_review=needs_review,
        subgroups_detected=subgroups_detected,
        alerts=list(alerts or []),
        crop_coordinates=_BBOX,
    )


def _synthetic_profile(*, jev_enabled: bool = True, threshold: float = 0.85) -> dict[str, Any]:
    return {
        "profile_id": "ensaio_agricola_v1",
        "schema_version": "1.0",
        "domain": "Agronomia - Parcelas",
        "document_title": "Ficha de Campo",
        "layout": {
            "multi_block": False,
            "row_mode": "dynamic",
            "expected_rows_per_block": None,
            "block_anchor_header": "PARCELA",
            "footer_anchors": ["OBS"],
            "peripheral_metadata": [
                {
                    "field": "lote",
                    "search_zones": ["top_header"],
                    "regex": r"^\d+$",
                    "propagate_to_rows": True,
                }
            ],
        },
        "columns": [
            {
                "canonical_name": "PARCELA",
                "aliases": ["PARCELA"],
                "data_type": "integer",
                "extractor": "ppocr_onnx",
                "required": True,
            },
            {
                "canonical_name": "PESO",
                "aliases": ["PESO"],
                "data_type": "decimal",
                "extractor": "ppocr_onnx",
                "required": False,
            },
            {
                "canonical_name": "CONTAGEM",
                "aliases": ["CONTAGEM"],
                "data_type": "tally_square_sum",
                "extractor": "vlm_tally",
                "required": False,
                "empty_default": 0,
            },
        ],
        "validation_rules": [],
        "jev": {
            "enabled": jev_enabled,
            "granularity": "row",
            "question_templates": ["value_plausible"],
        },
        "confidence_threshold": threshold,
        "export_mode": "layout_papel",
    }


def test_compute_needs_review_handles_nan_and_rules() -> None:
    """Regra única trata NaN/inf como baixa confiança e respeita todos os 4 critérios."""
    assert compute_needs_review(math.nan, [], False, 5, 0.85) is True
    assert compute_needs_review(math.inf, [], False, 5, 0.85) is True
    assert compute_needs_review(0.95, [], False, 5, 0.85) is False
    assert compute_needs_review(0.84, [], False, 5, 0.85) is True
    assert (
        compute_needs_review(
            0.99,
            [Alert(rule_id="r1", severity="warning", source="rule", message="warn")],
            False,
            5,
            0.85,
        )
        is True
    )
    assert compute_needs_review(0.99, [], True, None, 0.85) is True
    assert compute_needs_review(0.99, [], False, 5, 0.85, extractor_failed=True) is True


def test_select_flagged_columns_skips_clean_rows_and_empty_default() -> None:
    """Linha limpa (incluindo empty_default com conf=1.0) não dispara Jev."""
    clean_row = RowResult(
        row_index=1,
        cells={
            "PARCELA": _make_cell("b1-r1-PARCELA", "PARCELA", raw_value="1", parsed_value=1, confidence=0.96),
            "PESO": _make_cell("b1-r1-PESO", "PESO", raw_value="12.5", parsed_value=12.5, confidence=0.92),
            "CONTAGEM": _make_cell(
                "b1-r1-CONTAGEM",
                "CONTAGEM",
                raw_value=None,
                parsed_value=0,
                extractor_used="empty_default",
                confidence=1.0,
                extractor_confidence=1.0,
            ),
        },
        alerts=[],
    )
    req = {"PARCELA": True, "PESO": False, "CONTAGEM": False}

    assert is_cell_extractor_failed(clean_row.cells["CONTAGEM"]) is False
    assert cell_requires_jev(clean_row.cells["CONTAGEM"], threshold=0.85, required=False) is False
    assert select_flagged_columns_for_row(clean_row, threshold=0.85, required_by_column=req) == []
    assert row_requires_jev(clean_row, threshold=0.85, required_by_column=req) is False


def test_select_flagged_columns_handles_row_alerts_fallback() -> None:
    """INV-03: row.alerts sem alerta nas células seleciona colunas não-empty_default (ou todas)."""
    row_with_alert = RowResult(
        row_index=2,
        cells={
            "PARCELA": _make_cell("b1-r2-PARCELA", "PARCELA", raw_value="2", parsed_value=2, confidence=0.96),
            "PESO": _make_cell("b1-r2-PESO", "PESO", raw_value="99", parsed_value=99, confidence=0.95),
            "CONTAGEM": _make_cell(
                "b1-r2-CONTAGEM",
                "CONTAGEM",
                raw_value=None,
                parsed_value=0,
                extractor_used="empty_default",
                confidence=1.0,
            ),
        },
        alerts=[
            Alert(
                rule_id="peso_inconsistente",
                severity="warning",
                source="rule",
                message="Alerta de linha sem duplicação nas células.",
            )
        ],
    )
    selected = select_flagged_columns_for_row(row_with_alert, threshold=0.85)
    assert selected == ["PARCELA", "PESO"]
    assert row_requires_jev(row_with_alert, threshold=0.85) is True

    # Se todas forem empty_default, ainda seleciona todas para não descartar o alerta
    all_empty_row = RowResult(
        row_index=3,
        cells={
            "CONTAGEM": _make_cell(
                "b1-r3-CONTAGEM",
                "CONTAGEM",
                raw_value=None,
                parsed_value=0,
                extractor_used="empty_default",
                confidence=1.0,
            ),
        },
        alerts=[
            Alert(
                rule_id="linha_vazia",
                severity="warning",
                source="rule",
                message="Linha com alerta.",
            )
        ],
    )
    assert select_flagged_columns_for_row(all_empty_row, threshold=0.85) == ["CONTAGEM"]


def test_recompute_document_needs_review_counts_data_and_metadata_cells() -> None:
    """Recalcula needs_review em células de dados e metadata_cells e retorna contagem exata."""
    profile = _synthetic_profile(threshold=0.85)
    block = BlockResult(
        block_index=1,
        metadata={"lote": None},
        metadata_cells={
            "lote": _make_cell(
                "b1-meta-lote",
                "lote",
                raw_value=None,
                parsed_value=None,
                confidence=0.95,
                needs_review=False,
                alerts=[
                    Alert(
                        rule_id="missing_block_metadata",
                        severity="warning",
                        source="regex",
                        message="Metadado ausente.",
                    )
                ],
            )
        },
        bbox=(0, 0, 400, 300),
        rows=[
            RowResult(
                row_index=1,
                cells={
                    "PARCELA": _make_cell(
                        "b1-r1-PARCELA",
                        "PARCELA",
                        raw_value=None,
                        parsed_value=None,
                        confidence=0.95,
                        needs_review=False,
                    ),
                    "PESO": _make_cell(
                        "b1-r1-PESO",
                        "PESO",
                        raw_value="10",
                        parsed_value=10,
                        confidence=0.95,
                        needs_review=True,
                    ),
                },
                alerts=[],
            )
        ],
    )

    flagged = recompute_document_needs_review([block], profile)
    assert flagged == 2
    assert block.metadata_cells["lote"].needs_review is True
    assert block.rows[0].cells["PARCELA"].needs_review is True  # required & parsed_value is None
    assert block.rows[0].cells["PESO"].needs_review is False  # limpa -> volta para False


import ast
import json
import logging
import re
from pathlib import Path

import httpx
import pytest
from app.config import Settings
from app.pipeline.jev_decider import (
    JevAnswerItem,
    JevDecisionResult,
    build_row_questions,
    build_row_state,
    decide_document,
)
from app.services import profile_loader
from pydantic import ValidationError

_PIPELINE_DIR = Path(__file__).resolve().parents[1] / "app" / "pipeline"


def _live_settings(*, max_retries: int = 3, timeout_s: int = 10) -> Settings:
    return Settings(
        _env_file=None,
        MOCK_EXTERNAL_APIS=False,
        OPENROUTER_API_KEY="sk-or-v1-sentinel-secret-token-999",
        OPENROUTER_DECISIONS_URL="https://openrouter.ai/api/alpha/decisions",
        JEV_MODEL_ID="typesafe/jev-1.14",
        JEV_TIMEOUT_S=timeout_s,
        CLOUDFLARE_ACCOUNT_ID="acct-test-only",
        CLOUDFLARE_API_TOKEN="cf-test-only",
        HTTP_MAX_RETRIES=max_retries,
    )


def _mock_settings() -> Settings:
    return Settings(
        _env_file=None,
        MOCK_EXTERNAL_APIS=True,
        JEV_MODEL_ID="typesafe/jev-1.14",
    )


def _profile_zootecnia() -> dict[str, Any]:
    profile, _ = profile_loader.get_profile_with_hash("zootecnia_controle_semanal_v1")
    return profile


def _make_flagged_zootecnia_block(*, with_symbolic_alert: bool = True) -> BlockResult:
    ovos_alerts = (
        [
            Alert(
                rule_id="acumulo_coleta_ovos",
                severity="warning",
                source="rule",
                message="Total de ovos excede o nº de aves.",
            )
        ]
        if with_symbolic_alert
        else []
    )
    ovos_conf = 0.88 if with_symbolic_alert else 0.72
    row_flagged = RowResult(
        row_index=5,
        cells={
            "GAIOLA": _make_cell("b2-r5-GAIOLA", "GAIOLA", raw_value="5", parsed_value=5, confidence=0.97, extractor_confidence=0.97),
            "N_AVES": _make_cell(
                "b2-r5-N_AVES",
                "N_AVES",
                raw_value="6",
                parsed_value=6,
                confidence=0.80 if not with_symbolic_alert else 0.91,
                extractor_confidence=0.80 if not with_symbolic_alert else 0.91,
                alerts=list(ovos_alerts),
            ),
            "OVOS_INT": _make_cell(
                "b2-r5-OVOS_INT",
                "OVOS_INT",
                raw_value="9",
                parsed_value=9,
                extractor_used="vlm_tally",
                confidence=ovos_conf,
                extractor_confidence=ovos_conf,
                subgroups_detected=3,
                alerts=list(ovos_alerts),
            ),
            "OVOS_QUEB": _make_cell(
                "b2-r5-OVOS_QUEB",
                "OVOS_QUEB",
                raw_value=None,
                parsed_value=0,
                extractor_used="empty_default",
                confidence=1.0,
                extractor_confidence=1.0,
            ),
            "AVES_MORTAS": _make_cell(
                "b2-r5-AVES_MORTAS",
                "AVES_MORTAS",
                raw_value=None,
                parsed_value=0,
                extractor_used="empty_default",
                confidence=1.0,
                extractor_confidence=1.0,
            ),
        },
        alerts=list(ovos_alerts),
    )
    return BlockResult(
        block_index=2,
        metadata={"data_coleta": "15/11/26", "grupo": "2"},
        metadata_cells={},
        bbox=(0, 0, 800, 600),
        rows=[row_flagged],
    )


@pytest.mark.asyncio
async def test_jev_clean_rows_make_zero_calls() -> None:
    """T5.3: Linhas limpas (incluindo empty_default) fazem 0 chamadas HTTP ao Jev."""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"id": "dec-unexpected", "answers": {}})

    profile = _synthetic_profile(jev_enabled=True, threshold=0.85)
    clean_block = BlockResult(
        block_index=1,
        metadata={"lote": "10"},
        metadata_cells={},
        bbox=(0, 0, 400, 300),
        rows=[
            RowResult(
                row_index=1,
                cells={
                    "PARCELA": _make_cell("b1-r1-PARCELA", "PARCELA", raw_value="1", parsed_value=1, confidence=0.96),
                    "PESO": _make_cell("b1-r1-PESO", "PESO", raw_value="4.5", parsed_value=4.5, confidence=0.93),
                    "CONTAGEM": _make_cell(
                        "b1-r1-CONTAGEM",
                        "CONTAGEM",
                        raw_value=None,
                        parsed_value=0,
                        extractor_used="empty_default",
                        confidence=1.0,
                        extractor_confidence=1.0,
                    ),
                },
                alerts=[],
            )
        ],
    )

    result = await decide_document(
        [clean_block],
        profile,
        settings=_live_settings(),
        transport=httpx.MockTransport(handler),
    )
    assert isinstance(result, JevDecisionResult)
    assert result.jev_calls == 0
    assert result.flagged_cells == 0
    assert calls == []


@pytest.mark.asyncio
async def test_jev_disabled_in_profile_makes_zero_calls() -> None:
    """Quando profile.jev.enabled=False, Jev não é chamado e needs_review é recalculado."""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"id": "dec-unexpected", "answers": {}})

    profile = _synthetic_profile(jev_enabled=False, threshold=0.85)
    block = BlockResult(
        block_index=1,
        metadata={"lote": "10"},
        metadata_cells={},
        bbox=(0, 0, 400, 300),
        rows=[
            RowResult(
                row_index=1,
                cells={
                    "PARCELA": _make_cell("b1-r1-PARCELA", "PARCELA", raw_value="1", parsed_value=1, confidence=0.50),
                    "PESO": _make_cell("b1-r1-PESO", "PESO", raw_value="4.5", parsed_value=4.5, confidence=0.95),
                },
                alerts=[],
            )
        ],
    )

    result = await decide_document(
        [block],
        profile,
        settings=_live_settings(),
        transport=httpx.MockTransport(handler),
    )
    assert result.jev_calls == 0
    assert calls == []
    assert result.flagged_cells == 1
    assert result.blocks[0].rows[0].cells["PARCELA"].needs_review is True
    assert result.blocks[0].rows[0].cells["PARCELA"].confidence == pytest.approx(0.50)


@pytest.mark.asyncio
async def test_jev_mock_mode_low_conf_and_plausible_fixtures() -> None:
    """T5.1/T5.3/INV-02: Modo mock usa fixtures Jev e mantém needs_review=True se houver alerta."""
    profile = _profile_zootecnia()
    block_with_alert = _make_flagged_zootecnia_block(with_symbolic_alert=True)

    # 1) Fixture conservadora (row_warning_low_conf): OVOS_INT=0.62, N_AVES=0.94
    res_low = await decide_document(
        [block_with_alert],
        profile,
        settings=_mock_settings(),
        mock_fixture="row_warning_low_conf",
    )
    assert res_low.mock_mode is True
    assert res_low.jev_calls == 1
    row_low = res_low.blocks[0].rows[0]
    assert row_low.cells["OVOS_INT"].confidence == pytest.approx(0.62)
    assert row_low.cells["OVOS_INT"].extractor_confidence == pytest.approx(0.88)
    assert row_low.cells["OVOS_INT"].needs_review is True
    assert row_low.cells["N_AVES"].confidence == pytest.approx(0.94)
    assert row_low.cells["N_AVES"].needs_review is True  # alerta warning ativo -> INV-02

    # 2) Fixture plausível (row_warning_plausible): OVOS_INT=0.91 >= 0.85, MAS alerta warning continua -> needs_review=True (INV-02)
    res_plausible = await decide_document(
        [block_with_alert],
        profile,
        settings=_mock_settings(),
        mock_fixture="row_warning_plausible",
    )
    assert res_plausible.jev_calls == 1
    row_p = res_plausible.blocks[0].rows[0]
    assert row_p.cells["OVOS_INT"].confidence == pytest.approx(0.91)
    assert row_p.cells["OVOS_INT"].needs_review is True  # nunca apaga alerta simbólico!

    # 3) Célula sinalizada SÓ por baixa confiança (sem alerta simbólico): noul=0.91 >= 0.85 libera needs_review=False
    block_low_conf_only = _make_flagged_zootecnia_block(with_symbolic_alert=False)
    res_cleared = await decide_document(
        [block_low_conf_only],
        profile,
        settings=_mock_settings(),
        mock_fixture="row_warning_plausible",
    )
    assert res_cleared.jev_calls == 1
    row_c = res_cleared.blocks[0].rows[0]
    assert row_c.cells["OVOS_INT"].confidence == pytest.approx(0.91)
    assert row_c.cells["OVOS_INT"].needs_review is False
    assert row_c.cells["N_AVES"].confidence == pytest.approx(0.97)
    assert row_c.cells["N_AVES"].needs_review is False


@pytest.mark.asyncio
async def test_jev_live_http_groups_questions_by_row_and_updates_confidence() -> None:
    """T5.1/D6/INV-05/INV-07: Agrupa perguntas noul por linha via httpx sem vazar imagens."""
    captured_requests: list[tuple[str, dict[str, str], dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append((str(request.url), dict(request.headers), body))
        return httpx.Response(
            200,
            json={
                "id": "dec-live-001",
                "model": "typesafe/jev-1.14",
                "answers": {
                    "N_AVES_plausivel": {"noul": 0.96},
                    "OVOS_INT_plausivel": {"noul": 0.64},
                },
            },
        )

    profile = _profile_zootecnia()
    clean_row = RowResult(
        row_index=1,
        cells={
            "GAIOLA": _make_cell("b2-r1-GAIOLA", "GAIOLA", raw_value="1", parsed_value=1, confidence=0.98),
            "N_AVES": _make_cell("b2-r1-N_AVES", "N_AVES", raw_value="6", parsed_value=6, confidence=0.95),
            "OVOS_INT": _make_cell("b2-r1-OVOS_INT", "OVOS_INT", raw_value="5", parsed_value=5, extractor_used="vlm_tally", confidence=0.92),
            "OVOS_QUEB": _make_cell("b2-r1-OVOS_QUEB", "OVOS_QUEB", raw_value=None, parsed_value=0, extractor_used="empty_default", confidence=1.0),
            "AVES_MORTAS": _make_cell("b2-r1-AVES_MORTAS", "AVES_MORTAS", raw_value=None, parsed_value=0, extractor_used="empty_default", confidence=1.0),
        },
        alerts=[],
    )
    block = _make_flagged_zootecnia_block(with_symbolic_alert=True)
    block.rows.insert(0, clean_row)

    result = await decide_document(
        [block],
        profile,
        settings=_live_settings(),
        transport=httpx.MockTransport(handler),
    )

    assert result.jev_calls == 1
    assert len(captured_requests) == 1
    url, headers, body = captured_requests[0]
    assert url == "https://openrouter.ai/api/alpha/decisions"
    assert headers.get("authorization") == "Bearer sk-or-v1-sentinel-secret-token-999"
    assert body["model"] == "typesafe/jev-1.14"
    assert isinstance(body["state"], str)
    assert "image_url" not in json.dumps(body)
    assert "data:image/" not in body["state"]
    assert set(body["questions"].keys()) == {"N_AVES_plausivel", "OVOS_INT_plausivel"}
    for q_spec in body["questions"].values():
        assert q_spec["type"] == "noul"
        assert "instructions" in q_spec
        assert set(q_spec["criteria"].keys()) == {"true", "false"}

    flagged_row = result.blocks[0].rows[1]
    assert flagged_row.cells["OVOS_INT"].confidence == pytest.approx(0.64)
    assert flagged_row.cells["OVOS_INT"].extractor_confidence == pytest.approx(0.88)
    assert flagged_row.cells["N_AVES"].confidence == pytest.approx(0.96)
    assert flagged_row.cells["GAIOLA"].confidence == pytest.approx(0.97)


@pytest.mark.asyncio
async def test_jev_retries_on_429_and_503_then_succeeds() -> None:
    """Retries com Retry-After em 429 e backoff em 503 antes de retornar 200."""
    attempts = 0
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"error": "rate limit"})
        if attempts == 2:
            return httpx.Response(503, json={"error": "unavailable"})
        return httpx.Response(
            200,
            json={
                "id": "dec-retry-ok",
                "model": "typesafe/jev-1.14",
                "answers": {
                    "N_AVES_plausivel": {"noul": 0.92},
                    "OVOS_INT_plausivel": {"noul": 0.71},
                },
            },
        )

    profile = _profile_zootecnia()
    block = _make_flagged_zootecnia_block(with_symbolic_alert=True)
    result = await decide_document(
        [block],
        profile,
        settings=_live_settings(max_retries=3),
        transport=httpx.MockTransport(handler),
        sleep_fn=fake_sleep,
    )

    assert attempts == 3
    assert sleeps == [0.0, 2.0]
    assert result.jev_calls == 1
    assert result.blocks[0].rows[0].cells["OVOS_INT"].confidence == pytest.approx(0.71)


@pytest.mark.asyncio
async def test_jev_invalid_output_and_missing_question_emit_jev_alert() -> None:
    """INV-03/INV-10: noul booleano/fora de faixa, JSON inválido ou chave ausente emitem jev_invalid_output."""
    with pytest.raises(ValidationError):
        JevAnswerItem.model_validate({"noul": True})
    with pytest.raises(ValidationError):
        JevAnswerItem.model_validate({"noul": 1.5})
    with pytest.raises(ValidationError):
        JevAnswerItem.model_validate({"noul": float("nan")})

    # 1) Resposta com noul booleano (rejeitado pela validação)
    def bad_bool_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"id": "dec-bad", "answers": {"OVOS_INT_plausivel": {"noul": True}}},
        )

    profile = _profile_zootecnia()
    block = _make_flagged_zootecnia_block(with_symbolic_alert=False)
    res_bad = await decide_document(
        [block],
        profile,
        settings=_live_settings(max_retries=1),
        transport=httpx.MockTransport(bad_bool_handler),
    )
    cell_bad = res_bad.blocks[0].rows[0].cells["OVOS_INT"]
    assert cell_bad.confidence == pytest.approx(0.72)  # preservada
    assert cell_bad.needs_review is True
    assert any(a.rule_id == "jev_invalid_output" and a.source == "jev" for a in cell_bad.alerts)

    # 2) Chave ausente em answers (retorna só N_AVES_plausivel, falta OVOS_INT_plausivel)
    def partial_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"id": "dec-partial", "answers": {"N_AVES_plausivel": {"noul": 0.95}}},
        )

    res_partial = await decide_document(
        [block],
        profile,
        settings=_live_settings(max_retries=1),
        transport=httpx.MockTransport(partial_handler),
    )
    row_p = res_partial.blocks[0].rows[0]
    assert row_p.cells["N_AVES"].confidence == pytest.approx(0.95)
    assert row_p.cells["N_AVES"].needs_review is False
    assert row_p.cells["OVOS_INT"].confidence == pytest.approx(0.72)
    assert row_p.cells["OVOS_INT"].needs_review is True
    assert any(a.rule_id == "jev_invalid_output" and a.source == "jev" for a in row_p.cells["OVOS_INT"].alerts)

    # 3) HTTP 200 com corpo não-JSON
    def non_json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-valid-json")

    res_non_json = await decide_document(
        [block],
        profile,
        settings=_live_settings(max_retries=1),
        transport=httpx.MockTransport(non_json_handler),
    )
    assert any(
        a.rule_id == "jev_invalid_output" and a.source == "jev"
        for a in res_non_json.blocks[0].rows[0].cells["OVOS_INT"].alerts
    )


@pytest.mark.asyncio
async def test_jev_upstream_500_and_401_do_not_crash_and_never_leak_secret(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """INV-03/INV-10/INV-11: Falhas HTTP 500/401 geram jev_unavailable sem vazar chave nem derrubar job."""
    secret = "sk-or-v1-sentinel-secret-token-999"
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    profile = _profile_zootecnia()
    block = _make_flagged_zootecnia_block(with_symbolic_alert=False)

    with caplog.at_level(logging.DEBUG):
        res_500 = await decide_document(
            [block],
            profile,
            settings=_live_settings(max_retries=2),
            transport=httpx.MockTransport(lambda req: httpx.Response(500, text="server error")),
            sleep_fn=fake_sleep,
        )
        res_401 = await decide_document(
            [block],
            profile,
            settings=_live_settings(max_retries=2),
            transport=httpx.MockTransport(lambda req: httpx.Response(401, text="unauthorized")),
            sleep_fn=fake_sleep,
        )

    for res in (res_500, res_401):
        cell = res.blocks[0].rows[0].cells["OVOS_INT"]
        assert cell.needs_review is True
        assert cell.confidence == pytest.approx(0.72)
        jev_alerts = [a for a in cell.alerts if a.rule_id == "jev_unavailable"]
        assert len(jev_alerts) == 1
        assert jev_alerts[0].source == "jev"
        assert secret not in jev_alerts[0].message

    assert secret not in caplog.text
    assert "Bearer " not in caplog.text


@pytest.mark.asyncio
async def test_jev_preserves_input_immutability_and_raw_value_inv01() -> None:
    """INV-01/INV-02: Blocos de entrada, raw_value, parsed_value, human_value e extractor_confidence são intocados."""
    profile = _profile_zootecnia()
    block = _make_flagged_zootecnia_block(with_symbolic_alert=True)
    block.rows[0].cells["OVOS_INT"].human_value = None
    snapshot_before = block.model_dump()

    result = await decide_document(
        [block],
        profile,
        settings=_mock_settings(),
        mock_fixture="row_warning_low_conf",
    )

    # Entrada não foi mutada
    assert block.model_dump() == snapshot_before

    # Saída preserva raw_value, parsed_value, human_value e extractor_confidence
    for orig_row, out_row in zip(block.rows, result.blocks[0].rows, strict=True):
        for col_name, orig_cell in orig_row.cells.items():
            out_cell = out_row.cells[col_name]
            assert out_cell.raw_value == orig_cell.raw_value
            assert out_cell.parsed_value == orig_cell.parsed_value
            assert out_cell.human_value == orig_cell.human_value
            assert out_cell.extractor_confidence == orig_cell.extractor_confidence


@pytest.mark.asyncio
async def test_jev_domain_agnostic_profile_and_ast_audit() -> None:
    """INV-04/INV-06/INV-07: Perfil sintético funciona em live/mock e código não tem domínio nem requests/eval."""
    profile = _synthetic_profile(jev_enabled=True, threshold=0.85)
    block = BlockResult(
        block_index=1,
        metadata={"lote": "42"},
        metadata_cells={},
        bbox=(0, 0, 400, 300),
        rows=[
            RowResult(
                row_index=1,
                cells={
                    "PARCELA": _make_cell("b1-r1-PARCELA", "PARCELA", raw_value="1", parsed_value=1, confidence=0.95),
                    "PESO": _make_cell("b1-r1-PESO", "PESO", raw_value="12.3", parsed_value=12.3, confidence=0.60, extractor_confidence=0.60),
                },
                alerts=[],
            )
        ],
    )

    # Verifica build_row_state e build_row_questions
    state_txt = build_row_state(block, block.rows[0], profile)
    assert "Ficha de Campo" in state_txt
    assert "Agronomia - Parcelas" in state_txt
    assert "lote=42" in state_txt
    questions = build_row_questions(block.rows[0], ["PESO"], profile)
    assert list(questions.keys()) == ["PESO_plausivel"]
    assert questions["PESO_plausivel"]["type"] == "noul"

    # Modo mock com perfil sintético (fallback conservador determinístico na fixture padrão)
    res_mock = await decide_document([block], profile, settings=_mock_settings())
    assert res_mock.jev_calls == 1
    assert res_mock.blocks[0].rows[0].cells["PESO"].confidence == pytest.approx(0.62)
    assert res_mock.blocks[0].rows[0].cells["PESO"].needs_review is True

    # Auditoria AST e literais de domínio em jev_decider.py e review_rules.py
    forbidden_domain = (
        "zootecnia",
        "avicultura",
        "gaiola",
        "ovos_int",
        "ovos_queb",
        "n_aves",
        "aves_mortas",
        "data_coleta",
    )
    for filename in ("jev_decider.py", "review_rules.py"):
        source = (_PIPELINE_DIR / filename).read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "requests"
            elif isinstance(node, ast.ImportFrom):
                assert node.module != "requests"
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"eval", "exec"}
        lowered = source.lower()
        for term in forbidden_domain:
            assert re.search(rf"\b{re.escape(term)}\b", lowered) is None, (
                f"Termo de domínio {term!r} encontrado em {filename}"
            )
