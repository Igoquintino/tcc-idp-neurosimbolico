"""Testes TDD do roteador de extração visual e isolamento LGPD (Tasks T3.3 e T3.6)."""

from __future__ import annotations

import ast
import base64
import copy
import json
from pathlib import Path
from typing import Any

import cv2
import httpx
import numpy as np
import pytest
from app.config import Settings
from app.pipeline.extractors import (
    DocumentExtractor,
    ExtractionResult,
    ExtractionStats,
    PeripheralTextExtraction,
    extract_document,
)
from app.pipeline.vlm_client import CloudflareVlmClient, VlmTallyInput
from app.schemas import (
    DetectedTable,
    GridCellCrop,
    GridRowCrops,
    LogicalBlockCrops,
    PeripheralZoneCrop,
    VisionResult,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROFILE_01_PATH = BACKEND_DIR / "profiles" / "zootecnia_controle_semanal.json"


def _load_profile_01() -> dict[str, Any]:
    return json.loads(PROFILE_01_PATH.read_text(encoding="utf-8"))


def _make_sentinel_png_b64(color_bgr: tuple[int, int, int], marker_val: int) -> str:
    img = np.full((32, 48, 3), color_bgr, dtype=np.uint8)
    cv2.putText(
        img,
        str(marker_val),
        (4, 24),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (255 - color_bgr[0], 255 - color_bgr[1], 255 - color_bgr[2]),
        2,
    )
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return base64.b64encode(buf.tobytes()).decode("ascii")


def _cell(
    row_idx: int,
    col_idx: int,
    bbox: tuple[int, int, int, int],
    *,
    is_empty: bool = False,
    crop_bbox: tuple[int, int, int, int] | None = None,
    image_b64: str | None = None,
) -> GridCellCrop:
    resolved_crop = crop_bbox or (
        bbox[0] + 2,
        bbox[1] + 2,
        bbox[2] - 2,
        bbox[3] - 2,
    )
    return GridCellCrop(
        row_idx=row_idx,
        col_idx=col_idx,
        bbox=bbox,
        crop_bbox=resolved_crop,
        ink_ratio=0.0 if is_empty else 0.08,
        is_empty=is_empty,
        image_b64=image_b64,
    )


def _sample_vision_for_profile_01(
    *,
    include_b64: bool = True,
    with_unmapped_col: bool = False,
    with_required_empty: bool = False,
) -> VisionResult:
    col_map = {
        0: "GAIOLA",
        1: "N_AVES",
        2: "OVOS_INT",
        3: "OVOS_QUEB",
        4: "AVES_MORTAS",
    }

    def opt_b64(color: tuple[int, int, int], tag: int) -> str | None:
        return _make_sentinel_png_b64(color, tag) if include_b64 else None

    # Linha 1 -> b1-r1-* (OVOS_INT=7 e OVOS_QUEB=1 na fixture tally_batch_ok)
    row1_cells = [
        _cell(1, 0, (20, 120, 120, 170), is_empty=False, image_b64=opt_b64((10, 20, 30), 101)),
        _cell(1, 1, (120, 120, 220, 170), is_empty=False, image_b64=opt_b64((15, 25, 35), 102)),
        _cell(1, 2, (220, 120, 340, 170), is_empty=False, image_b64=opt_b64((20, 30, 40), 103)),
        _cell(1, 3, (340, 120, 460, 170), is_empty=False, image_b64=opt_b64((25, 35, 45), 104)),
        _cell(1, 4, (460, 120, 560, 170), is_empty=True, image_b64=opt_b64((250, 250, 250), 105)),
    ]
    if with_unmapped_col:
        row1_cells.append(
            _cell(1, 5, (560, 120, 640, 170), is_empty=False, image_b64=opt_b64((30, 40, 50), 106))
        )

    # Linha 2 -> b1-r2-* (OVOS_INT=5 legível e OVOS_QUEB ilegível na fixture tally_batch_illegible)
    row2_cells = [
        _cell(
            2,
            0,
            (20, 170, 120, 220),
            is_empty=with_required_empty,
            image_b64=opt_b64((40, 50, 60), 201),
        ),
        _cell(2, 1, (120, 170, 220, 220), is_empty=False, image_b64=opt_b64((45, 55, 65), 202)),
        _cell(2, 2, (220, 170, 340, 220), is_empty=False, image_b64=opt_b64((50, 60, 70), 203)),
        _cell(2, 3, (340, 170, 460, 220), is_empty=False, image_b64=opt_b64((55, 65, 75), 204)),
        _cell(2, 4, (460, 170, 560, 220), is_empty=True, image_b64=opt_b64((245, 245, 245), 205)),
    ]

    # Linha 3 -> b1-r3-* com ambas colunas vlm_tally vazias -> devem ir para empty_default (0), nunca para VLM
    row3_cells = [
        _cell(3, 0, (20, 220, 120, 270), is_empty=False, image_b64=opt_b64((60, 70, 80), 301)),
        _cell(3, 1, (120, 220, 220, 270), is_empty=False, image_b64=opt_b64((65, 75, 85), 302)),
        _cell(3, 2, (220, 220, 340, 270), is_empty=True, image_b64=opt_b64((240, 240, 240), 303)),
        _cell(3, 3, (340, 220, 460, 270), is_empty=True, image_b64=opt_b64((235, 235, 235), 304)),
        _cell(3, 4, (460, 220, 560, 270), is_empty=False, image_b64=opt_b64((70, 80, 90), 305)),
    ]

    rows = [
        GridRowCrops(row_idx=1, y_range=(120, 170), cells=row1_cells),
        GridRowCrops(row_idx=2, y_range=(170, 220), cells=row2_cells),
        GridRowCrops(row_idx=3, y_range=(220, 270), cells=row3_cells),
    ]

    footer_row = GridRowCrops(
        row_idx=4,
        y_range=(270, 320),
        cells=[
            _cell(4, 0, (20, 270, 560, 320), is_empty=False, image_b64=opt_b64((90, 95, 100), 401)),
        ],
    )

    peripherals = [
        PeripheralZoneCrop(
            zone_name="top_header",
            bbox=(20, 60, 560, 110),
            rotated_degrees=0,
            image_b64=opt_b64((110, 115, 120), 501),
        ),
        PeripheralZoneCrop(
            zone_name="left_margin_vertical",
            bbox=(0, 110, 20, 270),
            rotated_degrees=90,
            image_b64=opt_b64((120, 125, 130), 502),
            ocr_text="15/11/26",
            ocr_confidence=0.94,
        ),
    ]

    block = LogicalBlockCrops(
        block_index=1,
        table_index=1,
        header_row_idx=0,
        y_range=(120, 270),
        bbox=(20, 120, 560, 270),
        data_rows=rows,
        peripheral_crops=peripherals,
    )

    return VisionResult(
        image_width=700,
        image_height=400,
        rotation_applied=0,
        tables=[
            DetectedTable(
                table_index=1,
                bbox=(20, 100, 640 if with_unmapped_col else 560, 320),
                y_lines=[100, 120, 170, 220, 270, 320],
                x_lines=[20, 120, 220, 340, 460, 560, 640]
                if with_unmapped_col
                else [20, 120, 220, 340, 460, 560],
                rows=rows,
            )
        ],
        blocks=[block],
        title_crop=PeripheralZoneCrop(
            zone_name="document_title_area",
            bbox=(0, 0, 700, 60),
            rotated_degrees=0,
            image_b64=opt_b64((130, 135, 140), 601),
        ),
        footer_rows=[footer_row],
        column_map=col_map,
        alerts=[],
    )


@pytest.mark.asyncio
async def test_router_routes_empty_ocr_and_vlm_and_stats_match_t3_3() -> None:
    """T3.3: roteia empty_default, ppocr_onnx e vlm_tally conforme Perfil #01 e bate contadores."""
    profile = _load_profile_01()
    vision = _sample_vision_for_profile_01(include_b64=True)

    ocr_calls: list[tuple[int, int]] = []

    def fake_ocr(crop: np.ndarray) -> tuple[str, float]:
        ocr_calls.append(crop.shape[:2])
        # Pixel (0, 0) identifica deterministicamente o recorte sentinela
        tag_b = int(crop[0, 0, 0])
        if tag_b >= 125:
            return ("Ficha de controle semanal - Grupo 2", 0.97)
        if tag_b >= 105:
            return ("Data: 14/11/26", 0.93)
        if tag_b >= 85:
            return ("OBS: turno da manha", 0.91)
        return (str(tag_b), 0.92)

    settings = Settings(_env_file=None, MOCK_EXTERNAL_APIS=True)
    vlm_client = CloudflareVlmClient(settings)

    result = await extract_document(
        vision,
        profile,
        ocr_reader=fake_ocr,
        vlm_client=vlm_client,
    )

    assert isinstance(result, ExtractionResult)
    assert isinstance(result.stats, ExtractionStats)
    assert len(result.blocks) == 1
    block = result.blocks[0]
    assert block.block_index == 1
    assert block.bbox == (20, 120, 560, 270)
    assert len(block.rows) == 3

    # Linha 1: GAIOLA (OCR), N_AVES (OCR), OVOS_INT=7 (VLM), OVOS_QUEB=1 (VLM), AVES_MORTAS=0 (empty_default)
    r1 = block.rows[0].cells
    assert r1["GAIOLA"].cell_id == "b1-r1-GAIOLA"
    assert r1["GAIOLA"].extractor_used == "ppocr_onnx"
    assert r1["GAIOLA"].crop_coordinates == (22, 122, 118, 168)
    assert r1["N_AVES"].extractor_used == "ppocr_onnx"
    assert r1["OVOS_INT"].extractor_used == "vlm_tally"
    assert r1["OVOS_INT"].raw_value == "7"
    assert r1["OVOS_INT"].parsed_value == 7
    assert r1["OVOS_INT"].subgroups_detected == 2
    assert r1["OVOS_INT"].needs_review is False
    assert r1["OVOS_QUEB"].extractor_used == "vlm_tally"
    assert r1["OVOS_QUEB"].raw_value == "1"
    assert r1["OVOS_QUEB"].parsed_value == 1
    assert r1["AVES_MORTAS"].extractor_used == "empty_default"
    assert r1["AVES_MORTAS"].raw_value is None
    assert r1["AVES_MORTAS"].parsed_value == 0
    assert r1["AVES_MORTAS"].confidence == 1.0
    assert r1["AVES_MORTAS"].needs_review is False

    # Linha 2: OVOS_QUEB ilegível pela VLM mock -> needs_review=True + alerta vlm_illegible
    r2 = block.rows[1].cells
    assert r2["OVOS_INT"].parsed_value == 5
    assert r2["OVOS_QUEB"].extractor_used == "vlm_tally"
    assert r2["OVOS_QUEB"].raw_value is None
    assert r2["OVOS_QUEB"].parsed_value is None
    assert r2["OVOS_QUEB"].needs_review is True
    assert any(a.rule_id == "vlm_illegible" and a.source == "extractor" for a in r2["OVOS_QUEB"].alerts)

    # Linha 3: OVOS_INT e OVOS_QUEB com is_empty=True -> vão para empty_default (0), NÃO para VLM!
    r3 = block.rows[2].cells
    assert r3["OVOS_INT"].extractor_used == "empty_default"
    assert r3["OVOS_INT"].raw_value is None
    assert r3["OVOS_INT"].parsed_value == 0
    assert r3["OVOS_QUEB"].extractor_used == "empty_default"
    assert r3["OVOS_QUEB"].parsed_value == 0

    # Contadores exatos: 15 células = 4 empty + 7 ocr + 4 vlm
    assert result.stats.total_cells == 15
    assert result.stats.empty_cells == 4
    assert result.stats.ocr_cells == 7
    assert result.stats.vlm_cells == 4
    assert result.stats.vlm_calls == 1
    assert result.stats.flagged_cells == 1
    assert result.stats.total_cells == (
        result.stats.empty_cells + result.stats.ocr_cells + result.stats.vlm_cells
    )

    # Periféricos e rodapé lidos localmente (left_margin_vertical reaproveitou ocr_text existente)
    assert isinstance(result.title_extraction, PeripheralTextExtraction)
    assert result.title_extraction.raw_text == "Ficha de controle semanal - Grupo 2"
    assert len(result.block_peripherals[1]) == 2
    assert result.block_peripherals[1][0].raw_text == "Data: 14/11/26"
    assert result.block_peripherals[1][1].raw_text == "15/11/26"
    assert result.footer_texts == [(4, "OBS: turno da manha", 0.91)]
    # 7 células OCR + title_crop + top_header + 1 footer_row cell = 10 chamadas ao OCR local
    assert len(ocr_calls) == 10


@pytest.mark.asyncio
async def test_router_handles_required_empty_ocr_exception_and_unmapped_column_t3_3() -> None:
    """INV-03 / INV-10: obrigatória vazia, falha de OCR e coluna não mapeada com tinta geram alertas."""
    profile = _load_profile_01()
    vision = _sample_vision_for_profile_01(
        include_b64=True,
        with_unmapped_col=True,
        with_required_empty=True,
    )

    call_idx = 0

    def flaky_ocr(crop: np.ndarray) -> tuple[str, float]:
        nonlocal call_idx
        call_idx += 1
        # Primeira célula de dados (`b1-r1-GAIOLA`, pixel (0,0) B=10): simula exceção no OCR local
        if int(crop[0, 0, 0]) == 10:
            raise RuntimeError("Falha simulada ONNX Runtime")
        return ("12", 0.91)

    settings = Settings(_env_file=None, MOCK_EXTERNAL_APIS=True)
    res = await DocumentExtractor(
        profile,
        ocr_reader=flaky_ocr,
        vlm_client=CloudflareVlmClient(settings),
    ).extract(vision)

    # b1-r1-GAIOLA falhou no OCR -> needs_review=True + alert error source=extractor
    c_fail = res.blocks[0].rows[0].cells["GAIOLA"]
    assert c_fail.raw_value is None
    assert c_fail.parsed_value is None
    assert c_fail.confidence == 0.0
    assert c_fail.needs_review is True
    assert any(
        a.rule_id == "ocr_extractor_error" and a.severity == "error" and a.source == "extractor"
        for a in c_fail.alerts
    )

    # b1-r2-GAIOLA estava vazia e é required=True sem empty_default -> needs_review=True + required_cell_empty
    c_req_empty = res.blocks[0].rows[1].cells["GAIOLA"]
    assert c_req_empty.extractor_used == "empty_default"
    assert c_req_empty.raw_value is None
    assert c_req_empty.parsed_value is None
    assert c_req_empty.confidence == 1.0
    assert c_req_empty.needs_review is True
    assert any(
        a.rule_id == "required_cell_empty" and a.severity == "warning" and a.source == "extractor"
        for a in c_req_empty.alerts
    )

    # Coluna 5 com tinta e sem mapeamento no column_map -> alerta document-level (não descarta em silêncio)
    assert any(
        a.rule_id == "unmapped_column_skipped" and a.severity == "warning" and a.source == "extractor"
        for a in res.alerts
    )


@pytest.mark.asyncio
async def test_router_decodes_from_normalized_jpeg_when_image_b64_absent_t3_3() -> None:
    """T3.3: quando image_b64=None (encode_crops_b64=False), recorta sob demanda de normalized_image_jpeg."""
    profile = _load_profile_01()
    vision = _sample_vision_for_profile_01(include_b64=False)

    canvas = np.full((vision.image_height, vision.image_width, 3), 255, dtype=np.uint8)
    # Desenha tinta preta nas regiões de dados e periféricos
    cv2.rectangle(canvas, (30, 130), (90, 160), (0, 0, 0), -1)
    ok, jpeg_buf = cv2.imencode(".jpg", canvas)
    assert ok
    vision.normalized_image_jpeg = jpeg_buf.tobytes()

    captured_vlm_inputs: list[VlmTallyInput] = []

    class RecordingVlmClient(CloudflareVlmClient):
        async def extract_batch(self, items, *, tally_rules=None, mock_fixture=None):  # type: ignore[override]
            captured_vlm_inputs.extend(items)
            return await super().extract_batch(items, tally_rules=tally_rules, mock_fixture=mock_fixture)

    ocr_shapes: list[tuple[int, int]] = []

    def reader(crop: np.ndarray) -> tuple[str, float]:
        ocr_shapes.append(crop.shape[:2])
        assert crop.shape[0] > 0 and crop.shape[1] > 0
        return ("5", 0.90)

    client = RecordingVlmClient(Settings(_env_file=None, MOCK_EXTERNAL_APIS=True))
    res = await extract_document(vision, profile, ocr_reader=reader, vlm_client=client)

    assert len(ocr_shapes) == 10
    assert len(captured_vlm_inputs) == 4
    for item in captured_vlm_inputs:
        decoded_png = base64.b64decode(item.image_b64)
        arr = cv2.imdecode(np.frombuffer(decoded_png, np.uint8), cv2.IMREAD_COLOR)
        assert arr is not None and arr.size > 0
    assert res.blocks[0].rows[0].cells["OVOS_INT"].raw_value == "7"


@pytest.mark.asyncio
async def test_router_preserves_raw_value_without_autocorrection_inv01_inv02_t3_3() -> None:
    """INV-01 / INV-02: roteador preserva raw_value exatamente como retornado, sem limpar unidades ou ruído."""
    profile = {
        "profile_id": "ensaio_pesagem_v1",
        "schema_version": "1.0",
        "domain": "Pesagem",
        "document_title": "Pesagem",
        "layout": {
            "multi_block": False,
            "row_mode": "dynamic",
            "expected_rows_per_block": None,
            "block_anchor_header": "PARCELA",
            "footer_anchors": ["NOTA"],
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
            },
        ],
        "confidence_threshold": 0.85,
        "export_mode": "tabular_tidy",
    }

    samples = ["O7", "23g", "1,346 Kg"]
    rows = [
        GridRowCrops(
            row_idx=idx,
            y_range=(50 * idx, 50 * (idx + 1)),
            cells=[
                _cell(idx, 0, (10, 50 * idx, 100, 50 * (idx + 1)), image_b64=_make_sentinel_png_b64((10, 10, idx), idx)),
                _cell(idx, 1, (100, 50 * idx, 220, 50 * (idx + 1)), image_b64=_make_sentinel_png_b64((20, 20, idx * 20), idx + 10)),
            ],
        )
        for idx in range(1, 4)
    ]
    vision = VisionResult(
        image_width=300,
        image_height=250,
        blocks=[
            LogicalBlockCrops(
                block_index=1,
                table_index=1,
                header_row_idx=0,
                y_range=(50, 200),
                bbox=(10, 50, 220, 200),
                data_rows=rows,
            )
        ],
        column_map={0: "PARCELA", 1: "PESO"},
    )

    readings = iter(["O7", "O7", "2", "23g", "3", "1,346 Kg"])
    res = await extract_document(
        vision,
        profile,
        ocr_reader=lambda _crop: (next(readings), 0.89),
    )

    got_raws = [res.blocks[0].rows[i].cells["PESO"].raw_value for i in range(3)]
    assert got_raws == samples
    assert res.blocks[0].rows[0].cells["PARCELA"].raw_value == "O7"


