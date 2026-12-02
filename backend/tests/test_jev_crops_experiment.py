"""Testes TDD da Task T5.4 — Recorte vlm_tally no `state` do Jev 1.14 e experimento Brier/ECE."""

from __future__ import annotations

import ast
import base64
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.config import Settings
from app.pipeline.jev_decider import (
    build_row_state_payload,
    decide_document,
    filter_lgpd_allowed_crops,
)
from app.schemas import Alert, BlockResult, CellResult, RowResult
from app.services import profile_loader
from scripts.experiment_jev_crops import (
    CalibrationMetrics,
    ExperimentReport,
    build_synthetic_tally_benchmark,
    compute_brier_score,
    compute_ece,
    format_markdown_report,
    run_experiment,
)

_BACKEND_DIR = Path(__file__).resolve().parents[1]
_SCRIPTS_DIR = _BACKEND_DIR / "scripts"

_BBOX = (10, 10, 80, 50)


def _b64_sentinel(tag: str) -> str:
    return base64.b64encode(f"PNG-SENTINEL-{tag}".encode()).decode("ascii")


def _make_cell(
    cell_id: str,
    column: str,
    *,
    raw_value: str | None = "5",
    parsed_value: float | str | None = 5,
    extractor_used: str = "ppocr_onnx",
    confidence: float = 0.95,
    extractor_confidence: float | None = 0.95,
    subgroups_detected: int | None = None,
    alerts: list[Alert] | None = None,
) -> CellResult:
    return CellResult(
        cell_id=cell_id,
        column=column,
        raw_value=raw_value,
        parsed_value=parsed_value,
        extractor_used=extractor_used,  # type: ignore[arg-type]
        confidence=confidence,
        extractor_confidence=extractor_confidence,
        needs_review=False,
        subgroups_detected=subgroups_detected,
        alerts=list(alerts or []),
        crop_coordinates=_BBOX,
    )


def _live_settings(*, max_retries: int = 1) -> Settings:
    return Settings(
        _env_file=None,
        MOCK_EXTERNAL_APIS=False,
        OPENROUTER_API_KEY="sk-or-v1-sentinel-t54-secret",
        OPENROUTER_DECISIONS_URL="https://openrouter.ai/api/alpha/decisions",
        JEV_MODEL_ID="typesafe/jev-1.14",
        JEV_TIMEOUT_S=10,
        CLOUDFLARE_ACCOUNT_ID="acct-test-only",
        CLOUDFLARE_API_TOKEN="cf-test-only",
        HTTP_MAX_RETRIES=max_retries,
    )


def _synthetic_profile(*, include_cell_crops: bool = False) -> dict[str, Any]:
    return {
        "profile_id": "ensaio_tally_v1",
        "schema_version": "1.0",
        "domain": "Agronomia - Contagem",
        "document_title": "Ficha de Contagem",
        "layout": {
            "multi_block": False,
            "row_mode": "dynamic",
            "expected_rows_per_block": None,
            "block_anchor_header": "PARCELA",
            "footer_anchors": ["OBS"],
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
                "canonical_name": "MARCAS",
                "aliases": ["MARCAS"],
                "data_type": "tally_square_sum",
                "extractor": "vlm_tally",
                "required": False,
                "empty_default": 0,
            },
        ],
        "validation_rules": [],
        "jev": {
            "enabled": True,
            "granularity": "row",
            "question_templates": ["value_plausible"],
            "include_cell_crops": include_cell_crops,
        },
        "confidence_threshold": 0.85,
        "export_mode": "layout_papel",
    }


def test_profile_schema_accepts_jev_include_cell_crops_boolean() -> None:
    """INV-04: profile.schema.json aceita jev.include_cell_crops booleano e rejeita tipo inválido."""
    profile_loader.validate_profile_data(_synthetic_profile(include_cell_crops=True))
    profile_loader.validate_profile_data(_synthetic_profile(include_cell_crops=False))

    invalid = _synthetic_profile(include_cell_crops=True)
    invalid["jev"]["include_cell_crops"] = "sim"
    with pytest.raises(profile_loader.ProfileValidationError):
        profile_loader.validate_profile_data(invalid)


