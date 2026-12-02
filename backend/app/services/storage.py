import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.schemas import (
    CellCorrection,
    CellResult,
    CorrectionLogEntry,
    DocumentResponse,
    JobCreated,
    JobState,
    JobStatus,
    ReviewMetrics,
    ReviewMetricsLogEntry,
    Stage,
)

_JOB_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
_NOT_READY_STATES = frozenset({"queued", "processing", "failed"})


class JobNotFoundError(FileNotFoundError):
    """Erro levantado quando o job ou arquivo solicitado não existe."""


class JobStateError(ValueError):
    """Erro levantado quando o estado atual do job impede a operação."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        self.message = message or code
        super().__init__(self.message)


class CellNotFoundError(KeyError):
    """Erro levantado quando `cell_id` não existe no resultado do job."""


def _validate_job_id(job_id: str) -> str:
    if not isinstance(job_id, str) or not _JOB_ID_PATTERN.fullmatch(job_id):
        raise ValueError(f"job_id inválido: {job_id!r}")
    return job_id


def _resolve_data_dir(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir)
    return Path(get_settings().data_dir)


def _resolve_job_dir(job_id: str, data_dir: Path | None = None) -> Path:
    safe_id = _validate_job_id(job_id)
    base_dir = _resolve_data_dir(data_dir)
    jobs_root = (base_dir / "jobs").resolve()
    job_dir = (jobs_root / safe_id).resolve()
    if job_dir.parent != jobs_root:
        raise ValueError(f"job_id fora do diretório de jobs: {job_id!r}")
    return job_dir


def _atomic_write_bytes(target: Path, content: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_text(target: Path, content: str) -> None:
    _atomic_write_bytes(target, content.encode("utf-8"))


def _read_status_payload(job_dir: Path, job_id: str) -> dict[str, Any]:
    status_path = job_dir / "status.json"
    if not status_path.is_file():
        raise JobNotFoundError(f"Job '{job_id}' não encontrado.")
    return json.loads(status_path.read_text(encoding="utf-8"))


def create_job(
    image_bytes: bytes,
    profile_id: str,
    filename: str = "input.jpg",
    job_id: str | None = None,
    data_dir: Path | None = None,
    force_rotation: int | None = None,
) -> JobCreated:
    """Cria o diretório do job, persiste `input.jpg` e inicializa `status.json`."""
    if force_rotation is not None and force_rotation not in {0, 90, 180, 270}:
        raise ValueError(f"force_rotation inválido: {force_rotation!r}")
    resolved_id = _validate_job_id(job_id if job_id is not None else uuid.uuid4().hex)
    job_dir = _resolve_job_dir(resolved_id, data_dir=data_dir)
    job_dir.mkdir(parents=True, exist_ok=False)

    (job_dir / "input.jpg").write_bytes(bytes(image_bytes))

    status_payload = {
        "job_id": resolved_id,
        "profile_id": profile_id,
        "original_filename": Path(filename).name if filename else "input.jpg",
        "force_rotation": force_rotation,
        "status": "queued",
        "stage": None,
        "progress": 0.0,
        "error": None,
    }
    _atomic_write_text(
        job_dir / "status.json",
        json.dumps(status_payload, ensure_ascii=False, indent=2),
    )
    return JobCreated(job_id=resolved_id, status="queued")


def get_job_status(job_id: str, data_dir: Path | None = None) -> JobStatus:
    """Carrega o estado do job e inclui `result` quando `result.json` existir."""
    job_dir = _resolve_job_dir(job_id, data_dir=data_dir)
    payload = _read_status_payload(job_dir, job_id)

    result_path = job_dir / "result.json"
    result: DocumentResponse | None = None
    if result_path.is_file():
        result = DocumentResponse.model_validate_json(
            result_path.read_text(encoding="utf-8")
        )

    return JobStatus(
        job_id=payload["job_id"],
        status=payload["status"],
        stage=payload.get("stage"),
        progress=payload.get("progress", 0.0),
        error=payload.get("error"),
        result=result,
    )


def update_job_status(
    job_id: str,
    *,
    status: JobState | None = None,
    stage: Stage | None = None,
    progress: float | None = None,
    error: str | None = None,
    data_dir: Path | None = None,
) -> JobStatus:
    """Atualiza `status.json` atomicamente e retorna o `JobStatus` resultante."""
    job_dir = _resolve_job_dir(job_id, data_dir=data_dir)
    payload = _read_status_payload(job_dir, job_id)

    if status is not None:
        payload["status"] = status
    if stage is not None:
        payload["stage"] = stage
    if progress is not None:
        payload["progress"] = progress
    if error is not None:
        payload["error"] = error

    # Valida transições de schema antes de gravar
    JobStatus(
        job_id=payload["job_id"],
        status=payload["status"],
        stage=payload.get("stage"),
        progress=payload.get("progress", 0.0),
        error=payload.get("error"),
    )

    _atomic_write_text(
        job_dir / "status.json",
        json.dumps(payload, ensure_ascii=False, indent=2),
    )
    return get_job_status(job_id, data_dir=data_dir)


def save_result(
    job_id: str, result: DocumentResponse, data_dir: Path | None = None
) -> None:
    """Persiste `result.json` do job atomicamente em UTF-8."""
    job_dir = _resolve_job_dir(job_id, data_dir=data_dir)
    _read_status_payload(job_dir, job_id)
    _atomic_write_text(job_dir / "result.json", result.model_dump_json(indent=2))


def load_result(job_id: str, data_dir: Path | None = None) -> DocumentResponse:
    """Carrega `result.json` de um job já processado."""
    job_dir = _resolve_job_dir(job_id, data_dir=data_dir)
    _read_status_payload(job_dir, job_id)
    result_path = job_dir / "result.json"
    if not result_path.is_file():
        raise JobStateError(
            "job_not_ready",
            f"Resultado do job '{job_id}' ainda não está disponível.",
        )
    return DocumentResponse.model_validate_json(result_path.read_text(encoding="utf-8"))


def get_input_image_path(job_id: str, data_dir: Path | None = None) -> Path:
    """Retorna o `Path` da imagem `input.jpg` do job."""
    job_dir = _resolve_job_dir(job_id, data_dir=data_dir)
    img_path = job_dir / "input.jpg"
    if not img_path.is_file():
        raise JobNotFoundError(f"Imagem do job '{job_id}' não encontrada.")
    return img_path


def get_job_profile_id(job_id: str, data_dir: Path | None = None) -> str:
    """Retorna o `profile_id` persistido em `status.json` para o job."""
    job_dir = _resolve_job_dir(job_id, data_dir=data_dir)
    payload = _read_status_payload(job_dir, job_id)
    profile_id = payload.get("profile_id")
    if not isinstance(profile_id, str) or not profile_id:
        raise ValueError(f"Job '{job_id}' não possui 'profile_id' válido em status.json.")
    return profile_id


def get_job_force_rotation(job_id: str, data_dir: Path | None = None) -> int:
    """Retorna a rotação forçada (0/90/180/270) persistida em `status.json` para o job."""
    job_dir = _resolve_job_dir(job_id, data_dir=data_dir)
    payload = _read_status_payload(job_dir, job_id)
    return int(payload.get("force_rotation") or 0)


def save_normalized_image(
    job_id: str, jpeg_bytes: bytes, data_dir: Path | None = None
) -> Path:
    """Grava `input.jpg` normalizada atomicamente em modo binário."""
    job_dir = _resolve_job_dir(job_id, data_dir=data_dir)
    _read_status_payload(job_dir, job_id)
    target = job_dir / "input.jpg"
    _atomic_write_bytes(target, bytes(jpeg_bytes))
    return target


def append_correction(
    job_id: str, entry: CorrectionLogEntry, data_dir: Path | None = None
) -> None:
    """Acrescenta uma entrada em `corrections.jsonl` em modo estritamente append-only."""
    job_dir = _resolve_job_dir(job_id, data_dir=data_dir)
    _read_status_payload(job_dir, job_id)
    corrections_path = job_dir / "corrections.jsonl"
    line = entry.model_dump_json() + "\n"
    with corrections_path.open("a", encoding="utf-8") as handle:
        handle.write(line)
        handle.flush()


def list_corrections(
    job_id: str, data_dir: Path | None = None
) -> list[CorrectionLogEntry]:
    """Lê as entradas registradas em `corrections.jsonl` na ordem cronológica."""
    job_dir = _resolve_job_dir(job_id, data_dir=data_dir)
    _read_status_payload(job_dir, job_id)
    corrections_path = job_dir / "corrections.jsonl"
    if not corrections_path.is_file():
        return []
    entries: list[CorrectionLogEntry] = []
    with corrections_path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if line:
                entries.append(CorrectionLogEntry.model_validate_json(line))
    return entries


def _find_cell(result: DocumentResponse, cell_id: str) -> CellResult:
    for block in result.blocks:
        for cell in block.metadata_cells.values():
            if cell.cell_id == cell_id:
                return cell
        for row in block.rows:
            for cell in row.cells.values():
                if cell.cell_id == cell_id:
                    return cell
    raise CellNotFoundError(f"Célula '{cell_id}' não encontrada no job '{result.job_id}'.")


def apply_cell_correction(
    job_id: str,
    cell_id: str,
    correction: CellCorrection,
    timestamp: str | None = None,
    data_dir: Path | None = None,
) -> tuple[CellResult, CorrectionLogEntry]:
    """Aplica confirmação ou edição humana sem alterar `raw_value` nem `parsed_value` (INV-01)."""
    job_status = get_job_status(job_id, data_dir=data_dir)
    if job_status.status == "approved":
        raise JobStateError(
            "job_locked",
            f"Job '{job_id}' está aprovado e bloqueado para edição.",
        )
    if job_status.status in _NOT_READY_STATES or job_status.result is None:
        raise JobStateError(
            "job_not_ready",
            f"Job '{job_id}' não está pronto para revisão (status={job_status.status}).",
        )

    if correction.action == "edit" and correction.value is None:
        raise ValueError("Campo 'value' é obrigatório quando action == 'edit'.")

    result = job_status.result
    cell = _find_cell(result, cell_id)

    previous_value = (
        cell.human_value if cell.human_value is not None else cell.parsed_value
    )
    confidence_before = cell.confidence
    alerts_before = [alert.rule_id for alert in cell.alerts]

    if correction.action == "edit":
        cell.human_value = correction.value
        new_value = correction.value
    else:
        new_value = previous_value

    cell.reviewed = True
    cell.needs_review = False

    ts = timestamp if timestamp is not None else datetime.now(timezone.utc).isoformat()
    entry = CorrectionLogEntry(
        timestamp=ts,
        job_id=job_id,
        cell_id=cell.cell_id,
        raw_value=cell.raw_value,
        previous_value=previous_value,
        new_value=new_value,
        action=correction.action,
        confidence_before=confidence_before,
        alerts_before=alerts_before,
    )

    save_result(job_id, result, data_dir=data_dir)
    append_correction(job_id, entry, data_dir=data_dir)
    return cell.model_copy(deep=True), entry


def append_review_metrics(
    job_id: str,
    metrics: ReviewMetrics,
    *,
    reviewer: str | None = None,
    timestamp: str | None = None,
    data_dir: Path | None = None,
) -> ReviewMetricsLogEntry:
    """Acrescenta eventos de tempo de revisão em `review_metrics.jsonl` (append-only)."""
    job_dir = _resolve_job_dir(job_id, data_dir=data_dir)
    _read_status_payload(job_dir, job_id)
    ts = timestamp if timestamp is not None else datetime.now(timezone.utc).isoformat()
    entry = ReviewMetricsLogEntry(
        recorded_at=ts,
        job_id=job_id,
        reviewer=reviewer,
        **metrics.model_dump(),
    )
    metrics_path = job_dir / "review_metrics.jsonl"
    line = entry.model_dump_json() + "\n"
    with metrics_path.open("a", encoding="utf-8") as handle:
        handle.write(line)
        handle.flush()
    return entry


def list_review_metrics(
    job_id: str, data_dir: Path | None = None
) -> list[ReviewMetricsLogEntry]:
    """Lê as entradas registradas em `review_metrics.jsonl` na ordem cronológica."""
    job_dir = _resolve_job_dir(job_id, data_dir=data_dir)
    _read_status_payload(job_dir, job_id)
    metrics_path = job_dir / "review_metrics.jsonl"
    if not metrics_path.is_file():
        return []
    entries: list[ReviewMetricsLogEntry] = []
    with metrics_path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if line:
                entries.append(ReviewMetricsLogEntry.model_validate_json(line))
    return entries