@pytest.mark.asyncio
async def test_router_is_schema_driven_for_generic_profile_without_vlm_inv04_t3_3() -> None:
    """INV-04 / INV-05: perfil sem colunas vlm_tally executa 0 chamadas à nuvem."""
    profile = {
        "profile_id": "agronomia_solo_v1",
        "schema_version": "1.0",
        "domain": "Agronomia",
        "document_title": "Analise de Solo",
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
                "canonical_name": "PESO",
                "aliases": ["PESO"],
                "data_type": "decimal",
                "extractor": "ppocr_onnx",
                "empty_default": 0,
            },
        ],
        "confidence_threshold": 0.85,
        "export_mode": "tabular_tidy",
    }

    vision = VisionResult(
        image_width=400,
        image_height=300,
        blocks=[
            LogicalBlockCrops(
                block_index=1,
                table_index=1,
                header_row_idx=0,
                y_range=(40, 140),
                bbox=(20, 40, 300, 140),
                data_rows=[
                    GridRowCrops(
                        row_idx=1,
                        y_range=(40, 140),
                        cells=[
                            _cell(1, 0, (20, 40, 140, 140), image_b64=_make_sentinel_png_b64((5, 5, 5), 1)),
                            _cell(1, 1, (140, 40, 300, 140), is_empty=True),
                        ],
                    )
                ],
            )
        ],
        column_map={0: "PARCELA", 1: "PESO"},
    )

    class FailIfCalledVlmClient(CloudflareVlmClient):
        async def extract_batch(self, items, *, tally_rules=None, mock_fixture=None):  # type: ignore[override]
            raise AssertionError("VLM não deveria ser chamado para perfil apenas OCR local")

    res = await extract_document(
        vision,
        profile,
        ocr_reader=lambda _crop: ("10", 0.96),
        vlm_client=FailIfCalledVlmClient(Settings(_env_file=None, MOCK_EXTERNAL_APIS=True)),
    )
    assert res.stats.vlm_calls == 0
    assert res.stats.vlm_cells == 0
    assert res.stats.ocr_cells == 1
    assert res.stats.empty_cells == 1
    assert res.stats.total_cells == 2
    assert res.blocks[0].rows[0].cells["PARCELA"].raw_value == "10"
    assert res.blocks[0].rows[0].cells["PESO"].parsed_value == 0


