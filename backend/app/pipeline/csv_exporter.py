import csv
import re
import unicodedata
from collections.abc import Mapping
from io import StringIO
from typing import Any

from app.schemas import BlockResult, CellResult, DocumentResponse, ExportMode

UTF8_BOM: bytes = b"\xef\xbb\xbf"
DEFAULT_CSV_DELIMITER: str = ";"
DEFAULT_CSV_DECIMAL_SEP: str = ","

_VALID_EXPORT_MODES = frozenset({"layout_papel", "tabular_tidy"})
_VALID_DECIMAL_SEPS = frozenset({",", "."})
_NON_FILENAME_CHARS_RE = re.compile(r"[^A-Za-z0-9_.-]+")
_MULTI_DOT_RE = re.compile(r"\.{2,}")
_MULTI_UNDERSCORE_RE = re.compile(r"_+")


def _validate_decimal_sep(decimal_sep: str) -> None:
    if decimal_sep not in _VALID_DECIMAL_SEPS:
        raise ValueError(
            f"decimal_sep inválido: {decimal_sep!r}. Esperado ',' ou '.'."
        )


def _validate_delimiter(delimiter: str) -> None:
    if not isinstance(delimiter, str) or len(delimiter) != 1 or delimiter in ("\r", "\n"):
        raise ValueError(
            f"delimiter inválido: {delimiter!r}. Deve ser exatamente 1 caractere."
        )


def format_csv_scalar(
    value: float | str | bool | None,
    *,
    decimal_sep: str = DEFAULT_CSV_DECIMAL_SEP,
) -> str:
    """Formata escalar tipado para CSV sem alterar strings arbitrárias (INV-02)."""
    _validate_decimal_sep(decimal_sep)
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        text = str(value)
        return text.replace(".", decimal_sep) if decimal_sep != "." else text
    return str(value)


def export_value(cell: CellResult, *, decimal_sep: str = ".") -> str:
    """Retorna o valor CSV pela precedência `human_value ?? parsed_value ?? ""`.

    Função pura: nunca lê nem modifica `cell.raw_value` (INV-01).
    Mantém `decimal_sep="."` como padrão para retrocompatibilidade com T6.2.
    """
    _validate_decimal_sep(decimal_sep)
    if cell.human_value is not None:
        return format_csv_scalar(cell.human_value, decimal_sep=decimal_sep)
    if cell.parsed_value is not None:
        return format_csv_scalar(cell.parsed_value, decimal_sep=decimal_sep)
    return ""


def _profile_metadata_keys(profile: Mapping[str, Any] | None) -> list[str]:
    if profile is None:
        return []
    layout = profile.get("layout")
    if not isinstance(layout, Mapping):
        return []
    peripheral = layout.get("peripheral_metadata")
    if not isinstance(peripheral, list):
        return []
    keys: list[str] = []
    for item in peripheral:
        if isinstance(item, Mapping):
            field = item.get("field")
            if isinstance(field, str) and field and field not in keys:
                keys.append(field)
    return keys


def _profile_column_names(profile: Mapping[str, Any] | None) -> list[str]:
    if profile is None:
        return []
    columns = profile.get("columns")
    if not isinstance(columns, list):
        return []
    names: list[str] = []
    for col in columns:
        if isinstance(col, Mapping):
            canonical = col.get("canonical_name")
            if isinstance(canonical, str) and canonical and canonical not in names:
                names.append(canonical)
    return names


def _collect_block_metadata_keys(
    block: BlockResult,
    seed_keys: list[str],
) -> list[str]:
    keys = [
        k for k in seed_keys if k in block.metadata_cells or k in block.metadata
    ]
    for k in block.metadata_cells:
        if k not in keys:
            keys.append(k)
    for k in block.metadata:
        if k not in keys:
            keys.append(k)
    return keys


def _collect_block_column_names(
    block: BlockResult,
    seed_cols: list[str],
) -> list[str]:
    cols = list(seed_cols) if block.rows else []
    for row in block.rows:
        for col in row.cells:
            if col not in cols:
                cols.append(col)
    return cols


def _resolve_block_metadata_value(
    block: BlockResult,
    key: str,
    *,
    decimal_sep: str,
) -> str:
    if key in block.metadata_cells:
        return export_value(block.metadata_cells[key], decimal_sep=decimal_sep)
    return format_csv_scalar(block.metadata.get(key), decimal_sep=decimal_sep)


