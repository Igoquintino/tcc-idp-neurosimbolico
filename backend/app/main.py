from typing import Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.errors import ApiError
from app.routers import (
    documents_router,
    health_router,
    legacy_processar_router,
    profiles_router,
)
from app.schemas import ErrorResponse

APP_TITLE = "TCC IDP Neuro-Simbólico API"


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    """Cria e configura a instância FastAPI com CORS e routers registrados."""
    cfg = settings or get_settings()
    application = FastAPI(title=APP_TITLE, version=cfg.version)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(ApiError)
    async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
        """Padroniza respostas de erro no envelope `ErrorResponse`."""
        payload = ErrorResponse(
            code=exc.code,
            message=exc.message,
            details=exc.details,
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    application.include_router(health_router)
    application.include_router(profiles_router)
    application.include_router(documents_router)
    application.include_router(legacy_processar_router)
    return application


app = create_app()
