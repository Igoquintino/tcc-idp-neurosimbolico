from typing import Annotated

from app.config import Settings, get_settings
from app.pipeline.ocr_onnx import is_ocr_loaded
from app.schemas import HealthResponse
from fastapi import APIRouter, Depends

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthResponse)
def get_health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Retorna o estado da API com versão, modo mock e estado lazy do OCR."""
    return HealthResponse(
        status="ok",
        version=settings.version,
        mock_mode=settings.mock_mode,
        ocr_loaded=is_ocr_loaded(),
    )
