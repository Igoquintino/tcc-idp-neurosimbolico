import copy
import csv
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from app.pipeline.csv_exporter import (
    UTF8_BOM,
    build_export_filename,
    export_document_csv,
    export_document_csv_text,
    export_value,
    format_csv_scalar,
)
from app.schemas import (
    Alert,
    BlockResult,
    CellResult,
    DocumentResponse,
    ExportMode,
    ExtractorName,
    ProcessingStats,
    Provenance,
    RowResult,
)
from app.services import profile_loader

RESPONSE_DIR = Path(__file__).resolve().parents[1] / "docs" / "response"


def _make_cell(
    cell_id: str,
    column: str,
    *,
    raw_value: str | None = None,
    parsed_value: float | str | None = None,
    human_value: float | str | None = None,
    extractor_used: ExtractorName = "ppocr_onnx",
    confidence: float = 0.96,
    needs_review: bool = False,
    reviewed: bool = False,
    alerts: list[Alert] | None = None,
) -> CellResult:
    return CellResult(
        cell_id=cell_id,
        column=column,
        raw_value=raw_value,
        parsed_value=parsed_value,
        human_value=human_value,
        extractor_used=extractor_used,
        confidence=confidence,
        extractor_confidence=confidence,
        needs_review=needs_review,
        reviewed=reviewed,
        alerts=alerts or [],
        crop_coordinates=(0, 0, 50, 20),
    )


def _make_doc(
    blocks: list[BlockResult],
    *,
    profile_id: str = "zootecnia_controle_semanal_v1",
    document_title: str = "Ficha de controle semanal",
    export_mode: ExportMode = "layout_papel",
) -> DocumentResponse:
    return DocumentResponse(
        job_id="job-csv-01",
        profile_id=profile_id,
        document_title=document_title,
        export_mode=export_mode,
        blocks=blocks,
        footer_notes={},
        document_alerts=[],
        stats=ProcessingStats(
            total_cells=10,
            empty_cells=2,
            ocr_cells=4,
            vlm_cells=4,
            vlm_calls=1,
            jev_calls=0,
            flagged_cells=0,
            rotation_applied=0,
            tables_detected=len(blocks),
            timings_ms={"vision": 1, "extraction": 1, "symbolic": 1, "decision": 1},
        ),
        provenance=Provenance(
            pipeline_version="0.1.0",
            profile_id=profile_id,
            profile_sha256="sha256-fixture",
            vlm_model="@cf/google/gemma-4-26b-a4b-it",
            jev_model="typesafe/jev-1.14",
            ocr_models_sha256={},
            seed=42,
            temperature=0.0,
            mock_mode=True,
        ),
    )


