import ast
import math
import re
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Any

from app.schemas import Alert, RowResult

MAX_EXPRESSION_LENGTH = 512
MAX_AST_NODES = 64

_SUBGROUPS_SUFFIX = "_subgroups"
_IDENTIFIER_RE = re.compile(r"^[A-Z][A-Z0-9_]*(?:_subgroups)?$")

_ALLOWED_BINOPS = (ast.Add, ast.Sub)
_ALLOWED_UNARYOPS = (ast.UAdd, ast.USub)
_ALLOWED_CMPOPS = (ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq)
_ALLOWED_BOOLOPS = (ast.And, ast.Or)


class RuleSyntaxError(ValueError):
    """Erro levantado quando uma expressão de regra viola a AST whitelist (INV-06)."""


@dataclass(frozen=True)
class CompiledRule:
    """AST validado e imutável de uma expressão de regra do perfil."""

    expression: str
    tree: ast.Expression
    referenced_identifiers: frozenset[str]


def _is_valid_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _validate_identifier(
    name: str,
    allowed_columns: AbstractSet[str] | None,
) -> None:
    if name.startswith("__") or name.endswith("__") or not _IDENTIFIER_RE.match(name):
        raise RuleSyntaxError(
            f"Identificador não permitido na expressão de regra: {name!r} (INV-06)."
        )
    if allowed_columns is not None:
        base_col = (
            name.removesuffix(_SUBGROUPS_SUFFIX)
        )
        if not base_col or base_col not in allowed_columns:
            raise RuleSyntaxError(
                f"Identificador {name!r} não corresponde a nenhuma coluna declarada no perfil."
            )


def _validate_numeric_node(
    node: ast.AST,
    *,
    allowed_columns: AbstractSet[str] | None,
    identifiers: set[str],
) -> None:
    if isinstance(node, ast.Constant):
        if not _is_valid_number(node.value):
            raise RuleSyntaxError(
                f"Constante não numérica ou inválida na expressão: {node.value!r} (INV-06)."
            )
        return

    if isinstance(node, ast.Name):
        if not isinstance(node.ctx, ast.Load):
            raise RuleSyntaxError("Apenas leitura de identificadores é permitida (INV-06).")
        _validate_identifier(node.id, allowed_columns)
        identifiers.add(node.id)
        return

    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, _ALLOWED_UNARYOPS):
            raise RuleSyntaxError(
                f"Operador unário não permitido: {type(node.op).__name__} (INV-06)."
            )
        _validate_numeric_node(
            node.operand,
            allowed_columns=allowed_columns,
            identifiers=identifiers,
        )
        return

    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, _ALLOWED_BINOPS):
            raise RuleSyntaxError(
                f"Operador binário não permitido: {type(node.op).__name__} (INV-06)."
            )
        _validate_numeric_node(
            node.left,
            allowed_columns=allowed_columns,
            identifiers=identifiers,
        )
        _validate_numeric_node(
            node.right,
            allowed_columns=allowed_columns,
            identifiers=identifiers,
        )
        return

    raise RuleSyntaxError(
        f"Nó AST não permitido em termo numérico: {type(node).__name__} (INV-06)."
    )


