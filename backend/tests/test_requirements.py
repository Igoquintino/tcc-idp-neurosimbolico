"""Testes TDD da estrutura de dependências de produção e dev (Task T0.4)."""

import ast
import importlib
import importlib.util
import re
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
REQUIREMENTS_PROD = BACKEND_DIR / "requirements.txt"
REQUIREMENTS_DEV = BACKEND_DIR / "requirements-dev.txt"

_PINNED_LINE_RE = re.compile(
    r"^(?P<name>[A-Za-z0-9_.-]+)(?:\[(?P<extras>[A-Za-z0-9_,.-]+)\])?==(?P<version>[^\s#]+)$"
)


def _normalize_pkg_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _parse_requirements(path: Path) -> tuple[list[str], dict[str, tuple[str, str, set[str]]]]:
    """Retorna (linhas -r/include, mapa normalizado -> (nome_original, versao, extras))."""
    includes: list[str] = []
    pinned: dict[str, tuple[str, str, set[str]]] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith(("-r ", "--requirement ")):
            includes.append(line.split(None, 1)[1].strip())
            continue
        match = _PINNED_LINE_RE.match(line)
        assert match is not None, (
            f"Linha em {path.name} deve ter versão estritamente fixada com '==' (INV-09): {line!r}"
        )
        name = match.group("name")
        extras = {
            e.strip().lower()
            for e in (match.group("extras") or "").split(",")
            if e.strip()
        }
        version = match.group("version")
        pinned[_normalize_pkg_name(name)] = (name, version, extras)
    return includes, pinned


def test_requirements_txt_contains_pinned_production_deps() -> None:
    """Produção deve conter apenas dependências diretas fixadas com `==`."""
    includes, pinned = _parse_requirements(REQUIREMENTS_PROD)
    assert includes == [], "requirements.txt de produção não deve incluir outros arquivos -r"

    expected_packages = {
        "fastapi": set(),
        "uvicorn": {"standard"},
        "pydantic": set(),
        "pydantic-settings": set(),
        "python-multipart": set(),
        "httpx": set(),
        "numpy": set(),
        "opencv-python-headless": set(),
        "onnxruntime": set(),
        "rapidfuzz": set(),
        "pillow": set(),
        "python-dotenv": set(),
        "rapidocr-onnxruntime": set(),
    }

    for pkg, expected_extras in expected_packages.items():
        assert pkg in pinned, f"Dependência obrigatória ausente em requirements.txt: {pkg}"
        _, version, extras = pinned[pkg]
        assert version and not version.startswith("<"), f"Versão inválida para {pkg}: {version}"
        assert expected_extras.issubset(extras), (
            f"Extras esperados {expected_extras} ausentes para {pkg}: {extras}"
        )

    assert set(pinned.keys()) == set(expected_packages.keys()), (
        "requirements.txt deve listar apenas dependências diretas de produção; "
        f"diferença: {set(pinned.keys()) ^ set(expected_packages.keys())}"
    )


def test_requirements_txt_excludes_obsolete_and_forbidden_packages() -> None:
    """Produção não deve conter paddlepaddle, requests nem pacotes obsoletos/pesados (INV-07, INV-08)."""
    _, pinned = _parse_requirements(REQUIREMENTS_PROD)
    forbidden = {
        "paddlepaddle",
        "paddlepaddle-gpu",
        "paddleocr",
        "requests",
        "asarpy",
        "cloudpickle",
        "opentelemetry-api",
        "jiwer",
        "scikit-learn",
        "scipy",
    }
    present = forbidden & set(pinned.keys())
    assert not present, f"Pacotes proibidos/obsoletos encontrados em requirements.txt: {sorted(present)}"


def test_requirements_dev_includes_prod_and_pinned_dev_tools() -> None:
    """requirements-dev.txt deve referenciar requirements.txt e fixar ferramentas de dev."""
    includes, pinned = _parse_requirements(REQUIREMENTS_DEV)
    assert "requirements.txt" in includes, "requirements-dev.txt deve referenciar '-r requirements.txt'"

    for pkg in ("pytest", "pytest-asyncio", "ruff", "jiwer", "requests"):
        assert pkg in pinned, f"Dependência de desenvolvimento ausente em requirements-dev.txt: {pkg}"


def test_no_requests_in_production_code_or_scripts() -> None:
    """INV-07: nenhum módulo em backend/app/ ou backend/scripts/ pode importar `requests`."""
    scan_dirs = [BACKEND_DIR / "app", BACKEND_DIR / "scripts"]
    offenders: list[str] = []

    for base_dir in scan_dirs:
        if not base_dir.exists():
            continue
        for py_file in sorted(base_dir.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "requests" or alias.name.startswith("requests."):
                            offenders.append(f"{py_file}:{node.lineno}")
                elif (
                    isinstance(node, ast.ImportFrom)
                    and node.module
                    and (node.module == "requests" or node.module.startswith("requests."))
                ):
                    offenders.append(f"{py_file}:{node.lineno}")

    assert not offenders, f"Uso proibido de `requests` detectado (INV-07): {offenders}"


def test_no_obsolete_packages_imported_in_app() -> None:
    """INV-08: backend/app/ não deve importar pacotes removidos nem paddle."""
    app_dir = BACKEND_DIR / "app"
    forbidden_modules = {
        "asarPy",
        "cloudpickle",
        "jiwer",
        "sklearn",
        "scipy",
        "paddle",
        "paddleocr",
    }
    offenders: list[str] = []

    for py_file in sorted(app_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_mod = alias.name.split(".", 1)[0]
                    if root_mod in forbidden_modules:
                        offenders.append(f"{py_file}:{node.lineno} ({root_mod})")
            elif isinstance(node, ast.ImportFrom) and node.module:
                root_mod = node.module.split(".", 1)[0]
                if root_mod in forbidden_modules:
                    offenders.append(f"{py_file}:{node.lineno} ({root_mod})")

    assert not offenders, f"Imports obsoletos/proibidos em backend/app/: {offenders}"


def test_rapidocr_onnxruntime_importable_without_paddle_in_python_312() -> None:
    """INV-08 / INV-09: rapidocr_onnxruntime, cv2 e onnxruntime importam em Python 3.12 sem paddlepaddle."""
    assert sys.version_info[:2] == (3, 12), f"Esperado Python 3.12.x, encontrado {sys.version}"
    assert importlib.util.find_spec("paddle") is None, "paddle não deve estar instalado (INV-08)"
    assert importlib.util.find_spec("paddlepaddle") is None, "paddlepaddle não deve estar instalado (INV-08)"

    cv2 = importlib.import_module("cv2")
    ort = importlib.import_module("onnxruntime")
    rapidocr = importlib.import_module("rapidocr_onnxruntime")

    assert hasattr(cv2, "__version__")
    assert hasattr(ort, "InferenceSession")
    assert hasattr(rapidocr, "RapidOCR")
