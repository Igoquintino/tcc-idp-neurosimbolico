"""Protocolo de ground truth, validação LGPD e concordância entre anotadores (T8.1)."""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.schemas import CellResult, DocumentResponse
from pydantic import BaseModel, Field, ValidationError

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_GROUND_TRUTH_DIR = BACKEND_DIR / "data" / "ground_truth"

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_CPF_RE = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")
_HOST_PATH_RE = re.compile(r"(?:/home/|/Users/|[A-Za-z]:\\Users\\)")


class GroundTruthValidationError(ValueError):
    """Erro levantado quando um documento de ground truth viola o contrato ou guardas LGPD."""


class AnnotatorDisagreement(BaseModel):
    """Divergência explícita entre dois anotadores em uma célula específica (INV-03)."""

    document_id: str
    cell_id: str
    column: str
    annotator_a: str
    annotator_b: str


class ColumnAgreement(BaseModel):
    """Concordância agregada por coluna entre dois anotadores."""

    column: str
    total_cells: int = Field(ge=0)
    exact_matches: int = Field(ge=0)
    agreement_rate: float = Field(ge=0.0, le=1.0)
    cohen_kappa: float


class InterAnnotatorReport(BaseModel):
    """Relatório consolidado de dupla transcrição (T8.1)."""

    documents_compared: int = Field(ge=0)
    total_cells: int = Field(ge=0)
    exact_matches: int = Field(ge=0)
    overall_agreement: float = Field(ge=0.0, le=1.0)
    overall_cohen_kappa: float
    by_column: dict[str, ColumnAgreement] = Field(default_factory=dict)
    disagreements: list[AnnotatorDisagreement] = Field(default_factory=list)


def canonical_cell_value(cell: CellResult) -> str:
    """Lê o valor canônico da célula respeitando `human_value ?? parsed_value ?? ""` (INV-01)."""
    val = cell.human_value if cell.human_value is not None else cell.parsed_value
    if val is None:
        return ""
    if isinstance(val, bool):
        return str(val)
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if math.isfinite(val) and val.is_integer():
            return str(int(val))
        return str(val)
    return str(val).strip()


def _check_no_pii(text: str, *, field_label: str) -> None:
    if not text:
        return
    if _EMAIL_RE.search(text):
        raise GroundTruthValidationError(
            f"Padrão de e-mail detectado em '{field_label}' (violação LGPD / INV-05)."
        )
    if _CPF_RE.search(text):
        raise GroundTruthValidationError(
            f"Padrão de CPF detectado em '{field_label}' (violação LGPD / INV-05)."
        )
    if _HOST_PATH_RE.search(text):
        raise GroundTruthValidationError(
            f"Caminho absoluto de usuário detectado em '{field_label}' (violação LGPD / INV-05)."
        )


def validate_ground_truth_document(
    payload: Mapping[str, Any] | DocumentResponse,
) -> DocumentResponse:
    """Valida documento de ground truth contra `DocumentResponse` e guardas LGPD (T8.1)."""
    if isinstance(payload, DocumentResponse):
        doc = payload.model_copy(deep=True)
    else:
        try:
            doc = DocumentResponse.model_validate(payload)
        except ValidationError as exc:
            raise GroundTruthValidationError(
                f"Documento de ground truth inválido segundo DocumentResponse: {exc.error_count()} erro(s)."
            ) from exc

    if not doc.blocks:
        raise GroundTruthValidationError(
            "Documento de ground truth deve possuir ao menos um bloco."
        )

    _check_no_pii(doc.job_id, field_label="job_id")
    for note_key, note_val in doc.footer_notes.items():
        _check_no_pii(str(note_key), field_label="footer_notes.key")
        _check_no_pii(str(note_val), field_label=f"footer_notes[{note_key}]")

    for block in doc.blocks:
        for meta_key, meta_val in block.metadata.items():
            if meta_val is not None:
                _check_no_pii(str(meta_val), field_label=f"block[{block.block_index}].metadata[{meta_key}]")
        for meta_key, meta_cell in block.metadata_cells.items():
            text_val = canonical_cell_value(meta_cell)
            if text_val:
                _check_no_pii(
                    text_val,
                    field_label=f"block[{block.block_index}].metadata_cells[{meta_key}]",
                )

    return doc