def _validate_boolean_node(
    node: ast.AST,
    *,
    allowed_columns: AbstractSet[str] | None,
    identifiers: set[str],
) -> None:
    if isinstance(node, ast.BoolOp):
        if not isinstance(node.op, _ALLOWED_BOOLOPS):
            raise RuleSyntaxError(
                f"Operador lógico não permitido: {type(node.op).__name__} (INV-06)."
            )
        if len(node.values) < 2:
            raise RuleSyntaxError("Operador lógico requer ao menos 2 operandos.")
        for child in node.values:
            _validate_boolean_node(
                child,
                allowed_columns=allowed_columns,
                identifiers=identifiers,
            )
        return

    if isinstance(node, ast.Compare):
        if not node.ops or len(node.ops) != len(node.comparators):
            raise RuleSyntaxError("Comparação malformada na expressão.")
        for op in node.ops:
            if not isinstance(op, _ALLOWED_CMPOPS):
                raise RuleSyntaxError(
                    f"Operador de comparação não permitido: {type(op).__name__} (INV-06)."
                )
        _validate_numeric_node(
            node.left,
            allowed_columns=allowed_columns,
            identifiers=identifiers,
        )
        for comp in node.comparators:
            _validate_numeric_node(
                comp,
                allowed_columns=allowed_columns,
                identifiers=identifiers,
            )
        return

    raise RuleSyntaxError(
        f"Expressão de regra deve ser uma comparação ou combinação lógica (and/or), "
        f"recebido {type(node).__name__} (INV-06)."
    )


def validate_rule_expression(
    expression: str,
    *,
    allowed_columns: AbstractSet[str] | None = None,
) -> CompiledRule:
    """
    Faz parse e valida uma expressão de regra contra a AST whitelist estrita (doc 03 §3 / INV-06).
    Rejeita qualquer nó fora da gramática segura (chamadas, atributos, subscripts, lambdas, etc.).
    """
    if not isinstance(expression, str) or not expression.strip():
        raise RuleSyntaxError("Expressão de regra não pode ser vazia.")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise RuleSyntaxError(
            f"Expressão excede limite máximo de {MAX_EXPRESSION_LENGTH} caracteres (INV-06)."
        )

    try:
        parsed = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        raise RuleSyntaxError(f"Erro de sintaxe na expressão de regra: {exc.msg}") from exc

    node_count = sum(1 for _ in ast.walk(parsed))
    if node_count > MAX_AST_NODES:
        raise RuleSyntaxError(
            f"Expressão excede limite máximo de {MAX_AST_NODES} nós AST ({node_count}) (INV-06)."
        )

    identifiers: set[str] = set()
    _validate_boolean_node(
        parsed.body,
        allowed_columns=allowed_columns,
        identifiers=identifiers,
    )
    return CompiledRule(
        expression=expression.strip(),
        tree=parsed,
        referenced_identifiers=frozenset(identifiers),
    )


compile_rule_expression = validate_rule_expression


def _eval_numeric_node(
    node: ast.AST,
    context: Mapping[str, Any],
) -> int | float | None:
    if isinstance(node, ast.Constant):
        if _is_valid_number(node.value):
            return node.value
        return None

    if isinstance(node, ast.Name):
        raw = context.get(node.id)
        return raw if _is_valid_number(raw) else None

    if isinstance(node, ast.UnaryOp):
        val = _eval_numeric_node(node.operand, context)
        if val is None:
            return None
        if isinstance(node.op, ast.UAdd):
            return +val
        if isinstance(node.op, ast.USub):
            return -val
        raise RuleSyntaxError(f"Operador unário não suportado: {type(node.op).__name__}")

    if isinstance(node, ast.BinOp):
        left = _eval_numeric_node(node.left, context)
        right = _eval_numeric_node(node.right, context)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        raise RuleSyntaxError(f"Operador binário não suportado: {type(node.op).__name__}")

    raise RuleSyntaxError(f"Nó numérico não suportado: {type(node).__name__}")


def _compare_pair(op: ast.cmpop, left: float, right: float) -> bool:
    if isinstance(op, ast.Lt):
        return left < right
    if isinstance(op, ast.LtE):
        return left <= right
    if isinstance(op, ast.Gt):
        return left > right
    if isinstance(op, ast.GtE):
        return left >= right
    if isinstance(op, ast.Eq):
        return left == right
    if isinstance(op, ast.NotEq):
        return left != right
    raise RuleSyntaxError(f"Operador de comparação não suportado: {type(op).__name__}")


