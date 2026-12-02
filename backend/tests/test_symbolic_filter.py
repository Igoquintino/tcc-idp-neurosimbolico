import ast
import copy
import re
from pathlib import Path

import pytest
from app.pipeline.extractors import (
    ExtractionResult,
    ExtractionStats,
    PeripheralTextExtraction,
)
from app.pipeline.rule_engine import RuleSyntaxError
from app.pipeline.symbolic_filter import (
    SymbolicFilter,
    SymbolicFilterResult,
    apply_symbolic_filter,
    extract_block_metadata,
    extract_footer_notes,
    parse_cell_value,
    resolve_column_alias,
    strip_numeric_unit,
    validate_cell_range,
)
from app.schemas import (
    Alert,
    BlockResult,
    CellResult,
    DocumentResponse,
    ProcessingStats,
    Provenance,
    RowResult,
)
from app.services.profile_loader import load_profile

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROFILES_DIR = BACKEND_DIR / "profiles"


def _make_cell(
    cell_id: str,
    column: str,
    *,
    raw_value: str | None = None,
    parsed_value: float | str | None = None,
    extractor_used: str = "ppocr_onnx",
    confidence: float = 0.95,
    needs_review: bool = False,
    subgroups_detected: int | None = None,
    alerts: list[Alert] | None = None,
) -> CellResult:
    return CellResult(
        cell_id=cell_id,
        column=column,
        raw_value=raw_value,
        parsed_value=parsed_value,
        extractor_used=extractor_used,
        confidence=confidence,
        extractor_confidence=confidence,
        needs_review=needs_review,
        reviewed=False,
        subgroups_detected=subgroups_detected,
        alerts=alerts or [],
        crop_coordinates=(10, 10, 80, 40),
    )


def _make_neutral_profile() -> dict:
    return {
        "profile_id": "ensaio_quimico_v1",
        "schema_version": "1.0",
        "domain": "Laboratório - Química",
        "document_title": "Planilha de ensaio",
        "layout": {
            "multi_block": True,
            "row_mode": "dynamic",
            "expected_rows_per_block": None,
            "block_anchor_header": "AMOSTRA_ID",
            "footer_anchors": ["NOTAS"],
            "peripheral_metadata": [
                {
                    "field": "data_ensaio",
                    "search_zones": ["top_header", "left_margin_vertical"],
                    "regex": r"^\d{2}/\d{2}/\d{4}$",
                    "propagate_to_rows": True,
                },
                {
                    "field": "lote",
                    "search_zones": ["document_title_area"],
                    "regex": r"^LOTE-\d+$",
                    "propagate_to_rows": True,
                },
            ],
        },
        "columns": [
            {
                "canonical_name": "AMOSTRA_ID",
                "aliases": ["AMOSTRA", "ID"],
                "data_type": "integer",
                "extractor": "ppocr_onnx",
                "required": True,
                "regex": r"^\d{1,3}$",
            },
            {
                "canonical_name": "PESO_LIQ",
                "aliases": ["PESO"],
                "data_type": "decimal",
                "extractor": "ppocr_onnx",
                "required": True,
                "range": {"min": 0.1, "max": 100.0},
            },
            {
                "canonical_name": "CONTAGEM_TALLY",
                "aliases": ["CONTAGEM"],
                "data_type": "tally_square_sum",
                "extractor": "vlm_tally",
                "empty_default": 0,
                "tally_rules": {"flag_if_subgroups_gte": 3},
            },
        ],
        "validation_rules": [
            {
                "rule_id": "peso_elevado",
                "expression": "PESO_LIQ > 50",
                "severity": "warning",
                "auto_correct": False,
                "message": "Peso acima de 50 unidades.",
            }
        ],
        "confidence_threshold": 0.85,
        "export_mode": "tabular_tidy",
    }


@pytest.mark.parametrize(
    ("raw_text", "expected_num", "expected_unit"),
    [
        ("23g", "23", "g"),
        (" 23 G ", "23", "G"),
        ("1,346 Kg", "1,346", "Kg"),
        ("500ml", "500", "ml"),
        ("15 mg", "15", "mg"),
        ("12 und", "12", "und"),
        ("8 UN", "8", "UN"),
        ("100%", "100", "%"),
        ("2.5m", "2.5", "m"),
        ("42", "42", None),
        ("6a", "6a", None),
        ("", "", None),
    ],
)
def test_strip_numeric_unit_detects_suffix_without_scaling_t4_2(
    raw_text: str, expected_num: str, expected_unit: str | None
) -> None:
    """T4.2 / INV-02: detecta unidade sem converter escala."""
    num, unit = strip_numeric_unit(raw_text)
    assert num == expected_num
    assert unit == expected_unit


