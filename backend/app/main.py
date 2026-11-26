from fastapi import APIRouter, Depends, FastAPI

from app.config import Settings, get_settings
from app.schemas import HealthResponse

APP_TITLE = "TCC IDP Neuro-Simbólico API"

app = FastAPI(title=APP_TITLE, version=get_settings().version)

health_router = APIRouter(prefix="/api", tags=["health"])


@health_router.get("/health", response_model=HealthResponse)
def get_health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Retorna o estado da API com versão e modo mock vindos das configurações."""
    return HealthResponse(
        status="ok",
        version=settings.version,
        mock_mode=settings.mock_mode,
        ocr_loaded=False,
    )


app.include_router(health_router)
