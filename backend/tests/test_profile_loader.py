import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from app.services.profile_loader import (
    ProfileAlreadyExistsError,
    ProfileNotFoundError,
    ProfileValidationError,
    clear_profile_cache,
    compute_profile_sha256,
    get_profile_with_hash,
    list_profiles,
    load_profile,
    load_profile_schema,
    save_profile,
    validate_profile_data,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROFILES_DIR = BACKEND_DIR / "profiles"


def _minimal_generic_profile() -> dict[str, Any]:
    """Perfil sintético neutro de domínio para provar comportamento schema-driven (INV-04)."""
    return {
        "profile_id": "generic_inventory_v1",
        "schema_version": "1.0",
        "domain": "Logística - Inventário",
        "document_title": "Planilha de contagem",
        "layout": {
            "multi_block": False,
            "row_mode": "fixed",
            "expected_rows_per_block": 10,
            "block_anchor_header": "ITEM_ID",
            "footer_anchors": ["OBSERVACOES"],
            "peripheral_metadata": [
                {
                    "field": "data_registro",
                    "search_zones": ["top_header"],
                    "regex": r"^\d{2}/\d{2}/\d{4}$",
                    "propagate_to_rows": True,
                }
            ],
            "vision": {
                "empty_ink_threshold": 0.02,
                "min_cell_px": 14,
                "multi_table_min_area_ratio": 0.1,
                "margin_rotation_candidates": [0, 90],
            },
        },
        "columns": [
            {
                "canonical_name": "ITEM_ID",
                "aliases": ["ITEM", "Código"],
                "data_type": "integer",
                "extractor": "ppocr_onnx",
                "required": True,
                "regex": r"^\d{1,4}$",
            },
            {
                "canonical_name": "QTD_CONTADA",
                "aliases": ["QTD", "Quantidade"],
                "data_type": "tally_square_sum",
                "extractor": "vlm_tally",
                "empty_default": 0,
                "range": {"min": 0, "max": 100},
                "tally_rules": {"sum_horizontal_subgroups": True},
            },
        ],
        "validation_rules": [
            {
                "rule_id": "limite_contagem",
                "expression": "QTD_CONTADA > 50",
                "severity": "warning",
                "auto_correct": False,
                "message": "Contagem acima do esperado.",
            }
        ],
        "jev": {
            "enabled": True,
            "granularity": "row",
            "question_templates": ["value_plausible"],
        },
        "confidence_threshold": 0.85,
        "export_mode": "tabular_tidy",
    }


@pytest.fixture(autouse=True)
def _clear_cache_around_tests() -> None:
    clear_profile_cache()
    yield
    clear_profile_cache()


def test_load_profile_schema_has_inv02_auto_correct_const_false() -> None:
    schema = load_profile_schema()

    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    rule_props = schema["properties"]["validation_rules"]["items"]["properties"]
    assert rule_props["auto_correct"] == {"type": "boolean", "const": False}


def test_load_profile_01_by_profile_id_even_when_filename_differs() -> None:
    profile = load_profile("zootecnia_controle_semanal_v1", profiles_dir=PROFILES_DIR)

    assert profile["profile_id"] == "zootecnia_controle_semanal_v1"
    assert profile["document_title"] == "Ficha de controle semanal"
    assert len(profile["columns"]) == 5


def test_list_profiles_returns_sorted_profile_summaries_skipping_invalid_files(
    tmp_path: Path,
) -> None:
    p_b = _minimal_generic_profile()
    p_b["profile_id"] = "beta_form_v1"
    p_a = _minimal_generic_profile()
    p_a["profile_id"] = "alpha_form_v2"
    p_a["domain"] = "Outro Domínio"
    p_a["document_title"] = "Outro Documento"
    p_invalid = _minimal_generic_profile()
    p_invalid["profile_id"] = "broken_v1"
    p_invalid["validation_rules"][0]["auto_correct"] = True

    (tmp_path / "b.json").write_text(json.dumps(p_b), encoding="utf-8")
    (tmp_path / "alpha_form_v2.json").write_text(json.dumps(p_a), encoding="utf-8")
    (tmp_path / "broken.json").write_text(json.dumps(p_invalid), encoding="utf-8")
    (tmp_path / "extra.schema.json").write_text('{"type": "object"}', encoding="utf-8")

    summaries = list_profiles(profiles_dir=tmp_path)

    assert [s.profile_id for s in summaries] == ["alpha_form_v2", "beta_form_v1"]
    assert summaries[0].domain == "Outro Domínio"
    assert summaries[0].columns == ["ITEM_ID", "QTD_CONTADA"]
    assert summaries[0].export_mode == "tabular_tidy"


def test_rejects_auto_correct_true_inv02() -> None:
    """INV-02: toda regra com auto_correct != false deve ser rejeitada."""
    bad = _minimal_generic_profile()
    bad["validation_rules"][0]["auto_correct"] = True

    with pytest.raises(ProfileValidationError) as exc_info:
        validate_profile_data(bad)

    msg = str(exc_info.value)
    assert "validation_rules[0].auto_correct" in msg
    assert exc_info.value.errors


def test_rejects_missing_auto_correct_inv02() -> None:
    bad = _minimal_generic_profile()
    del bad["validation_rules"][0]["auto_correct"]

    with pytest.raises(ProfileValidationError) as exc_info:
        validate_profile_data(bad)

    assert "auto_correct" in str(exc_info.value)


@pytest.mark.parametrize("bad_id", ["INVALID_UPPER", "sem_versao", "foo_v", "foo-bar_v1", ""])
def test_rejects_invalid_profile_id_pattern(bad_id: str) -> None:
    bad = _minimal_generic_profile()
    bad["profile_id"] = bad_id

    with pytest.raises(ProfileValidationError) as exc_info:
        validate_profile_data(bad)

    assert "profile_id" in str(exc_info.value)


@pytest.mark.parametrize("bad_threshold", [-0.01, 1.01, True, "0.85"])
def test_rejects_out_of_range_or_wrong_type_confidence_threshold(bad_threshold: Any) -> None:
    bad = _minimal_generic_profile()
    bad["confidence_threshold"] = bad_threshold

    with pytest.raises(ProfileValidationError) as exc_info:
        validate_profile_data(bad)

    assert "confidence_threshold" in str(exc_info.value)


def test_rejects_unknown_extractor() -> None:
    bad = _minimal_generic_profile()
    bad["columns"][0]["extractor"] = "chatgpt_vision"

    with pytest.raises(ProfileValidationError) as exc_info:
        validate_profile_data(bad)

    assert "columns[0].extractor" in str(exc_info.value)


def test_rejects_additional_unknown_property_at_root_and_nested() -> None:
    bad_root = _minimal_generic_profile()
    bad_root["unexpected_field"] = 123

    with pytest.raises(ProfileValidationError) as exc_info_root:
        validate_profile_data(bad_root)
    assert "unexpected_field" in str(exc_info_root.value)

    bad_col = _minimal_generic_profile()
    bad_col["columns"][0]["unknown_col_opt"] = True

    with pytest.raises(ProfileValidationError) as exc_info_col:
        validate_profile_data(bad_col)
    assert "unknown_col_opt" in str(exc_info_col.value)


@pytest.mark.parametrize(
    "missing_key",
    [
        "profile_id",
        "schema_version",
        "domain",
        "document_title",
        "layout",
        "columns",
        "confidence_threshold",
        "export_mode",
    ],
)
def test_rejects_missing_required_root_field(missing_key: str) -> None:
    bad = _minimal_generic_profile()
    del bad[missing_key]

    with pytest.raises(ProfileValidationError) as exc_info:
        validate_profile_data(bad)

    assert missing_key in str(exc_info.value)


def test_allows_nullable_expected_rows_per_block_when_dynamic() -> None:
    profile = _minimal_generic_profile()
    profile["layout"]["row_mode"] = "dynamic"
    profile["layout"]["expected_rows_per_block"] = None

    validate_profile_data(profile)


def test_rejects_invalid_expected_rows_per_block_minimum_or_bool() -> None:
    for invalid_val in (0, -2, True):
        bad = _minimal_generic_profile()
        bad["layout"]["expected_rows_per_block"] = invalid_val
        with pytest.raises(ProfileValidationError):
            validate_profile_data(bad)


def test_compute_profile_sha256_deterministic_and_get_profile_with_hash(tmp_path: Path) -> None:
    """INV-09: hash SHA-256 determinístico de 64 chars hex para rastreabilidade."""
    profile = _minimal_generic_profile()
    raw_bytes = json.dumps(profile, ensure_ascii=False, indent=2).encode("utf-8")
    profile_path = tmp_path / "generic_inventory_v1.json"
    profile_path.write_bytes(raw_bytes)

    expected_file_hash = hashlib.sha256(raw_bytes).hexdigest()
    assert len(expected_file_hash) == 64
    assert compute_profile_sha256(raw_bytes) == expected_file_hash
    assert compute_profile_sha256(profile_path) == expected_file_hash

    loaded, loaded_hash = get_profile_with_hash("generic_inventory_v1", profiles_dir=tmp_path)
    assert loaded == profile
    assert loaded_hash == expected_file_hash

    # Dict hashing must be key-order independent
    reordered = {k: profile[k] for k in reversed(list(profile.keys()))}
    assert compute_profile_sha256(profile) == compute_profile_sha256(reordered)
    assert len(compute_profile_sha256(profile)) == 64


def test_profile_cache_and_clear_profile_cache(tmp_path: Path) -> None:
    profile = _minimal_generic_profile()
    path = tmp_path / "generic_inventory_v1.json"
    path.write_text(json.dumps(profile), encoding="utf-8")

    first = load_profile("generic_inventory_v1", profiles_dir=tmp_path)
    second = load_profile("generic_inventory_v1", profiles_dir=tmp_path)
    assert first is second

    # Mutate file on disk; cache still returns old title until cleared
    updated = copy.deepcopy(profile)
    updated["document_title"] = "Título atualizado"
    path.write_text(json.dumps(updated), encoding="utf-8")

    assert load_profile("generic_inventory_v1", profiles_dir=tmp_path)["document_title"] == "Planilha de contagem"

    clear_profile_cache()
    reloaded = load_profile("generic_inventory_v1", profiles_dir=tmp_path)
    assert reloaded["document_title"] == "Título atualizado"


def test_load_profile_raises_not_found_for_unknown_id(tmp_path: Path) -> None:
    with pytest.raises(ProfileNotFoundError):
        load_profile("nao_existe_v1", profiles_dir=tmp_path)


def test_load_profile_rejects_invalid_profile_file_on_disk(tmp_path: Path) -> None:
    bad = _minimal_generic_profile()
    bad["validation_rules"][0]["auto_correct"] = True
    (tmp_path / "generic_inventory_v1.json").write_text(json.dumps(bad), encoding="utf-8")

    with pytest.raises(ProfileValidationError) as exc_info:
        load_profile("generic_inventory_v1", profiles_dir=tmp_path)

    assert "auto_correct" in str(exc_info.value)


def test_rejects_invalid_column_canonical_name_and_vision_values() -> None:
    bad_col = _minimal_generic_profile()
    bad_col["columns"][0]["canonical_name"] = "col_lower"
    with pytest.raises(ProfileValidationError) as exc_col:
        validate_profile_data(bad_col)
    assert "canonical_name" in str(exc_col.value)

    bad_vision = _minimal_generic_profile()
    bad_vision["layout"]["vision"]["margin_rotation_candidates"] = [45]
    with pytest.raises(ProfileValidationError) as exc_vis:
        validate_profile_data(bad_vision)
    assert "margin_rotation_candidates[0]" in str(exc_vis.value)


def test_profile_01_has_all_t14_adjustments() -> None:
    profile = load_profile("zootecnia_controle_semanal_v1", profiles_dir=PROFILES_DIR)

    assert profile["schema_version"] == "1.0"
    for key, expected_val in {
        "empty_ink_threshold": 0.01,
        "min_cell_px": 12,
        "multi_table_min_area_ratio": 0.05,
        "margin_rotation_candidates": [90, 270],
    }.items():
        assert profile["layout"]["vision"][key] == expected_val

    cols = {col["canonical_name"]: col for col in profile["columns"]}
    assert cols["GAIOLA"]["regex"] == r"^\d{1,3}$"
    assert cols["GAIOLA"]["required"] is True
    assert cols["N_AVES"]["range"] == {"min": 0, "max": 20}
    assert cols["N_AVES"]["required"] is True

    ovos_int_tally = cols["OVOS_INT"]["tally_rules"]
    assert ovos_int_tally["stroke_values"]["square_plus_stroke"] == 5
    assert "square_plus_stroke" not in ovos_int_tally

    ovos_queb_tally = cols["OVOS_QUEB"]["tally_rules"]
    assert ovos_queb_tally["stroke_values"]["square_plus_stroke"] == 5

    assert cols["AVES_MORTAS"]["required"] is False
    assert profile["jev"] == {
        "enabled": True,
        "granularity": "row",
        "question_templates": ["value_plausible", "column_consistent"],
    }


def test_vision_thresholds_schema_validation_and_profile_01_t2_9() -> None:
    profile = load_profile("zootecnia_controle_semanal_v1", profiles_dir=PROFILES_DIR)
    assert profile["layout"]["vision"] == {
        "empty_ink_threshold": 0.01,
        "min_cell_px": 12,
        "multi_table_min_area_ratio": 0.05,
        "margin_rotation_candidates": [90, 270],
        "cell_padding_px": 3,
        "max_long_edge_px": 2500,
        "row_projection_ratio_threshold": 0.35,
        "col_projection_ratio_threshold": 0.30,
        "ink_inner_margin_ratio": 0.12,
        "ink_min_std_dev": 12.0,
        "header_match_threshold": 0.80,
        "deskew_enabled": True,
        "deskew_min_angle_deg": 0.25,
        "deskew_max_angle_deg": 15.0,
        "outside_grid_ink_threshold": 0.015,
        "auto_orientation_enabled": True,
        "orientation_confidence_threshold": 0.70,
    }

    valid = _minimal_generic_profile()
    valid["layout"]["vision"].update(
        {
            "cell_padding_px": 4,
            "max_long_edge_px": 2000,
            "row_projection_ratio_threshold": 0.4,
            "col_projection_ratio_threshold": 0.25,
            "ink_inner_margin_ratio": 0.15,
            "ink_min_std_dev": 8.0,
            "header_match_threshold": 0.75,
            "deskew_enabled": False,
            "deskew_min_angle_deg": 0.5,
            "deskew_max_angle_deg": 12.0,
            "outside_grid_ink_threshold": 0.02,
            "auto_orientation_enabled": False,
            "orientation_confidence_threshold": 0.65,
        }
    )
    validate_profile_data(valid)

    invalid_vision_cases = [
        ("cell_padding_px", -1),
        ("max_long_edge_px", 99),
        ("row_projection_ratio_threshold", 0.0),
        ("row_projection_ratio_threshold", 1.1),
        ("col_projection_ratio_threshold", 0.0),
        ("col_projection_ratio_threshold", 1.1),
        ("ink_inner_margin_ratio", -0.01),
        ("ink_inner_margin_ratio", 0.5),
        ("ink_min_std_dev", -1.0),
        ("header_match_threshold", 0.0),
        ("header_match_threshold", 1.1),
        ("deskew_enabled", "true"),
        ("deskew_min_angle_deg", -0.1),
        ("deskew_min_angle_deg", 5.5),
        ("deskew_max_angle_deg", 0.5),
        ("deskew_max_angle_deg", 35.0),
        ("outside_grid_ink_threshold", 0.0),
        ("outside_grid_ink_threshold", 1.1),
        ("auto_orientation_enabled", "false"),
        ("orientation_confidence_threshold", -0.05),
        ("orientation_confidence_threshold", 1.05),
    ]
    for key, bad_val in invalid_vision_cases:
        bad = _minimal_generic_profile()
        bad["layout"]["vision"][key] = bad_val
        with pytest.raises(ProfileValidationError) as exc_info:
            validate_profile_data(bad)
        assert key in str(exc_info.value)


def test_few_shot_mosaic_asset_and_profile_reference_t3_5() -> None:
    """INV-04 / T3.5: mosaico few-shot das 6 notações versionado e referenciado em tally_rules."""
    import cv2
    import numpy as np

    from app.pipeline.tally_mosaic import (
        DEFAULT_TALLY_MOSAIC_PATH,
        generate_tally_few_shot_mosaic,
    )

    # 1. Schema rejeita few_shot_mosaic_path vazio ou propriedade desconhecida em tally_rules
    bad_empty_path = _minimal_generic_profile()
    bad_empty_path["columns"][1]["tally_rules"]["few_shot_mosaic_path"] = ""
    with pytest.raises(ProfileValidationError) as exc_empty:
        validate_profile_data(bad_empty_path)
    assert "few_shot_mosaic_path" in str(exc_empty.value)

    bad_unknown = _minimal_generic_profile()
    bad_unknown["columns"][1]["tally_rules"]["extra_unknown_key"] = 1
    with pytest.raises(ProfileValidationError) as exc_unk:
        validate_profile_data(bad_unknown)
    assert "extra_unknown_key" in str(exc_unk.value)

    # 2. Perfil #01 referencia o mosaico versionado em todas as colunas vlm_tally
    profile = load_profile("zootecnia_controle_semanal_v1", profiles_dir=PROFILES_DIR)
    vlm_cols = [c for c in profile["columns"] if c["extractor"] == "vlm_tally"]
    assert {c["canonical_name"] for c in vlm_cols} == {"OVOS_INT", "OVOS_QUEB"}
    for col in vlm_cols:
        rel_path = col["tally_rules"]["few_shot_mosaic_path"]
        assert rel_path == "profiles/assets/tally_few_shot_v1.png"
        resolved = (BACKEND_DIR / rel_path).resolve()
        assert resolved == DEFAULT_TALLY_MOSAIC_PATH.resolve()
        assert resolved.is_file()

    # 3. Asset PNG válido, decodificável e determinístico
    raw_bytes = DEFAULT_TALLY_MOSAIC_PATH.read_bytes()
    assert raw_bytes.startswith(b"\x89PNG\r\n\x1a\n")

    decoded = cv2.imdecode(np.frombuffer(raw_bytes, np.uint8), cv2.IMREAD_COLOR)
    imread_img = cv2.imread(str(DEFAULT_TALLY_MOSAIC_PATH), cv2.IMREAD_COLOR)
    assert decoded is not None and imread_img is not None
    assert np.array_equal(decoded, imread_img)
    height, width = decoded.shape[:2]
    assert width == 720 and height == 160

    generated_1 = generate_tally_few_shot_mosaic()
    generated_2 = generate_tally_few_shot_mosaic()
    assert np.array_equal(generated_1, generated_2)
    assert np.array_equal(decoded, generated_1)

    # 4. 6 quadros distintos com tinta desenhada (incluindo 6º quadro □ | = 5)
    panel_w = width // 6
    glyph_panels = []
    for idx in range(6):
        x1 = idx * panel_w + 6
        x2 = (idx + 1) * panel_w - 6
        glyph_roi = decoded[18:100, x1:x2]
        gray = cv2.cvtColor(glyph_roi, cv2.COLOR_BGR2GRAY)
        ink_pixels = int(np.count_nonzero(gray < 120))
        assert ink_pixels > 50, f"Quadro {idx + 1} sem desenho legível"
        glyph_panels.append(glyph_roi)

    for i in range(6):
        for j in range(i + 1, 6):
            assert not np.array_equal(glyph_panels[i], glyph_panels[j]), (
                f"Quadros {i + 1} e {j + 1} não devem ser idênticos"
            )

    # 6º quadro (□ |) tem tanto o quadrado à esquerda quanto o traço à direita separados
    sixth = glyph_panels[5]
    sixth_gray = cv2.cvtColor(sixth, cv2.COLOR_BGR2GRAY)
    mid_x = sixth_gray.shape[1] // 2 + 12
    assert np.count_nonzero(sixth_gray[:, :mid_x] < 120) > 100
    assert np.count_nonzero(sixth_gray[:, mid_x:] < 120) > 40


@pytest.mark.parametrize(
    "malicious_expr",
    [
        "__import__('os').system('id')",
        "QTD_CONTADA.__class__",
        "QTD_CONTADA ** 99",
        "COL_DESCONHECIDA > 1",
    ],
)
def test_profile_loader_rejects_malicious_or_unknown_rule_expression_t4_1(
    malicious_expr: str, tmp_path: Path
) -> None:
    """INV-06 / T4.1: expressões maliciosas ou colunas desconhecidas falham no carregamento."""
    bad = _minimal_generic_profile()
    bad["validation_rules"][0]["expression"] = malicious_expr

    with pytest.raises(ProfileValidationError) as exc_info:
        validate_profile_data(bad)
    assert "validation_rules[0].expression" in str(exc_info.value)

    bad_path = tmp_path / "generic_inventory_v1.json"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ProfileValidationError):
        load_profile("generic_inventory_v1", profiles_dir=tmp_path)