def _eval_boolean_node(
    node: ast.AST,
    context: Mapping[str, Any],
) -> bool | None:
    if isinstance(node, ast.Compare):
        left_val = _eval_numeric_node(node.left, context)
        if left_val is None:
            return None
        curr = left_val
        for op, comp_node in zip(node.ops, node.comparators, strict=True):
            right_val = _eval_numeric_node(comp_node, context)
            if right_val is None:
                return None
            if not _compare_pair(op, curr, right_val):
                return False
            curr = right_val
        return True

    if isinstance(node, ast.BoolOp):
        results = [_eval_boolean_node(child, context) for child in node.values]
        if isinstance(node.op, ast.And):
            if any(res is False for res in results):
                return False
            if any(res is None for res in results):
                return None
            return True
        if isinstance(node.op, ast.Or):
            if any(res is True for res in results):
                return True
            if any(res is None for res in results):
                return None
            return False
        raise RuleSyntaxError(f"Operador lógico não suportado: {type(node.op).__name__}")

    raise RuleSyntaxError(f"Nó booleano não suportado: {type(node).__name__}")


def evaluate_expression(
    expression: str | CompiledRule,
    context: Mapping[str, Any],
    *,
    allowed_columns: AbstractSet[str] | None = None,
) -> bool | None:
    """
    Avalia uma expressão compilada (ou string validada) em lógica de 3 valores:
    retorna `True`, `False` ou `None` quando algum operando necessário for ausente/inválido.
    """
    compiled = (
        expression
        if isinstance(expression, CompiledRule)
        else validate_rule_expression(expression, allowed_columns=allowed_columns)
    )
    return _eval_boolean_node(compiled.tree.body, context)


def build_row_context(row: RowResult) -> dict[str, int | float | None]:
    """
    Extrai o contexto numérico somente-leitura de uma `RowResult` para avaliação de regras,
    expondo `COL` (`parsed_value` numérico) e `COL_subgroups` (`subgroups_detected`).
    Nunca altera `raw_value`, `parsed_value` ou `human_value` (INV-01).
    """
    context: dict[str, int | float | None] = {}
    for col_name, cell in row.cells.items():
        val = cell.parsed_value
        context[col_name] = val if _is_valid_number(val) else None
        sub = cell.subgroups_detected
        context[f"{col_name}{_SUBGROUPS_SUFFIX}"] = (
            sub if _is_valid_number(sub) else None
        )
    return context


def evaluate_row_rules(
    row: RowResult,
    validation_rules: Sequence[Mapping[str, Any]],
    *,
    allowed_columns: AbstractSet[str] | None = None,
) -> list[Alert]:
    """
    Avalia todas as regras simbólicas de linha sobre `row` sem mutar células (INV-01/INV-02).
    - Resultado `True` -> emite alerta configurado da regra com `source="rule"`.
    - Resultado `None` -> emite `Alert(rule_id="rule_not_evaluable", severity="warning", source="rule")`.
    - Resultado `False` -> nenhum alerta.
    """
    context = build_row_context(row)
    alerts: list[Alert] = []

    for rule in validation_rules:
        if rule.get("auto_correct", False) is not False:
            raise ValueError(
                f"Regra {rule.get('rule_id')!r} com auto_correct != False viola INV-02."
            )
        rule_id = str(rule["rule_id"])
        expression = str(rule["expression"])
        severity = rule.get("severity", "warning")
        message = str(rule.get("message", ""))

        outcome = evaluate_expression(
            expression,
            context,
            allowed_columns=allowed_columns,
        )
        if outcome is True:
            alerts.append(
                Alert(
                    rule_id=rule_id,
                    severity=severity,
                    source="rule",
                    message=message,
                )
            )
        elif outcome is None:
            alerts.append(
                Alert(
                    rule_id="rule_not_evaluable",
                    severity="warning",
                    source="rule",
                    message=(
                        f"Regra '{rule_id}' não pôde ser avaliada por operando ausente ou não numérico."
                    ),
                )
            )

    return alerts
