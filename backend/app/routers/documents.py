import csv
import re
from io import BytesIO, StringIO
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, File, Form, Query, Response, UploadFile
from PIL import Image
from pydantic import BaseModel

from app.config import Settings, get_settings
from app.errors import ApiError
from app.pipeline.csv_exporter import export_value
from app.schemas import (
    CellCorrection,
    CellResult,
    CorrectionLogEntry,
    DocumentResponse,
    ExportMode,
    JobCreated,
    JobStatus,
)
from app.services import profile_loader, storage
from app.services.orchestrator import run_pipeline_job

router = APIRouter(prefix="/api/documents", tags=["documents"])
legacy_processar_router = APIRouter(tags=["documents"])

_NOT_READY_STATES = frozenset({"queued", "processing", "failed"})
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")
_ALLOWED_IMAGE_MIMES = frozenset({"image/jpeg", "image/jpg", "image/png", "image/webp"})
_ALLOWED_PIL_FORMATS = frozenset({"JPEG", "PNG", "WEBP"})


class ApproveRequest(BaseModel):
    reviewer: Optional[str] = None


def _get_job_status_or_404(job_id: str) -> JobStatus:
    try:
        return storage.get_job_status(job_id)
    except (storage.JobNotFoundError, ValueError) as exc:
        raise ApiError(404, "job_not_found", str(exc)) from exc


def _require_ready_result(job_id: str) -> tuple[JobStatus, DocumentResponse]:
    job_status = _get_job_status_or_404(job_id)
    if job_status.status in _NOT_READY_STATES or job_status.result is None:
        raise ApiError(
            409,
            "job_not_ready",
            f"Job '{job_id}' não está pronto (status={job_status.status}).",
        )
    return job_status, job_status.result


def _find_cell_in_doc(doc: DocumentResponse, cell_id: str) -> CellResult:
    for block in doc.blocks:
        for cell in block.metadata_cells.values():
            if cell.cell_id == cell_id:
                return cell
        for row in block.rows:
            for cell in row.cells.values():
                if cell.cell_id == cell_id:
                    return cell
    raise ApiError(
        404,
        "cell_not_found",
        f"Célula '{cell_id}' não encontrada no job '{doc.job_id}'.",
    )


def _render_csv_bytes(
    doc: DocumentResponse, export_mode: ExportMode, *, delimiter: str
) -> bytes:
    buf = StringIO()
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n")

    if export_mode == "tabular_tidy":
        meta_keys: list[str] = []
        col_names: list[str] = []
        for block in doc.blocks:
            for k in block.metadata:
                if k not in meta_keys:
                    meta_keys.append(k)
            for row in block.rows:
                for col in row.cells:
                    if col not in col_names:
                        col_names.append(col)

        writer.writerow([*meta_keys, *col_names])
        for block in doc.blocks:
            meta_vals = [str(block.metadata.get(k, "")) for k in meta_keys]
            for row in block.rows:
                row_vals = [
                    export_value(row.cells[col]) if col in row.cells else ""
                    for col in col_names
                ]
                writer.writerow([*meta_vals, *row_vals])
    else:
        for b_idx, block in enumerate(doc.blocks):
            col_names: list[str] = []
            for row in block.rows:
                for col in row.cells:
                    if col not in col_names:
                        col_names.append(col)

            if b_idx > 0:
                writer.writerow([""] * max(1, len(col_names)))

            if block.metadata:
                meta_row = [f"{k}: {v}" for k, v in block.metadata.items()]
                if len(meta_row) < len(col_names):
                    meta_row.extend([""] * (len(col_names) - len(meta_row)))
                writer.writerow(meta_row)

            if col_names:
                writer.writerow(col_names)
                for row in block.rows:
                    writer.writerow(
                        [
                            export_value(row.cells[col]) if col in row.cells else ""
                            for col in col_names
                        ]
                    )

    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


@router.post("", status_code=202, response_model=JobCreated)
async def create_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    profile_id: str = Form(...),
    force_rotation: Optional[int] = Form(default=None),
    settings: Settings = Depends(get_settings),
) -> JobCreated:
    """Recebe uma imagem + `profile_id`, persiste o job e agenda o pipeline."""
    try:
        profile_loader.load_profile(profile_id)
    except profile_loader.ProfileNotFoundError as exc:
        raise ApiError(404, "profile_not_found", str(exc)) from exc
    except profile_loader.ProfileValidationError as exc:
        raise ApiError(
            422,
            "invalid_profile",
            str(exc),
            details={"errors": exc.errors},
        ) from exc

    if force_rotation is not None and force_rotation not in {0, 90, 180, 270}:
        raise ApiError(
            400,
            "invalid_rotation",
            "Parâmetro 'force_rotation' deve ser 0, 90, 180 ou 270.",
        )

    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type not in _ALLOWED_IMAGE_MIMES:
        raise ApiError(
            400,
            "invalid_image",
            "Formato de arquivo não suportado. Envie JPEG, PNG ou WebP.",
        )

    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    raw_bytes = await file.read(max_bytes + 1)
    if not raw_bytes:
        raise ApiError(400, "invalid_image", "Arquivo de imagem vazio.")
    if len(raw_bytes) > max_bytes:
        raise ApiError(
            400,
            "invalid_image",
            f"Imagem excede o tamanho máximo permitido de {settings.MAX_UPLOAD_MB} MB.",
        )

    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            if (img.format or "").upper() not in _ALLOWED_PIL_FORMATS:
                raise ValueError("Unsupported image format")
            img.verify()
    except Exception as exc:
        raise ApiError(400, "invalid_image", "Arquivo não é uma imagem válida.") from exc

    created = storage.create_job(
        raw_bytes,
        profile_id=profile_id,
        filename=file.filename or "input.jpg",
        force_rotation=force_rotation,
    )
    background_tasks.add_task(run_pipeline_job, created.job_id)
    return created


