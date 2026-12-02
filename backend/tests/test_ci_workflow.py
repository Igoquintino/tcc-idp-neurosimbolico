"""Validações estruturais do workflow de CI em `.github/workflows/ci.yml` (T9.3 / INV-11)."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "ci.yml"


def test_ci_workflow_covers_required_jobs_versions_and_lgpd_guards() -> None:
    """T9.3 / INV-11: CI roda lint, pytest mock, build frontend e docker build sem segredos."""
    assert CI_WORKFLOW_PATH.is_file(), f"Arquivo de CI ausente: {CI_WORKFLOW_PATH}"
    content = CI_WORKFLOW_PATH.read_text(encoding="utf-8")

    # Permissões mínimas e sem segredos
    assert re.search(r"permissions:\s*\n\s+contents:\s*read", content)
    assert "sk-or-v1-" not in content
    assert "cfut_" not in content
    assert "secrets." not in content

    # Jobs obrigatórios
    assert re.search(r"(?m)^\s{2}backend:\s*$", content)
    assert re.search(r"(?m)^\s{2}frontend:\s*$", content)
    assert re.search(r"(?m)^\s{2}docker-build:\s*$", content)

    # Versões e comandos esperados
    assert "3.12.3" in content
    assert "24.15.0" in content
    assert re.search(r"MOCK_EXTERNAL_APIS:\s*[\"']?true[\"']?|MOCK_EXTERNAL_APIS=true", content)
    assert "ruff check --select E4,E7,E9,F backend/app backend/scripts backend/tests" in content
    assert "pytest backend/tests" in content
    assert "npm test" in content
    assert "npm run build" in content
    assert "docker build -f backend/Dockerfile backend" in content