def test_filter_lgpd_allowed_crops_blocks_ppocr_peripheral_and_urls_inv05() -> None:
    """INV-05: Só permite base64/data-url de células vlm_tally; bloqueia ppocr, empty_default, periféricos e URLs."""
    profile = _synthetic_profile(include_cell_crops=True)
    row = RowResult(
        row_index=1,
        cells={
            "PARCELA": _make_cell(
                "b1-r1-PARCELA",
                "PARCELA",
                raw_value="7",
                parsed_value=7,
                extractor_used="ppocr_onnx",
                confidence=0.60,
            ),
            "MARCAS": _make_cell(
                "b1-r1-MARCAS",
                "MARCAS",
                raw_value="4",
                parsed_value=4,
                extractor_used="vlm_tally",
                confidence=0.70,
                subgroups_detected=1,
            ),
        },
        alerts=[],
    )

    tally_b64 = _b64_sentinel("VLM_TALLY_OK")
    ppocr_b64 = _b64_sentinel("PPOCR_FORBIDDEN")
    meta_b64 = _b64_sentinel("META_FORBIDDEN")

    allowed = filter_lgpd_allowed_crops(
        row,
        ["PARCELA", "MARCAS"],
        profile,
        {
            "b1-r1-PARCELA": ppocr_b64,
            "b1-meta-data": meta_b64,
            "top_header": meta_b64,
            "b1-r1-MARCAS": tally_b64,
        },
    )
    assert len(allowed) == 1
    col_name, cell_id, data_url = allowed[0]
    assert col_name == "MARCAS"
    assert cell_id == "b1-r1-MARCAS"
    assert data_url == f"data:image/png;base64,{tally_b64}"

    # Rejeita URLs remotas / file:// (segurança / SSRF)
    for forbidden_url in (
        "https://evil.example/image.png",
        "http://127.0.0.1/secret.png",
        "file:///etc/passwd",
        "data:text/html;base64,PHNjcmlwdD4=",
    ):
        assert (
            filter_lgpd_allowed_crops(
                row,
                ["MARCAS"],
                profile,
                {"b1-r1-MARCAS": forbidden_url},
            )
            == []
        )

    # Rejeita quando a célula é empty_default mesmo em coluna vlm_tally
    empty_row = row.model_copy(deep=True)
    empty_row.cells["MARCAS"].extractor_used = "empty_default"
    assert (
        filter_lgpd_allowed_crops(
            empty_row,
            ["MARCAS"],
            profile,
            {"b1-r1-MARCAS": tally_b64},
        )
        == []
    )


