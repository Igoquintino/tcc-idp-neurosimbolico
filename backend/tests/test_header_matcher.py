"""Testes TDD para casamento fuzzy Jaro-Winkler de cabeçalhos e column_map (Tasks T2.6 / T4.3)."""

from __future__ import annotations

import json
from pathlib import Path

from app.pipeline.header_matcher import (
    build_column_map,
    is_anchor_match,
    jaro_winkler_header_similarity,
    match_header_to_column,
    normalize_header_text,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROFILE_01 = json.loads(
    (BACKEND_DIR / "profiles" / "zootecnia_controle_semanal.json").read_text(encoding="utf-8")
)


def test_normalize_header_text_strips_accents_ordinals_and_punctuation() -> None:
    """Remove acentos, ordinais (º/°/ª) e pontuação, convertendo para maiúsculas limpas."""
    assert normalize_header_text("  Nº aves mortas  ") == "N AVES MORTAS"
    assert normalize_header_text("N° AVES") == "N AVES"
    assert normalize_header_text("OBSERVAÇÕES:") == "OBSERVACOES"
    assert normalize_header_text("N&aves") == "N AVES"
    assert normalize_header_text("   ") == ""
    assert normalize_header_text("口") == ""


def test_match_header_to_column_handles_real_ocr_typos_and_aliases() -> None:
    """Casamento Jaro-Winkler resolve aliases e ruídos reais do OCR sem falsos positivos."""
    columns = PROFILE_01["columns"]

    expected_matches = {
        "GAIOLA": "GAIOLA",
        "Gainla": "GAIOLA",
        "No AVES": "N_AVES",
        "Naves": "N_AVES",
        "N&aves": "N_AVES",
        "Ngaves": "N_AVES",
        "OV INT": "OVOS_INT",
        "OVI INT": "OVOS_INT",
        "OVINT": "OVOS_INT",
        "Ovos inteiro": "OVOS_INT",
        "OVQUEB": "OVOS_QUEB",
        "Ovosquebrado": "OVOS_QUEB",
        "Ovos auebrado": "OVOS_QUEB",
        "Oyos guebrado": "OVOS_QUEB",
        "N avesmortas": "AVES_MORTAS",
    }
    for raw_text, expected_canonical in expected_matches.items():
        matched, score = match_header_to_column(raw_text, columns, threshold=0.80)
        assert matched == expected_canonical, (
            f"Esperado {expected_canonical!r} para {raw_text!r}, obtido {matched!r} (score={score:.3f})"
        )
        assert score >= 0.80

    # Textos fora do perfil ou ruídos devem ficar sem match
    for noise in ("Peso ovo", "Sobra deracao", "Sobra", "wsms", "PE", "C", "口", ""):
        matched, score = match_header_to_column(noise, columns, threshold=0.80)
        assert matched is None, f"Falso positivo para {noise!r}: {matched!r} (score={score:.3f})"

    assert is_anchor_match("Gainla", "GAIOLA", threshold=0.80) is True
    assert is_anchor_match("OBS:", "OBS", threshold=0.80) is True
    assert is_anchor_match("12", "GAIOLA", threshold=0.80) is False
    assert jaro_winkler_header_similarity("OV INT", "OVOS INT") > 0.90


def test_build_column_map_generic_domain_and_reordered_columns_inv04() -> None:
    """INV-04: funciona em domínio totalmente genérico e com colunas em ordem trocada."""
    generic_columns = [
        {"canonical_name": "AMOSTRA_ID", "aliases": ["Amostra", "ID Amostra"], "required": True},
        {"canonical_name": "PESO_LIQ", "aliases": ["Peso Líquido", "Peso Liq"], "required": True},
        {"canonical_name": "TEMPERATURA", "aliases": ["Temp C", "Temperatura"], "required": False},
    ]
    header_rows = [
        {0: "Temp C", 1: "Peso Liquido", 2: "ID Amostra"},
    ]

    result = build_column_map(header_rows, generic_columns, threshold=0.80)

    assert result.column_map == {0: "TEMPERATURA", 1: "PESO_LIQ", 2: "AMOSTRA_ID"}
    assert result.unmapped_columns == {}
    assert result.missing_required_columns == []
    assert result.alerts == []


def test_build_column_map_prevents_duplicate_canonical_name_and_alerts_unmapped_inv03() -> None:
    """INV-03 / INV-10: atribuição 1-para-1 global sem duplicação e alerta para extras/colisões."""
    columns = PROFILE_01["columns"]
    header_rows = [
        {
            0: "Gaiola",
            1: "Naves",
            2: "OVOS INT",
            3: "OVI INT",  # colide com col 2 (score menor que 1.0)
            4: "Peso ovo",  # coluna extra fora do perfil
        }
    ]

    result = build_column_map(header_rows, columns, threshold=0.80)

    assert result.column_map == {0: "GAIOLA", 1: "N_AVES", 2: "OVOS_INT"}
    assert len(set(result.column_map.values())) == len(result.column_map)
    assert set(result.unmapped_columns.keys()) == {3, 4}

    unmapped_alerts = [a for a in result.alerts if a.rule_id == "unmapped_header_column"]
    assert len(unmapped_alerts) == 2
    assert all(a.source == "vision" and a.severity == "warning" for a in unmapped_alerts)


def test_build_column_map_emits_missing_required_column_and_header_not_detected_inv03_inv10() -> None:
    """INV-03 / INV-10: emite missing_required_column e header_not_detected com source='vision'."""
    columns = PROFILE_01["columns"]

    # 1) Cabeçalho parcial: falta N_AVES (required=True); AVES_MORTAS (required=False) não alerta
    partial = build_column_map([{0: "GAIOLA", 2: "OV INT"}], columns, threshold=0.80)
    assert partial.column_map == {0: "GAIOLA", 2: "OVOS_INT"}
    assert partial.missing_required_columns == ["N_AVES"]
    missing_alerts = [a for a in partial.alerts if a.rule_id == "missing_required_column"]
    assert len(missing_alerts) == 1
    assert "N_AVES" in missing_alerts[0].message
    assert missing_alerts[0].source == "vision"
    assert missing_alerts[0].severity == "warning"

    # 2) Nenhuma linha de cabeçalho lida
    empty = build_column_map([], columns, threshold=0.80)
    assert empty.column_map == {}
    assert empty.missing_required_columns == ["GAIOLA", "N_AVES"]
    rule_ids = [a.rule_id for a in empty.alerts]
    assert "header_not_detected" in rule_ids
    assert rule_ids.count("missing_required_column") == 2
    assert all(a.source == "vision" and a.severity == "warning" for a in empty.alerts)
