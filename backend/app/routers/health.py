from fastapi import APIRouter, Depends

from app.config import Settings, get_settings
from app.schemas import HealthResponse

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthResponse)
def get_health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Retorna o estado da API com versão e modo mock vindos das configurações."""
    return HealthResponse(
        status="ok",
        version=settings.version,
        mock_mode=settings.mock_mode,
        ocr_loaded=False,
    )