def test_parse_cell_value_types_units_and_regex_preserve_raw_t4_2() -> None:
    """T4.2: regex por data_type/coluna e sanitizador de unidades atuam só em parsed_value."""
    # Integer com unidade 'g'
    c_int_unit = _make_cell("b1-r1-COL_INT", "COL_INT", raw_value="23g", parsed_value="23g")
    parsed, alerts = parse_cell_value(c_int_unit, {"canonical_name": "COL_INT", "data_type": "integer"})
    assert parsed == 23
    assert c_int_unit.raw_value == "23g"
    assert [(a.rule_id, a.severity, a.source) for a in alerts] == [("unit_detected", "warning", "regex")]

    # Decimal pt-BR com unidade 'Kg' — NÃO multiplica por 1000 (INV-02)
    c_dec_unit = _make_cell("b1-r1-PESO", "PESO", raw_value="1,346 Kg", parsed_value="1,346 Kg")
    parsed, alerts = parse_cell_value(c_dec_unit, {"canonical_name": "PESO", "data_type": "decimal"})
    assert parsed == pytest.approx(1.346)
    assert c_dec_unit.raw_value == "1,346 Kg"
    assert [(a.rule_id, a.severity, a.source) for a in alerts] == [("unit_detected", "warning", "regex")]

    # Decimal com separador de milhar e vírgula
    c_dec_pt = _make_cell("b1-r2-PESO", "PESO", raw_value="1.234,50", parsed_value="1.234,50")
    parsed, alerts = parse_cell_value(c_dec_pt, {"canonical_name": "PESO", "data_type": "decimal"})
    assert parsed == pytest.approx(1234.5)
    assert alerts == []

    # Datas válidas e inválidas
    c_date_ok = _make_cell("b1-r1-DATA", "DATA", raw_value="15/11/26", parsed_value="15/11/26")
    parsed, alerts = parse_cell_value(c_date_ok, {"canonical_name": "DATA", "data_type": "date"})
    assert parsed == "15/11/26"
    assert alerts == []

    for bad_date in ("32/13/26", "29/02/25", "15-11-26"):
        c_date_bad = _make_cell("b1-r2-DATA", "DATA", raw_value=bad_date, parsed_value=bad_date)
        parsed, alerts = parse_cell_value(c_date_bad, {"canonical_name": "DATA", "data_type": "date"})
        assert parsed is None
        assert [(a.rule_id, a.severity, a.source) for a in alerts] == [("invalid_data_type", "warning", "regex")]
        assert c_date_bad.raw_value == bad_date

    # Regex mismatch mantendo parsed_value inteiro e raw_value intacto (INV-01/02)
    c_regex_fail = _make_cell("b1-r1-ID", "ID", raw_value="1234", parsed_value="1234")
    parsed, alerts = parse_cell_value(
        c_regex_fail,
        {"canonical_name": "ID", "data_type": "integer", "regex": r"^\d{1,3}$"},
    )
    assert parsed == 1234
    assert c_regex_fail.raw_value == "1234"
    assert [(a.rule_id, a.severity, a.source) for a in alerts] == [("regex_mismatch", "warning", "regex")]

    # Tipo inteiro inválido ("6a")
    c_bad_int = _make_cell("b1-r2-ID", "ID", raw_value="6a", parsed_value="6a")
    parsed, alerts = parse_cell_value(
        c_bad_int,
        {"canonical_name": "ID", "data_type": "integer", "regex": r"^\d{1,3}$"},
    )
    assert parsed is None
    assert c_bad_int.raw_value == "6a"
    assert [(a.rule_id, a.severity, a.source) for a in alerts] == [("invalid_data_type", "warning", "regex")]

    # empty_default preservado
    c_empty = _make_cell(
        "b1-r1-Z",
        "Z",
        raw_value=None,
        parsed_value=0,
        extractor_used="empty_default",
        confidence=1.0,
    )
    parsed, alerts = parse_cell_value(c_empty, {"canonical_name": "Z", "data_type": "integer"})
    assert parsed == 0
    assert alerts == []

    # vlm_tally com parsed_value em string e regex opcional
    c_vlm = _make_cell(
        "b1-r1-TALLY",
        "TALLY",
        raw_value='{"total": 7, "subgroups": [4, 3]}',
        parsed_value="7",
        extractor_used="vlm_tally",
        subgroups_detected=2,
    )
    parsed, alerts = parse_cell_value(
        c_vlm,
        {"canonical_name": "TALLY", "data_type": "tally_square_sum", "regex": r"^[0-5]$"},
    )
    assert parsed == 7
    assert [(a.rule_id, a.severity, a.source) for a in alerts] == [("regex_mismatch", "warning", "regex")]


