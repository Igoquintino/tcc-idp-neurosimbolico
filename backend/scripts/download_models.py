"""Download e verificação SHA-256 dos pesos ONNX locais (Task T3.1)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

CHUNK_SIZE = 65536
REQUIRED_ROLES: tuple[str, ...] = ("det", "cls", "rec")
ALLOWED_ROLES: frozenset[str] = frozenset({"det", "cls", "rec", "doc_ori", "rec_keys"})
ONNX_ROLES: frozenset[str] = frozenset({"det", "cls", "rec", "doc_ori"})
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
DEFAULT_TIMEOUT_S = 60.0

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST_PATH = BACKEND_DIR / "models" / "manifest.json"
DEFAULT_MODELS_DIR = BACKEND_DIR / "models"


class ManifestError(ValueError):
    """Erro de estrutura ou validação no arquivo manifest.json."""


class ModelIntegrityError(RuntimeError):
    """Erro de ausência, tamanho ou SHA-256 divergente nos pesos ONNX."""


def compute_sha256(path: Path) -> str:
    """Calcula o SHA-256 hexadecimal minúsculo de um arquivo em chunks de 64 KB."""
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK_SIZE):
            hasher.update(chunk)
    return hasher.hexdigest()


def _validate_filename(filename: Any, *, role: str) -> str:
    if not isinstance(filename, str) or not filename.strip():
        raise ManifestError(f"filename inválido para role '{role}'.")
    if "/" in filename or "\\" in filename or "\x00" in filename:
        raise ManifestError(f"filename com separador de caminho proibido para '{role}': {filename!r}")
    if filename in {".", ".."} or ".." in filename or Path(filename).name != filename:
        raise ManifestError(f"filename inseguro (path traversal) para '{role}': {filename!r}")
    if role in ONNX_ROLES and not filename.endswith(".onnx"):
        raise ManifestError(f"filename para '{role}' deve terminar com '.onnx': {filename!r}")
    if filename.endswith(".tmp"):
        raise ManifestError(f"filename não pode terminar com '.tmp': {filename!r}")
    return filename


def _validate_url(url: Any, *, role: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise ManifestError(f"url ausente ou vazia para role '{role}'.")
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ManifestError(f"url para '{role}' deve usar HTTPS com host válido: {url!r}")
    return url


def _validate_model_entry(role_key: str, raw_entry: Any) -> dict[str, Any]:
    if role_key not in ALLOWED_ROLES:
        raise ManifestError(f"Role desconhecida no manifest: {role_key!r}")
    if not isinstance(raw_entry, dict):
        raise ManifestError(f"Entrada do modelo '{role_key}' deve ser um objeto JSON.")

    entry_role = raw_entry.get("role")
    if entry_role != role_key:
        raise ManifestError(
            f"Campo 'role' ({entry_role!r}) deve coincidir com a chave '{role_key}'."
        )

    filename = _validate_filename(raw_entry.get("filename"), role=role_key)
    url = _validate_url(raw_entry.get("url"), role=role_key)

    sha256 = raw_entry.get("sha256")
    if not isinstance(sha256, str) or not _SHA256_RE.match(sha256):
        raise ManifestError(
            f"sha256 inválido para '{role_key}': esperado 64 hex chars minúsculos."
        )

    validated: dict[str, Any] = {
        "role": role_key,
        "filename": filename,
        "url": url,
        "sha256": sha256,
    }

    if "size_bytes" in raw_entry and raw_entry["size_bytes"] is not None:
        size_bytes = raw_entry["size_bytes"]
        if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or size_bytes <= 0:
            raise ManifestError(
                f"size_bytes inválido para '{role_key}': deve ser inteiro positivo."
            )
        validated["size_bytes"] = size_bytes

    return validated


def load_manifest(manifest_path: Path) -> dict[str, Any]:
    """Carrega e valida o manifest.json de pesos ONNX."""
    if not manifest_path.is_file():
        raise ManifestError(f"Arquivo manifest não encontrado: {manifest_path}")

    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ManifestError(f"JSON inválido em {manifest_path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ManifestError("Manifest deve ser um objeto JSON na raiz.")

    schema_version = raw.get("schema_version")
    if not isinstance(schema_version, str) or not schema_version.strip():
        raise ManifestError("Campo obrigatório 'schema_version' ausente ou inválido.")

    runtime = raw.get("runtime")
    if not isinstance(runtime, str) or not runtime.strip():
        raise ManifestError("Campo obrigatório 'runtime' ausente ou inválido.")

    raw_models = raw.get("models")
    if not isinstance(raw_models, dict):
        raise ManifestError("Campo obrigatório 'models' deve ser um objeto mapeando roles.")

    missing_roles = [role for role in REQUIRED_ROLES if role not in raw_models]
    if missing_roles:
        raise ManifestError(f"Roles obrigatórias ausentes no manifest: {', '.join(missing_roles)}")

    validated_models: dict[str, dict[str, Any]] = {}
    seen_filenames: set[str] = set()
    for role_key, raw_entry in raw_models.items():
        entry = _validate_model_entry(role_key, raw_entry)
        if entry["filename"] in seen_filenames:
            raise ManifestError(f"filename duplicado no manifest: {entry['filename']!r}")
        seen_filenames.add(entry["filename"])
        validated_models[role_key] = entry

    return {
        "schema_version": schema_version,
        "runtime": runtime,
        "models": validated_models,
    }


def _verify_single_file(entry: dict[str, Any], file_path: Path) -> str:
    role = entry["role"]
    if not file_path.is_file():
        raise ModelIntegrityError(
            f"Modelo '{role}' ausente em {file_path}."
        )

    expected_size = entry.get("size_bytes")
    if expected_size is not None:
        actual_size = file_path.stat().st_size
        if actual_size != expected_size:
            raise ModelIntegrityError(
                f"Tamanho divergente para modelo '{role}' ({file_path.name}): "
                f"esperado {expected_size} bytes, obtido {actual_size} bytes."
            )

    actual_sha = compute_sha256(file_path)
    expected_sha = entry["sha256"]
    if actual_sha != expected_sha:
        raise ModelIntegrityError(
            f"SHA-256 divergente para modelo '{role}' ({file_path.name}): "
            f"esperado {expected_sha}, obtido {actual_sha}."
        )
    return actual_sha


def verify_models(manifest_path: Path, models_dir: Path) -> dict[str, str]:
    """Verifica existência, tamanho (se informado) e SHA-256 de todos os modelos do manifesto."""
    manifest = load_manifest(manifest_path)
    verified: dict[str, str] = {}
    for role, entry in manifest["models"].items():
        file_path = models_dir / entry["filename"]
        verified[role] = _verify_single_file(entry, file_path)
    return verified


def _stream_download_and_verify(
    entry: dict[str, Any],
    dest_path: Path,
    client: httpx.Client,
) -> str:
    role = entry["role"]
    tmp_path = dest_path.with_name(f"{dest_path.name}.tmp")
    expected_size = entry.get("size_bytes")
    expected_sha = entry["sha256"]

    hasher = hashlib.sha256()
    total_bytes = 0

    try:
        with client.stream("GET", entry["url"], follow_redirects=True) as response:
            response.raise_for_status()
            with tmp_path.open("wb") as handle:
                for chunk in response.iter_bytes(chunk_size=CHUNK_SIZE):
                    if not chunk:
                        continue
                    total_bytes += len(chunk)
                    if expected_size is not None and total_bytes > expected_size:
                        raise ModelIntegrityError(
                            f"Tamanho máximo excedido no download de '{role}' ({dest_path.name}): "
                            f"esperado {expected_size} bytes, recebido mais de {expected_size} bytes."
                        )
                    handle.write(chunk)
                    hasher.update(chunk)

        if expected_size is not None and total_bytes != expected_size:
            raise ModelIntegrityError(
                f"Tamanho divergente no download de '{role}' ({dest_path.name}): "
                f"esperado {expected_size} bytes, recebido {total_bytes} bytes."
            )

        actual_sha = hasher.hexdigest()
        if actual_sha != expected_sha:
            raise ModelIntegrityError(
                f"SHA-256 divergente no download de '{role}' ({dest_path.name}): "
                f"esperado {expected_sha}, obtido {actual_sha}."
            )

        os.replace(tmp_path, dest_path)
        return actual_sha
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def download_models(
    manifest_path: Path,
    out_dir: Path,
    *,
    force: bool = False,
    verify_only: bool = False,
    client: httpx.Client | None = None,
) -> dict[str, str]:
    """Baixa (em streaming) e valida os pesos ONNX declarados no manifest.json."""
    if verify_only:
        return verify_models(manifest_path, out_dir)

    manifest = load_manifest(manifest_path)
    out_dir.mkdir(parents=True, exist_ok=True)

    def _run_with_client(active_client: httpx.Client) -> dict[str, str]:
        hashes: dict[str, str] = {}
        for role, entry in manifest["models"].items():
            dest_path = out_dir / entry["filename"]
            if dest_path.exists() and not force:
                hashes[role] = _verify_single_file(entry, dest_path)
            else:
                hashes[role] = _stream_download_and_verify(entry, dest_path, active_client)
        return hashes

    if client is not None:
        return _run_with_client(client)

    timeout = httpx.Timeout(DEFAULT_TIMEOUT_S, connect=15.0)
    with httpx.Client(timeout=timeout) as managed_client:
        return _run_with_client(managed_client)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Baixa e valida SHA-256 dos pesos ONNX locais definidos em manifest.json."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST_PATH,
        help="Caminho para o arquivo manifest.json.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_MODELS_DIR,
        help="Diretório de destino dos arquivos .onnx.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Apenas valida os arquivos locais sem fazer requisições HTTP.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Força o re-download mesmo se os arquivos já existirem.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Ponto de entrada CLI para download/verificação dos modelos ONNX."""
    args = _build_parser().parse_args(argv)
    try:
        hashes = download_models(
            args.manifest,
            args.out,
            force=args.force,
            verify_only=args.verify_only,
        )
    except (ManifestError, ModelIntegrityError, httpx.HTTPError, OSError) as exc:
        print(f"Erro ao validar/baixar modelos ONNX: {exc}", file=sys.stderr)
        return 1

    for role, sha in hashes.items():
        print(f"{role}: OK (sha256={sha})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
