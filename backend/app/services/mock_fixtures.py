import json
from pathlib import Path
from typing import Any, Literal

from app.config import get_settings

FixtureCategory = Literal["vlm", "jev"]

DEFAULT_FIXTURES_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
_VALID_CATEGORIES = frozenset({"vlm", "jev"})


class FixtureNotFoundError(FileNotFoundError):
    """Erro levantado quando uma fixture mock solicitada não existe."""


def _resolve_fixture_path(
    category: FixtureCategory,
    name: str,
    fixtures_dir: Path | None = None,
) -> Path:
    if category not in _VALID_CATEGORIES:
        raise ValueError(
            f"Categoria de fixture inválida: {category!r}. Use 'vlm' ou 'jev'."
        )
    if not name or not name.strip():
        raise ValueError("Nome da fixture não pode ser vazio.")
    if "/" in name or "\\" in name or ".." in name:
        raise ValueError(f"Nome de fixture inválido (caminho não permitido): {name!r}")

    filename = name if name.endswith(".json") else f"{name}.json"
    configured_dir = get_settings().FIXTURES_DIR
    base_dir = (fixtures_dir or configured_dir or DEFAULT_FIXTURES_DIR).resolve()
    category_dir = (base_dir / category).resolve()
    target = (category_dir / filename).resolve()

    if target.parent != category_dir:
        raise ValueError(f"Caminho fora do diretório de fixtures: {name!r}")
    return target


def load_fixture(
    category: FixtureCategory,
    name: str,
    *,
    fixtures_dir: Path | None = None,
) -> dict[str, Any]:
    """Carrega uma fixture JSON local de `tests/fixtures/{vlm,jev}/` sem usar rede."""
    path = _resolve_fixture_path(category, name, fixtures_dir=fixtures_dir)
    if not path.is_file():
        raise FixtureNotFoundError(
            f"Fixture mock '{category}/{path.name}' não encontrada em '{path.parent}'."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def load_vlm_fixture(
    name: str, *, fixtures_dir: Path | None = None
) -> dict[str, Any]:
    """Carrega uma fixture de resposta VLM (`vlm_tally`)."""
    return load_fixture("vlm", name, fixtures_dir=fixtures_dir)


def load_jev_fixture(
    name: str, *, fixtures_dir: Path | None = None
) -> dict[str, Any]:
    """Carrega uma fixture de resposta Jev (`decisions`)."""
    return load_fixture("jev", name, fixtures_dir=fixtures_dir)
