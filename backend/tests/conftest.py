import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings  # noqa: E402


def pytest_configure(config: pytest.Config) -> None:
    """Garante MOCK_EXTERNAL_APIS=true antes da coleta/importação dos testes."""
    os.environ["MOCK_EXTERNAL_APIS"] = "true"
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _force_mock_mode_and_clear_settings_cache(monkeypatch: pytest.MonkeyPatch):
    """Força modo mock e limpa o cache de Settings antes e depois de cada teste."""
    monkeypatch.setenv("MOCK_EXTERNAL_APIS", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