def test_profile_01_validation_rules_pass_rule_engine_ast_whitelist_t4_1() -> None:
    """Perfil #01 passa na validação AST whitelist com todas as regras válidas."""
    profile = load_profile("zootecnia_controle_semanal_v1", profiles_dir=PROFILES_DIR)
    assert len(profile["validation_rules"]) == 2


def test_validate_profile_data_semantic_checks_t7_11() -> None:
    """T7.11: detecta colunas/regras duplicadas, regex inválida, range invertido e fixed sem linhas."""
    dup_col = _minimal_generic_profile()
    dup_col["columns"].append(copy.deepcopy(dup_col["columns"][0]))
    with pytest.raises(ProfileValidationError) as exc_dup_col:
        validate_profile_data(dup_col)
    assert any("columns[2].canonical_name" in err for err in exc_dup_col.value.errors)

    dup_rule = _minimal_generic_profile()
    dup_rule["validation_rules"].append(copy.deepcopy(dup_rule["validation_rules"][0]))
    with pytest.raises(ProfileValidationError) as exc_dup_rule:
        validate_profile_data(dup_rule)
    assert any("validation_rules[1].rule_id" in err for err in exc_dup_rule.value.errors)

    bad_col_regex = _minimal_generic_profile()
    bad_col_regex["columns"][0]["regex"] = "[unclosed"
    with pytest.raises(ProfileValidationError) as exc_col_re:
        validate_profile_data(bad_col_regex)
    assert any("columns[0].regex" in err for err in exc_col_re.value.errors)

    bad_meta_regex = _minimal_generic_profile()
    bad_meta_regex["layout"]["peripheral_metadata"][0]["regex"] = "(unclosed"
    with pytest.raises(ProfileValidationError) as exc_meta_re:
        validate_profile_data(bad_meta_regex)
    assert any("layout.peripheral_metadata[0].regex" in err for err in exc_meta_re.value.errors)

    bad_range = _minimal_generic_profile()
    bad_range["columns"][1]["range"] = {"min": 20, "max": 5}
    with pytest.raises(ProfileValidationError) as exc_range:
        validate_profile_data(bad_range)
    assert any("columns[1].range" in err for err in exc_range.value.errors)

    bad_fixed = _minimal_generic_profile()
    bad_fixed["layout"]["row_mode"] = "fixed"
    bad_fixed["layout"]["expected_rows_per_block"] = None
    with pytest.raises(ProfileValidationError) as exc_fixed:
        validate_profile_data(bad_fixed)
    assert any("layout.expected_rows_per_block" in err for err in exc_fixed.value.errors)