def test_raw_value_immutability_property_inv01_t4_2() -> None:
    """INV-01 / T4.2: raw_value é idêntico antes e depois do filtro simbólico em todas as células."""
    profile = _make_neutral_profile()
    extraction = ExtractionResult(
        blocks=[
            BlockResult(
                block_index=1,
                bbox=(0, 0, 400, 300),
                rows=[
                    RowResult(
                        row_index=1,
                        cells={
                            "AMOSTRA_ID": _make_cell("b1-r1-AMOSTRA_ID", "AMOSTRA_ID", raw_value=" 12 ", parsed_value=" 12 "),
                            "PESO_LIQ": _make_cell("b1-r1-PESO_LIQ", "PESO_LIQ", raw_value="1,346 Kg", parsed_value="1,346 Kg"),
                            "CONTAGEM_TALLY": _make_cell(
                                "b1-r1-CONTAGEM_TALLY",
                                "CONTAGEM_TALLY",
                                raw_value="0",
                                parsed_value=0,
                                extractor_used="empty_default",
                                confidence=1.0,
                            ),
                        },
                    ),
                    RowResult(
                        row_index=2,
                        cells={
                            "AMOSTRA_ID": _make_cell("b1-r2-AMOSTRA_ID", "AMOSTRA_ID", raw_value="9999", parsed_value="9999"),
                            "PESO_LIQ": _make_cell("b1-r2-PESO_LIQ", "PESO_LIQ", raw_value="65g", parsed_value="65g"),
                            "CONTAGEM_TALLY": _make_cell(
                                "b1-r2-CONTAGEM_TALLY",
                                "CONTAGEM_TALLY",
                                raw_value='{"total": 9, "subgroups": [4, 4, 1]}',
                                parsed_value=9,
                                extractor_used="vlm_tally",
                                subgroups_detected=3,
                            ),
                        },
                    ),
                ],
            )
        ],
        title_extraction=PeripheralTextExtraction(
            zone_name="document_title_area",
            bbox=(0, 0, 200, 30),
            raw_text="Planilha - LOTE-42",
            confidence=0.96,
        ),
        block_peripherals={
            1: [
                PeripheralTextExtraction(
                    zone_name="top_header",
                    bbox=(0, 30, 200, 60),
                    raw_text="Data: 02/12/2026",
                    confidence=0.93,
                )
            ]
        },
        stats=ExtractionStats(total_cells=6, empty_cells=1, ocr_cells=4, vlm_cells=1, vlm_calls=1, flagged_cells=0),
    )

    input_snapshot = copy.deepcopy(extraction.model_dump())
    expected_raws = {
        cell.cell_id: cell.raw_value
        for block in extraction.blocks
        for row in block.rows
        for cell in row.cells.values()
    }

    filtered = apply_symbolic_filter(extraction, profile)
    assert isinstance(filtered, SymbolicFilterResult)
    # Input original permanece intacto
    assert extraction.model_dump() == input_snapshot

    observed_raws = {
        cell.cell_id: cell.raw_value
        for block in filtered.blocks
        for row in block.rows
        for cell in row.cells.values()
    }
    assert observed_raws == expected_raws
    assert filtered.blocks[0].rows[0].cells["PESO_LIQ"].parsed_value == pytest.approx(1.346)
    assert filtered.blocks[0].metadata_cells["data_ensaio"].raw_value == "Data: 02/12/2026"
    assert filtered.blocks[0].metadata_cells["data_ensaio"].parsed_value == "02/12/2026"
    assert filtered.blocks[0].metadata["lote"] == "LOTE-42"
    assert filtered.blocks[0].metadata_cells["lote"].raw_value == "Planilha - LOTE-42"
    assert filtered.blocks[0].metadata_cells["lote"].parsed_value == "LOTE-42"
    assert filtered.blocks[0].metadata_cells["lote"].needs_review is False


