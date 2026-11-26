from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

Severity = Literal["warning", "error"]
AlertSource = Literal["vision", "extractor", "regex", "rule", "jev", "human"]
ExtractorName = Literal["empty_default", "ppocr_onnx", "vlm_tally", "human"]
JobState = Literal["queued", "processing", "review_pending", "approved", "failed"]
Stage = Literal["vision", "extraction", "symbolic", "decision", "done"]
ExportMode = Literal["layout_papel", "tabular_tidy"]
BBox = tuple[int, int, int, int]  # (x1, y1, x2, y2) na imagem NORMALIZADA

class Alert(BaseModel):
    rule_id: str
    severity: Severity = "warning"
    source: AlertSource
    message: str

class CellResult(BaseModel):
    cell_id: str                          # "b2-r5-OVOS_INT"
    column: str                           # canonical_name
    raw_value: Optional[str] = None       # IMUTÁVEL: o que o extrator leu
    parsed_value: Optional[int | float | str] = None
    human_value: Optional[int | float | str] = None
    extractor_used: ExtractorName
    confidence: float = Field(ge=0.0, le=1.0)   # final (Jev ou extrator)
    extractor_confidence: Optional[float] = Field(default=None, ge=0, le=1)
    needs_review: bool
    reviewed: bool = False
    subgroups_detected: Optional[int] = None
    alerts: list[Alert] = Field(default_factory=list)
    crop_coordinates: BBox                # obrigatório (Etapa 1 do pipeline)

class RowResult(BaseModel):
    row_index: int                        # 1..n dentro do bloco
    cells: dict[str, CellResult]          # chave = canonical_name
    alerts: list[Alert] = Field(default_factory=list)  # regras de linha

class BlockResult(BaseModel):
    block_index: int
    metadata: dict[str, Any] = Field(default_factory=dict)        # {"data_coleta": "15/11/26", "grupo": "2"}
    metadata_cells: dict[str, CellResult] = Field(default_factory=dict)  # metadados também são revisáveis
    bbox: BBox
    rows: list[RowResult]

class ProcessingStats(BaseModel):
    total_cells: int
    empty_cells: int
    ocr_cells: int
    vlm_cells: int
    vlm_calls: int
    jev_calls: int
    flagged_cells: int
    rotation_applied: int                 # 0 | 90 | 180 | 270
    tables_detected: int
    timings_ms: dict[str, int]            # por etapa

class Provenance(BaseModel):
    pipeline_version: str
    profile_id: str
    profile_sha256: str
    vlm_model: str
    jev_model: str
    ocr_models_sha256: dict[str, str]
    seed: int
    temperature: float
    mock_mode: bool

class DocumentResponse(BaseModel):
    job_id: str
    profile_id: str
    document_title: str
    export_mode: ExportMode
    blocks: list[BlockResult]
    footer_notes: dict[str, str] = Field(default_factory=dict)   # OBS (lido localmente, nunca auto-corrigido)
    document_alerts: list[Alert] = Field(default_factory=list)   # ex.: "tinta fora de qualquer grade"
    stats: ProcessingStats
    provenance: Provenance

# ---- Envelopes de API ----
class JobCreated(BaseModel):
    job_id: str
    status: JobState = "queued"

class JobStatus(BaseModel):
    job_id: str
    status: JobState
    stage: Optional[Stage] = None
    progress: float = Field(0.0, ge=0, le=1)
    error: Optional[str] = None
    result: Optional[DocumentResponse] = None   # presente a partir de review_pending

class CellCorrection(BaseModel):
    action: Literal["confirm", "edit"]
    value: Optional[int | float | str] = None   # obrigatório se action == "edit"
    note: Optional[str] = None

class CorrectionLogEntry(BaseModel):
    timestamp: str
    job_id: str
    cell_id: str
    raw_value: Optional[str]
    previous_value: Optional[int | float | str]
    new_value: Optional[int | float | str]
    action: Literal["confirm", "edit"]
    confidence_before: float
    alerts_before: list[str]                    # rule_ids

class ProfileSummary(BaseModel):
    profile_id: str
    domain: str
    document_title: str
    columns: list[str]
    export_mode: ExportMode

class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    mock_mode: bool
    ocr_loaded: bool

class ErrorResponse(BaseModel):
    code: str
    message: str
    details: Optional[dict] = None
