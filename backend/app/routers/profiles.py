from pathlib import Path
from typing import Annotated, Any

from app.config import Settings, get_settings
from app.errors import ApiError
from app.schemas import ProfileSummary, ProfileValidationResponse
from app.services import profile_loader
from fastapi import APIRouter, Depends

router = APIRouter(prefix="/api/profiles", tags=["profiles"])
SettingsDep = Annotated[Settings, Depends(get_settings)]


def _profiles_dir(settings: Settings) -> Path | None:
    return settings.PROFILES_DIR


@router.get("", response_model=list[ProfileSummary])
def list_profiles(settings: SettingsDep) -> list[ProfileSummary]:
    """Lista todos os perfis de documento válidos disponíveis."""
    return profile_loader.list_profiles(profiles_dir=_profiles_dir(settings))


@router.post("/validate", response_model=ProfileValidationResponse)
def validate_profile(payload: dict[str, Any]) -> ProfileValidationResponse:
    """Valida um perfil JSON contra `profile.schema.json`, AST whitelist e regras semânticas sem gravar em disco."""
    try:
        profile_loader.validate_profile_data(payload)
    except profile_loader.ProfileValidationError as exc:
        return ProfileValidationResponse(valid=False, errors=exc.errors)
    return ProfileValidationResponse(valid=True, errors=[])


@router.post("", status_code=201, response_model=ProfileSummary)
def create_profile(
    payload: dict[str, Any],
    settings: SettingsDep,
) -> ProfileSummary:
    """Valida e cria um novo perfil JSON imutável (bloqueia sobrescrita de `profile_id` existente)."""
    try:
        return profile_loader.save_profile(payload, profiles_dir=_profiles_dir(settings))
    except profile_loader.ProfileValidationError as exc:
        raise ApiError(
            422,
            "invalid_profile",
            str(exc),
            details={"errors": exc.errors},
        ) from exc
    except profile_loader.ProfileAlreadyExistsError as exc:
        raise ApiError(409, "profile_already_exists", str(exc)) from exc


@router.get("/{profile_id}")
def get_profile(
    profile_id: str,
    settings: SettingsDep,
) -> dict[str, Any]:
    """Retorna o JSON completo e validado de um perfil pelo `profile_id`."""
    try:
        return profile_loader.load_profile(profile_id, profiles_dir=_profiles_dir(settings))
    except profile_loader.ProfileNotFoundError as exc:
        raise ApiError(404, "profile_not_found", str(exc)) from exc
    except profile_loader.ProfileValidationError as exc:
        raise ApiError(
            422,
            "invalid_profile",
            str(exc),
            details={"errors": exc.errors},
        ) from exc