def test_log16_row_rules_range_and_subgroups_on_profile_01_t4_4() -> None:
    """T4.4 / INV-02, INV-03, INV-10: casos do Log #16 geram warning sem bloqueio nem auto-correção."""
    profile = load_profile("zootecnia_controle_semanal_v1", profiles_dir=PROFILES_DIR)

    extraction = ExtractionResult(
        blocks=[
            BlockResult(
                block_index=1,
                bbox=(0, 0, 600, 800),
                rows=[
                    # Linha 1 (Log #16 completo): 7 + 2 > 6 e OVOS_INT_subgroups=3 >= 3
                    RowResult(
                        row_index=1,
                        cells={
                            "GAIOLA": _make_cell("b1-r1-GAIOLA", "GAIOLA", raw_value="2", parsed_value="2", confidence=0.98),
                            "N_AVES": _make_cell("b1-r1-N_AVES", "N_AVES", raw_value="6", parsed_value="6", confidence=0.96),
                            "OVOS_INT": _make_cell(
                                "b1-r1-OVOS_INT",
                                "OVOS_INT",
                                raw_value="7",
                                parsed_value=7,
                                extractor_used="vlm_tally",
                                confidence=0.92,
                                subgroups_detected=3,
                            ),
                            "OVOS_QUEB": _make_cell(
                                "b1-r1-OVOS_QUEB",
                                "OVOS_QUEB",
                                raw_value="2",
                                parsed_value=2,
                                extractor_used="vlm_tally",
                                confidence=0.95,
                                subgroups_detected=1,
                            ),
                            "AVES_MORTAS": _make_cell(
                                "b1-r1-AVES_MORTAS",
                                "AVES_MORTAS",
                                raw_value=None,
                                parsed_value=0,
                                extractor_used="empty_default",
                                confidence=1.0,
                            ),
                        },
                    ),
                    # Linha 2: acumulo dispara mesmo com OVOS_QUEB empty_default=0 -> OVOS_QUEB needs_review=True
                    RowResult(
                        row_index=2,
                        cells={
                            "GAIOLA": _make_cell("b1-r2-GAIOLA", "GAIOLA", raw_value="1", parsed_value="1", confidence=0.98),
                            "N_AVES": _make_cell("b1-r2-N_AVES", "N_AVES", raw_value="6", parsed_value="6", confidence=0.96),
                            "OVOS_INT": _make_cell(
                                "b1-r2-OVOS_INT",
                                "OVOS_INT",
                                raw_value="7",
                                parsed_value=7,
                                extractor_used="vlm_tally",
                                confidence=0.94,
                                subgroups_detected=2,
                            ),
                            "OVOS_QUEB": _make_cell(
                                "b1-r2-OVOS_QUEB",
                                "OVOS_QUEB",
                                raw_value=None,
                                parsed_value=0,
                                extractor_used="empty_default",
                                confidence=1.0,
                            ),
                            "AVES_MORTAS": _make_cell(
                                "b1-r2-AVES_MORTAS",
                                "AVES_MORTAS",
                                raw_value=None,
                                parsed_value=0,
                                extractor_used="empty_default",
                                confidence=1.0,
                            ),
                        },
                    ),
                    # Linha 3: normal (5 + 0 <= 6, 2 subgrupos) -> 0 alertas, tudo needs_review=False
                    RowResult(
                        row_index=3,
                        cells={
                            "GAIOLA": _make_cell("b1-r3-GAIOLA", "GAIOLA", raw_value="3", parsed_value="3", confidence=0.98),
                            "N_AVES": _make_cell("b1-r3-N_AVES", "N_AVES", raw_value="6", parsed_value="6", confidence=0.96),
                            "OVOS_INT": _make_cell(
                                "b1-r3-OVOS_INT",
                                "OVOS_INT",
                                raw_value="5",
                                parsed_value=5,
                                extractor_used="vlm_tally",
                                confidence=0.94,
                                subgroups_detected=2,
                            ),
                            "OVOS_QUEB": _make_cell(
                                "b1-r3-OVOS_QUEB",
                                "OVOS_QUEB",
                                raw_value=None,
                                parsed_value=0,
                                extractor_used="empty_default",
                                confidence=1.0,
                            ),
                            "AVES_MORTAS": _make_cell(
                                "b1-r3-AVES_MORTAS",
                                "AVES_MORTAS",
                                raw_value=None,
                                parsed_value=0,
                                extractor_used="empty_default",
                                confidence=1.0,
                            ),
                        },
                    ),
                    # Linha 4: range acima do máximo (N_AVES=25 > 20) sem clamp
                    RowResult(
                        row_index=4,
                        cells={
                            "GAIOLA": _make_cell("b1-r4-GAIOLA", "GAIOLA", raw_value="4", parsed_value="4", confidence=0.98),
                            "N_AVES": _make_cell("b1-r4-N_AVES", "N_AVES", raw_value="25", parsed_value="25", confidence=0.96),
                            "OVOS_INT": _make_cell(
                                "b1-r4-OVOS_INT",
                                "OVOS_INT",
                                raw_value="4",
                                parsed_value=4,
                                extractor_used="vlm_tally",
                                confidence=0.94,
                                subgroups_detected=1,
                            ),
                            "OVOS_QUEB": _make_cell(
                                "b1-r4-OVOS_QUEB",
                                "OVOS_QUEB",
                                raw_value=None,
                                parsed_value=0,
                                extractor_used="empty_default",
                                confidence=1.0,
                            ),
                            "AVES_MORTAS": _make_cell(
                                "b1-r4-AVES_MORTAS",
                                "AVES_MORTAS",
                                raw_value=None,
                                parsed_value=0,
                                extractor_used="empty_default",
                                confidence=1.0,
                            ),
                        },
                    ),
                    # Linha 5: N_AVES ilegível ("?") -> invalid_data_type + rule_not_evaluable
                    RowResult(
                        row_index=5,
                        cells={
                            "GAIOLA": _make_cell("b1-r5-GAIOLA", "GAIOLA", raw_value="5", parsed_value="5", confidence=0.98),
                            "N_AVES": _make_cell("b1-r5-N_AVES", "N_AVES", raw_value="?", parsed_value="?", confidence=0.45),
                            "OVOS_INT": _make_cell(
                                "b1-r5-OVOS_INT",
                                "OVOS_INT",
                                raw_value="4",
                                parsed_value=4,
                                extractor_used="vlm_tally",
                                confidence=0.94,
                                subgroups_detected=1,
                            ),
                            "OVOS_QUEB": _make_cell(
                                "b1-r5-OVOS_QUEB",
                                "OVOS_QUEB",
                                raw_value=None,
                                parsed_value=0,
                                extractor_used="empty_default",
                                confidence=1.0,
                            ),
                            "AVES_MORTAS": _make_cell(
                                "b1-r5-AVES_MORTAS",
                                "AVES_MORTAS",
                                raw_value=None,
                                parsed_value=0,
                                extractor_used="empty_default",
                                confidence=1.0,
                            ),
                        },
                    ),
                ],
            )
        ],
        title_extraction=PeripheralTextExtraction(
            zone_name="document_title_area",
            bbox=(0, 0, 200, 30),
            raw_text="Grupo 2",
            confidence=0.95,
        ),
        block_peripherals={
            1: [
                PeripheralTextExtraction(
                    zone_name="top_header",
                    bbox=(0, 30, 200, 60),
                    raw_text="14/11/26",
                    confidence=0.96,
                )
            ]
        },
        stats=ExtractionStats(total_cells=25, empty_cells=8, ocr_cells=11, vlm_cells=6, vlm_calls=1, flagged_cells=1),
    )

    result = apply_symbolic_filter(extraction, profile)
    rows = result.blocks[0].rows

    # Linha 1: 2 regras disparadas como warning, nenhum valor alterado
    r1 = rows[0]
    assert {a.rule_id for a in r1.alerts} == {"acumulo_coleta_ovos", "multiplos_subgrupos_risco"}
    assert all(a.severity == "warning" and a.source == "rule" for a in r1.alerts)
    assert r1.cells["OVOS_INT"].parsed_value == 7
    assert any(a.rule_id == "subgroups_threshold_exceeded" and a.source == "rule" for a in r1.cells["OVOS_INT"].alerts)
    assert r1.cells["OVOS_INT"].needs_review is True
    assert r1.cells["OVOS_QUEB"].needs_review is True
    assert r1.cells["N_AVES"].needs_review is True
    assert r1.cells["GAIOLA"].needs_review is False
    assert r1.cells["AVES_MORTAS"].needs_review is False

    # Linha 2: empty_default OVOS_QUEB vira needs_review=True porque acumulo_coleta_ovos disparou
    r2 = rows[1]
    assert [a.rule_id for a in r2.alerts] == ["acumulo_coleta_ovos"]
    assert r2.cells["OVOS_QUEB"].extractor_used == "empty_default"
    assert r2.cells["OVOS_QUEB"].needs_review is True
    assert r2.cells["GAIOLA"].needs_review is False

    # Linha 3: tudo dentro do esperado
    r3 = rows[2]
    assert r3.alerts == []
    assert all(not c.needs_review for c in r3.cells.values())

    # Linha 4: range > max sem clamp
    r4 = rows[3]
    assert r4.cells["N_AVES"].parsed_value == 25
    assert r4.cells["N_AVES"].raw_value == "25"
    assert [(a.rule_id, a.severity, a.source) for a in r4.cells["N_AVES"].alerts] == [
        ("range_above_max", "warning", "rule")
    ]
    assert r4.cells["N_AVES"].needs_review is True

    # Linha 5: N_AVES ilegível -> rule_not_evaluable
    r5 = rows[4]
    assert r5.cells["N_AVES"].parsed_value is None
    assert r5.cells["N_AVES"].raw_value == "?"
    assert any(a.rule_id == "invalid_data_type" and a.source == "regex" for a in r5.cells["N_AVES"].alerts)
    assert any(a.rule_id == "rule_not_evaluable" and a.source == "rule" for a in r5.alerts)
    assert r5.cells["N_AVES"].needs_review is True


