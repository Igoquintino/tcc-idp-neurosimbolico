from fastapi import APIRouter, FastAPI

from app.schemas import HealthResponse

APP_TITLE = "TCC IDP Neuro-Simbólico API"
APP_VERSION = "0.1.0"

app = FastAPI(title=APP_TITLE, version=APP_VERSION)

health_router = APIRouter(prefix="/api", tags=["health"])


@health_router.get("/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    """Retorna o estado mínimo da API (esqueleto F0/T0.5, sem leitura de .env)."""
    return HealthResponse(
        status="ok",
        version=APP_VERSION,
        mock_mode=True,
        ocr_loaded=False,
    )


app.include_router(health_router)