def ensure_ground_truth_dir(base_dir: Path | None = None) -> Path:
    """Cria o diretório de ground truth local se não existir."""
    target = base_dir or DEFAULT_GROUND_TRUTH_DIR
    target.mkdir(parents=True, exist_ok=True)
    return target


def load_ground_truth_file(path: Path) -> DocumentResponse:
    """Carrega e valida um arquivo JSON de ground truth ou predição."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return validate_ground_truth_document(raw)


def save_ground_truth_file(doc: DocumentResponse, path: Path) -> Path:
    """Salva atomicamente um documento de ground truth validado em JSON UTF-8."""
    validated = validate_ground_truth_document(doc)
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(validated.model_dump(), ensure_ascii=False, indent=2) + "\n"

    fd, tmp_name = tempfile.mkstemp(
        prefix=".gt_",
        suffix=".tmp",
        dir=str(path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return path


def build_ground_truth_from_job(
    job_result: DocumentResponse,
    *,
    gt_id: str,
) -> DocumentResponse:
    """Gera uma cópia anonimizada do `DocumentResponse` para ground truth preservando `raw_value` (INV-01)."""
    gt_doc = job_result.model_copy(deep=True)
    gt_doc.job_id = gt_id
    return validate_ground_truth_document(gt_doc)


def compute_cohen_kappa(labels_a: Sequence[str], labels_b: Sequence[str]) -> float:
    """Calcula Cohen's Kappa entre dois anotadores, tratando casos vazios/degenerados."""
    if len(labels_a) != len(labels_b):
        raise ValueError("Listas de rótulos devem ter o mesmo comprimento.")
    n = len(labels_a)
    if n == 0:
        return 1.0

    p_o = sum(1 for a, b in zip(labels_a, labels_b, strict=True) if a == b) / n
    counts_a = Counter(labels_a)
    counts_b = Counter(labels_b)
    categories = set(counts_a) | set(counts_b)
    p_e = sum((counts_a[cat] / n) * (counts_b[cat] / n) for cat in categories)

    denom = 1.0 - p_e
    if math.isclose(denom, 0.0, abs_tol=1e-12):
        return 1.0 if math.isclose(p_o, 1.0, abs_tol=1e-12) else 0.0
    return (p_o - p_e) / denom


def extract_document_cells_map(
    doc: DocumentResponse,
    *,
    include_metadata: bool = True,
) -> dict[tuple[Any, ...], tuple[str, str, str]]:
    """Extrai mapa ordenado `{chave_estrutural: (coluna, cell_id, valor_canonico)}` sem mutar entrada."""
    cells_map: dict[tuple[Any, ...], tuple[str, str, str]] = {}
    for block in doc.blocks:
        if include_metadata:
            for field, meta_cell in block.metadata_cells.items():
                key = ("meta", block.block_index, str(field))
                cells_map[key] = (
                    f"meta:{field}",
                    meta_cell.cell_id,
                    canonical_cell_value(meta_cell),
                )
        for row in block.rows:
            for col_name, cell in row.cells.items():
                key = ("cell", block.block_index, row.row_index, str(col_name))
                cells_map[key] = (
                    str(col_name),
                    cell.cell_id,
                    canonical_cell_value(cell),
                )
    return cells_map