def test_validate_cell_range_below_and_above_t4_4() -> None:
    """T4.4: range_below_min e range_above_max sempre warning + source='rule'."""
    spec = {"range": {"min": 0, "max": 20}}
    below = validate_cell_range(-1, spec, cell_id="b1-r1-N_AVES")
    above = validate_cell_range(21, spec, cell_id="b1-r2-N_AVES")
    inside = validate_cell_range(20, spec, cell_id="b1-r3-N_AVES")
    assert [(a.rule_id, a.severity, a.source) for a in below] == [("range_below_min", "warning", "rule")]
    assert [(a.rule_id, a.severity, a.source) for a in above] == [("range_above_max", "warning", "rule")]
    assert inside == []


def test_symbolic_filter_rejects_auto_correct_and_malicious_rules_inv02_inv06() -> None:
    """INV-02 e INV-06: rejeita auto_correct!=false e AST fora da whitelist na construção."""
    bad_auto = _make_neutral_profile()
    bad_auto["validation_rules"][0]["auto_correct"] = True
    with pytest.raises(ValueError, match="INV-02"):
        SymbolicFilter(bad_auto)

    bad_ast = _make_neutral_profile()
    bad_ast["validation_rules"][0]["expression"] = "__import__('os').system('id')"
    with pytest.raises(RuleSyntaxError):
        SymbolicFilter(bad_ast)

    bad_col = _make_neutral_profile()
    bad_col["validation_rules"][0]["expression"] = "COLUNA_INEXISTENTE > 1"
    with pytest.raises(RuleSyntaxError):
        SymbolicFilter(bad_col)


