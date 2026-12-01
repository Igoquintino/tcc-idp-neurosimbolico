import base64
import json
import os
import resource
import subprocess
import sys
import tracemalloc
from pathlib import Path

import cv2
import numpy as np
import pytest
from pydantic import ValidationError

from app.schemas import (
    Alert,
    DetectedTable,
    GridCellCrop,
    GridRowCrops,
    LogicalBlockCrops,
    PeripheralZoneCrop,
    VisionResult,
)
from app.pipeline.vision_grid import VisionGridProcessor

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROFILE_PATH = BACKEND_DIR / "profiles" / "zootecnia_controle_semanal.json"
REAL_FICHA_PATH = BACKEND_DIR / "docs" / "image" / "Ficha_de_controle_semanal_2.jpeg"
OUTRA_FICHA_PATH = BACKEND_DIR / "docs" / "image" / "Outra_ficha_de_controle_semanal.jpeg"


def _load_default_profile() -> dict:
    return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))


def _make_custom_domain_profile(
    *,
    min_cell_px: int = 12,
    empty_ink_threshold: float = 0.010,
) -> dict:
    return {
        "profile_id": "ensaio_agronomia_v1",
        "schema_version": "1.0",
        "domain": "Agronomia",
        "document_title": "Planilha de Parcelas",
        "layout": {
            "multi_block": False,
            "row_mode": "dynamic",
            "expected_rows_per_block": None,
            "block_anchor_header": "PARCELA",
            "footer_anchors": ["NOTA"],
            "vision": {
                "empty_ink_threshold": empty_ink_threshold,
                "min_cell_px": min_cell_px,
            },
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


def _make_synthetic_grid_image(
    x_lines: list[int],
    y_lines: list[int],
    width: int,
    height: int,
    *,
    line_thickness: int = 3,
    line_color: tuple[int, int, int] = (0, 0, 0),
    filled_cells: list[tuple[int, int]] | None = None,
) -> np.ndarray:
    img = np.full((height, width, 3), 255, dtype=np.uint8)
    x_min, x_max = x_lines[0], x_lines[-1]
    y_min, y_max = y_lines[0], y_lines[-1]

    if filled_cells:
        for r_idx, c_idx in filled_cells:
            cx1, cx2 = x_lines[c_idx], x_lines[c_idx + 1]
            cy1, cy2 = y_lines[r_idx], y_lines[r_idx + 1]
            mx = max(4, (cx2 - cx1) // 4)
            my = max(4, (cy2 - cy1) // 4)
            cv2.line(
                img,
                (cx1 + mx, cy1 + my),
                (cx2 - mx, cy2 - my),
                (20, 20, 20),
                max(2, line_thickness),
            )
            cv2.line(
                img,
                (cx1 + mx, cy2 - my),
                (cx2 - mx, cy1 + my),
                (20, 20, 20),
                max(2, line_thickness),
            )

    for y in y_lines:
        cv2.line(img, (x_min, y), (x_max, y), line_color, line_thickness)
    for x in x_lines:
        cv2.line(img, (x, y_min), (x, y_max), line_color, line_thickness)
    return img


def _encode_image(img: np.ndarray, fmt: str = ".png") -> bytes:
    ok, buf = cv2.imencode(fmt, img)
    assert ok
    return buf.tobytes()


# ---- 1. Contratos dos modelos internos de visão (§3.1) ----


def test_internal_vision_schemas_defaults_and_validators() -> None:
    cell = GridCellCrop(
        row_idx=0,
        col_idx=2,
        bbox=(10, 20, 60, 80),
        ink_ratio=0.15,
        is_empty=False,
    )
    assert cell.crop_bbox == (10, 20, 60, 80)

    with pytest.raises(ValidationError):
        GridCellCrop(
            row_idx=0,
            col_idx=0,
            bbox=(10, 20, 60, 80),
            crop_bbox=(5, 20, 60, 80),  # invade à esquerda (INV-05)
            ink_ratio=0.15,
            is_empty=False,
        )

    c0 = GridCellCrop(row_idx=0, col_idx=0, bbox=(10, 20, 40, 60), ink_ratio=0.2, is_empty=False)
    c2 = GridCellCrop(row_idx=0, col_idx=2, bbox=(80, 20, 120, 60), ink_ratio=0.0, is_empty=True)
    row = GridRowCrops(row_idx=0, y_range=(20, 60), cells=[c2, c0])
    assert row.get_cell(0) == c0
    assert row.get_cell(2) == c2
    assert row.get_cell(1) is None
    assert row.cells_by_col() == {2: c2, 0: c0}

    p_zone = PeripheralZoneCrop(
        zone_name="left_margin_vertical",
        bbox=(0, 20, 10, 60),
        rotated_degrees=90,
    )
    block = LogicalBlockCrops(
        block_index=1,
        header_row_idx=0,
        y_range=(20, 60),
        data_rows=[row],
        peripheral_crops=[p_zone],
    )
    assert block.table_index == 1

    table = DetectedTable(
        table_index=1,
        bbox=(10, 20, 120, 60),
        y_lines=[20, 60],
        x_lines=[10, 40, 80, 120],
        rows=[row],
    )
    result = VisionResult(
        image_width=200,
        image_height=100,
        normalized_image_jpeg=b"\xff\xd8\xff\xe0",
        tables=[table],
        blocks=[block],
    )
    assert result.rotation_applied == 0
    assert result.scale_factor == 1.0
    assert result.deskew_angle_deg == 0.0
    assert result.perspective_applied is False
    assert "normalized_image_jpeg" not in repr(result)


# ---- 2. T2.3 — Índice de coluna por col_idx (INV-03, INV-04, INV-10) ----


def test_build_valid_intervals_filters_narrow_strips_before_indexing() -> None:
    lines = [400, 45, 286, 40, 160, 280]
    intervals = VisionGridProcessor._build_valid_intervals(lines, min_span_px=12)
    assert intervals == [(45, 160), (160, 280), (286, 400)]


def test_double_left_border_and_inner_double_line_keep_col_idx_aligned_t2_3() -> None:
    profile = _load_default_profile()
    processor = VisionGridProcessor(profile)

    x_lines = [40, 45, 160, 280, 286, 400]
    y_lines = [40, 90, 140, 190]
    img = _make_synthetic_grid_image(
        x_lines,
        y_lines,
        width=450,
        height=240,
        filled_cells=[(0, 1), (1, 1), (2, 1)],  # coluna real 0 está em x_lines[1..2] = (45, 160)
    )

    grid_rows = processor.extract_grid_rows(img, y_lines, x_lines)
    assert len(grid_rows) == 3
    for r_idx, row in enumerate(grid_rows):
        assert row.row_idx == r_idx
        assert [cell.col_idx for cell in row.cells] == [0, 1, 2]
        col0 = row.get_cell(0)
        assert col0 is not None
        assert col0.bbox[0] == 45 and col0.bbox[2] == 160
        assert row.get_cell(1).bbox[0] == 160 and row.get_cell(1).bbox[2] == 280
        assert row.get_cell(2).bbox[0] == 286 and row.get_cell(2).bbox[2] == 400

    seen_bboxes: list[tuple[int, int, int, int]] = []

    def fake_reader(cell: GridCellCrop) -> str:
        seen_bboxes.append(cell.bbox)
        assert cell.col_idx == 0
        assert cell.bbox[0] == 45 and cell.bbox[2] == 160
        if cell.row_idx == 0:
            return "GAIOLA"
        return str(cell.row_idx)

    alerts: list[Alert] = []
    blocks, _, footer_rows = processor.segment_logical_blocks(
        img, grid_rows, (40, 40, 400, 190), fake_reader, alerts_out=alerts
    )

    assert alerts == []
    assert footer_rows == []
    assert len(blocks) == 1
    assert blocks[0].header_row_idx == 0
    assert len(blocks[0].data_rows) == 2
    assert len(seen_bboxes) == 3


def test_segment_logical_blocks_uses_col_idx_not_list_position_when_shuffled() -> None:
    profile = _load_default_profile()
    processor = VisionGridProcessor(profile)
    img = np.full((200, 400, 3), 255, dtype=np.uint8)

    def _row(r_idx: int, y1: int, y2: int) -> GridRowCrops:
        c0 = GridCellCrop(row_idx=r_idx, col_idx=0, bbox=(20, y1, 100, y2), ink_ratio=0.2, is_empty=False)
        c1 = GridCellCrop(row_idx=r_idx, col_idx=1, bbox=(100, y1, 200, y2), ink_ratio=0.2, is_empty=False)
        c2 = GridCellCrop(row_idx=r_idx, col_idx=2, bbox=(200, y1, 300, y2), ink_ratio=0.2, is_empty=False)
        # col_idx=2 intencionalmente na posição 0 da lista
        return GridRowCrops(row_idx=r_idx, y_range=(y1, y2), cells=[c2, c0, c1])

    rows = [_row(0, 40, 80), _row(1, 80, 120), _row(2, 120, 160)]

    def fake_reader(cell: GridCellCrop) -> str:
        assert cell.col_idx == 0
        return "GAIOLA" if cell.row_idx == 0 else "10"

    alerts: list[Alert] = []
    blocks, _, _ = processor.segment_logical_blocks(
        img, rows, (20, 40, 300, 160), fake_reader, alerts_out=alerts
    )
    assert len(blocks) == 1
    assert blocks[0].data_rows[0].row_idx == 1
    assert alerts == []


def test_segment_logical_blocks_emits_vision_alerts_for_missing_col0_and_unanchored_rows_inv03_inv10() -> None:
    profile = _load_default_profile()
    processor = VisionGridProcessor(profile)
    img = np.full((300, 400, 3), 255, dtype=np.uint8)

    row_no_col0 = GridRowCrops(
        row_idx=0,
        y_range=(40, 80),
        cells=[
            GridCellCrop(row_idx=0, col_idx=1, bbox=(100, 40, 200, 80), ink_ratio=0.3, is_empty=False),
        ],
    )
    row_orphan_filled = GridRowCrops(
        row_idx=1,
        y_range=(80, 120),
        cells=[
            GridCellCrop(row_idx=1, col_idx=0, bbox=(20, 80, 100, 120), ink_ratio=0.0, is_empty=True),
            GridCellCrop(row_idx=1, col_idx=1, bbox=(100, 80, 200, 120), ink_ratio=0.3, is_empty=False),
        ],
    )
    row_also_no_anchor = GridRowCrops(
        row_idx=2,
        y_range=(120, 160),
        cells=[
            GridCellCrop(row_idx=2, col_idx=0, bbox=(20, 120, 100, 160), ink_ratio=0.2, is_empty=False),
        ],
    )

    alerts: list[Alert] = []
    blocks, _, _ = processor.segment_logical_blocks(
        img,
        [row_no_col0, row_orphan_filled, row_also_no_anchor],
        (20, 40, 300, 160),
        lambda cell: "99",  # nunca casa com GAIOLA
        alerts_out=alerts,
    )

    assert blocks == []
    rule_ids = {a.rule_id for a in alerts}
    assert "missing_anchor_column" in rule_ids
    assert "unanchored_rows_detected" in rule_ids
    assert "no_logical_blocks_detected" in rule_ids
    assert all(a.source == "vision" for a in alerts)
    assert all(a.severity == "warning" for a in alerts)


def test_vision_thresholds_and_anchors_are_schema_driven_inv04() -> None:
    custom_profile = _make_custom_domain_profile(min_cell_px=25, empty_ink_threshold=0.04)
    processor = VisionGridProcessor(custom_profile)
    assert processor.min_cell_px == 25
    assert processor.empty_ink_threshold == pytest.approx(0.04)

    # Faixa de 20px (< min_cell_px=25) deve ser descartada, embora >= default 12
    x_lines = [20, 40, 140, 240]
    y_lines = [30, 80, 130, 180]
    img = _make_synthetic_grid_image(
        x_lines,
        y_lines,
        width=280,
        height=210,
        filled_cells=[(0, 1), (1, 1), (2, 1)],
    )
    grid_rows = processor.extract_grid_rows(img, y_lines, x_lines)
    assert len(grid_rows) == 3
    assert [c.col_idx for c in grid_rows[0].cells] == [0, 1]
    assert grid_rows[0].get_cell(0).bbox == (40, 30, 140, 80)

    def reader(cell: GridCellCrop) -> str:
        if cell.row_idx == 0:
            return "PARCELA"
        if cell.row_idx == 2:
            return "NOTA"
        return "1"

    alerts: list[Alert] = []
    blocks, _, footer_rows = processor.segment_logical_blocks(
        img, grid_rows, (20, 30, 240, 180), reader, alerts_out=alerts
    )
    assert alerts == []
    assert len(blocks) == 1
    assert len(blocks[0].data_rows) == 1
    assert len(footer_rows) == 1


# ---- 3. T2.7 — Recorte sem invadir células vizinhas (INV-05) ----


def test_negative_cell_padding_rejected_inv05() -> None:
    profile = _load_default_profile()
    with pytest.raises(ValueError):
        VisionGridProcessor(profile, cell_padding_px=-1)


def test_compute_inward_crop_bbox_never_exceeds_cell_bbox() -> None:
    processor = VisionGridProcessor(_load_default_profile(), cell_padding_px=3)
    assert processor.compute_inward_crop_bbox((100, 200, 160, 250)) == (103, 203, 157, 247)
    # Célula estreita de 4x4 ainda mantém largura/altura >= 2
    cx1, cy1, cx2, cy2 = processor.compute_inward_crop_bbox((10, 10, 14, 14))
    assert 10 <= cx1 < cx2 <= 14
    assert 10 <= cy1 < cy2 <= 14


def test_pixel_sentinel_zero_leakage_from_neighbors_grid_lines_and_periphery_t2_7() -> None:
    profile = _load_default_profile()
    processor = VisionGridProcessor(profile)  # default cell_padding_px == 3
    assert processor.cell_padding_px == 3

    x_lines = [80, 160, 240, 320]
    y_lines = [80, 160, 240, 320]
    img = np.full((400, 400, 3), 255, dtype=np.uint8)

    red_sentinel = (0, 0, 255)
    blue_grid = (255, 0, 0)
    dark_green_stroke = (0, 120, 0)

    # Pinta periferias externas com cor sentinela vermelha
    img[0:80, :] = red_sentinel
    img[320:400, :] = red_sentinel
    img[:, 0:80] = red_sentinel
    img[:, 320:400] = red_sentinel

    # Pinta todas as 8 células vizinhas ao redor de (1, 1) com vermelho puro
    for r in range(3):
        for c in range(3):
            if (r, c) == (1, 1):
                continue
            img[y_lines[r] : y_lines[r + 1], x_lines[c] : x_lines[c + 1]] = red_sentinel

    # Traço manuscrito verde escuro no miolo da célula central (1, 1)
    cv2.line(img, (185, 185), (215, 215), dark_green_stroke, 4)

    # Linhas da grade de 3 px centradas em (x_lines, y_lines) em azul puro
    for y in y_lines:
        cv2.line(img, (x_lines[0], y), (x_lines[-1], y), blue_grid, 3)
    for x in x_lines:
        cv2.line(img, (x, y_lines[0]), (x, y_lines[-1]), blue_grid, 3)

    rows = processor.extract_grid_rows(img, y_lines, x_lines)
    center_cell = rows[1].get_cell(1)
    assert center_cell is not None
    assert center_cell.is_empty is False
    assert center_cell.image_b64 is not None
    assert center_cell.crop_bbox is not None
    x1, y1, x2, y2 = center_cell.bbox
    cx1, cy1, cx2, cy2 = center_cell.crop_bbox
    assert x1 < cx1 < cx2 < x2
    assert y1 < cy1 < cy2 < y2

    raw_png = base64.b64decode(center_cell.image_b64)
    decoded = cv2.imdecode(np.frombuffer(raw_png, np.uint8), cv2.IMREAD_COLOR)
    assert decoded is not None
    direct_crop = processor.crop_cell(img, center_cell)
    assert np.array_equal(decoded, direct_crop)

    # 0 pixels vermelhos das células vizinhas/periferia e 0 pixels azuis das linhas da grade
    red_pixels = np.count_nonzero(np.all(decoded == np.array(red_sentinel, dtype=np.uint8), axis=-1))
    blue_pixels = np.count_nonzero(np.all(decoded == np.array(blue_grid, dtype=np.uint8), axis=-1))
    green_pixels = np.count_nonzero(
        np.all(decoded == np.array(dark_green_stroke, dtype=np.uint8), axis=-1)
    )
    assert red_pixels == 0
    assert blue_pixels == 0
    assert green_pixels > 0


def test_debug_overlay_draws_inward_crop_boxes_separated_between_neighbors_t2_7(
    tmp_path: Path,
) -> None:
    processor = VisionGridProcessor(_load_default_profile())
    x_lines = [60, 140, 220, 300]
    y_lines = [60, 120, 180, 240]
    img = _make_synthetic_grid_image(
        x_lines,
        y_lines,
        width=360,
        height=300,
        line_thickness=3,
        filled_cells=[(1, 0), (1, 1)],
    )

    rows = processor.extract_grid_rows(img, y_lines, x_lines)
    c0 = rows[1].get_cell(0)
    c1 = rows[1].get_cell(1)
    assert c0 is not None and c1 is not None
    assert c0.crop_bbox is not None and c1.crop_bbox is not None
    assert c0.crop_bbox[2] < c1.crop_bbox[0]

    overlay_path = tmp_path / "overlay.png"
    processor.save_debug_overlay(img, rows, (60, 60, 300, 240), str(overlay_path))
    assert overlay_path.is_file()

    overlay = cv2.imread(str(overlay_path))
    assert overlay is not None
    assert overlay.shape == img.shape

    # A linha divisória x=140 entre (1,0) e (1,1) não recebe verde (0, 200, 0) do overlay
    div_strip = overlay[125:175, 140]
    green_on_divider = np.count_nonzero(
        np.all(div_strip == np.array([0, 200, 0], dtype=np.uint8), axis=-1)
    )
    assert green_on_divider == 0


# ---- 4. T2.11 — Redimensionamento <= 2500 px, VisionResult e RAM < 300 MB (INV-08) ----


def test_normalize_image_validates_inputs_and_max_long_edge() -> None:
    profile = _load_default_profile()
    with pytest.raises(ValueError):
        VisionGridProcessor(profile, max_long_edge_px=0)

    processor = VisionGridProcessor(profile)
    valid_bytes = _encode_image(np.full((100, 120, 3), 255, dtype=np.uint8), ".png")
    with pytest.raises(ValueError):
        processor.normalize_image(valid_bytes, force_rotate_deg=45)
    with pytest.raises(ValueError):
        processor.normalize_image(b"not-an-image", force_rotate_deg=0)


def test_process_resizes_5000x3750_to_2500x1875_and_returns_vision_result_t2_11() -> None:
    profile = _load_default_profile()
    processor = VisionGridProcessor(profile)

    x_lines = [300, 1100, 1900, 2700, 3500, 4500]
    y_lines = [200 + i * 130 for i in range(26)]  # 25 linhas x 5 colunas
    img = _make_synthetic_grid_image(
        x_lines,
        y_lines,
        width=5000,
        height=3750,
        line_thickness=6,
        filled_cells=[(0, 0), (1, 0), (1, 2)],
    )
    raw_bytes = _encode_image(img, ".jpg")
    del img

    # Sem col0_text_reader: ainda retorna VisionResult completo com title_crop e table
    result_no_reader = processor.process(raw_bytes)
    assert isinstance(result_no_reader, VisionResult)
    assert result_no_reader.image_width == 2500
    assert result_no_reader.image_height == 1875
    assert result_no_reader.scale_factor == pytest.approx(0.5)
    assert result_no_reader.rotation_applied == 0
    assert result_no_reader.normalized_image_jpeg.startswith(b"\xff\xd8\xff")
    decoded = cv2.imdecode(
        np.frombuffer(result_no_reader.normalized_image_jpeg, np.uint8),
        cv2.IMREAD_COLOR,
    )
    assert decoded is not None
    assert decoded.shape[:2] == (1875, 2500)
    assert len(result_no_reader.tables) == 1
    assert len(result_no_reader.tables[0].rows) >= 20
    assert result_no_reader.blocks == []
    assert result_no_reader.title_crop is not None

    # Com col0_text_reader: segmenta blocos e preenche block.bbox
    result_with_reader = processor.process(
        raw_bytes,
        col0_text_reader=lambda c: "GAIOLA" if c.row_idx == 0 else "1",
    )
    assert len(result_with_reader.blocks) == 1
    assert result_with_reader.blocks[0].bbox is not None


def test_process_portrait_3000x4000_force_rotate_90_resizes_to_2500x1875_t2_11() -> None:
    processor = VisionGridProcessor(_load_default_profile())
    x_lines = [200, 800, 1400, 2000, 2600]
    y_lines = [200, 900, 1600, 2300, 3000, 3700]
    img = _make_synthetic_grid_image(
        x_lines, y_lines, width=3000, height=4000, line_thickness=6, filled_cells=[(1, 1)]
    )
    raw_bytes = _encode_image(img, ".png")
    del img

    result = processor.process(raw_bytes, force_rotate_deg=90)
    assert result.rotation_applied == 90
    assert result.image_width == 2500
    assert result.image_height == 1875
    assert result.scale_factor == pytest.approx(0.625)


def test_process_smaller_image_1200x900_does_not_upscale_t2_11() -> None:
    processor = VisionGridProcessor(_load_default_profile())
    x_lines = [100, 300, 500, 700, 900, 1100]
    y_lines = [80, 200, 320, 440, 560, 680]
    img = _make_synthetic_grid_image(
        x_lines, y_lines, width=1200, height=900, line_thickness=3, filled_cells=[(0, 0), (1, 0)]
    )
    raw_bytes = _encode_image(img, ".png")

    result = processor.process(raw_bytes)
    assert result.image_width == 1200
    assert result.image_height == 900
    assert result.scale_factor == pytest.approx(1.0)


def test_vision_memory_peak_tracemalloc_under_300mb_inv08() -> None:
    processor = VisionGridProcessor(_load_default_profile())
    x_lines = [300, 1100, 1900, 2700, 3500, 4500]
    y_lines = [200 + i * 130 for i in range(26)]
    img = _make_synthetic_grid_image(
        x_lines,
        y_lines,
        width=5000,
        height=3750,
        line_thickness=6,
        filled_cells=[(r, c) for r in range(25) for c in range(5)],
    )
    raw_bytes = _encode_image(img, ".jpg")
    del img

    tracemalloc.start()
    try:
        result = processor.process(raw_bytes)
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert result.image_width == 2500
    assert result.image_height == 1875
    assert peak_bytes < 300 * 1024 * 1024


def test_vision_memory_peak_subprocess_ru_maxrss_under_300mb_inv08(tmp_path: Path) -> None:
    x_lines = [300, 1100, 1900, 2700, 3500, 4500]
    y_lines = [200 + i * 130 for i in range(26)]
    img = _make_synthetic_grid_image(
        x_lines,
        y_lines,
        width=5000,
        height=3750,
        line_thickness=6,
        filled_cells=[(r, c) for r in range(25) for c in range(5)],
    )
    img_file = tmp_path / "big_grid_5000x3750.jpg"
    img_file.write_bytes(_encode_image(img, ".jpg"))
    del img

    worker_script = (
        "import json, resource\n"
        "from pathlib import Path\n"
        "from app.pipeline.vision_grid import VisionGridProcessor\n"
        f"profile = json.loads(Path({str(PROFILE_PATH)!r}).read_text(encoding='utf-8'))\n"
        f"img_bytes = Path({str(img_file)!r}).read_bytes()\n"
        "res = VisionGridProcessor(profile).process(img_bytes)\n"
        "peak_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
        "peak_mb = peak_kb / 1024.0\n"
        "print(json.dumps({'w': res.image_width, 'h': res.image_height, 'peak_mb': peak_mb}))\n"
    )
    # Launcher intermediário limpo (~11 MB) evita que o vfork/exec do pytest
    # transfira o hiwater_rss acumulado da suíte para o ru_maxrss do filho no Linux.
    launcher_script = (
        "import subprocess, sys\n"
        "proc = subprocess.run([sys.executable, '-c', sys.argv[1]], check=True)\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(BACKEND_DIR)
    env["MOCK_EXTERNAL_APIS"] = "true"
    proc = subprocess.run(
        [sys.executable, "-c", launcher_script, worker_script],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["w"] == 2500
    assert payload["h"] == 1875
    assert payload["peak_mb"] < 300.0


@pytest.mark.skipif(not REAL_FICHA_PATH.is_file(), reason="Imagem local ignorada no git")
def test_real_ficha_smoke_resizes_to_2500_t2_11() -> None:
    processor = VisionGridProcessor(_load_default_profile())
    result = processor.process(REAL_FICHA_PATH.read_bytes())
    assert isinstance(result, VisionResult)
    assert max(result.image_width, result.image_height) == 2500
    assert result.normalized_image_jpeg.startswith(b"\xff\xd8\xff")
    assert len(result.tables) == 1


# ---- 5. T2.1 — Múltiplas tabelas ordenadas por Y e x_lines por tabela (INV-03, INV-04, INV-10) ----


def _draw_table_on_canvas(
    img: np.ndarray,
    x_lines: list[int],
    y_lines: list[int],
    *,
    line_thickness: int = 3,
    line_color: tuple[int, int, int] = (0, 0, 0),
    filled_cells: list[tuple[int, int]] | None = None,
) -> None:
    x_min, x_max = x_lines[0], x_lines[-1]
    y_min, y_max = y_lines[0], y_lines[-1]
    if filled_cells:
        for r_idx, c_idx in filled_cells:
            cx1, cx2 = x_lines[c_idx], x_lines[c_idx + 1]
            cy1, cy2 = y_lines[r_idx], y_lines[r_idx + 1]
            mx = max(4, (cx2 - cx1) // 4)
            my = max(4, (cy2 - cy1) // 4)
            cv2.line(img, (cx1 + mx, cy1 + my), (cx2 - mx, cy2 - my), (20, 20, 20), max(2, line_thickness))
            cv2.line(img, (cx1 + mx, cy2 - my), (cx2 - mx, cy1 + my), (20, 20, 20), max(2, line_thickness))
    for y in y_lines:
        cv2.line(img, (x_min, y), (x_max, y), line_color, line_thickness)
    for x in x_lines:
        cv2.line(img, (x, y_min), (x, y_max), line_color, line_thickness)


def test_detect_multiple_tables_synthetic_and_real_t2_1() -> None:
    profile = _load_default_profile()
    processor = VisionGridProcessor(profile)

    # Imagem 800x1200 com 3 tabelas separadas verticalmente e x_lines deslocados em X
    img = np.full((1200, 800, 3), 255, dtype=np.uint8)
    t1_x = [60, 180, 320, 480, 640]
    t1_y = [100, 160, 220, 280]
    t2_x = [110, 250, 410, 570, 710]
    t2_y = [450, 510, 570, 630]
    t3_x = [40, 150, 290, 450, 610]
    t3_y = [800, 860, 920, 980]

    _draw_table_on_canvas(img, t1_x, t1_y, filled_cells=[(0, 0), (1, 0), (2, 1)])
    _draw_table_on_canvas(img, t2_x, t2_y, filled_cells=[(0, 0), (1, 0), (2, 2)])
    _draw_table_on_canvas(img, t3_x, t3_y, filled_cells=[(0, 0), (1, 0), (2, 3)])

    raw_bytes = _encode_image(img, ".png")
    res = processor.process(
        raw_bytes,
        col0_text_reader=lambda c: "GAIOLA" if c.row_idx == 0 else str(c.row_idx),
    )

    assert len(res.tables) == 3
    assert [t.table_index for t in res.tables] == [1, 2, 3]
    # Ordenadas por Y crescente
    assert res.tables[0].bbox[1] < res.tables[1].bbox[1] < res.tables[2].bbox[1]
    # x_lines específicos por tabela (deslocados em X entre T1, T2 e T3)
    assert abs(res.tables[0].x_lines[0] - 60) <= 5
    assert abs(res.tables[1].x_lines[0] - 110) <= 5
    assert abs(res.tables[2].x_lines[0] - 40) <= 5
    assert all(len(t.rows) == 3 for t in res.tables)

    # Blocos lógicos segmentados ao longo de todas as 3 tabelas
    assert len(res.blocks) == 3
    assert [b.block_index for b in res.blocks] == [1, 2, 3]
    assert [b.table_index for b in res.blocks] == [1, 2, 3]
    for b, t in zip(res.blocks, res.tables):
        assert b.bbox is not None
        assert b.bbox[0] == t.bbox[0] and b.bbox[2] == t.bbox[2]
        # top_header periférico não invade a tabela anterior
        for pc in b.peripheral_crops:
            if pc.zone_name == "top_header" and t.table_index > 1:
                prev_table = res.tables[t.table_index - 2]
                assert pc.bbox[1] >= prev_table.bbox[3]


def test_multi_table_min_area_ratio_from_profile_inv04() -> None:
    # Valores inválidos (<= 0 ou > 1) devem falhar rapidamente
    bad_low = _make_custom_domain_profile()
    bad_low["layout"]["vision"]["multi_table_min_area_ratio"] = 0.0
    with pytest.raises(ValueError):
        VisionGridProcessor(bad_low)

    bad_high = _make_custom_domain_profile()
    bad_high["layout"]["vision"]["multi_table_min_area_ratio"] = 1.05
    with pytest.raises(ValueError):
        VisionGridProcessor(bad_high)

    # Imagem 1000x1000 (área = 1_000_000):
    # - Tabela principal: 600x200 = 120_000 (ratio = 0.12)
    # - Mini-grade: 200x150 = 30_000 (ratio = 0.03)
    img = np.full((1000, 1000, 3), 255, dtype=np.uint8)
    _draw_table_on_canvas(img, [100, 300, 500, 700], [100, 170, 240, 300], filled_cells=[(0, 0), (1, 0)])
    _draw_table_on_canvas(img, [100, 200, 300], [600, 675, 750], filled_cells=[(0, 0), (1, 0)])
    raw_bytes = _encode_image(img, ".png")

    prof_default = _make_custom_domain_profile()
    prof_default["layout"]["vision"]["multi_table_min_area_ratio"] = 0.05
    proc_005 = VisionGridProcessor(prof_default)
    assert proc_005.multi_table_min_area_ratio == pytest.approx(0.05)
    res_005 = proc_005.process(raw_bytes, encode_crops_b64=False)
    assert len(res_005.tables) == 1

    prof_small = _make_custom_domain_profile()
    prof_small["layout"]["vision"]["multi_table_min_area_ratio"] = 0.02
    proc_002 = VisionGridProcessor(prof_small)
    assert proc_002.multi_table_min_area_ratio == pytest.approx(0.02)
    res_002 = proc_002.process(raw_bytes, encode_crops_b64=False)
    assert len(res_002.tables) == 2
    assert [t.table_index for t in res_002.tables] == [1, 2]


def test_multi_table_alerts_have_vision_source_inv10() -> None:
    profile = _load_default_profile()
    processor = VisionGridProcessor(profile)

    img = np.full((1200, 800, 3), 255, dtype=np.uint8)
    t1_x, t1_y = [60, 200, 360, 520], [80, 140, 200, 260]
    t2_x, t2_y = [60, 200, 360, 520], [440, 500, 560, 620]
    t3_x, t3_y = [60, 200, 360, 520], [800, 860, 920, 980]

    _draw_table_on_canvas(img, t1_x, t1_y, filled_cells=[(0, 0), (1, 0), (2, 1)])
    _draw_table_on_canvas(img, t2_x, t2_y, filled_cells=[(0, 0), (1, 1), (2, 1)])
    _draw_table_on_canvas(img, t3_x, t3_y, filled_cells=[(0, 0), (1, 0), (2, 1)])

    def reader(cell: GridCellCrop) -> str:
        # Tabela 2 está na faixa Y [440, 620]: simula ausência de âncora GAIOLA na tabela 2
        if 400 <= cell.bbox[1] <= 650:
            return "99"
        return "GAIOLA" if cell.row_idx == 0 else "1"

    res = processor.process(_encode_image(img, ".png"), col0_text_reader=reader)
    assert len(res.tables) == 3
    # Tabelas 1 e 3 preservam seus blocos lógicos!
    assert len(res.blocks) == 2
    assert [b.block_index for b in res.blocks] == [1, 2]
    assert [b.table_index for b in res.blocks] == [1, 3]

    rule_ids = {a.rule_id for a in res.alerts}
    assert "unanchored_rows_detected" in rule_ids
    assert "no_logical_blocks_detected" in rule_ids
    assert all(a.source == "vision" for a in res.alerts)
    assert any("table_index=2" in a.message or "tabela 2" in a.message.lower() for a in res.alerts)


@pytest.mark.skipif(not OUTRA_FICHA_PATH.is_file(), reason="Imagem local ignorada no git")
def test_real_outra_ficha_detects_three_separate_tables_t2_1() -> None:
    processor = VisionGridProcessor(_load_default_profile())
    res = processor.process(
        OUTRA_FICHA_PATH.read_bytes(),
        col0_text_reader=lambda c: "GAIOLA" if c.row_idx == 0 else "1",
        encode_crops_b64=False,
    )
    assert len(res.tables) == 3
    assert [t.table_index for t in res.tables] == [1, 2, 3]
    assert res.tables[0].bbox[1] < res.tables[1].bbox[1] < res.tables[2].bbox[1]
    for table in res.tables:
        assert len(table.rows) >= 8
        assert len(table.x_lines) >= 7  # 6 colunas => 7 linhas verticais
        assert len(table.rows[0].cells) == 6
    assert len(res.blocks) == 3
    assert [b.block_index for b in res.blocks] == [1, 2, 3]
    assert [b.table_index for b in res.blocks] == [1, 2, 3]


# ---- 6. T2.9 — Limiares de visão lidos de profile.layout.vision (INV-04) ----


def test_all_vision_thresholds_from_profile_t2_9() -> None:
    """INV-04: todos os limiares de VisionGridProcessor vêm de profile.layout.vision."""
    custom = _make_custom_domain_profile(min_cell_px=10, empty_ink_threshold=0.02)
    custom["layout"]["vision"] = {
        "empty_ink_threshold": 0.02,
        "min_cell_px": 10,
        "multi_table_min_area_ratio": 0.08,
        "margin_rotation_candidates": [270, 90],
        "cell_padding_px": 7,
        "max_long_edge_px": 400,
        "row_projection_ratio_threshold": 0.15,
        "col_projection_ratio_threshold": 0.15,
        "ink_inner_margin_ratio": 0.25,
        "ink_min_std_dev": 5.0,
        "header_match_threshold": 0.75,
        "deskew_enabled": False,
        "deskew_min_angle_deg": 0.4,
        "deskew_max_angle_deg": 12.0,
        "outside_grid_ink_threshold": 0.03,
    }
    proc = VisionGridProcessor(custom)
    assert proc.empty_ink_threshold == pytest.approx(0.02)
    assert proc.min_cell_px == 10
    assert proc.multi_table_min_area_ratio == pytest.approx(0.08)
    assert proc.margin_rotation_candidates == [270, 90]
    assert proc.cell_padding_px == 7
    assert proc.max_long_edge_px == 400
    assert proc.row_projection_ratio_threshold == pytest.approx(0.15)
    assert proc.col_projection_ratio_threshold == pytest.approx(0.15)
    assert proc.ink_inner_margin_ratio == pytest.approx(0.25)
    assert proc.ink_min_std_dev == pytest.approx(5.0)
    assert proc.header_match_threshold == pytest.approx(0.75)
    assert proc.deskew_enabled is False
    assert proc.deskew_min_angle_deg == pytest.approx(0.4)
    assert proc.deskew_max_angle_deg == pytest.approx(12.0)
    assert proc.outside_grid_ink_threshold == pytest.approx(0.03)

    # 1. cell_padding_px vindo do perfil afeta compute_inward_crop_bbox
    assert proc.compute_inward_crop_bbox((100, 100, 160, 160)) == (107, 107, 153, 153)

    # 2. max_long_edge_px vindo do perfil reduz imagem 800x600 para 400x300
    big_bytes = _encode_image(np.full((600, 800, 3), 255, dtype=np.uint8), ".png")
    norm_img, _, scale = proc.normalize_image(big_bytes)
    assert norm_img.shape[:2] == (300, 400)
    assert scale == pytest.approx(0.5)

    # 3. row_projection_ratio_threshold / col_projection_ratio_threshold afetam _project_table_lines
    h_crop = np.zeros((100, 100), dtype=np.uint8)
    h_crop[10, :] = 255  # pico 1.0
    h_crop[90, :] = 255  # pico 1.0
    h_crop[50, :20] = 255  # pico fraco (ratio 0.20)
    v_crop = np.zeros((100, 100), dtype=np.uint8)
    v_crop[:, 10] = 255
    v_crop[:, 90] = 255
    v_crop[:20, 50] = 255  # pico fraco (ratio 0.20)

    strict_prof = _make_custom_domain_profile()
    strict_prof["layout"]["vision"]["row_projection_ratio_threshold"] = 0.35
    strict_prof["layout"]["vision"]["col_projection_ratio_threshold"] = 0.30
    proc_strict = VisionGridProcessor(strict_prof)
    rel_y_strict, rel_x_strict = proc_strict._project_table_lines(h_crop, v_crop, 5, 5)
    assert 50 not in rel_y_strict
    assert 50 not in rel_x_strict

    rel_y_lenient, rel_x_lenient = proc._project_table_lines(h_crop, v_crop, 5, 5)
    assert 50 in rel_y_lenient
    assert 50 in rel_x_lenient

    # 4. ink_inner_margin_ratio vindo do perfil controla faixa ignorada nas bordas
    ring_cell = np.full((100, 100, 3), 255, dtype=np.uint8)
    ring_cell[12:18, 12:88] = 0  # tinta entre 12% e 18% da borda; centro [25:75] branco
    prof_margin_10 = _make_custom_domain_profile()
    prof_margin_10["layout"]["vision"]["ink_inner_margin_ratio"] = 0.10
    prof_margin_25 = _make_custom_domain_profile()
    prof_margin_25["layout"]["vision"]["ink_inner_margin_ratio"] = 0.25
    assert VisionGridProcessor(prof_margin_10).compute_ink_density(ring_cell) > 0.0
    assert VisionGridProcessor(prof_margin_25).compute_ink_density(ring_cell) == 0.0

    # 5. ink_min_std_dev vindo do perfil controla contraste mínimo antes do Otsu
    low_contrast_cell = np.full((100, 100, 3), 250, dtype=np.uint8)
    low_contrast_cell[:, 50:] = 230  # std_dev no miolo == 10.0 (< 12.0, >= 5.0)
    prof_std_12 = _make_custom_domain_profile()
    prof_std_12["layout"]["vision"]["ink_min_std_dev"] = 12.0
    prof_std_5 = _make_custom_domain_profile()
    prof_std_5["layout"]["vision"]["ink_min_std_dev"] = 5.0
    assert VisionGridProcessor(prof_std_12).compute_ink_density(low_contrast_cell) == 0.0
    assert VisionGridProcessor(prof_std_5).compute_ink_density(low_contrast_cell) > 0.0

    # 6. margin_rotation_candidates define rotação primária em extract_peripheral_crops
    canvas = np.full((240, 300, 3), 255, dtype=np.uint8)
    cv2.rectangle(canvas, (30, 70), (50, 110), (0, 0, 0), -1)  # marca assimétrica na margem esquerda
    left_roi = canvas[45:215, 18:60]

    for deg, rot_flag in [
        (90, cv2.ROTATE_90_CLOCKWISE),
        (270, cv2.ROTATE_90_COUNTERCLOCKWISE),
        (180, cv2.ROTATE_180),
        (0, None),
    ]:
        p_rot = _make_custom_domain_profile()
        p_rot["layout"]["vision"]["margin_rotation_candidates"] = [deg]
        crops = VisionGridProcessor(p_rot).extract_peripheral_crops(
            canvas, (60, 50, 260, 220), (60, 200), prev_block_bottom_y=0
        )
        margin_crop = next(c for c in crops if c.zone_name == "left_margin_vertical")
        assert margin_crop.rotated_degrees == deg
        decoded_margin = cv2.imdecode(
            np.frombuffer(base64.b64decode(margin_crop.image_b64 or ""), np.uint8),
            cv2.IMREAD_COLOR,
        )
        expected_margin = left_roi if rot_flag is None else cv2.rotate(left_roi, rot_flag)
        assert decoded_margin is not None
        assert np.array_equal(decoded_margin, expected_margin)

    # 7. Valores fora de faixa em profile.layout.vision levantam ValueError
    invalid_cases = [
        ("empty_ink_threshold", -0.01),
        ("empty_ink_threshold", 1.01),
        ("min_cell_px", 1),
        ("cell_padding_px", -1),
        ("max_long_edge_px", 0),
        ("row_projection_ratio_threshold", 0.0),
        ("row_projection_ratio_threshold", 1.1),
        ("col_projection_ratio_threshold", 0.0),
        ("col_projection_ratio_threshold", 1.1),
        ("ink_inner_margin_ratio", -0.05),
        ("ink_inner_margin_ratio", 0.5),
        ("ink_min_std_dev", -0.1),
        ("header_match_threshold", 0.0),
        ("header_match_threshold", 1.05),
        ("deskew_enabled", "yes"),
        ("deskew_min_angle_deg", -0.1),
        ("deskew_min_angle_deg", 6.0),
        ("deskew_max_angle_deg", 0.5),
        ("deskew_max_angle_deg", 35.0),
        ("outside_grid_ink_threshold", 0.0),
        ("outside_grid_ink_threshold", 1.2),
        ("margin_rotation_candidates", []),
        ("margin_rotation_candidates", [45]),
    ]
    for key, bad_val in invalid_cases:
        bad_prof = _make_custom_domain_profile()
        bad_prof["layout"]["vision"][key] = bad_val
        with pytest.raises(ValueError):
            VisionGridProcessor(bad_prof)

    # deskew_min_angle_deg >= deskew_max_angle_deg também é inválido
    bad_range = _make_custom_domain_profile()
    bad_range["layout"]["vision"]["deskew_min_angle_deg"] = 2.0
    bad_range["layout"]["vision"]["deskew_max_angle_deg"] = 2.0
    with pytest.raises(ValueError):
        VisionGridProcessor(bad_range)


# ---- 7. T2.6 — column_map via Jaro-Winkler no cabeçalho (Achado A4) ----


def test_process_builds_column_map_from_injected_reader_without_calling_ocr_t2_6() -> None:
    """INV-03 / INV-04 / INV-10: process() monta column_map com leitor injetado e alerta extras."""
    profile = {
        "profile_id": "lab_ensaios_v1",
        "layout": {
            "block_anchor_header": "AMOSTRA",
            "footer_anchors": ["NOTAS"],
            "vision": {
                "empty_ink_threshold": 0.01,
                "min_cell_px": 12,
                "header_match_threshold": 0.80,
            },
        },
        "columns": [
            {"canonical_name": "AMOSTRA_ID", "aliases": ["Amostra"], "required": True},
            {"canonical_name": "PESO_LIQ", "aliases": ["Peso Liq", "Peso Líquido"], "required": True},
            {"canonical_name": "PH", "aliases": ["pH", "Acidez pH"], "required": False},
        ],
    }

    img = np.full((340, 560, 3), 255, dtype=np.uint8)
    y_lines = [60, 120, 180, 240, 300]
    x_lines = [60, 180, 300, 420, 520]  # 4 colunas (1 extra fora do perfil)
    for y in y_lines:
        cv2.line(img, (x_lines[0], y), (x_lines[-1], y), (0, 0, 0), 2)
    for x in x_lines:
        cv2.line(img, (x, y_lines[0]), (x, y_lines[-1]), (0, 0, 0), 2)

    # Coloca tinta nas células da linha 0 (cabeçalho) e linha 1 (dados)
    for r in (0, 1):
        for c in range(4):
            cv2.rectangle(
                img,
                (x_lines[c] + 20, y_lines[r] + 20),
                (x_lines[c] + 55, y_lines[r] + 40),
                (0, 0, 0),
                -1,
            )

    header_lookup = {
        (0, 0): "Amostra",
        (0, 1): "Coluna Desconhecida",
        (0, 2): "Acidez pH",
        (0, 3): "Peso Liquido",
    }

    def fake_reader(cell: GridCellCrop) -> str:
        return header_lookup.get((cell.row_idx, cell.col_idx), "123")

    proc = VisionGridProcessor(profile)
    res = proc.process(_encode_image(img, ".png"), cell_text_reader=fake_reader, encode_crops_b64=False)

    assert res.column_map == {0: "AMOSTRA_ID", 2: "PH", 3: "PESO_LIQ"}
    unmapped = [a for a in res.alerts if a.rule_id == "unmapped_header_column"]
    assert len(unmapped) == 1
    assert unmapped[0].source == "vision"
    assert "Coluna Desconhecida" in unmapped[0].message


def test_segment_logical_blocks_fuzzy_anchor_rescues_ocr_typo_t2_6() -> None:
    """Âncora de bloco tolera typo leve do OCR via Jaro-Winkler ('Gainla' -> 'GAIOLA')."""
    profile_path = BACKEND_DIR / "profiles" / "zootecnia_controle_semanal.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    proc = VisionGridProcessor(profile)

    img = np.full((240, 360, 3), 255, dtype=np.uint8)
    rows = [
        GridRowCrops(
            row_idx=0,
            y_range=(40, 80),
            cells=[
                GridCellCrop(row_idx=0, col_idx=0, bbox=(40, 40, 140, 80), ink_ratio=0.1, is_empty=False),
                GridCellCrop(row_idx=0, col_idx=1, bbox=(140, 40, 260, 80), ink_ratio=0.1, is_empty=False),
            ],
        ),
        GridRowCrops(
            row_idx=1,
            y_range=(80, 120),
            cells=[
                GridCellCrop(row_idx=1, col_idx=0, bbox=(40, 80, 140, 120), ink_ratio=0.1, is_empty=False),
                GridCellCrop(row_idx=1, col_idx=1, bbox=(140, 80, 260, 120), ink_ratio=0.1, is_empty=False),
            ],
        ),
    ]
    texts = {(0, 0): "Gainla", (1, 0): "1"}
    blocks, _, _ = proc.segment_logical_blocks(
        img, rows, (40, 40, 260, 120), lambda c: texts.get((c.row_idx, c.col_idx), "")
    )
    assert len(blocks) == 1
    assert blocks[0].header_row_idx == 0


def test_real_images_column_map_with_ocr_onnx_t2_6() -> None:
    """Critério T2.6: mapeia colunas reais com OCR ONNX nas 3 imagens da ficha semanal."""
    from app.pipeline.ocr_onnx import get_ocr_engine, reset_ocr_engine

    profile_path = BACKEND_DIR / "profiles" / "zootecnia_controle_semanal.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    proc = VisionGridProcessor(profile)

    models_dir = BACKEND_DIR / "models"
    if not (models_dir / "manifest.json").is_file():
        pytest.skip("Pesos ONNX locais não disponíveis")

    ocr = get_ocr_engine(models_dir)

    def ocr_cell_reader(cell: GridCellCrop) -> str:
        if not cell.image_b64:
            return ""
        arr = np.frombuffer(base64.b64decode(cell.image_b64), dtype=np.uint8)
        crop = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        text, _ = ocr.read(crop)
        return text

    try:
        # 1) Ficha_de_controle_semanal_2.jpeg -> 5 colunas completas do Perfil #01
        img1 = BACKEND_DIR / "docs" / "image" / "Ficha_de_controle_semanal_2.jpeg"
        if img1.is_file():
            res1 = proc.process(img1.read_bytes(), cell_text_reader=ocr_cell_reader)
            assert res1.column_map == {
                0: "GAIOLA",
                1: "N_AVES",
                2: "OVOS_INT",
                3: "OVOS_QUEB",
                4: "AVES_MORTAS",
            }
            assert not any(a.rule_id == "missing_required_column" for a in res1.alerts)

        # 2) Ficha_de _controle_semanal.jpeg -> com deskew T2.5, todas as 5 colunas do Perfil #01 são mapeadas
        img2 = BACKEND_DIR / "docs" / "image" / "Ficha_de _controle_semanal.jpeg"
        if img2.is_file():
            res2 = proc.process(img2.read_bytes(), cell_text_reader=ocr_cell_reader)
            assert res2.column_map == {
                0: "GAIOLA",
                1: "N_AVES",
                2: "OVOS_INT",
                3: "OVOS_QUEB",
                4: "AVES_MORTAS",
            }
            assert not any(a.rule_id == "missing_required_column" for a in res2.alerts)

        # 3) Outra_ficha_de_controle_semanal.jpeg -> 3 blocos + 4 colunas do perfil + 2 extras alertadas
        img3 = BACKEND_DIR / "docs" / "image" / "Outra_ficha_de_controle_semanal.jpeg"
        if img3.is_file():
            res3 = proc.process(img3.read_bytes(), cell_text_reader=ocr_cell_reader)
            assert len(res3.tables) == 3
            assert len(res3.blocks) == 3
            assert res3.column_map == {
                0: "GAIOLA",
                1: "N_AVES",
                2: "OVOS_INT",
                3: "OVOS_QUEB",
            }
            unmapped3 = [a for a in res3.alerts if a.rule_id == "unmapped_header_column"]
            assert len(unmapped3) == 2
            assert all(a.source == "vision" for a in unmapped3)
            assert not any(a.rule_id == "missing_required_column" for a in res3.alerts)
    finally:
        reset_ocr_engine()


# ---- 8. T2.5 — Deskew e perspectiva sem dilatação (Achado A2 / INV-03) ----


def _rotate_image_white_bg(img: np.ndarray, angle_deg: float) -> np.ndarray:
    """Rotaciona imagem sintética em torno do centro com fundo branco (sem borda preta)."""
    h, w = img.shape[:2]
    mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle_deg, 1.0)
    return cv2.warpAffine(
        img,
        mat,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )


def test_deskew_image_rectifies_synthetic_trapezoid_and_rotation_under_0_5_deg_t2_5() -> None:
    """T2.5 / INV-03: retifica perspectiva trapezoidal + rotação com residual < 0,5°."""
    proc = VisionGridProcessor(_load_default_profile())

    synth = np.full((900, 700, 3), 255, dtype=np.uint8)
    for y in range(120, 781, 60):
        cv2.line(synth, (100, y), (600, y), (0, 0, 0), 3)
    for x in range(100, 601, 100):
        cv2.line(synth, (x, 120), (x, 780), (0, 0, 0), 3)

    orig_q = np.array([[100, 120], [600, 120], [600, 780], [100, 780]], dtype=np.float32)
    dist_q = np.array([[135, 145], [575, 110], [625, 765], [85, 800]], dtype=np.float32)
    warped_in = cv2.warpPerspective(
        synth,
        cv2.getPerspectiveTransform(orig_q, dist_q),
        (700, 900),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )

    h_before, _v_before = proc.measure_grid_skew(warped_in)
    assert h_before is not None and abs(h_before) > 2.0

    alerts: list[Alert] = []
    rectified, angle_deg, applied = proc.deskew_image(warped_in, alerts_out=alerts)
    assert applied is True
    assert abs(angle_deg) >= 1.5
    assert alerts == []
    assert rectified.shape == warped_in.shape

    h_after, v_after = proc.measure_grid_skew(rectified)
    assert h_after is not None and abs(h_after) < 0.5
    assert v_after is not None and abs(v_after) < 0.5

    tables = proc.detect_tables(rectified, encode_b64=False)
    assert len(tables) == 1
    assert len(tables[0].rows) >= 10
    assert len(tables[0].x_lines) == 6  # 5 colunas


def test_deskew_image_no_dilation_preserves_thin_parallel_strokes_inv03_t2_5() -> None:
    """INV-03 (Carvalho et al., 2026): sem dilatação — traços paralelos próximos não fundem."""
    proc = VisionGridProcessor(_load_default_profile())

    x_lines = [100, 220, 340, 460, 580]
    y_lines = [120, 210, 300, 390, 480, 570]
    img = _make_synthetic_grid_image(x_lines, y_lines, width=700, height=700, line_thickness=3)

    # Desenha dois traços verticais finos (2 px) separados por 3 px na célula (r=2, c=1)
    # x ∈ [220..340], y ∈ [300..390] -> centro x=280, y=345
    img[325:365, 276:278] = (15, 15, 15)  # traço 1 (2 px)
    img[325:365, 281:283] = (15, 15, 15)  # vão branco de 3 px (278, 279, 280) + traço 2 (2 px)

    tilted = _rotate_image_white_bg(img, 3.0)
    rectified, _, applied = proc.deskew_image(tilted)
    assert applied is True

    tables = proc.detect_tables(rectified, encode_b64=False)
    assert len(tables) == 1
    cell = tables[0].rows[2].get_cell(1)
    assert cell is not None
    crop = proc.crop_cell(rectified, cell)
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)

    # Perfil horizontal médio no terço central vertical da célula
    ch = gray.shape[0]
    profile_1d = np.mean(gray[ch // 3 : (2 * ch) // 3, :], axis=0)
    dark_cols = np.where(profile_1d < 150)[0]
    assert len(dark_cols) >= 2

    # Deve haver pelo menos 2 grupos escuros separados por pelo menos 1 coluna clara (>= 180)
    gaps = np.where(np.diff(dark_cols) > 1)[0]
    assert len(gaps) >= 1, "Traços paralelos fundiram (possível dilatação indevida)!"
    left_end = int(dark_cols[gaps[0]])
    right_start = int(dark_cols[gaps[0] + 1])
    valley_max = float(np.max(profile_1d[left_end + 1 : right_start]))
    assert valley_max >= 180.0


def test_deskew_image_preserves_aligned_and_gridless_images_without_distortion_t2_5() -> None:
    """Imagens já alinhadas, sem grade ou com deskew_enabled=False retornam intactas."""
    proc = VisionGridProcessor(_load_default_profile())

    aligned = _make_synthetic_grid_image(
        [100, 220, 340, 460, 580],
        [120, 210, 300, 390, 480],
        width=700,
        height=620,
        line_thickness=3,
    )
    out_aligned, ang_aligned, applied_aligned = proc.deskew_image(aligned)
    assert applied_aligned is False
    assert ang_aligned == 0.0
    assert np.array_equal(out_aligned, aligned)

    blank = np.full((600, 500, 3), 255, dtype=np.uint8)
    out_blank, ang_blank, applied_blank = proc.deskew_image(blank)
    assert applied_blank is False
    assert ang_blank == 0.0
    assert np.array_equal(out_blank, blank)

    tilted = _rotate_image_white_bg(aligned, 3.0)
    disabled_prof = _load_default_profile()
    disabled_prof["layout"]["vision"]["deskew_enabled"] = False
    proc_disabled = VisionGridProcessor(disabled_prof)
    out_dis, ang_dis, applied_dis = proc_disabled.deskew_image(tilted)
    assert applied_dis is False
    assert ang_dis == 0.0
    assert np.array_equal(out_dis, tilted)


def test_deskew_guard_skips_extreme_or_unstable_warp_and_emits_vision_alert_inv03_inv10() -> None:
    """INV-03 / INV-10: inclinação além do teto ou quadrilátero degenerado emite alerta vision."""
    prof = _load_default_profile()
    prof["layout"]["vision"]["deskew_max_angle_deg"] = 2.0
    proc = VisionGridProcessor(prof)

    aligned = _make_synthetic_grid_image(
        [100, 220, 340, 460, 580],
        [120, 210, 300, 390, 480],
        width=700,
        height=620,
        line_thickness=3,
    )
    tilted_5deg = _rotate_image_white_bg(aligned, 5.0)
    alerts: list[Alert] = []
    out, ang, applied = proc.deskew_image(tilted_5deg, alerts_out=alerts)
    assert applied is False
    assert ang == 0.0
    assert np.array_equal(out, tilted_5deg)
    assert len(alerts) == 1
    assert alerts[0].rule_id == "deskew_skipped_unstable"
    assert alerts[0].source == "vision"
    assert alerts[0].severity == "warning"

    # Validação geométrica direta rejeita quadrilátero não-convexo ou com razão aberrante
    dst = np.array([[100, 100], [500, 100], [500, 500], [100, 500]], dtype=np.float32)
    non_convex = np.array([[100, 100], [500, 100], [200, 200], [100, 500]], dtype=np.float32)
    extreme_ratio = np.array([[260, 100], [340, 100], [500, 500], [100, 500]], dtype=np.float32)
    assert VisionGridProcessor._validate_perspective_quad(non_convex, dst, 700, 620) is False
    assert VisionGridProcessor._validate_perspective_quad(extreme_ratio, dst, 700, 620) is False


def test_process_integrates_deskew_and_preserves_multi_table_canvas_t2_5() -> None:
    """process() retifica imagem inclinada com múltiplas tabelas mantendo canvas e title_crop."""
    proc = VisionGridProcessor(_load_default_profile())

    img = np.full((1100, 800, 3), 255, dtype=np.uint8)
    _draw_table_on_canvas(img, [100, 250, 400, 550, 680], [160, 230, 300, 370, 440], filled_cells=[(0, 0), (1, 0)])
    _draw_table_on_canvas(img, [100, 250, 400, 550, 680], [600, 670, 740, 810, 880], filled_cells=[(0, 0), (1, 0)])
    tilted = _rotate_image_white_bg(img, 2.5)

    res = proc.process(_encode_image(tilted, ".png"), encode_crops_b64=False)
    assert res.perspective_applied is True
    assert abs(res.deskew_angle_deg) >= 1.5
    assert len(res.tables) == 2
    assert res.title_crop is not None

    decoded = cv2.imdecode(
        np.frombuffer(res.normalized_image_jpeg, np.uint8),
        cv2.IMREAD_COLOR,
    )
    assert decoded is not None
    h_res, v_res = proc.measure_grid_skew(decoded)
    assert h_res is not None and abs(h_res) < 0.5
    assert v_res is not None and abs(v_res) < 0.5


def test_real_images_deskew_residual_angle_under_0_5_deg_t2_5() -> None:
    """Critério T2.5: linhas da grade com inclinação residual < 0,5° nas 3 fichas reais."""
    proc = VisionGridProcessor(_load_default_profile())
    real_files = [
        ("Ficha_de_controle_semanal_2.jpeg", 1, 35, 6),
        ("Ficha_de _controle_semanal.jpeg", 1, 35, 6),
        ("Outra_ficha_de_controle_semanal.jpeg", 3, 8, 7),
    ]
    checked = 0
    for filename, exp_tables, min_rows, exp_x_lines in real_files:
        path = BACKEND_DIR / "docs" / "image" / filename
        if not path.is_file():
            continue
        checked += 1
        img, _, _ = proc.normalize_image(path.read_bytes())
        alerts: list[Alert] = []
        rectified, angle_deg, applied = proc.deskew_image(img, alerts_out=alerts)
        assert applied is True, f"{filename}: esperado applied=True"
        assert abs(angle_deg) >= 0.5, f"{filename}: ângulo corrigido inesperadamente pequeno ({angle_deg})"
        assert not any(a.rule_id == "deskew_skipped_unstable" for a in alerts)

        h_after, v_after = proc.measure_grid_skew(rectified)
        assert h_after is not None and abs(h_after) < 0.5, f"{filename}: h_after={h_after}"
        assert v_after is not None and abs(v_after) < 0.5, f"{filename}: v_after={v_after}"

        tables = proc.detect_tables(rectified, encode_b64=False)
        assert len(tables) == exp_tables, f"{filename}: esperadas {exp_tables} tabelas, obtidas {len(tables)}"
        for table in tables:
            assert len(table.rows) >= min_rows, f"{filename}: linhas={len(table.rows)} < {min_rows}"
            assert len(table.x_lines) == exp_x_lines, f"{filename}: x_lines={len(table.x_lines)} != {exp_x_lines}"

    if checked == 0:
        pytest.skip("Nenhuma ficha real local encontrada em backend/docs/image/")


# ---- 9. T2.10 — Histograma de projeção vertical P_i (Santana, 2025 / Achado M2) ----


def test_vertical_projection_histogram_santana_2025_matches_ink_density_t2_10() -> None:
    """T2.10 / M2: P_i = (1/H) * sum_j I_{i,j} no miolo interno e mean(P_i) == compute_ink_density."""
    proc = VisionGridProcessor(_load_default_profile())

    # 1) Célula 100x100 com traço vertical escuro em x ∈ [45..55), y ∈ [20..80)
    # Com ink_inner_margin_ratio=0.12 -> mx=12, my=12 -> miolo inner = [12:88, 12:88] (76x76)
    cell = np.full((100, 100, 3), 255, dtype=np.uint8)
    cell[20:80, 45:55] = (10, 10, 10)

    hist = proc.compute_vertical_projection_histogram(cell)
    assert isinstance(hist, np.ndarray)
    assert hist.ndim == 1
    assert hist.dtype == np.float32
    assert hist.shape == (76,)
    assert float(np.min(hist)) >= 0.0 and float(np.max(hist)) <= 1.0

    # Colunas brancas laterais (ex.: índice 0..20 do miolo) têm P_i == 0.0
    assert np.all(hist[:20] == 0.0)
    assert np.all(hist[50:] == 0.0)
    # Colunas do traço (x_global 45..55 -> x_inner 33..43) têm P_i == (80-20)/76 ≈ 0.789
    assert np.all(hist[33:43] >= 0.75)

    # Identidade matemática com compute_ink_density
    assert round(float(np.mean(hist)), 5) == proc.compute_ink_density(cell)

    # 2) Célula de baixo contraste (std < ink_min_std_dev=12.0) -> histograma todo zeros
    low_contrast = np.full((100, 100, 3), 250, dtype=np.uint8)
    low_contrast[:, 50:] = 240  # std == 5.0 < 12.0
    hist_low = proc.compute_vertical_projection_histogram(low_contrast)
    assert hist_low.shape == (76,)
    assert np.all(hist_low == 0.0)
    assert proc.compute_ink_density(low_contrast) == 0.0

    # 3) Célula minúscula (< min_dim) -> array vazio e densidade 0.0
    tiny = np.full((5, 5, 3), 0, dtype=np.uint8)
    hist_tiny = proc.compute_vertical_projection_histogram(tiny)
    assert hist_tiny.size == 0
    assert proc.compute_ink_density(tiny) == 0.0


# ---- 10. T2.8 — Margem vertical com rotação 90°/270° por confiança (Achado M3 / INV-05) ----


def test_select_best_margin_rotation_chooses_highest_confidence_between_90_and_270_t2_8() -> None:
    """T2.8 / INV-05: escolhe entre margin_rotation_candidates pela confiança do leitor local."""
    proc = VisionGridProcessor(_load_default_profile())  # candidates = [90, 270]

    # Margem vertical 160x40 assimétrica: canto superior esquerdo tem marcador escuro (10, 10, 10)
    left_roi = np.full((160, 40, 3), 255, dtype=np.uint8)
    left_roi[5:25, 5:15] = (10, 10, 10)

    rot_90_expected = cv2.rotate(left_roi, cv2.ROTATE_90_CLOCKWISE)
    rot_270_expected = cv2.rotate(left_roi, cv2.ROTATE_90_COUNTERCLOCKWISE)

    # Caso 1: 270° tem maior confiança -> vence 270°
    def reader_270_wins(crop: np.ndarray) -> tuple[str, float]:
        if np.array_equal(crop, rot_270_expected):
            return ("15/11/26", 0.94)
        return ("??", 0.35)

    chosen_img, chosen_deg, chosen_text, chosen_conf = proc.select_best_margin_rotation(
        left_roi, reader_270_wins
    )
    assert chosen_deg == 270
    assert chosen_text == "15/11/26"
    assert chosen_conf == pytest.approx(0.94)
    assert np.array_equal(chosen_img, rot_270_expected)

    # Caso 2: 90° tem maior confiança -> vence 90°
    def reader_90_wins(crop: np.ndarray) -> tuple[str, float]:
        if np.array_equal(crop, rot_90_expected):
            return ("16/11/26", 0.91)
        return ("##", 0.42)

    chosen_img_90, chosen_deg_90, chosen_text_90, chosen_conf_90 = proc.select_best_margin_rotation(
        left_roi, reader_90_wins
    )
    assert chosen_deg_90 == 90
    assert chosen_text_90 == "16/11/26"
    assert chosen_conf_90 == pytest.approx(0.91)
    assert np.array_equal(chosen_img_90, rot_90_expected)

    # Caso 3: sem leitor ou todos vazios -> fallback para margin_rotation_candidates[0] (90°)
    fb_img, fb_deg, fb_text, fb_conf = proc.select_best_margin_rotation(left_roi, None)
    assert fb_deg == 90
    assert fb_text is None
    assert fb_conf is None
    assert np.array_equal(fb_img, rot_90_expected)

    fb_empty_img, fb_empty_deg, fb_empty_text, fb_empty_conf = proc.select_best_margin_rotation(
        left_roi, lambda _c: ("   ", 0.0)
    )
    assert fb_empty_deg == 90
    assert fb_empty_text == ""
    assert fb_empty_conf == 0.0
    assert np.array_equal(fb_empty_img, rot_90_expected)


def test_process_passes_peripheral_text_reader_to_left_margin_crop_t2_8() -> None:
    """process() repassa peripheral_text_reader para left_margin_vertical e preenche PeripheralZoneCrop."""
    proc = VisionGridProcessor(_load_default_profile())

    img = _make_synthetic_grid_image(
        [140, 260, 380, 500, 620],
        [140, 210, 280, 350, 420],
        width=720,
        height=560,
        line_thickness=3,
        filled_cells=[(0, 0), (1, 0)],
    )
    # Desenha marca assimétrica na margem esquerda do bloco (x ∈ [60..110], y ∈ [160..200])
    img[160:200, 60:110] = (15, 15, 15)

    seen_shapes: list[tuple[int, int]] = []

    def margin_reader(crop: np.ndarray) -> tuple[str, float]:
        seen_shapes.append(crop.shape[:2])
        # Em 270° (ROTATE_90_COUNTERCLOCKWISE), a marca do topo-esquerdo vai para a base-esquerda
        h_c, w_c = crop.shape[:2]
        bottom_left_dark = int(np.count_nonzero(crop[h_c // 2 :, : w_c // 3] < 50))
        if bottom_left_dark > 50:
            return ("17/11/26", 0.96)
        return ("92/11/LI", 0.28)

    res = proc.process(
        _encode_image(img, ".png"),
        col0_text_reader=lambda c: "GAIOLA" if c.row_idx == 0 else "1",
        peripheral_text_reader=margin_reader,
        encode_crops_b64=False,
    )
    assert len(res.blocks) == 1
    assert len(seen_shapes) == 2  # testou 90° e 270°
    margin_crop = next(
        pc for pc in res.blocks[0].peripheral_crops if pc.zone_name == "left_margin_vertical"
    )
    assert margin_crop.rotated_degrees == 270
    assert margin_crop.ocr_text == "17/11/26"
    assert margin_crop.ocr_confidence == pytest.approx(0.96)


# ---- 11. T2.2 — Alerta ink_outside_grid fora da grade e zonas periféricas (C5 / INV-03 / INV-10) ----


def _draw_handwritten_strokes_region(
    img: np.ndarray,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    *,
    step_y: int = 16,
) -> None:
    """Desenha linhas manuscritas densas em uma região (simulando anotação/bloco fora da grade)."""
    for y in range(y1, y2, step_y):
        cv2.line(img, (x1, y), (x2, y + 3), (15, 15, 15), 3)
    for x in range(x1, x2, 28):
        cv2.line(img, (x, y1), (x + 6, min(y2, y1 + 35)), (15, 15, 15), 2)


def test_detect_ink_outside_grid_emits_vision_alert_when_ink_outside_table_t2_2() -> None:
    """INV-03 / INV-10: tinta relevante fora de qualquer grade e periferia emite ink_outside_grid."""
    proc = VisionGridProcessor(_load_default_profile())

    clean = _make_synthetic_grid_image(
        [120, 260, 400, 540, 680],
        [140, 220, 300, 380, 460],
        width=800,
        height=900,
        line_thickness=3,
        filled_cells=[(0, 0), (1, 0), (2, 1)],
    )
    res_clean = proc.process(_encode_image(clean, ".png"), encode_crops_b64=False)
    assert not any(a.rule_id == "ink_outside_grid" for a in res_clean.alerts)

    # Adiciona anotações manuscritas abaixo da grade (y ∈ [560..780], x ∈ [150..650])
    dirty = clean.copy()
    _draw_handwritten_strokes_region(dirty, 150, 560, 650, 780)
    res_dirty = proc.process(_encode_image(dirty, ".png"), encode_crops_b64=False)
    outside_alerts = [a for a in res_dirty.alerts if a.rule_id == "ink_outside_grid"]
    assert len(outside_alerts) == 1
    assert outside_alerts[0].source == "vision"
    assert outside_alerts[0].severity == "warning"


def test_detect_ink_outside_grid_ignores_peripheral_zones_t2_2() -> None:
    """T2.2: tinta no título superior, top_header e margem esquerda NÃO dispara ink_outside_grid."""
    proc = VisionGridProcessor(_load_default_profile())

    img = _make_synthetic_grid_image(
        [140, 280, 420, 560, 680],
        [160, 240, 320, 400, 480],
        width=800,
        height=900,
        line_thickness=3,
        filled_cells=[(0, 0), (1, 0)],
    )
    # Tinta pesada apenas no document_title_area (y < 140) e na left_margin_vertical (x ∈ [50..125])
    _draw_handwritten_strokes_region(img, 80, 40, 700, 120, step_y=14)
    _draw_handwritten_strokes_region(img, 55, 180, 125, 450, step_y=14)

    res = proc.process(
        _encode_image(img, ".png"),
        col0_text_reader=lambda c: "GAIOLA" if c.row_idx == 0 else "1",
        encode_crops_b64=False,
    )
    assert not any(a.rule_id == "ink_outside_grid" for a in res.alerts)


def test_outside_grid_ink_threshold_from_profile_inv04_t2_2() -> None:
    """INV-04: outside_grid_ink_threshold vindo de profile.layout.vision controla o disparo."""
    img = _make_synthetic_grid_image(
        [120, 260, 400, 540, 680],
        [140, 220, 300, 380, 460],
        width=800,
        height=900,
        line_thickness=3,
        filled_cells=[(0, 0), (1, 0)],
    )
    # Pequena anotação fora da grade (~1% da área externa)
    _draw_handwritten_strokes_region(img, 200, 600, 440, 660, step_y=18)
    encoded = _encode_image(img, ".png")

    high_prof = _load_default_profile()
    high_prof["layout"]["vision"]["outside_grid_ink_threshold"] = 0.20
    res_high = VisionGridProcessor(high_prof).process(encoded, encode_crops_b64=False)
    assert not any(a.rule_id == "ink_outside_grid" for a in res_high.alerts)

    low_prof = _load_default_profile()
    low_prof["layout"]["vision"]["outside_grid_ink_threshold"] = 0.002
    res_low = VisionGridProcessor(low_prof).process(encoded, encode_crops_b64=False)
    assert any(
        a.rule_id == "ink_outside_grid" and a.source == "vision"
        for a in res_low.alerts
    )


def test_auto_orientation_uses_onnx_classifier_high_confidence_and_respects_force_rotate_t2_4() -> None:
    """T2.4: classificador ONNX com confiança >= limiar aplica rotação sem fallback; force_rotate_deg prevalece."""
    img_upright = _make_synthetic_grid_image(
        [80, 260, 440, 620],
        [100, 180, 260, 340],
        width=700,
        height=500,
        filled_cells=[(0, 0), (1, 0)],
    )
    img_180 = cv2.rotate(img_upright, cv2.ROTATE_180)
    encoded_180 = _encode_image(img_180, ".png")

    proc = VisionGridProcessor(_load_default_profile())
    clf_calls = 0
    fallback_calls = 0

    def fake_classifier(_img: np.ndarray) -> tuple[int, float]:
        nonlocal clf_calls
        clf_calls += 1
        return (180, 0.94)

    def fake_text_reader(_crop: np.ndarray) -> list[tuple[str, float]]:
        nonlocal fallback_calls
        fallback_calls += 1
        return [("GAIOLA", 0.95)]

    res_auto = proc.process(
        encoded_180,
        orientation_classifier=fake_classifier,
        orientation_text_reader=fake_text_reader,
        encode_crops_b64=False,
    )
    assert res_auto.rotation_applied == 180
    assert clf_calls == 1
    assert fallback_calls == 0
    assert not any(
        a.rule_id in {"orientation_low_confidence", "orientation_classifier_fallback"}
        for a in res_auto.alerts
    )

    # force_rotate_deg != 0 tem precedência sobre auto-orientação
    clf_calls = 0
    res_manual = proc.process(
        encoded_180,
        force_rotate_deg=90,
        orientation_classifier=fake_classifier,
        encode_crops_b64=False,
    )
    assert res_manual.rotation_applied == 90
    assert clf_calls == 0

    # auto_orientation_enabled=False desativa o classificador via perfil (INV-04)
    disabled_profile = _load_default_profile()
    disabled_profile["layout"]["vision"]["auto_orientation_enabled"] = False
    proc_disabled = VisionGridProcessor(disabled_profile)
    clf_calls = 0
    res_disabled = proc_disabled.process(
        encoded_180,
        orientation_classifier=fake_classifier,
        encode_crops_b64=False,
    )
    assert res_disabled.rotation_applied == 0
    assert clf_calls == 0


def test_auto_orientation_fallback_scans_4_rotations_schema_driven_and_emits_alerts_t2_4() -> None:
    """T2.4 / INV-03 / INV-04 / INV-10: fallback 0/90/180/270 usa âncora do perfil (PARCELA) e emite alertas."""
    profile = _make_custom_domain_profile()
    proc = VisionGridProcessor(profile)

    # Desenha grade com marcador assimétrico no quadrante superior esquerdo (x < 180, y < 180)
    img_upright = _make_synthetic_grid_image(
        [80, 260, 440],
        [90, 170, 250, 330],
        width=520,
        height=420,
        filled_cells=[(0, 0), (1, 0)],
    )
    # Marca escura exclusiva no canto superior esquerdo (identifica orientação correta no reader mock)
    cv2.rectangle(img_upright, (10, 10), (55, 55), (0, 0, 0), -1)
    img_180 = cv2.rotate(img_upright, cv2.ROTATE_180)
    encoded_180 = _encode_image(img_180, ".png")

    def marker_aware_reader(crop: np.ndarray) -> list[tuple[str, float]]:
        # Só reconhece a âncora "PARCELA" quando o marcador escuro está no canto superior esquerdo do crop
        if crop.shape[0] >= 55 and crop.shape[1] >= 55 and float(np.mean(crop[10:55, 10:55])) < 40.0:
            return [("PARCELA", 0.96), ("PESO", 0.93)]
        return []

    # 1. Classificador com baixa confiança -> fallback encontra "PARCELA" em 180°
    res_low = proc.process(
        encoded_180,
        orientation_classifier=lambda _img: (0, 0.25),
        orientation_text_reader=marker_aware_reader,
        encode_crops_b64=False,
    )
    assert res_low.rotation_applied == 180

    # 2. Classificador lança exceção -> fallback resolve 180° + emite alerta orientation_classifier_fallback
    def broken_classifier(_img: np.ndarray) -> tuple[int, float]:
        raise RuntimeError("Falha simulada no modelo ONNX")

    res_err = proc.process(
        encoded_180,
        orientation_classifier=broken_classifier,
        orientation_text_reader=marker_aware_reader,
        encode_crops_b64=False,
    )
    assert res_err.rotation_applied == 180
    fb_alerts = [a for a in res_err.alerts if a.rule_id == "orientation_classifier_fallback"]
    assert len(fb_alerts) == 1
    assert fb_alerts[0].source == "vision"
    assert fb_alerts[0].severity == "warning"

    # 3. Baixa confiança + fallback sem match -> preserva sugestão (0°) e emite orientation_low_confidence
    res_ambig = proc.process(
        encoded_180,
        orientation_classifier=lambda _img: (0, 0.30),
        orientation_text_reader=lambda _crop: [],
        encode_crops_b64=False,
    )
    assert res_ambig.rotation_applied == 0
    low_alerts = [a for a in res_ambig.alerts if a.rule_id == "orientation_low_confidence"]
    assert len(low_alerts) == 1
    assert low_alerts[0].source == "vision"
    assert low_alerts[0].severity == "warning"


def test_auto_orientation_real_sheet_rotated_180_and_all_4_angles_t2_4() -> None:
    """T2.4: ficha real girada a 180°/90°/270° é corrigida via ONNX real e também via fallback OCR local."""
    from app.pipeline.doc_orientation_onnx import DocOrientationClassifier
    from app.pipeline.ocr_onnx import get_ocr_engine

    model_file = BACKEND_DIR / "models" / "PP-LCNet_x1_0_doc_ori.onnx"
    if not model_file.is_file() or not OUTRA_FICHA_PATH.is_file():
        pytest.skip("Modelo PP-LCNet_x1_0_doc_ori.onnx ou Outra_ficha_de_controle_semanal.jpeg ausente.")

    clf = DocOrientationClassifier(models_dir=BACKEND_DIR / "models")
    proc = VisionGridProcessor(_load_default_profile())

    img0 = cv2.imread(str(OUTRA_FICHA_PATH))
    assert img0 is not None

    for rot_flag, expected_applied in (
        (cv2.ROTATE_180, 180),
        (cv2.ROTATE_90_CLOCKWISE, 270),
        (cv2.ROTATE_90_COUNTERCLOCKWISE, 90),
    ):
        rotated = cv2.rotate(img0, rot_flag)
        res = proc.process(
            _encode_image(rotated, ".jpg"),
            orientation_classifier=clf,
            encode_crops_b64=False,
        )
        assert res.rotation_applied == expected_applied
        assert res.image_height > res.image_width
        assert len(res.tables) == 3

    # Fallback real com OCR local (use_cls=False para não mascarar rotação 180°) quando o classificador retorna baixa confiança
    ocr = get_ocr_engine(models_dir=BACKEND_DIR / "models")
    rotated_180_bytes = _encode_image(cv2.rotate(img0, cv2.ROTATE_180), ".jpg")
    res_fb = proc.process(
        rotated_180_bytes,
        orientation_classifier=lambda _img: (0, 0.20),
        orientation_text_reader=lambda crop: ocr.read_lines(crop, use_cls=False),
        encode_crops_b64=False,
    )
    assert res_fb.rotation_applied == 180
    assert res_fb.image_height > res_fb.image_width
    assert len(res_fb.tables) == 3


def test_auto_orientation_plus_ocr_memory_budget_under_512mb_t2_4() -> None:
    """INV-08: DocOrientationClassifier + OcrOnnxEngine + VisionGridProcessor juntos ficam < 512 MB RAM."""
    model_file = BACKEND_DIR / "models" / "PP-LCNet_x1_0_doc_ori.onnx"
    if not model_file.is_file() or not OUTRA_FICHA_PATH.is_file():
        pytest.skip("Modelo PP-LCNet_x1_0_doc_ori.onnx ou Outra_ficha_de_controle_semanal.jpeg ausente.")

    worker_code = """
import json, resource, sys
from pathlib import Path
import cv2
sys.path.insert(0, str(Path('backend').resolve()))
from app.pipeline.doc_orientation_onnx import get_doc_orientation_classifier
from app.pipeline.ocr_onnx import get_ocr_engine
from app.pipeline.vision_grid import VisionGridProcessor

profile = json.loads(Path('backend/profiles/zootecnia_controle_semanal.json').read_text(encoding='utf-8'))
img0 = cv2.imread('backend/docs/image/Outra_ficha_de_controle_semanal.jpeg')
ok, buf = cv2.imencode('.jpg', cv2.rotate(img0, cv2.ROTATE_180))
assert ok
clf = get_doc_orientation_classifier(models_dir=Path('backend/models'))
ocr = get_ocr_engine(models_dir=Path('backend/models'))
proc = VisionGridProcessor(profile)
res = proc.process(
    buf.tobytes(),
    orientation_classifier=clf,
    orientation_text_reader=ocr.read_lines,
    encode_crops_b64=False,
)
rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
print(json.dumps({'rotation_applied': res.rotation_applied, 'tables': len(res.tables), 'rss_mb': round(rss_mb, 2)}))
"""
    launcher = (
        "import os, subprocess, sys; "
        "env = dict(os.environ, OMP_NUM_THREADS='1', MOCK_EXTERNAL_APIS='true'); "
        "p = subprocess.run([sys.executable, '-c', sys.argv[1]], env=env, capture_output=True, text=True, check=True); "
        "print(p.stdout.strip())"
    )
    proc_run = subprocess.run(
        [sys.executable, "-c", launcher, worker_code],
        cwd=str(BACKEND_DIR.parent),
        capture_output=True,
        text=True,
        check=True,
        timeout=90,
    )
    payload = json.loads(proc_run.stdout.strip().splitlines()[-1])
    assert payload["rotation_applied"] == 180
    assert payload["tables"] == 3
    assert payload["rss_mb"] < 512.0, f"Pico de RAM excedeu 512 MB: {payload['rss_mb']} MB"