def _build_two_block_doc() -> DocumentResponse:
    block1 = BlockResult(
        block_index=1,
        metadata={"data_coleta": "14/11/26", "grupo": "2"},
        metadata_cells={
            "data_coleta": _make_cell(
                "b1-meta-data_coleta",
                "data_coleta",
                raw_value="14/11/26",
                parsed_value="14/11/26",
            ),
            "grupo": _make_cell(
                "b1-meta-grupo",
                "grupo",
                raw_value="2",
                parsed_value="2",
            ),
        },
        bbox=(0, 0, 800, 300),
        rows=[
            RowResult(
                row_index=1,
                cells={
                    "GAIOLA": _make_cell("b1-r1-GAIOLA", "GAIOLA", raw_value="1", parsed_value=1),
                    "N_AVES": _make_cell("b1-r1-N_AVES", "N_AVES", raw_value="6", parsed_value=6),
                    "OVOS_INT": _make_cell(
                        "b1-r1-OVOS_INT",
                        "OVOS_INT",
                        raw_value="5",
                        parsed_value=5,
                        extractor_used="vlm_tally",
                    ),
                    "OVOS_QUEB": _make_cell(
                        "b1-r1-OVOS_QUEB",
                        "OVOS_QUEB",
                        raw_value=None,
                        parsed_value=0,
                        extractor_used="empty_default",
                        confidence=1.0,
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
            RowResult(
                row_index=2,
                cells={
                    "GAIOLA": _make_cell("b1-r2-GAIOLA", "GAIOLA", raw_value="2", parsed_value=2),
                    "N_AVES": _make_cell("b1-r2-N_AVES", "N_AVES", raw_value="6", parsed_value=6),
                    "OVOS_INT": _make_cell(
                        "b1-r2-OVOS_INT",
                        "OVOS_INT",
                        raw_value="RAW_NAO_EXPORTAR",
                        parsed_value=None,
                        human_value=None,
                        extractor_used="vlm_tally",
                        confidence=0.30,
                        needs_review=True,
                    ),
                    "OVOS_QUEB": _make_cell(
                        "b1-r2-OVOS_QUEB",
                        "OVOS_QUEB",
                        raw_value="1",
                        parsed_value=1,
                        extractor_used="vlm_tally",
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
        ],
    )

    block2 = BlockResult(
        block_index=2,
        # block.metadata propositalmente desatualizado em relacao a metadata_cells.human_value
        metadata={"data_coleta": "15/11/26", "grupo": "2"},
        metadata_cells={
            "data_coleta": _make_cell(
                "b2-meta-data_coleta",
                "data_coleta",
                raw_value="15/11/26",
                parsed_value="15/11/26",
                human_value="16/11/26",
                reviewed=True,
            ),
            "grupo": _make_cell(
                "b2-meta-grupo",
                "grupo",
                raw_value="2",
                parsed_value="2",
            ),
        },
        bbox=(0, 310, 800, 600),
        rows=[
            RowResult(
                row_index=1,
                cells={
                    "GAIOLA": _make_cell("b2-r1-GAIOLA", "GAIOLA", raw_value="1", parsed_value=1),
                    "N_AVES": _make_cell("b2-r1-N_AVES", "N_AVES", raw_value="6", parsed_value=6),
                    "OVOS_INT": _make_cell(
                        "b2-r1-OVOS_INT",
                        "OVOS_INT",
                        raw_value="9",
                        parsed_value=9,
                        human_value=8,
                        extractor_used="vlm_tally",
                        reviewed=True,
                    ),
                    "OVOS_QUEB": _make_cell(
                        "b2-r1-OVOS_QUEB",
                        "OVOS_QUEB",
                        raw_value=None,
                        parsed_value=0,
                        extractor_used="empty_default",
                        confidence=1.0,
                    ),
                    "AVES_MORTAS": _make_cell(
                        "b2-r1-AVES_MORTAS",
                        "AVES_MORTAS",
                        raw_value="1",
                        parsed_value=1,
                    ),
                },
            ),
        ],
    )

    return _make_doc([block1, block2])


def test_format_csv_scalar_and_export_value_decimal_sep() -> None:
    assert format_csv_scalar(1.5, decimal_sep=",") == "1,5"
    assert format_csv_scalar(0.0, decimal_sep=",") == "0,0"
    assert format_csv_scalar(-12.75, decimal_sep=",") == "-12,75"
    assert format_csv_scalar(1.5, decimal_sep=".") == "1.5"
    assert format_csv_scalar(0, decimal_sep=",") == "0"
    assert format_csv_scalar(9, decimal_sep=",") == "9"
    assert format_csv_scalar(None, decimal_sep=",") == ""
    assert format_csv_scalar("1.5g", decimal_sep=",") == "1.5g"
    assert format_csv_scalar("14/11/26", decimal_sep=",") == "14/11/26"
    assert format_csv_scalar("", decimal_sep=",") == ""
    assert format_csv_scalar(True, decimal_sep=",") == "True"
    assert format_csv_scalar(False, decimal_sep=",") == "False"

    cell_float = _make_cell("b1-r1-P", "P", raw_value="1.5", parsed_value=1.5)
    # Retrocompatibilidade T6.2: export_value(cell) sem args mantem ponto decimal
    assert export_value(cell_float) == "1.5"
    assert export_value(cell_float, decimal_sep=",") == "1,5"


def test_layout_papel_multi_block_structure_and_bom() -> None:
    doc = _build_two_block_doc()
    raw_bytes = export_document_csv(doc, "layout_papel")

    assert raw_bytes.startswith(UTF8_BOM)
    assert b"\r\n" not in raw_bytes

    text = raw_bytes.decode("utf-8-sig")
    expected = (
        "data_coleta: 14/11/26;grupo: 2;;;\n"
        "GAIOLA;N_AVES;OVOS_INT;OVOS_QUEB;AVES_MORTAS\n"
        "1;6;5;0;0\n"
        "2;6;;1;0\n"
        ";;;;\n"
        "data_coleta: 16/11/26;grupo: 2;;;\n"
        "GAIOLA;N_AVES;OVOS_INT;OVOS_QUEB;AVES_MORTAS\n"
        "1;6;8;0;1\n"
    )
    assert text == expected


def test_tabular_tidy_repeats_block_metadata_and_honors_delimiter() -> None:
    doc = _build_two_block_doc()
    profile = profile_loader.load_profile("zootecnia_controle_semanal_v1")

    raw_bytes = export_document_csv(doc, "tabular_tidy", delimiter=",", profile=profile)
    assert raw_bytes.startswith(UTF8_BOM)
    text = raw_bytes.decode("utf-8-sig")
    expected = (
        "data_coleta,grupo,GAIOLA,N_AVES,OVOS_INT,OVOS_QUEB,AVES_MORTAS\n"
        "14/11/26,2,1,6,5,0,0\n"
        "14/11/26,2,2,6,,1,0\n"
        "16/11/26,2,1,6,8,0,1\n"
    )
    assert text == expected


def test_export_preserves_document_and_raw_value_inv01() -> None:
    """Propriedade INV-01: exportacao nunca muta DocumentResponse nem vaza raw_value."""
    doc = _build_two_block_doc()
    before = copy.deepcopy(doc.model_dump())

    papel_bytes = export_document_csv(doc, "layout_papel")
    tidy_bytes = export_document_csv(doc, "tabular_tidy")

    assert doc.model_dump() == before
    assert b"RAW_NAO_EXPORTAR" not in papel_bytes
    assert b"RAW_NAO_EXPORTAR" not in tidy_bytes


def test_export_never_auto_corrects_strings_or_unparsed_raw_inv02() -> None:
    """INV-02: strings com ponto e human_value vazio nunca sofrem auto-correcao."""
    block = BlockResult(
        block_index=1,
        metadata={"codigo": "v1.0"},
        metadata_cells={
            "codigo": _make_cell(
                "b1-meta-codigo",
                "codigo",
                raw_value="RAW_META",
                parsed_value=None,
                human_value=None,
            )
        },
        bbox=(0, 0, 200, 100),
        rows=[
            RowResult(
                row_index=1,
                cells={
                    "COD": _make_cell("b1-r1-COD", "COD", raw_value="A.12", parsed_value="A.12"),
                    "NOTA": _make_cell(
                        "b1-r1-NOTA",
                        "NOTA",
                        raw_value="12.5g",
                        parsed_value="12.5g",
                        human_value="",
                        reviewed=True,
                    ),
                },
            )
        ],
    )
    doc = _make_doc([block], profile_id="gen_v1", document_title="Gen")

    text = export_document_csv_text(doc, "tabular_tidy")
    assert text == "codigo;COD;NOTA\n;A.12;\n"
    assert "RAW_META" not in text
    assert "12.5g" not in text


def test_extra_and_missing_columns_preserve_alignment_inv03() -> None:
    """INV-03: coluna extra nao e descartada e celula ausente gera '' sem deslocar."""
    profile: dict[str, Any] = {
        "layout": {"peripheral_metadata": [{"field": "lote"}]},
        "columns": [
            {"canonical_name": "COL_A"},
            {"canonical_name": "COL_B"},
        ],
    }
    block = BlockResult(
        block_index=1,
        metadata={"lote": "L1", "turno": "M"},
        metadata_cells={},
        bbox=(0, 0, 200, 100),
        rows=[
            RowResult(
                row_index=1,
                cells={
                    "COL_A": _make_cell("b1-r1-COL_A", "COL_A", raw_value="10", parsed_value=10),
                    # COL_B ausente nesta linha
                    "COL_EXTRA": _make_cell(
                        "b1-r1-COL_EXTRA", "COL_EXTRA", raw_value="X", parsed_value="X"
                    ),
                },
            ),
            RowResult(
                row_index=2,
                cells={
                    "COL_B": _make_cell("b1-r2-COL_B", "COL_B", raw_value="20", parsed_value=20),
                },
            ),
        ],
    )
    doc = _make_doc([block], profile_id="gen_v1", document_title="Gen")

    tidy = export_document_csv_text(doc, "tabular_tidy", profile=profile)
    assert tidy == (
        "lote;turno;COL_A;COL_B;COL_EXTRA\n"
        "L1;M;10;;X\n"
        "L1;M;;20;\n"
    )

    papel = export_document_csv_text(doc, "layout_papel", profile=profile)
    assert papel == (
        "lote: L1;turno: M;\n"
        "COL_A;COL_B;COL_EXTRA\n"
        "10;;X\n"
        ";20;\n"
    )


def test_generic_domain_profile_with_decimals_inv04() -> None:
    """INV-04 + D7: perfil generico sem literais de zootecnia e virgula decimal pt-BR."""
    generic_profile: dict[str, Any] = {
        "layout": {
            "peripheral_metadata": [
                {"field": "lote"},
                {"field": "operador"},
            ]
        },
        "columns": [
            {"canonical_name": "AMOSTRA_ID"},
            {"canonical_name": "PESO_LIQ"},
            {"canonical_name": "TEMP_C"},
        ],
    }
    block = BlockResult(
        block_index=1,
        metadata={"lote": "L-42", "operador": "Ana"},
        metadata_cells={},
        bbox=(0, 0, 300, 120),
        rows=[
            RowResult(
                row_index=1,
                cells={
                    "AMOSTRA_ID": _make_cell(
                        "b1-r1-AMOSTRA_ID", "AMOSTRA_ID", raw_value="A-01", parsed_value="A-01"
                    ),
                    "PESO_LIQ": _make_cell(
                        "b1-r1-PESO_LIQ", "PESO_LIQ", raw_value="12,5", parsed_value=12.5
                    ),
                    "TEMP_C": _make_cell(
                        "b1-r1-TEMP_C", "TEMP_C", raw_value="0", parsed_value=0.0
                    ),
                },
            ),
        ],
    )
    doc = _make_doc(
        [block],
        profile_id="lab_amostras_v1",
        document_title="Planilha de amostras",
        export_mode="tabular_tidy",
    )

    tidy_bytes = export_document_csv(doc, profile=generic_profile)
    assert tidy_bytes.startswith(UTF8_BOM)
    assert tidy_bytes.decode("utf-8-sig") == (
        "lote;operador;AMOSTRA_ID;PESO_LIQ;TEMP_C\n"
        "L-42;Ana;A-01;12,5;0,0\n"
    )


def test_csv_escaping_and_empty_document_edge_cases() -> None:
    block = BlockResult(
        block_index=1,
        metadata={"obs_bloco": 'nota; "A"'},
        metadata_cells={},
        bbox=(0, 0, 200, 100),
        rows=[
            RowResult(
                row_index=1,
                cells={
                    "TEXTO": _make_cell(
                        "b1-r1-TEXTO",
                        "TEXTO",
                        raw_value='obs; turno "2"\nlinha2',
                        parsed_value='obs; turno "2"\nlinha2',
                    ),
                    "VAL": _make_cell("b1-r1-VAL", "VAL", raw_value="3", parsed_value=3),
                },
            )
        ],
    )
    doc = _make_doc([block], profile_id="esc_v1", document_title="Escaping")

    tidy_text = export_document_csv_text(doc, "tabular_tidy")
    parsed_rows = list(csv.reader(StringIO(tidy_text), delimiter=";"))
    assert parsed_rows == [
        ["obs_bloco", "TEXTO", "VAL"],
        ['nota; "A"', 'obs; turno "2"\nlinha2', "3"],
    ]

    # Determinismo (INV-09)
    assert export_document_csv(doc, "layout_papel") == export_document_csv(doc, "layout_papel")
    assert export_document_csv(doc, "tabular_tidy") == export_document_csv(doc, "tabular_tidy")

    # Documento sem blocos e bloco sem linhas nao quebram
    empty_doc = _make_doc([], profile_id="empty_v1", document_title="Vazio")
    assert export_document_csv(empty_doc, "layout_papel") == UTF8_BOM
    assert export_document_csv(empty_doc, "tabular_tidy") == UTF8_BOM

    no_rows_block = BlockResult(
        block_index=1,
        metadata={"data_coleta": "14/11/26"},
        metadata_cells={},
        bbox=(0, 0, 100, 100),
        rows=[],
    )
    doc_no_rows = _make_doc([no_rows_block], profile_id="norows_v1", document_title="Sem linhas")
    assert export_document_csv(doc_no_rows, "layout_papel") == (
        UTF8_BOM + b"data_coleta: 14/11/26\n"
    )
    assert export_document_csv(doc_no_rows, "tabular_tidy") == UTF8_BOM + b"data_coleta\n"

    # Parametros invalidos levantam ValueError
    with pytest.raises(ValueError, match="export_mode"):
        export_document_csv(doc, "invalido")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="delimiter"):
        export_document_csv(doc, "layout_papel", delimiter=";;")
    with pytest.raises(ValueError, match="decimal_sep"):
        export_document_csv(doc, "layout_papel", decimal_sep=":")


@pytest.mark.parametrize(
    ("export_mode", "golden_filename"),
    [
        ("layout_papel", "zootecnia_controle_semanal_v1_2_14-11-26_layout_papel.csv"),
        ("tabular_tidy", "zootecnia_controle_semanal_v1_2_14-11-26_tabular_tidy.csv"),
    ],
)
def test_golden_files_match_byte_for_byte_inv09(
    export_mode: ExportMode,
    golden_filename: str,
) -> None:
    """INV-09 + doc 03 §5: comparacao byte a byte com golden files em backend/docs/response/."""
    golden_path = RESPONSE_DIR / golden_filename
    assert golden_path.is_file(), f"Golden file ausente: {golden_path}"

    expected_bytes = golden_path.read_bytes()
    assert expected_bytes.startswith(UTF8_BOM)
    assert b"\r\n" not in expected_bytes

    doc = _build_two_block_doc()
    profile = profile_loader.load_profile("zootecnia_controle_semanal_v1")
    actual_bytes = export_document_csv(doc, export_mode, profile=profile)

    assert actual_bytes == expected_bytes


def test_build_export_filename_profile_01_and_sanitization() -> None:
    doc = _build_two_block_doc()
    profile = profile_loader.load_profile("zootecnia_controle_semanal_v1")

    assert (
        build_export_filename(doc, "layout_papel", profile=profile)
        == "zootecnia_controle_semanal_v1_2_14-11-26_layout_papel.csv"
    )
    assert (
        build_export_filename(doc, "tabular_tidy", profile=profile)
        == "zootecnia_controle_semanal_v1_2_14-11-26_tabular_tidy.csv"
    )

    # Sanitização contra path traversal / header injection / aspas / CRLF + precedência human_value
    dirty_doc = _build_two_block_doc()
    dirty_doc.blocks[0].metadata_cells["data_coleta"].human_value = '../evil"\r\n/14/11/26'
    dirty_doc.blocks[0].metadata_cells["grupo"].human_value = "Lote Á/B"
    dirty_name = build_export_filename(dirty_doc, "layout_papel", profile=profile)
    assert '"' not in dirty_name
    assert "/" not in dirty_name
    assert "\\" not in dirty_name
    assert "\r" not in dirty_name and "\n" not in dirty_name
    assert ".." not in dirty_name
    assert dirty_name.endswith("_layout_papel.csv")
    assert "Lote_A-B" in dirty_name
    assert "14-11-26" in dirty_name

    # Fallback para job_id sem metadados ou sem blocos
    empty_doc = _make_doc([], profile_id="gen_v1", document_title="Vazio")
    assert build_export_filename(empty_doc, "tabular_tidy") == "gen_v1_job-csv-01_tabular_tidy.csv"

    # Perfil sintético genérico (INV-04)
    generic_profile: dict[str, Any] = {
        "layout": {
            "peripheral_metadata": [
                {"field": "data_ensaio", "search_zones": ["top_header"]},
                {"field": "lote", "search_zones": ["document_title_area"]},
            ]
        }
    }
    generic_block = BlockResult(
        block_index=1,
        metadata={"data_ensaio": "02/12/26", "lote": "L9"},
        metadata_cells={},
        bbox=(0, 0, 100, 100),
        rows=[],
    )
    generic_doc = _make_doc([generic_block], profile_id="lab_v1", document_title="Lab")
    assert (
        build_export_filename(generic_doc, "layout_papel", profile=generic_profile)
        == "lab_v1_L9_02-12-26_layout_papel.csv"
    )


