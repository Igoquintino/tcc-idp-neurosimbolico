import hashlib
import json
import logging
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from app.pipeline.rule_engine import RuleSyntaxError, validate_rule_expression
from app.schemas import ProfileSummary

logger = logging.getLogger(__name__)

DEFAULT_PROFILES_DIR = Path(__file__).resolve().parents[2] / "profiles"
DEFAULT_SCHEMA_PATH = DEFAULT_PROFILES_DIR / "profile.schema.json"

_PROFILE_CACHE: dict[tuple[Path, str], tuple[dict[str, Any], str]] = {}
_SCHEMA_CACHE: dict[Path, dict[str, Any]] = {}


class ProfileNotFoundError(FileNotFoundError):
    """Erro levantado quando o perfil solicitado não é encontrado."""


class ProfileAlreadyExistsError(FileExistsError):
    """Erro levantado ao tentar salvar um perfil com `profile_id` já existente (INV-09)."""


class ProfileValidationError(ValueError):
    """Erro levantado quando um perfil viola o contrato de `profile.schema.json`."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = list(errors)
        joined = "; ".join(self.errors) if self.errors else "Perfil inválido."
        super().__init__(f"Perfil inválido: {joined}")


def clear_profile_cache() -> None:
    """Limpa o cache em memória de perfis e schemas."""
    _PROFILE_CACHE.clear()
    _SCHEMA_CACHE.clear()


def load_profile_schema(schema_path: Path | None = None) -> dict[str, Any]:
    """Carrega o JSON Schema de validação de perfis."""
    resolved = (schema_path or DEFAULT_SCHEMA_PATH).resolve()
    if resolved in _SCHEMA_CACHE:
        return _SCHEMA_CACHE[resolved]
    if not resolved.is_file():
        raise FileNotFoundError(f"Schema de perfil não encontrado em '{resolved}'.")
    schema = json.loads(resolved.read_text(encoding="utf-8"))
    _SCHEMA_CACHE[resolved] = schema
    return schema


def _join_path(base: str, key: str) -> str:
    return key if not base else f"{base}.{key}"


def _matches_json_type(value: Any, json_type: str) -> bool:
    if json_type == "object":
        return isinstance(value, dict)
    if json_type == "array":
        return isinstance(value, list)
    if json_type == "string":
        return isinstance(value, str)
    if json_type == "boolean":
        return isinstance(value, bool)
    if json_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if json_type == "number":
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
        )
    if json_type == "null":
        return value is None
    return False


def _same_typed_value(left: Any, right: Any) -> bool:
    return isinstance(left, bool) == isinstance(right, bool) and left == right


def _validate_node(
    value: Any,
    schema: dict[str, Any],
    path: str,
    errors: list[str],
) -> None:
    display_path = path or "$"

    expected_type = schema.get("type")
    if expected_type is not None:
        allowed_types = (
            [expected_type] if isinstance(expected_type, str) else list(expected_type)
        )
        if not any(_matches_json_type(value, t) for t in allowed_types):
            errors.append(
                f"{display_path}: expected type {expected_type!r}, got {type(value).__name__}"
            )
            return

    if "const" in schema:
        expected_const = schema["const"]
        if not _same_typed_value(value, expected_const):
            errors.append(
                f"{display_path}: expected const {expected_const!r}, got {value!r}"
            )

    if "enum" in schema:
        allowed_values = schema["enum"]
        if not any(_same_typed_value(value, item) for item in allowed_values):
            errors.append(
                f"{display_path}: value {value!r} not in enum {allowed_values!r}"
            )

    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(
                f"{display_path}: length {len(value)} < minLength {schema['minLength']}"
            )
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            errors.append(
                f"{display_path}: {value!r} does not match pattern {schema['pattern']!r}"
            )

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(
                f"{display_path}: {value} < minimum {schema['minimum']}"
            )
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(
                f"{display_path}: {value} > maximum {schema['maximum']}"
            )

    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(
                f"{display_path}: {len(value)} items < minItems {schema['minItems']}"
            )
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(value):
                _validate_node(item, item_schema, f"{path}[{idx}]", errors)

    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for req_key in schema.get("required", []):
            if req_key not in value:
                errors.append(
                    f"{_join_path(path, req_key)}: missing required property {req_key!r}"
                )

        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in properties:
                    errors.append(
                        f"{_join_path(path, key)}: unknown property {key!r}"
                    )

        for key, prop_schema in properties.items():
            if key in value:
                _validate_node(value[key], prop_schema, _join_path(path, key), errors)


def validate_profile_data(
    data: dict[str, Any], schema: dict[str, Any] | None = None
) -> None:
    """Valida um dicionário de perfil contra `profile.schema.json` e a AST whitelist das regras."""
    resolved_schema = schema if schema is not None else load_profile_schema()
    errors: list[str] = []
    _validate_node(data, resolved_schema, "", errors)

    if isinstance(data, dict):
        layout = data.get("layout")
        if isinstance(layout, dict):
            if (
                layout.get("row_mode") == "fixed"
                and layout.get("expected_rows_per_block") is None
            ):
                errors.append(
                    "layout.expected_rows_per_block: required when row_mode is 'fixed'"
                )
            raw_meta = layout.get("peripheral_metadata")
            if isinstance(raw_meta, list):
                for idx, item in enumerate(raw_meta):
                    if isinstance(item, dict) and isinstance(item.get("regex"), str) and item["regex"]:
                        try:
                            re.compile(item["regex"])
                        except re.error as exc:
                            errors.append(
                                f"layout.peripheral_metadata[{idx}].regex: invalid regex ({exc})"
                            )

        raw_columns = data.get("columns")
        seen_columns: set[str] = set()
        if isinstance(raw_columns, list):
            for idx, col in enumerate(raw_columns):
                if not isinstance(col, dict):
                    continue
                canonical = col.get("canonical_name")
                if isinstance(canonical, str):
                    if canonical in seen_columns:
                        errors.append(
                            f"columns[{idx}].canonical_name: duplicate column {canonical!r}"
                        )
                    seen_columns.add(canonical)
                col_regex = col.get("regex")
                if isinstance(col_regex, str) and col_regex:
                    try:
                        re.compile(col_regex)
                    except re.error as exc:
                        errors.append(f"columns[{idx}].regex: invalid regex ({exc})")
                col_range = col.get("range")
                if isinstance(col_range, dict):
                    r_min = col_range.get("min")
                    r_max = col_range.get("max")
                    if (
                        isinstance(r_min, (int, float))
                        and not isinstance(r_min, bool)
                        and isinstance(r_max, (int, float))
                        and not isinstance(r_max, bool)
                        and r_min > r_max
                    ):
                        errors.append(
                            f"columns[{idx}].range: min ({r_min}) > max ({r_max})"
                        )

        allowed_columns: set[str] | None = seen_columns if isinstance(raw_columns, list) else None
        raw_rules = data.get("validation_rules")
        seen_rule_ids: set[str] = set()
        if isinstance(raw_rules, list):
            for idx, rule in enumerate(raw_rules):
                if not isinstance(rule, dict):
                    continue
                rule_id = rule.get("rule_id")
                if isinstance(rule_id, str):
                    if rule_id in seen_rule_ids:
                        errors.append(
                            f"validation_rules[{idx}].rule_id: duplicate rule_id {rule_id!r}"
                        )
                    seen_rule_ids.add(rule_id)
                if isinstance(rule.get("expression"), str):
                    try:
                        validate_rule_expression(
                            rule["expression"],
                            allowed_columns=allowed_columns,
                        )
                    except RuleSyntaxError as exc:
                        errors.append(
                            f"validation_rules[{idx}].expression: {exc}"
                        )

    if errors:
        raise ProfileValidationError(errors)


def compute_profile_sha256(source: bytes | Path | dict[str, Any]) -> str:
    """Calcula SHA-256 hex digest determinístico do perfil (INV-09)."""
    if isinstance(source, Path):
        payload = source.read_bytes()
    elif isinstance(source, bytes):
        payload = source
    elif isinstance(source, dict):
        payload = json.dumps(
            source,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    else:
        raise TypeError(
            f"Tipo não suportado para hash de perfil: {type(source).__name__}"
        )
    return hashlib.sha256(payload).hexdigest()


def _iter_profile_files(target_dir: Path) -> list[Path]:
    return [
        path
        for path in sorted(target_dir.glob("*.json"))
        if path.is_file() and not path.name.endswith(".schema.json")
    ]


def _resolve_profile_file(profile_id: str, target_dir: Path) -> tuple[Path, bytes, dict[str, Any]]:
    if not profile_id or "/" in profile_id or "\\" in profile_id or ".." in profile_id:
        raise ProfileNotFoundError(f"Identificador de perfil inválido: {profile_id!r}")

    direct_candidate = (target_dir / f"{profile_id}.json").resolve()
    if (
        direct_candidate.parent == target_dir
        and direct_candidate.is_file()
        and not direct_candidate.name.endswith(".schema.json")
    ):
        raw_bytes = direct_candidate.read_bytes()
        try:
            parsed = json.loads(raw_bytes.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ProfileValidationError(
                [f"JSON inválido em '{direct_candidate.name}': {exc}"]
            ) from exc
        if isinstance(parsed, dict) and (
            parsed.get("profile_id") == profile_id or "profile_id" not in parsed
        ):
            return direct_candidate, raw_bytes, parsed

    for candidate in _iter_profile_files(target_dir):
        raw_bytes = candidate.read_bytes()
        try:
            parsed = json.loads(raw_bytes.decode("utf-8"))
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict) and parsed.get("profile_id") == profile_id:
            return candidate, raw_bytes, parsed

    raise ProfileNotFoundError(
        f"Perfil '{profile_id}' não encontrado em '{target_dir}'."
    )


def get_profile_with_hash(
    profile_id: str, profiles_dir: Path | None = None
) -> tuple[dict[str, Any], str]:
    """Carrega, valida e cacheia um perfil junto ao seu hash SHA-256 (INV-09)."""
    target_dir = (profiles_dir or DEFAULT_PROFILES_DIR).resolve()
    cache_key = (target_dir, profile_id)
    if cache_key in _PROFILE_CACHE:
        return _PROFILE_CACHE[cache_key]

    if not target_dir.is_dir():
        raise ProfileNotFoundError(
            f"Diretório de perfis não encontrado: '{target_dir}'."
        )

    _, raw_bytes, data = _resolve_profile_file(profile_id, target_dir)
    validate_profile_data(data)
    sha256_hex = compute_profile_sha256(raw_bytes)
    _PROFILE_CACHE[cache_key] = (data, sha256_hex)
    return data, sha256_hex


def load_profile(
    profile_id: str, profiles_dir: Path | None = None
) -> dict[str, Any]:
    """Carrega e valida um perfil pelo `profile_id`."""
    data, _ = get_profile_with_hash(profile_id, profiles_dir=profiles_dir)
    return data


def list_profiles(profiles_dir: Path | None = None) -> list[ProfileSummary]:
    """Lista `ProfileSummary` dos perfis válidos do diretório, ordenados por `profile_id`."""
    target_dir = (profiles_dir or DEFAULT_PROFILES_DIR).resolve()
    if not target_dir.is_dir():
        return []

    schema = load_profile_schema()
    summaries: list[ProfileSummary] = []

    for candidate in _iter_profile_files(target_dir):
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
            validate_profile_data(data, schema)
        except (json.JSONDecodeError, ProfileValidationError) as exc:
            logger.warning(
                "Ignorando arquivo de perfil inválido '%s': %s",
                candidate.name,
                exc,
            )
            continue

        summaries.append(
            ProfileSummary(
                profile_id=data["profile_id"],
                domain=data["domain"],
                document_title=data["document_title"],
                columns=[col["canonical_name"] for col in data["columns"]],
                export_mode=data["export_mode"],
            )
        )

    summaries.sort(key=lambda item: item.profile_id)
    return summaries


def save_profile(
    data: dict[str, Any], profiles_dir: Path | None = None
) -> ProfileSummary:
    """Valida e grava um novo perfil JSON atomicamente, bloqueando colisões de `profile_id` (INV-02/06/09/11)."""
    validate_profile_data(data)

    profile_id = data["profile_id"]
    if not profile_id or "/" in profile_id or "\\" in profile_id or ".." in profile_id:
        raise ProfileValidationError([f"profile_id inválido: {profile_id!r}"])

    target_dir = (profiles_dir or DEFAULT_PROFILES_DIR).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    target_path = (target_dir / f"{profile_id}.json").resolve()
    if target_path.parent != target_dir or target_path.name.endswith(".schema.json"):
        raise ProfileValidationError([f"Caminho de perfil inválido para {profile_id!r}."])

    if target_path.exists():
        raise ProfileAlreadyExistsError(
            f"Perfil '{profile_id}' já existe. Crie uma nova versão (ex.: _v2) para preservar rastreabilidade."
        )

    for existing in _iter_profile_files(target_dir):
        try:
            parsed = json.loads(existing.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict) and parsed.get("profile_id") == profile_id:
            raise ProfileAlreadyExistsError(
                f"Perfil '{profile_id}' já existe em '{existing.name}'. Crie uma nova versão para preservar rastreabilidade."
            )

    serialized = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target_dir,
            prefix=f".{profile_id}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    for key in [k for k in _PROFILE_CACHE if k[0] == target_dir]:
        _PROFILE_CACHE.pop(key, None)

    return ProfileSummary(
        profile_id=data["profile_id"],
        domain=data["domain"],
        document_title=data["document_title"],
        columns=[col["canonical_name"] for col in data["columns"]],
        export_mode=data["export_mode"],
    )
