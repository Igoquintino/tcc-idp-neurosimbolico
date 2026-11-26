from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.errors import ApiError
from app.routers import documents_router, health_router, profiles_router
from app.schemas import ErrorResponse

APP_TITLE = "TCC IDP Neuro-Simbólico API"

app = FastAPI(title=APP_TITLE, version=get_settings().version)


@app.exception_handler(ApiError)
async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
    """Padroniza respostas de erro no envelope `ErrorResponse`."""
    payload = ErrorResponse(
        code=exc.code,
        message=exc.message,
        details=exc.details,
    )
    return JSONResponse(status_code=exc.status_code, content=payload.model_dump())


app.include_router(health_router)
app.include_router(profiles_router)
app.include_router(documents_router)
