from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, model_validator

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

class ReviewMetrics(BaseModel):
    review_started_at: str
    review_finished_at: str
    duration_ms: Optional[int] = Field(default=None, ge=0)
    cells_flagged: int = Field(ge=0)
    cells_confirmed: int = Field(ge=0)
    cells_edited: int = Field(ge=0)
    keyboard_actions: int = Field(default=0, ge=0)
    mouse_actions: int = Field(default=0, ge=0)
    keyboard_vs_mouse_ratio: Optional[float] = Field(default=None, ge=0.0, le=1.0)

class ReviewMetricsLogEntry(ReviewMetrics):
    recorded_at: str
    job_id: str
    reviewer: Optional[str] = None

class ProfileSummary(BaseModel):
    profile_id: str
    domain: str
    document_title: str
    columns: list[str]
    export_mode: ExportMode

class ProfileValidationResponse(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)

class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    mock_mode: bool
    ocr_loaded: bool

class ErrorResponse(BaseModel):
    code: str
    message: str
    details: Optional[dict] = None


# ---- Modelos internos de visão (Etapa 2) ----


class GridCellCrop(BaseModel):
    row_idx: int = Field(ge=0)
    col_idx: int = Field(ge=0)
    bbox: BBox
    crop_bbox: Optional[BBox] = None
    ink_ratio: float = Field(ge=0.0, le=1.0)
    is_empty: bool
    image_b64: Optional[str] = None

    @model_validator(mode="after")
    def _validate_and_default_crop_bbox(self) -> "GridCellCrop":
        x1, y1, x2, y2 = self.bbox
        if self.crop_bbox is None:
            self.crop_bbox = self.bbox
        cx1, cy1, cx2, cy2 = self.crop_bbox
        if not (x1 <= cx1 < cx2 <= x2 and y1 <= cy1 < cy2 <= y2):
            raise ValueError(
                f"crop_bbox {self.crop_bbox} deve estar contido em bbox {self.bbox} (INV-05)."
            )
        return self


class GridRowCrops(BaseModel):
    row_idx: int = Field(ge=0)
    y_range: tuple[int, int]
    cells: list[GridCellCrop]

    def get_cell(self, col_idx: int) -> Optional[GridCellCrop]:
        """Obtém a célula pelo `col_idx` explícito, nunca pela posição da lista."""
        for cell in self.cells:
            if cell.col_idx == col_idx:
                return cell
        return None

    def cells_by_col(self) -> dict[int, GridCellCrop]:
        """Mapeia `{col_idx: GridCellCrop}` para consulta direta por coluna."""
        return {cell.col_idx: cell for cell in self.cells}


class PeripheralZoneCrop(BaseModel):
    zone_name: Literal["top_header", "left_margin_vertical", "document_title_area"]
    bbox: BBox
    rotated_degrees: Literal[0, 90, 180, 270] = 0
    image_b64: Optional[str] = None
    ocr_text: Optional[str] = None
    ocr_confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class LogicalBlockCrops(BaseModel):
    block_index: int = Field(ge=1)
    table_index: int = Field(default=1, ge=1)
    header_row_idx: int = Field(ge=0)
    y_range: tuple[int, int]
    bbox: Optional[BBox] = None
    data_rows: list[GridRowCrops]
    peripheral_crops: list[PeripheralZoneCrop] = Field(default_factory=list)


class DetectedTable(BaseModel):
    table_index: int = Field(ge=1)
    bbox: BBox
    y_lines: list[int]
    x_lines: list[int]
    rows: list[GridRowCrops] = Field(default_factory=list)


class VisionResult(BaseModel):
    image_width: int = Field(ge=1)
    image_height: int = Field(ge=1)
    rotation_applied: Literal[0, 90, 180, 270] = 0
    scale_factor: float = Field(default=1.0, gt=0.0, le=1.0)
    deskew_angle_deg: float = 0.0
    perspective_applied: bool = False
    normalized_image_jpeg: bytes = Field(default=b"", repr=False)
    tables: list[DetectedTable] = Field(default_factory=list)
    blocks: list[LogicalBlockCrops] = Field(default_factory=list)
    title_crop: Optional[PeripheralZoneCrop] = None
    footer_rows: list[GridRowCrops] = Field(default_factory=list)
    column_map: dict[int, str] = Field(default_factory=dict)
    alerts: list[Alert] = Field(default_factory=list)