def test_block_metadata_propagation_and_alerts_t4_5() -> None:
    """T4.5 / INV-03, INV-04, INV-05, INV-10: metadados locais por bloco e alertas de ausência/regex."""
    profile = load_profile("zootecnia_controle_semanal_v1", profiles_dir=PROFILES_DIR)
    meta_specs = profile["layout"]["peripheral_metadata"]

    title_ok = PeripheralTextExtraction(
        zone_name="document_title_area",
        bbox=(10, 5, 300, 35),
        raw_text="Ficha de controle semanal - Grupo 2",
        confidence=0.95,
    )

    b1 = BlockResult(block_index=1, bbox=(10, 40, 500, 300), rows=[])
    m1, mc1, a1 = extract_block_metadata(
        b1,
        meta_specs=meta_specs,
        block_peripherals=[
            PeripheralTextExtraction(
                zone_name="top_header",
                bbox=(10, 40, 200, 70),
                raw_text="Data: 14/11/26",
                confidence=0.94,
            )
        ],
        title_extraction=title_ok,
        confidence_threshold=0.85,
    )
    assert m1 == {"data_coleta": "14/11/26", "grupo": "2"}
    assert a1 == []
    assert mc1["data_coleta"].raw_value == "Data: 14/11/26"
    assert mc1["data_coleta"].parsed_value == "14/11/26"
    assert mc1["data_coleta"].needs_review is False
    assert mc1["grupo"].raw_value == "Ficha de controle semanal - Grupo 2"
    assert mc1["grupo"].parsed_value == "2"
    assert mc1["grupo"].needs_review is False

    # Bloco 2: candidato válido na margem ganha de top_header com ruído
    b2 = BlockResult(block_index=2, bbox=(10, 310, 500, 600), rows=[])
    m2, mc2, a2 = extract_block_metadata(
        b2,
        meta_specs=meta_specs,
        block_peripherals=[
            PeripheralTextExtraction(
                zone_name="top_header",
                bbox=(10, 310, 200, 340),
                raw_text="ruido",
                confidence=0.99,
            ),
            PeripheralTextExtraction(
                zone_name="left_margin_vertical",
                bbox=(2, 340, 30, 500),
                raw_text="15/11/26",
                confidence=0.91,
            ),
        ],
        title_extraction=title_ok,
        confidence_threshold=0.85,
    )
    assert m2["data_coleta"] == "15/11/26"
    assert mc2["data_coleta"].needs_review is False
    assert a2 == []

    # Bloco 3: sem data -> missing_block_metadata (INV-03/10)
    b3 = BlockResult(block_index=3, bbox=(10, 610, 500, 900), rows=[])
    m3, mc3, a3 = extract_block_metadata(
        b3,
        meta_specs=meta_specs,
        block_peripherals=[
            PeripheralTextExtraction(
                zone_name="left_margin_vertical",
                bbox=(2, 620, 30, 800),
                raw_text="   ",
                confidence=0.0,
            )
        ],
        title_extraction=title_ok,
        confidence_threshold=0.85,
    )
    assert "data_coleta" not in m3
    assert mc3["data_coleta"].raw_value is None
    assert mc3["data_coleta"].parsed_value is None
    assert mc3["data_coleta"].confidence == 0.0
    assert mc3["data_coleta"].needs_review is True
    assert [(a.rule_id, a.severity, a.source) for a in a3] == [("missing_block_metadata", "warning", "regex")]

    # Bloco 4: texto inválido "sem-data" -> metadata_regex_mismatch preservando raw_value (INV-01/03)
    b4 = BlockResult(block_index=4, bbox=(10, 910, 500, 1200), rows=[])
    m4, mc4, a4 = extract_block_metadata(
        b4,
        meta_specs=meta_specs,
        block_peripherals=[
            PeripheralTextExtraction(
                zone_name="left_margin_vertical",
                bbox=(2, 920, 30, 1100),
                raw_text="sem-data",
                confidence=0.90,
            )
        ],
        title_extraction=title_ok,
        confidence_threshold=0.85,
    )
    assert "data_coleta" not in m4
    assert mc4["data_coleta"].raw_value == "sem-data"
    assert mc4["data_coleta"].parsed_value is None
    assert mc4["data_coleta"].needs_review is True
    assert [(a.rule_id, a.severity, a.source) for a in a4] == [("metadata_regex_mismatch", "warning", "regex")]

    # Confiança abaixo do limiar em metadado válido ainda sinaliza needs_review=True
    m_low, mc_low, a_low = extract_block_metadata(
        b2,
        meta_specs=meta_specs,
        block_peripherals=[
            PeripheralTextExtraction(
                zone_name="left_margin_vertical",
                bbox=(2, 340, 30, 500),
                raw_text="16/11/26",
                confidence=0.60,
            )
        ],
        title_extraction=title_ok,
        confidence_threshold=0.85,
    )
    assert m_low["data_coleta"] == "16/11/26"
    assert mc_low["data_coleta"].needs_review is True
    assert a_low == []


