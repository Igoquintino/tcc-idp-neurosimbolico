import copy
from typing import Optional

import pytest

from app.pipeline.csv_exporter import export_value
from app.schemas import Alert, CellResult, ExtractorName


def _make_cell(
    *,
    raw_value: Optional[str] = "raw-orig",
    parsed_value: Optional[int | float | str] = None,
    human_value: Optional[int | float | str] = None,
    extractor_used: ExtractorName = "ppocr_onnx",
) -> CellResult:
    return CellResult(
        cell_id="b1-r1-OVOS_INT",
        column="OVOS_INT",
        raw_value=raw_value,
        parsed_value=parsed_value,
        human_value=human_value,
        extractor_used=extractor_used,
        confidence=0.95,
        needs_review=False,
        alerts=[
            Alert(
                rule_id="test_rule",
                severity="warning",
                source="rule",
                message="alerta sintético",
            )
        ],
        crop_coordinates=(10, 20, 50, 60),
    )


@pytest.mark.parametrize(
    ("raw_value", "parsed_value", "human_value", "extractor_used", "expected"),
    [
        ("7", 7, 8, "vlm_tally", "8"),
        ("7", 7, 0, "vlm_tally", "0"),
        ("7", 7, 0.0, "ppocr_onnx", "0.0"),
        ("abc", "abc", "", "ppocr_onnx", ""),
        ("7", 7, None, "vlm_tally", "7"),
        ("0", 0, None, "empty_default", "0"),
        ("1.5", 1.5, None, "ppocr_onnx", "1.5"),
        ("0", 0.0, None, "ppocr_onnx", "0.0"),
        (None, None, None, "empty_default", ""),
        ("nao_parseado", None, None, "ppocr_onnx", ""),
        ("raw_nao_exportado", None, "corrigido", "ppocr_onnx", "corrigido"),
    ],
)
def test_export_value_precedence(
    raw_value: Optional[str],
    parsed_value: Optional[int | float | str],
    human_value: Optional[int | float | str],
    extractor_used: ExtractorName,
    expected: str,
) -> None:
    cell = _make_cell(
        raw_value=raw_value,
        parsed_value=parsed_value,
        human_value=human_value,
        extractor_used=extractor_used,
    )

    assert export_value(cell) == expected


@pytest.mark.parametrize(
    ("raw_value", "parsed_value", "human_value", "extractor_used"),
    [
        (None, None, None, "empty_default"),
        ("12", 12, None, "ppocr_onnx"),
        ("12", 12, 14, "vlm_tally"),
        ("23g", 23, 0, "ppocr_onnx"),
        ("ilegivel", None, None, "vlm_tally"),
    ],
)
def test_export_value_preserves_raw_value_and_cell_state(
    raw_value: Optional[str],
    parsed_value: Optional[int | float | str],
    human_value: Optional[int | float | str],
    extractor_used: ExtractorName,
) -> None:
    """Propriedade INV-01: export_value nunca altera raw_value nem muta CellResult."""
    cell = _make_cell(
        raw_value=raw_value,
        parsed_value=parsed_value,
        human_value=human_value,
        extractor_used=extractor_used,
    )
    before = copy.deepcopy(cell.model_dump())

    _ = export_value(cell)

    after = cell.model_dump()
    assert after == before
    assert cell.raw_value == before["raw_value"]