def compute_inter_annotator_agreement(
    docs_a: Mapping[str, DocumentResponse],
    docs_b: Mapping[str, DocumentResponse],
    *,
    include_metadata: bool = True,
) -> InterAnnotatorReport:
    """Compara transcrições de dois anotadores por documento/célula e calcula Cohen's Kappa."""
    common_ids = sorted(set(docs_a) & set(docs_b))
    all_a: list[str] = []
    all_b: list[str] = []
    col_labels_a: dict[str, list[str]] = defaultdict(list)
    col_labels_b: dict[str, list[str]] = defaultdict(list)
    disagreements: list[AnnotatorDisagreement] = []

    for doc_id in common_ids:
        map_a = extract_document_cells_map(docs_a[doc_id], include_metadata=include_metadata)
        map_b = extract_document_cells_map(docs_b[doc_id], include_metadata=include_metadata)

        seen_keys: list[tuple[Any, ...]] = list(map_a.keys())
        for k in map_b:
            if k not in map_a:
                seen_keys.append(k)

        for key in seen_keys:
            entry_a = map_a.get(key)
            entry_b = map_b.get(key)
            col_name = (entry_a or entry_b)[0]  # type: ignore[index]
            cell_id = (entry_a or entry_b)[1]  # type: ignore[index]
            val_a = entry_a[2] if entry_a is not None else ""
            val_b = entry_b[2] if entry_b is not None else ""

            all_a.append(val_a)
            all_b.append(val_b)
            col_labels_a[col_name].append(val_a)
            col_labels_b[col_name].append(val_b)
            if val_a != val_b:
                disagreements.append(
                    AnnotatorDisagreement(
                        document_id=doc_id,
                        cell_id=cell_id,
                        column=col_name,
                        annotator_a=val_a,
                        annotator_b=val_b,
                    )
                )

    total_cells = len(all_a)
    exact_matches = sum(1 for a, b in zip(all_a, all_b, strict=True) if a == b)
    overall_agreement = exact_matches / total_cells if total_cells > 0 else 1.0
    overall_kappa = compute_cohen_kappa(all_a, all_b)

    by_column: dict[str, ColumnAgreement] = {}
    for col_name, la in col_labels_a.items():
        lb = col_labels_b[col_name]
        col_matches = sum(1 for a, b in zip(la, lb, strict=True) if a == b)
        by_column[col_name] = ColumnAgreement(
            column=col_name,
            total_cells=len(la),
            exact_matches=col_matches,
            agreement_rate=round(col_matches / len(la) if la else 1.0, 4),
            cohen_kappa=round(compute_cohen_kappa(la, lb), 4),
        )

    return InterAnnotatorReport(
        documents_compared=len(common_ids),
        total_cells=total_cells,
        exact_matches=exact_matches,
        overall_agreement=round(overall_agreement, 4),
        overall_cohen_kappa=round(overall_kappa, 4),
        by_column=by_column,
        disagreements=disagreements,
    )


def format_agreement_markdown(report: InterAnnotatorReport) -> str:
    """Formata o relatório de concordância entre anotadores em tabela Markdown."""
    lines = [
        "## Concordância entre Anotadores (T8.1)",
        "",
        f"- Documentos comparados: **{report.documents_compared}**",
        f"- Total de células: **{report.total_cells}** (acordos exatos: **{report.exact_matches}**)",
        f"- Concordância global: **{report.overall_agreement:.2%}** · Cohen's Kappa: **{report.overall_cohen_kappa:.4f}**",
        "",
        "| Coluna | Células | Acordos exatos | Concordância | Cohen's Kappa |",
        "|--------|--------:|---------------:|-------------:|--------------:|",
    ]
    for col_name, metrics in report.by_column.items():
        lines.append(
            f"| `{col_name}` | {metrics.total_cells} | {metrics.exact_matches} | "
            f"{metrics.agreement_rate:.2%} | {metrics.cohen_kappa:.4f} |"
        )
    if report.disagreements:
        lines.extend(["", "### Divergências registradas"])
        for item in report.disagreements:
            lines.append(
                f"- `{item.document_id}` / `{item.cell_id}` (`{item.column}`): "
                f"A=`{item.annotator_a}` vs B=`{item.annotator_b}`"
            )
    return "\n".join(lines)