def test_save_profile_persists_atomically_and_blocks_collisions_t7_11(tmp_path: Path) -> None:
    """T7.11 / INV-02, INV-04, INV-06, INV-09, INV-11: salvar perfil novo sem sobrescrever existentes."""
    profile = _minimal_generic_profile()
    summary = save_profile(profile, profiles_dir=tmp_path)

    assert summary.profile_id == "generic_inventory_v1"
    assert summary.columns == ["ITEM_ID", "QTD_CONTADA"]
    saved_path = tmp_path / "generic_inventory_v1.json"
    assert saved_path.is_file()

    loaded, sha256_hex = get_profile_with_hash("generic_inventory_v1", profiles_dir=tmp_path)
    assert loaded == profile
    assert len(sha256_hex) == 64

    # Colisão direta pelo mesmo profile_id
    with pytest.raises(ProfileAlreadyExistsError):
        save_profile(profile, profiles_dir=tmp_path)

    # Colisão mesmo quando o arquivo existente tem nome diferente do profile_id
    other_dir = tmp_path / "alt"
    other_dir.mkdir()
    (other_dir / "nome_legado.json").write_text(json.dumps(profile), encoding="utf-8")
    with pytest.raises(ProfileAlreadyExistsError):
        save_profile(profile, profiles_dir=other_dir)
    assert not (other_dir / "generic_inventory_v1.json").exists()

    # Perfil inválido (INV-02 auto_correct=True ou INV-06 AST maliciosa) não grava em disco
    invalid_auto = _minimal_generic_profile()
    invalid_auto["profile_id"] = "bad_auto_v1"
    invalid_auto["validation_rules"][0]["auto_correct"] = True
    with pytest.raises(ProfileValidationError):
        save_profile(invalid_auto, profiles_dir=tmp_path)
    assert not (tmp_path / "bad_auto_v1.json").exists()

    invalid_ast = _minimal_generic_profile()
    invalid_ast["profile_id"] = "bad_ast_v1"
    invalid_ast["validation_rules"][0]["expression"] = "__import__('os').system('id')"
    with pytest.raises(ProfileValidationError):
        save_profile(invalid_ast, profiles_dir=tmp_path)
    assert not (tmp_path / "bad_ast_v1.json").exists()