def test_block_metadata_tie_break_and_flagged_cells_count_t4_5() -> None:
    """T4.5: empate de confiança respeita prioridade de search_zones e contabiliza flagged_cells."""
    profile = _make_neutral_profile()
    extraction = ExtractionResult(
        blocks=[
            BlockResult(
                block_index=1,
                bbox=(0, 0, 400, 300),
                rows=[
                    RowResult(
                        row_index=1,
                        cells={
                            "AMOSTRA_ID": _make_cell("b1-r1-AMOSTRA_ID", "AMOSTRA_ID", raw_value="10", parsed_value="10", confidence=0.95),
                            "PESO_LIQ": _make_cell("b1-r1-PESO_LIQ", "PESO_LIQ", raw_value="25", parsed_value="25", confidence=0.95),
                            "CONTAGEM_TALLY": _make_cell(
                                "b1-r1-CONTAGEM_TALLY",
                                "CONTAGEM_TALLY",
                                raw_value=None,
                                parsed_value=0,
                                extractor_used="empty_default",
                                confidence=1.0,
                            ),
                        },
                    )
                ],
            )
        ],
        title_extraction=PeripheralTextExtraction(
            zone_name="document_title_area",
            bbox=(0, 0, 200, 30),
            raw_text="LOTE-7",
            confidence=0.95,
        ),
        block_peripherals={
            1: [
                PeripheralTextExtraction(
                    zone_name="left_margin_vertical",
                    bbox=(0, 40, 20, 200),
                    raw_text="02/12/2026",
                    confidence=0.92,
                ),
                PeripheralTextExtraction(
                    zone_name="top_header",
                    bbox=(30, 30, 200, 50),
                    raw_text="01/12/2026",
                    confidence=0.92,
                ),
            ]
        },
        stats=ExtractionStats(total_cells=3, empty_cells=1, ocr_cells=2, vlm_cells=0, vlm_calls=0, flagged_cells=0),
    )

    filtered = apply_symbolic_filter(extraction, profile)
    # Em empate de confiança (0.92 == 0.92), top_header vem antes de left_margin_vertical no perfil
    assert filtered.blocks[0].metadata["data_ensaio"] == "01/12/2026"
    assert filtered.blocks[0].metadata["lote"] == "LOTE-7"
    assert filtered.flagged_cells == 0

    # Sem título e sem data -> os 2 metadados falham e incrementam flagged_cells corretamente
    extraction_missing = extraction.model_copy(
        update={
            "title_extraction": None,
            "block_peripherals": {1: []},
        }
    )
    filtered_missing = apply_symbolic_filter(extraction_missing, profile)
    assert filtered_missing.flagged_cells == 2
    assert {a.rule_id for a in filtered_missing.alerts} == {"missing_block_metadata"}


def test_block_metadata_preserves_hyphenated_tokens_and_supports_hyphen_glued_labels_t4_5() -> None:
    """T4.5 / INV-04: tokens hifenizados (ex.: ISO YYYY-MM-DD, LOTE-42) e rótulo colado com hífen."""
    block = BlockResult(block_index=1, bbox=(0, 0, 400, 300), rows=[])
    meta_specs = [
        {
            "field": "data_iso",
            "search_zones": ["top_header"],
            "regex": r"^\d{4}-\d{2}-\d{2}$",
            "propagate_to_rows": True,
        },
        {
            "field": "codigo_lote",
            "search_zones": ["document_title_area"],
            "regex": r"^LOTE-\d+$",
            "propagate_to_rows": True,
        },
        {
            "field": "data_colada",
            "search_zones": ["left_margin_vertical"],
            "regex": r"^\d{2}/\d{2}/\d{2}$",
            "propagate_to_rows": True,
        },
    ]

    metadata, meta_cells, alerts = extract_block_metadata(
        block,
        meta_specs=meta_specs,
        block_peripherals=[
            PeripheralTextExtraction(
                zone_name="top_header",
                bbox=(0, 0, 200, 30),
                raw_text="Data: 2026-12-02",
                confidence=0.95,
            ),
            PeripheralTextExtraction(
                zone_name="left_margin_vertical",
                bbox=(0, 30, 30, 200),
                raw_text="Data-15/11/26",
                confidence=0.93,
            ),
        ],
        title_extraction=PeripheralTextExtraction(
            zone_name="document_title_area",
            bbox=(0, 0, 300, 30),
            raw_text="Relatório - LOTE-42",
            confidence=0.96,
        ),
        confidence_threshold=0.85,
    )

    assert alerts == []
    assert metadata == {
        "data_iso": "2026-12-02",
        "codigo_lote": "LOTE-42",
        "data_colada": "15/11/26",
    }
    assert meta_cells["data_iso"].raw_value == "Data: 2026-12-02"
    assert meta_cells["codigo_lote"].raw_value == "Relatório - LOTE-42"
    assert meta_cells["data_colada"].raw_value == "Data-15/11/26"
    assert all(not cell.needs_review for cell in meta_cells.values())