def export_document_csv_text(
    doc: DocumentResponse,
    export_mode: ExportMode | None = None,
    *,
    delimiter: str = DEFAULT_CSV_DELIMITER,
    decimal_sep: str = DEFAULT_CSV_DECIMAL_SEP,
    profile: Mapping[str, Any] | None = None,
) -> str:
    """Renderiza o CSV determinístico (sem BOM) nos modos `layout_papel` ou `tabular_tidy`.

    Função pura: não usa IA, não altera `doc` nem lê `raw_value` (INV-01, INV-02, INV-04, INV-09).
    """
    resolved_mode: str = export_mode if export_mode is not None else doc.export_mode
    if resolved_mode not in _VALID_EXPORT_MODES:
        raise ValueError(
            f"export_mode inválido: {resolved_mode!r}. "
            "Esperado 'layout_papel' ou 'tabular_tidy'."
        )
    _validate_delimiter(delimiter)
    _validate_decimal_sep(decimal_sep)

    if not doc.blocks:
        return ""

    seed_meta = _profile_metadata_keys(profile)
    seed_cols = _profile_column_names(profile)

    buf = StringIO()
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n")

    if resolved_mode == "tabular_tidy":
        meta_keys: list[str] = []
        for k in seed_meta:
            if any(k in b.metadata_cells or k in b.metadata for b in doc.blocks):
                meta_keys.append(k)
        for block in doc.blocks:
            for k in _collect_block_metadata_keys(block, []):
                if k not in meta_keys:
                    meta_keys.append(k)

        has_any_rows = any(bool(b.rows) for b in doc.blocks)
        col_names: list[str] = list(seed_cols) if has_any_rows else []
        for block in doc.blocks:
            for row in block.rows:
                for col in row.cells:
                    if col not in col_names:
                        col_names.append(col)

        header = [*meta_keys, *col_names]
        if header:
            writer.writerow(header)

        for block in doc.blocks:
            meta_vals = [
                _resolve_block_metadata_value(block, k, decimal_sep=decimal_sep)
                for k in meta_keys
            ]
            for row in block.rows:
                row_vals = [
                    export_value(row.cells[col], decimal_sep=decimal_sep)
                    if col in row.cells
                    else ""
                    for col in col_names
                ]
                writer.writerow([*meta_vals, *row_vals])
    else:
        for b_idx, block in enumerate(doc.blocks):
            block_meta_keys = _collect_block_metadata_keys(block, seed_meta)
            block_col_names = _collect_block_column_names(block, seed_cols)

            if b_idx > 0:
                sep_width = max(len(block_col_names), len(block_meta_keys), 1)
                writer.writerow([""] * sep_width)

            if block_meta_keys:
                meta_row = [
                    f"{k}: {_resolve_block_metadata_value(block, k, decimal_sep=decimal_sep)}"
                    for k in block_meta_keys
                ]
                if len(meta_row) < len(block_col_names):
                    meta_row.extend([""] * (len(block_col_names) - len(meta_row)))
                writer.writerow(meta_row)

            if block_col_names:
                writer.writerow(block_col_names)
                for row in block.rows:
                    writer.writerow(
                        [
                            export_value(row.cells[col], decimal_sep=decimal_sep)
                            if col in row.cells
                            else ""
                            for col in block_col_names
                        ]
                    )

    return buf.getvalue()


def _sanitize_filename_segment(value: str, *, max_len: int = 48) -> str:
    """Normaliza segmento para nome de arquivo seguro (sem separadores, aspas, CRLF ou '..')."""
    normalized = unicodedata.normalize("NFKD", str(value))
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    replaced = ascii_text.replace("/", "-").replace("\\", "-")
    cleaned = _NON_FILENAME_CHARS_RE.sub("_", replaced)
    cleaned = _MULTI_DOT_RE.sub("_", cleaned)
    cleaned = _MULTI_UNDERSCORE_RE.sub("_", cleaned)
    cleaned = cleaned.strip("_.-")
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].strip("_.-")
    return cleaned


def _ordered_filename_metadata_keys(
    first_block: BlockResult,
    profile: Mapping[str, Any] | None,
) -> list[str]:
    if profile is None:
        return _collect_block_metadata_keys(first_block, [])
    layout = profile.get("layout")
    peripheral = layout.get("peripheral_metadata") if isinstance(layout, Mapping) else None
    if not isinstance(peripheral, list):
        return _collect_block_metadata_keys(first_block, [])

    title_scope: list[str] = []
    other_scope: list[str] = []
    for item in peripheral:
        if not isinstance(item, Mapping):
            continue
        field = item.get("field")
        if not isinstance(field, str) or not field:
            continue
        zones = item.get("search_zones")
        is_title_area = isinstance(zones, list) and "document_title_area" in zones
        target = title_scope if is_title_area else other_scope
        if field not in title_scope and field not in other_scope:
            target.append(field)
    return _collect_block_metadata_keys(first_block, [*title_scope, *other_scope])


def build_export_filename(
    doc: DocumentResponse,
    export_mode: ExportMode | None = None,
    *,
    profile: Mapping[str, Any] | None = None,
) -> str:
    """Gera nome determinístico e sanitizado `{profile_id}_{metadados}_{mode}.csv` (INV-04)."""
    resolved_mode: str = export_mode if export_mode is not None else doc.export_mode
    if resolved_mode not in _VALID_EXPORT_MODES:
        raise ValueError(
            f"export_mode inválido: {resolved_mode!r}. "
            "Esperado 'layout_papel' ou 'tabular_tidy'."
        )

    safe_profile = _sanitize_filename_segment(doc.profile_id, max_len=64) or "export"
    tokens: list[str] = []
    if doc.blocks:
        first_block = doc.blocks[0]
        for key in _ordered_filename_metadata_keys(first_block, profile):
            raw_token = _resolve_block_metadata_value(
                first_block, key, decimal_sep="."
            )
            safe_token = _sanitize_filename_segment(raw_token)
            if safe_token:
                tokens.append(safe_token)

    if not tokens:
        fallback = _sanitize_filename_segment(doc.job_id) or "documento"
        tokens.append(fallback)

    return f"{safe_profile}_{'_'.join(tokens)}_{resolved_mode}.csv"


def export_document_csv(
    doc: DocumentResponse,
    export_mode: ExportMode | None = None,
    *,
    delimiter: str = DEFAULT_CSV_DELIMITER,
    decimal_sep: str = DEFAULT_CSV_DECIMAL_SEP,
    profile: Mapping[str, Any] | None = None,
) -> bytes:
    """Renderiza o CSV determinístico em UTF-8 com BOM (`\\xef\\xbb\\xbf`, D7)."""
    text = export_document_csv_text(
        doc,
        export_mode,
        delimiter=delimiter,
        decimal_sep=decimal_sep,
        profile=profile,
    )
    return UTF8_BOM + text.encode("utf-8")
