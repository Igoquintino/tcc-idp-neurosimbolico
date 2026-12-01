import copy

import pytest
from app.pipeline.rule_engine import (
    CompiledRule,
    RuleSyntaxError,
    build_row_context,
    compile_rule_expression,
    evaluate_expression,
    evaluate_row_rules,
    validate_rule_expression,
)
from app.schemas import CellResult, RowResult


def _make_cell(
    col: str,
    *,
    raw_value: str | None = None,
    parsed_value: float | str | None = None,
    human_value: float | str | None = None,
    subgroups_detected: int | None = None,
) -> CellResult:
    return CellResult(
        cell_id=f"b1-r1-{col}",
        column=col,
        raw_value=raw_value,
        parsed_value=parsed_value,
        human_value=human_value,
        extractor_used="ppocr_onnx",
        confidence=0.95,
        needs_review=False,
        subgroups_detected=subgroups_detected,
        crop_coordinates=(0, 0, 50, 50),
    )


def test_valid_expressions_including_profile_01_and_chained_comparisons() -> None:
    """Aceita expressões válidas da gramática doc 03 §3, incluindo Perfil #01 e comparações encadeadas."""
    compiled_sum = compile_rule_expression("(COL_A + COL_B) > COL_C")
    assert isinstance(compiled_sum, CompiledRule)
    assert compiled_sum.referenced_identifiers == frozenset({"COL_A", "COL_B", "COL_C"})
    assert evaluate_expression(compiled_sum, {"COL_A": 5, "COL_B": 3, "COL_C": 6}) is True
    assert evaluate_expression(compiled_sum, {"COL_A": 2, "COL_B": 3, "COL_C": 6}) is False

    assert evaluate_expression("COL_A_subgroups >= 3", {"COL_A_subgroups": 3}) is True
    assert evaluate_expression("COL_A_subgroups >= 3", {"COL_A_subgroups": 2}) is False

    # Comparações encadeadas, subtração, unário negativo, decimais e conectores and/or
    assert evaluate_expression("0 <= COL_A <= 20", {"COL_A": 12}) is True
    assert evaluate_expression("0 <= COL_A <= 20", {"COL_A": 25}) is False
    assert evaluate_expression("(COL_A - COL_B) == -1", {"COL_A": 4, "COL_B": 5}) is True
    assert evaluate_expression("(COL_A + 1.5) != 3.0", {"COL_A": 1.5}) is False
    assert (
        evaluate_expression("(COL_A > 5) and (COL_B <= 10)", {"COL_A": 6, "COL_B": 10})
        is True
    )
    assert (
        evaluate_expression("(COL_A > 5) or (COL_B > 5)", {"COL_A": 1, "COL_B": 6})
        is True
    )
    assert (
        evaluate_expression("(COL_A > 5) or (COL_B > 5)", {"COL_A": 1, "COL_B": 2})
        is False
    )


@pytest.mark.parametrize(
    "bad_expr",
    [
        "__import__('os').system('id')",
        "eval('1 + 1')",
        "exec('x = 1')",
        "open('/etc/passwd')",
        "COL_A.__class__.__base__",
        "COL_A.real",
        "COL_A[0]",
        "(lambda x: x)(1)",
        "[x for x in (1, 2)]",
        "COL_A ** 999999",
        "COL_A * 2 > 10",
        "COL_A / 2 > 1",
        "True",
        "'abc' == 'abc'",
        "COL_A == None",
        "not (COL_A > 1)",
        "__builtins__ == 1",
        "COL_A + COL_B",  # aritmética pura sem comparação booleana
        "",
        "   ",
        "COL_A >",  # erro de sintaxe
        " + ".join(["COL_A"] * 40) + " > 0",  # excesso de nós AST (> 64)
        "COL_A > " + ("1" * 520),  # excesso de caracteres (> 512)
    ],
)
def test_rejects_malicious_and_disallowed_ast_nodes_inv06(bad_expr: str) -> None:
    """INV-06: nenhum nó fora da whitelist ou vetor de injeção/DoS é aceito."""
    with pytest.raises(RuleSyntaxError):
        validate_rule_expression(bad_expr)


def test_allowed_columns_validation_supports_col_and_col_subgroups() -> None:
    """Valida nomes referenciados contra colunas do perfil (incluindo sufixo _subgroups)."""
    allowed = {"COL_A", "COL_B"}

    rule_ok = validate_rule_expression(
        "(COL_A + COL_B) > 5 and COL_A_subgroups >= 3",
        allowed_columns=allowed,
    )
    assert rule_ok.referenced_identifiers == frozenset({"COL_A", "COL_B", "COL_A_subgroups"})

    for bad in (
        "COL_X > 1",
        "COL_X_subgroups >= 2",
        "_subgroups >= 1",
        "COL_A_extra > 0",
    ):
        with pytest.raises(RuleSyntaxError):
            validate_rule_expression(bad, allowed_columns=allowed)