@pytest.mark.asyncio
async def test_jev_multimodal_state_sends_only_vlm_tally_crop_and_preserves_inv01_inv05() -> None:
    """T5.4 / INV-01 / INV-05: Com include_cell_crops=True, envia lista multimodal só com recorte vlm_tally."""
    captured_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_bodies.append(body)
        return httpx.Response(
            200,
            json={
                "id": "dec-mm-001",
                "model": "typesafe/jev-1.14",
                "answers": {
                    "PARCELA_plausivel": {"noul": 0.93},
                    "MARCAS_plausivel": {"noul": 0.89},
                },
            },
        )

    profile_on = _synthetic_profile(include_cell_crops=True)
    profile_off = _synthetic_profile(include_cell_crops=False)

    block = BlockResult(
        block_index=1,
        metadata={"lote": "10"},
        metadata_cells={},
        bbox=(0, 0, 400, 300),
        rows=[
            RowResult(
                row_index=1,
                cells={
                    "PARCELA": _make_cell(
                        "b1-r1-PARCELA",
                        "PARCELA",
                        raw_value="7",
                        parsed_value=7,
                        extractor_used="ppocr_onnx",
                        confidence=0.65,
                        extractor_confidence=0.65,
                    ),
                    "MARCAS": _make_cell(
                        "b1-r1-MARCAS",
                        "MARCAS",
                        raw_value="4",
                        parsed_value=4,
                        extractor_used="vlm_tally",
                        confidence=0.70,
                        extractor_confidence=0.70,
                        subgroups_detected=1,
                        alerts=[
                            Alert(
                                rule_id="regra_teste",
                                severity="warning",
                                source="rule",
                                message="Alerta de teste.",
                            )
                        ],
                    ),
                },
                alerts=[],
            )
        ],
    )
    snapshot = block.model_dump()

    tally_b64 = _b64_sentinel("ALLOWED_TALLY")
    ppocr_b64 = _b64_sentinel("BLOCKED_PPOCR")
    periph_b64 = _b64_sentinel("BLOCKED_PERIPHERAL")
    crops_map = {
        "b1-r1-PARCELA": ppocr_b64,
        "b1-r1-MARCAS": tally_b64,
        "b1-meta-lote": periph_b64,
        "document_title_area": periph_b64,
    }

    # 1) include_cell_crops=True -> envia state multimodal contendo APENAS tally_b64
    res_mm = await decide_document(
        [block],
        profile_on,
        settings=_live_settings(),
        transport=httpx.MockTransport(handler),
        cell_crops_b64=crops_map,
    )
    assert block.model_dump() == snapshot
    assert res_mm.jev_calls == 1
    assert res_mm.crops_sent == 1
    assert len(captured_bodies) == 1

    mm_state = captured_bodies[0]["state"]
    assert isinstance(mm_state, list)
    serialized = json.dumps(mm_state)
    assert tally_b64 in serialized
    assert ppocr_b64 not in serialized
    assert periph_b64 not in serialized
    image_parts = [part for part in mm_state if part.get("type") == "image_url"]
    assert len(image_parts) == 1
    assert image_parts[0]["image_url"]["url"] == f"data:image/png;base64,{tally_b64}"

    # INV-01 / INV-02: valor e alerta preservados
    out_marcas = res_mm.blocks[0].rows[0].cells["MARCAS"]
    assert out_marcas.raw_value == "4"
    assert out_marcas.parsed_value == 4
    assert out_marcas.confidence == pytest.approx(0.89)
    assert out_marcas.needs_review is True  # alerta warning ativo!

    # 2) include_cell_crops=False -> envia state textual puro e crops_sent == 0
    captured_bodies.clear()
    res_txt = await decide_document(
        [block],
        profile_off,
        settings=_live_settings(),
        transport=httpx.MockTransport(handler),
        cell_crops_b64=crops_map,
    )
    assert res_txt.crops_sent == 0
    assert isinstance(captured_bodies[0]["state"], str)
    assert tally_b64 not in captured_bodies[0]["state"]

    # 3) include_cell_crops=True mas sem recortes elegíveis -> fallback limpo para state str
    state_fallback, crops_count = build_row_state_payload(
        block,
        block.rows[0],
        profile_on,
        flagged_columns=["PARCELA", "MARCAS"],
        cell_crops_b64={"b1-r1-PARCELA": ppocr_b64},
    )
    assert crops_count == 0
    assert isinstance(state_fallback, str)


# --- Testes do harness experimental (T5.4) ---


def test_brier_score_and_ece_math_and_edge_cases() -> None:
    """Métricas Brier Score e ECE em stdlib pura tratam lista vazia, 0.0 e 1.0 corretamente."""
    assert compute_brier_score([]) == 0.0
    assert compute_ece([]) == 0.0

    # Calibração perfeita: previsões (1.0, 1) e (0.0, 0) -> Brier=0.0, ECE=0.0
    perfect = [(1.0, 1), (0.0, 0), (1.0, 1), (0.0, 0)]
    assert compute_brier_score(perfect) == pytest.approx(0.0)
    assert compute_ece(perfect, n_bins=10) == pytest.approx(0.0)

    # Completamente errado: (1.0, 0) e (0.0, 1) -> Brier=1.0, ECE=1.0
    worst = [(1.0, 0), (0.0, 1)]
    assert compute_brier_score(worst) == pytest.approx(1.0)
    assert compute_ece(worst, n_bins=10) == pytest.approx(1.0)

    # Caso intermediário: [(0.8, 1), (0.8, 0)] -> Brier = (0.04 + 0.64)/2 = 0.34, ECE = |0.5 - 0.8| = 0.3
    mid = [(0.8, 1), (0.8, 0)]
    assert compute_brier_score(mid) == pytest.approx(0.34)
    assert compute_ece(mid, n_bins=10) == pytest.approx(0.30)


