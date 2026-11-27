from app.routers.documents import legacy_processar_router, router as documents_router
from app.routers.health import router as health_router
from app.routers.profiles import router as profiles_router

__all__ = [
    "documents_router",
    "health_router",
    "legacy_processar_router",
    "profiles_router",
]