def test_three_valued_logic_with_none_operands_inv06() -> None:
    """INV-06 / INV-03: operando None propaga None (lógica de 3 valores), nunca False silencioso."""
    assert evaluate_expression("(COL_A + COL_B) > COL_C", {"COL_A": None, "COL_B": 3, "COL_C": 5}) is None
    assert evaluate_expression("(COL_A + COL_B) > COL_C", {"COL_A": 4, "COL_B": 3, "COL_C": None}) is None
    assert evaluate_expression("COL_A_subgroups >= 3", {"COL_A_subgroups": None}) is None
    assert evaluate_expression("COL_A > 1", {}) is None

    # Booleano ou string ou NaN no contexto é tratado como não numérico -> None
    assert evaluate_expression("COL_A > 0", {"COL_A": True}) is None
    assert evaluate_expression("COL_A > 0", {"COL_A": "texto"}) is None
    assert evaluate_expression("COL_A > 0", {"COL_A": float("nan")}) is None

    # Conectores and / or na lógica de Kleene (3 valores)
    assert evaluate_expression("(COL_A > 5) and (COL_B > 5)", {"COL_A": 10, "COL_B": None}) is None
    assert evaluate_expression("(COL_A > 5) and (COL_B > 5)", {"COL_A": 1, "COL_B": None}) is False
    assert evaluate_expression("(COL_A > 5) or (COL_B > 5)", {"COL_A": 10, "COL_B": None}) is True
    assert evaluate_expression("(COL_A > 5) or (COL_B > 5)", {"COL_A": 1, "COL_B": None}) is None


def test_evaluate_row_rules_emits_rule_alerts_and_never_mutates_row_inv01_inv02_inv03_inv10() -> None:
    """INV-01 / INV-02 / INV-03 / INV-10: só alerta com source='rule', nunca muta RowResult/raw_value."""
    row = RowResult(
        row_index=1,
        cells={
            "COL_A": _make_cell("COL_A", raw_value="7", parsed_value=7, subgroups_detected=3),
            "COL_B": _make_cell("COL_B", raw_value="2", parsed_value=2, subgroups_detected=1),
            "COL_C": _make_cell("COL_C", raw_value="6", parsed_value=6),
            "COL_D": _make_cell("COL_D", raw_value="???", parsed_value=None),
        },
    )
    snapshot_before = copy.deepcopy(row.model_dump())

    ctx = build_row_context(row)
    assert ctx["COL_A"] == 7
    assert ctx["COL_A_subgroups"] == 3
    assert ctx["COL_D"] is None

    rules = [
        {
            "rule_id": "soma_excede_limite",
            "expression": "(COL_A + COL_B) > COL_C",
            "severity": "warning",
            "auto_correct": False,
            "message": "Soma excede limite.",
        },
        {
            "rule_id": "multiplos_subgrupos",
            "expression": "COL_A_subgroups >= 3",
            "severity": "warning",
            "auto_correct": False,
            "message": "Muitos subgrupos.",
        },
        {
            "rule_id": "nao_dispara",
            "expression": "COL_B > 10",
            "severity": "warning",
            "auto_correct": False,
            "message": "Não deve disparar.",
        },
        {
            "rule_id": "depende_de_celula_ilegivel",
            "expression": "COL_D > 0",
            "severity": "warning",
            "auto_correct": False,
            "message": "Não avaliável pois COL_D é None.",
        },
    ]

    alerts = evaluate_row_rules(row, rules, allowed_columns={"COL_A", "COL_B", "COL_C", "COL_D"})

    assert [a.rule_id for a in alerts] == [
        "soma_excede_limite",
        "multiplos_subgrupos",
        "rule_not_evaluable",
    ]
    assert all(a.source == "rule" for a in alerts)
    assert all(a.severity == "warning" for a in alerts)
    assert "depende_de_celula_ilegivel" in alerts[2].message

    # Propriedade INV-01: RowResult e raw_value rigorosamente intactos
    assert row.model_dump() == snapshot_before

    # Defesa em profundidade INV-02: auto_correct != False deve falhar
    with pytest.raises(ValueError, match="auto_correct"):
        evaluate_row_rules(
            row,
            [
                {
                    "rule_id": "ilegal",
                    "expression": "COL_A > 1",
                    "severity": "warning",
                    "auto_correct": True,
                    "message": "Proibido.",
                }
            ],
        )