@pytest.mark.asyncio
async def test_lgpd_only_non_empty_vlm_tally_crops_leave_machine_t3_6() -> None:
    """T3.6 / INV-05: somente recortes não-vazios de vlm_tally saem para a VLM; nada periférico/OCR/vazio vaza."""
    profile = _load_profile_01()

    # Sentinela distinta para CADA região/célula para provar zero vazamento no payload HTTP
    sentinels_forbidden: dict[str, str] = {
        "title_crop": _make_sentinel_png_b64((11, 22, 33), 901),
        "top_header": _make_sentinel_png_b64((22, 33, 44), 902),
        "left_margin_vertical": _make_sentinel_png_b64((33, 44, 55), 903),
        "footer_obs": _make_sentinel_png_b64((44, 55, 66), 904),
        "ocr_gaiola_r1": _make_sentinel_png_b64((55, 66, 77), 905),
        "ocr_n_aves_r1": _make_sentinel_png_b64((66, 77, 88), 906),
        "ocr_empty_mortas_r1": _make_sentinel_png_b64((77, 88, 99), 907),
        "vlm_empty_ovos_int_r2": _make_sentinel_png_b64((88, 99, 110), 908),
    }
    sentinels_allowed_vlm: dict[str, str] = {
        "b1-r1-OVOS_INT": _make_sentinel_png_b64((120, 10, 10), 701),
        "b1-r1-OVOS_QUEB": _make_sentinel_png_b64((10, 120, 10), 702),
    }

    sensitive_local_texts = {
        sentinels_forbidden["title_crop"]: "Universidade Federal - Prof. Fulano - CPF-000",
        sentinels_forbidden["top_header"]: "DATA: 15/11/26 Racao Especial",
        sentinels_forbidden["left_margin_vertical"]: "15/11/26",
        sentinels_forbidden["footer_obs"]: "OBS-PRIVADA: Aluno Joao Silva",
        sentinels_forbidden["ocr_gaiola_r1"]: "1",
        sentinels_forbidden["ocr_n_aves_r1"]: "6",
    }

    rows = [
        GridRowCrops(
            row_idx=1,
            y_range=(120, 170),
            cells=[
                _cell(1, 0, (20, 120, 120, 170), is_empty=False, image_b64=sentinels_forbidden["ocr_gaiola_r1"]),
                _cell(1, 1, (120, 120, 220, 170), is_empty=False, image_b64=sentinels_forbidden["ocr_n_aves_r1"]),
                _cell(1, 2, (220, 120, 340, 170), is_empty=False, image_b64=sentinels_allowed_vlm["b1-r1-OVOS_INT"]),
                _cell(1, 3, (340, 120, 460, 170), is_empty=False, image_b64=sentinels_allowed_vlm["b1-r1-OVOS_QUEB"]),
                _cell(1, 4, (460, 120, 560, 170), is_empty=True, image_b64=sentinels_forbidden["ocr_empty_mortas_r1"]),
            ],
        ),
        GridRowCrops(
            row_idx=2,
            y_range=(170, 220),
            cells=[
                _cell(2, 0, (20, 170, 120, 220), is_empty=False, image_b64=sentinels_forbidden["ocr_gaiola_r1"]),
                _cell(2, 1, (120, 170, 220, 220), is_empty=False, image_b64=sentinels_forbidden["ocr_n_aves_r1"]),
                # vlm_tally vazia -> NUNCA deve ser enviada para a nuvem!
                _cell(2, 2, (220, 170, 340, 220), is_empty=True, image_b64=sentinels_forbidden["vlm_empty_ovos_int_r2"]),
                _cell(2, 3, (340, 170, 460, 220), is_empty=True),
                _cell(2, 4, (460, 170, 560, 220), is_empty=True),
            ],
        ),
    ]

    vision = VisionResult(
        image_width=700,
        image_height=400,
        blocks=[
            LogicalBlockCrops(
                block_index=1,
                table_index=1,
                header_row_idx=0,
                y_range=(120, 220),
                bbox=(20, 120, 560, 220),
                data_rows=rows,
                peripheral_crops=[
                    PeripheralZoneCrop(
                        zone_name="top_header",
                        bbox=(20, 60, 560, 110),
                        rotated_degrees=0,
                        image_b64=sentinels_forbidden["top_header"],
                    ),
                    PeripheralZoneCrop(
                        zone_name="left_margin_vertical",
                        bbox=(0, 110, 20, 220),
                        rotated_degrees=90,
                        image_b64=sentinels_forbidden["left_margin_vertical"],
                        ocr_text=None,  # força passagem explícita pelo ocr_reader local
                    ),
                ],
            )
        ],
        title_crop=PeripheralZoneCrop(
            zone_name="document_title_area",
            bbox=(0, 0, 700, 60),
            rotated_degrees=0,
            image_b64=sentinels_forbidden["title_crop"],
        ),
        footer_rows=[
            GridRowCrops(
                row_idx=3,
                y_range=(220, 270),
                cells=[
                    _cell(3, 0, (20, 220, 560, 270), is_empty=False, image_b64=sentinels_forbidden["footer_obs"])
                ],
            )
        ],
        column_map={0: "GAIOLA", 1: "N_AVES", 2: "OVOS_INT", 3: "OVOS_QUEB", 4: "AVES_MORTAS"},
    )

    b64_by_tag_b: dict[int, str] = {}
    for b64_val, txt in sensitive_local_texts.items():
        img = cv2.imdecode(np.frombuffer(base64.b64decode(b64_val), np.uint8), cv2.IMREAD_COLOR)
        assert img is not None
        tag_b = int(img[0, 0, 0])
        assert tag_b not in b64_by_tag_b
        b64_by_tag_b[tag_b] = txt

    def local_ocr_reader(crop: np.ndarray) -> tuple[str, float]:
        tag_b = int(crop[0, 0, 0])
        return (b64_by_tag_b.get(tag_b, "?"), 0.95)

    captured_requests: list[bytes] = []

    def spy_transport(request: httpx.Request) -> httpx.Response:
        captured_requests.append(copy.deepcopy(request.content))
        body = json.dumps(
            {
                "cells": [
                    {"cell_id": "b1-r1-OVOS_INT", "total": 7, "subgroups": [4, 3], "legible": True},
                    {"cell_id": "b1-r1-OVOS_QUEB", "total": 1, "subgroups": [1], "legible": True},
                ]
            }
        )
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-lgpd-spy",
                "object": "chat.completion",
                "model": "@cf/google/gemma-4-26b-a4b-it",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": body}, "finish_reason": "stop"}],
            },
        )

    live_settings = Settings(
        _env_file=None,
        MOCK_EXTERNAL_APIS=False,
        OPENROUTER_API_KEY="or-lgpd-test-key",
        CLOUDFLARE_ACCOUNT_ID="acct-lgpd-test",
        CLOUDFLARE_API_TOKEN="cf-lgpd-test-token",
    )
    spy_vlm_client = CloudflareVlmClient(live_settings, transport=httpx.MockTransport(spy_transport))

    res = await extract_document(
        vision,
        profile,
        ocr_reader=local_ocr_reader,
        vlm_client=spy_vlm_client,
    )

    assert len(captured_requests) == 1
    raw_http_body = captured_requests[0].decode("utf-8")
    payload = json.loads(raw_http_body)

    user_parts = payload["messages"][1]["content"]
    image_urls = [p["image_url"]["url"] for p in user_parts if p.get("type") == "image_url"]
    # Exatamente 1 mosaico few-shot + os 2 recortes vlm_tally não vazios
    assert len(image_urls) == 3
    assert sentinels_allowed_vlm["b1-r1-OVOS_INT"] in image_urls[1]
    assert sentinels_allowed_vlm["b1-r1-OVOS_QUEB"] in image_urls[2]

    # Nenhum PNG sentinela proibido ou texto sensível pode sair da máquina
    for zone_label, forbidden_b64 in sentinels_forbidden.items():
        assert forbidden_b64 not in raw_http_body, f"Vazamento LGPD detectado em {zone_label}"
    for sensitive_txt in ("CPF-000", "Prof. Fulano", "OBS-PRIVADA", "Joao Silva", "15/11/26", "Racao Especial"):
        assert sensitive_txt not in raw_http_body, f"Texto sensível vazou para VLM: {sensitive_txt}"

    # Zonas sensíveis foram todas extraídas localmente
    assert res.title_extraction is not None
    assert "CPF-000" in res.title_extraction.raw_text
    assert res.block_peripherals[1][0].raw_text == "DATA: 15/11/26 Racao Especial"
    assert res.block_peripherals[1][1].raw_text == "15/11/26"
    assert res.footer_texts == [(3, "OBS-PRIVADA: Aluno Joao Silva", 0.95)]


def test_extractors_module_has_no_requests_or_domain_literals_inv04_inv07_t3_6() -> None:
    """INV-04 / INV-06 / INV-07 / INV-11: sem requests, eval/exec, segredos ou texto de domínio."""
    source_path = BACKEND_DIR / "app" / "pipeline" / "extractors.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    imported_roots: set[str] = set()
    called_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_roots.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            called_names.add(node.func.id)

    for forbidden_http in ("requests", "urllib", "aiohttp"):
        assert forbidden_http not in imported_roots

    assert "eval" not in called_names
    assert "exec" not in called_names

    for forbidden_literal in (
        "GAIOLA",
        "OVOS_INT",
        "OVOS_QUEB",
        "AVES_MORTAS",
        "N_AVES",
        "zootecnia",
        "OPENROUTER_API_KEY",
        "CLOUDFLARE_API_TOKEN",
        ".env",
    ):
        assert forbidden_literal not in source