def test_synthetic_tally_benchmark_is_anonymous_balanced_and_has_valid_pngs() -> None:
    """Benchmark sintético gera 8 casos anônimos balanceados (4 acertos, 4 erros) com PNGs válidos."""
    cases = build_synthetic_tally_benchmark()
    assert len(cases) == 8
    correct_count = sum(1 for c in cases if c.is_correct)
    error_count = sum(1 for c in cases if not c.is_correct)
    assert correct_count == 4
    assert error_count == 4

    for case in cases:
        raw_png = base64.b64decode(case.tally_crop_b64)
        assert raw_png.startswith(b"\x89PNG\r\n\x1a\n")
        assert case.ppocr_sentinel_b64 != case.tally_crop_b64


@pytest.mark.asyncio
async def test_run_experiment_compares_text_only_vs_multimodal_and_enforces_lgpd() -> None:
    """T5.4 / INV-05 / INV-07 / INV-08: Compara braços A/B via MockTransport sem vazar recorte ppocr."""
    seen_text_states = 0
    seen_multimodal_states = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal seen_text_states, seen_multimodal_states
        body = json.loads(request.content.decode("utf-8"))
        state = body["state"]
        serialized = json.dumps(body)
        # Nenhum recorte sentinela ppocr_onnx pode aparecer no payload
        assert "PPOCR-SENTINEL-" not in serialized

        if isinstance(state, list):
            seen_multimodal_states += 1
            # Braço multimodal simulado melhor calibrado: S01..S04 são acertos, S05..S08 são erros
            text_part = state[0]["text"]
            is_ok = any(f"amostra={code}" in text_part for code in ("S01", "S02", "S03", "S04"))
            noul = 0.92 if is_ok else 0.25
        else:
            seen_text_states += 1
            is_ok = any(f"amostra={code}" in state for code in ("S01", "S02", "S03", "S04"))
            noul = 0.80 if is_ok else 0.75

        answers = {q_key: {"noul": noul} for q_key in body["questions"]}
        return httpx.Response(200, json={"id": "dec-exp", "model": "typesafe/jev-1.14", "answers": answers})

    report = await run_experiment(
        live=True,
        settings=_live_settings(),
        transport=httpx.MockTransport(handler),
    )
    assert isinstance(report, ExperimentReport)
    assert isinstance(report.text_only, CalibrationMetrics)
    assert isinstance(report.multimodal_crop, CalibrationMetrics)
    assert seen_text_states == 8
    assert seen_multimodal_states == 8
    assert report.text_only.crops_sent == 0
    assert report.multimodal_crop.crops_sent == 8
    assert report.multimodal_crop.brier_score < report.text_only.brier_score
    assert report.multimodal_crop.ece < report.text_only.ece

    md = format_markdown_report(report)
    assert "text_only" in md
    assert "multimodal_crop" in md
    assert "Brier Score" in md

    # Modo offline (--mock) funciona sem chave nem rede
    mock_report = await run_experiment(live=False)
    assert mock_report.mock_mode is True
    assert mock_report.text_only.n_samples == 8
    assert mock_report.multimodal_crop.crops_sent == 8

    # Auditoria AST do script experimental (INV-06 / INV-07 / INV-08)
    script_src = (_SCRIPTS_DIR / "experiment_jev_crops.py").read_text(encoding="utf-8")
    tree = ast.parse(script_src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name not in {"requests", "sklearn", "scipy", "matplotlib"}
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] not in {"requests", "sklearn", "scipy", "matplotlib"}
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"eval", "exec"}
