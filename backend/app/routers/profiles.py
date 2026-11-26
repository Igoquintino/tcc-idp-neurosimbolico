from typing import Any

from fastapi import APIRouter

from app.errors import ApiError
from app.schemas import ProfileSummary
from app.services import profile_loader

router = APIRouter(prefix="/api/profiles", tags=["profiles"])


@router.get("", response_model=list[ProfileSummary])
def list_profiles() -> list[ProfileSummary]:
    """Lista todos os perfis de documento válidos disponíveis."""
    return profile_loader.list_profiles()


@router.get("/{profile_id}")
def get_profile(profile_id: str) -> dict[str, Any]:
    """Retorna o JSON completo e validado de um perfil pelo `profile_id`."""
    try:
        return profile_loader.load_profile(profile_id)
    except profile_loader.ProfileNotFoundError as exc:
        raise ApiError(404, "profile_not_found", str(exc)) from exc
    except profile_loader.ProfileValidationError as exc:
        raise ApiError(
            422,
            "invalid_profile",
            str(exc),
            details={"errors": exc.errors},
        ) from exc