def test_resolve_column_alias_jaro_winkler_t4_3() -> None:
    """T4.3 / INV-04: resolve cabeçalhos e aliases via Jaro-Winkler guiado pelo perfil."""
    profile_01 = load_profile("zootecnia_controle_semanal_v1", profiles_dir=PROFILES_DIR)

    col_ov_int, score_ov_int = resolve_column_alias("OV INT", profile_01)
    assert col_ov_int == "OVOS_INT"
    assert score_ov_int >= 0.80

    col_n_aves, score_n_aves = resolve_column_alias("Nº AVES", profile_01)
    assert col_n_aves == "N_AVES"
    assert score_n_aves >= 0.80

    col_ov_queb, score_ov_queb = resolve_column_alias("OV QUEB", profile_01)
    assert col_ov_queb == "OVOS_QUEB"
    assert score_ov_queb >= 0.80

    col_gaiola, score_gaiola = resolve_column_alias("Gaiola", profile_01)
    assert col_gaiola == "GAIOLA"
    assert score_gaiola >= 0.80

    col_unknown, score_unknown = resolve_column_alias("texto aleatorio", profile_01)
    assert col_unknown is None
    assert score_unknown < 0.80

    # Perfil sintético neutro (INV-04) + threshold customizado
    neutral = _make_neutral_profile()
    symbolic = SymbolicFilter(neutral)
    assert symbolic.resolve_column_alias("Peso")[0] == "PESO_LIQ"
    assert symbolic.resolve_column_alias("Amostra")[0] == "AMOSTRA_ID"
    assert resolve_column_alias("Amostr", neutral, threshold=0.99)[0] is None


def test_extract_footer_notes_local_verbatim_and_document_response_compat_t4_6() -> None:
    """T4.6 / INV-01, INV-02, INV-03, INV-04, INV-05: footer_notes locais verbatim e compatíveis com DocumentResponse."""
    footer_texts = [
        (18, "OBS: faltou racao no turno", 0.91),
        (19, "OBS: segunda linha sem correcao", 0.88),
        (20, "anotacao solta sem ancora", 0.85),
        (21, "   ", 0.0),
    ]
    notes = extract_footer_notes(
        footer_texts,
        footer_anchors=["OBS", "OBSERVAÇÕES"],
    )
    assert notes == {
        "OBS": "OBS: faltou racao no turno",
        "OBS_2": "OBS: segunda linha sem correcao",
        "footer_row_20": "anotacao solta sem ancora",
    }

    # Integração via apply_symbolic_filter com perfil sintético neutro + DocumentResponse
    neutral = _make_neutral_profile()
    extraction = ExtractionResult(
        blocks=[
            BlockResult(
                block_index=1,
                bbox=(0, 0, 400, 300),
                rows=[],
            )
        ],
        footer_texts=[
            (10, "NOTAS: amostra umida", 0.90),
            (11, "NOTAS: segunda obs", 0.87),
        ],
        stats=ExtractionStats(total_cells=0, empty_cells=0, ocr_cells=0, vlm_cells=0, vlm_calls=0, flagged_cells=0),
    )
    filtered = apply_symbolic_filter(extraction, neutral)
    assert filtered.footer_notes == {
        "NOTAS": "NOTAS: amostra umida",
        "NOTAS_2": "NOTAS: segunda obs",
    }

    doc = DocumentResponse(
        job_id="job-t4-6",
        profile_id=neutral["profile_id"],
        document_title=neutral["document_title"],
        export_mode=neutral["export_mode"],
        blocks=filtered.blocks,
        footer_notes=filtered.footer_notes,
        document_alerts=filtered.alerts,
        stats=ProcessingStats(
            total_cells=0,
            empty_cells=0,
            ocr_cells=0,
            vlm_cells=0,
            vlm_calls=0,
            jev_calls=0,
            flagged_cells=filtered.flagged_cells,
            rotation_applied=0,
            tables_detected=1,
            timings_ms={"symbolic": 1},
        ),
        provenance=Provenance(
            pipeline_version="0.1.0",
            profile_id=neutral["profile_id"],
            profile_sha256="a" * 64,
            vlm_model="mock-vlm",
            jev_model="mock-jev",
            ocr_models_sha256={},
            seed=42,
            temperature=0.0,
            mock_mode=True,
        ),
    )
    assert doc.footer_notes == filtered.footer_notes


def test_symbolic_filter_module_has_no_domain_literals_or_forbidden_calls_inv04_05_06_07() -> None:
    """INV-04 / INV-05 / INV-06 / INV-07: symbolic_filter.py é genérico, local e sem eval/exec/HTTP."""
    src_path = BACKEND_DIR / "app" / "pipeline" / "symbolic_filter.py"
    source = src_path.read_text(encoding="utf-8")

    for forbidden_domain in (
        "GAIOLA",
        "N_AVES",
        "OVOS_INT",
        "OVOS_QUEB",
        "AVES_MORTAS",
        "data_coleta",
        "grupo",
        "Zootecnia",
    ):
        assert re.search(rf"\b{re.escape(forbidden_domain)}\b", source) is None

    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name not in {"requests", "httpx"}
        elif isinstance(node, ast.ImportFrom):
            assert node.module not in {"requests", "httpx"}
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"eval", "exec"}