@router.get("/{job_id}", response_model=JobStatus)
def get_document_status(job_id: str) -> JobStatus:
    """Retorna status/progresso do job e o `result` quando disponível."""
    return _get_job_status_or_404(job_id)


@router.get("/{job_id}/image")
def get_document_image(job_id: str) -> Response:
    """Retorna a imagem do documento em JPEG."""
    try:
        img_path = storage.get_input_image_path(job_id)
    except (storage.JobNotFoundError, ValueError) as exc:
        raise ApiError(404, "job_not_found", str(exc)) from exc
    return Response(content=img_path.read_bytes(), media_type="image/jpeg")


@router.get("/{job_id}/cells/{cell_id}/crop")
def get_cell_crop(
    job_id: str,
    cell_id: str,
    pad: int = Query(default=8, ge=0, le=64),
) -> Response:
    """Retorna o recorte PNG ampliado da célula especificada."""
    _, doc = _require_ready_result(job_id)
    cell = _find_cell_in_doc(doc, cell_id)

    try:
        img_path = storage.get_input_image_path(job_id)
    except (storage.JobNotFoundError, ValueError) as exc:
        raise ApiError(404, "job_not_found", str(exc)) from exc

    with Image.open(img_path) as img:
        width, height = img.size
        x1, y1, x2, y2 = cell.crop_coordinates
        cx1 = max(0, min(x1 - pad, max(0, width - 1)))
        cy1 = max(0, min(y1 - pad, max(0, height - 1)))
        cx2 = max(cx1 + 1, min(x2 + pad, width))
        cy2 = max(cy1 + 1, min(y2 + pad, height))
        cropped = img.crop((cx1, cy1, cx2, cy2))
        out = BytesIO()
        cropped.save(out, format="PNG")

    return Response(content=out.getvalue(), media_type="image/png")


@router.patch("/{job_id}/cells/{cell_id}", response_model=CellResult)
def patch_cell(
    job_id: str,
    cell_id: str,
    correction: CellCorrection,
) -> CellResult:
    """Registra confirmação ou edição humana sem alterar `raw_value` (INV-01)."""
    _get_job_status_or_404(job_id)
    try:
        updated_cell, _ = storage.apply_cell_correction(job_id, cell_id, correction)
        return updated_cell
    except storage.JobNotFoundError as exc:
        raise ApiError(404, "job_not_found", str(exc)) from exc
    except storage.CellNotFoundError as exc:
        raise ApiError(404, "cell_not_found", str(exc)) from exc
    except storage.JobStateError as exc:
        raise ApiError(409, exc.code, exc.message) from exc
    except ValueError as exc:
        raise ApiError(400, "invalid_correction", str(exc)) from exc


@router.post("/{job_id}/approve", response_model=JobStatus)
def approve_document(
    job_id: str,
    _payload: Optional[ApproveRequest] = Body(default=None),
) -> JobStatus:
    """Marca o job revisado como aprovado (`status=approved`)."""
    _require_ready_result(job_id)
    return storage.update_job_status(
        job_id,
        status="approved",
        stage="done",
        progress=1.0,
    )


@router.get("/{job_id}/export")
def export_document_csv(
    job_id: str,
    mode: Optional[ExportMode] = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Exporta o resultado revisado em CSV determinístico UTF-8 com BOM."""
    _, doc = _require_ready_result(job_id)
    export_mode: ExportMode = mode or doc.export_mode
    csv_bytes = _render_csv_bytes(doc, export_mode, delimiter=settings.CSV_DELIMITER)

    safe_profile = _SAFE_FILENAME_RE.sub("_", doc.profile_id)
    safe_job = _SAFE_FILENAME_RE.sub("_", job_id)
    filename = f"{safe_profile}_{safe_job}_{export_mode}.csv"

    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{job_id}/corrections", response_model=list[CorrectionLogEntry])
def list_document_corrections(job_id: str) -> list[CorrectionLogEntry]:
    """Retorna o log cronológico append-only de correções humanas do job."""
    try:
        return storage.list_corrections(job_id)
    except (storage.JobNotFoundError, ValueError) as exc:
        raise ApiError(404, "job_not_found", str(exc)) from exc


@legacy_processar_router.post("/processar", status_code=202, response_model=JobCreated)
@legacy_processar_router.post(
    "/api/processar",
    status_code=202,
    response_model=JobCreated,
    include_in_schema=False,
)
async def legacy_processar(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    profile_id: str = Form(...),
    force_rotation: Optional[int] = Form(default=None),
    settings: Settings = Depends(get_settings),
) -> JobCreated:
    """Alias legado para `POST /api/documents`."""
    return await create_document(
        background_tasks=background_tasks,
        file=file,
        profile_id=profile_id,
        force_rotation=force_rotation,
        settings=settings,
    )

