"""Testes TDD para download e validação SHA-256 de modelos ONNX (Task T3.1)."""

import hashlib
import json
import sys
from pathlib import Path

import httpx
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = BACKEND_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from download_models import (  # noqa: E402
    ManifestError,
    ModelIntegrityError,
    compute_sha256,
    download_models,
    load_manifest,
    verify_models,
)
from download_models import (  # noqa: E402
    main as cli_main,
)

MODEL_BYTES: dict[str, bytes] = {
    "det": b"onnx-det-header-" + (b"D" * (80 * 1024)),
    "cls": b"onnx-cls-header-" + (b"C" * (12 * 1024)),
    "rec": b"onnx-rec-header-" + (b"R" * (140 * 1024)),
}

MODEL_FILENAMES: dict[str, str] = {
    "det": "det_model.onnx",
    "cls": "cls_model.onnx",
    "rec": "rec_model.onnx",
}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _build_valid_manifest_payload(
    *,
    sha_overrides: dict[str, str] | None = None,
    size_overrides: dict[str, int] | None = None,
    include_size: bool = True,
) -> dict:
    sha_overrides = sha_overrides or {}
    size_overrides = size_overrides or {}
    models = {}
    for role, data in MODEL_BYTES.items():
        entry: dict = {
            "role": role,
            "filename": MODEL_FILENAMES[role],
            "url": f"https://example.org/models/{MODEL_FILENAMES[role]}",
            "sha256": sha_overrides.get(role, _sha256_bytes(data)),
        }
        if include_size:
            entry["size_bytes"] = size_overrides.get(role, len(data))
        models[role] = entry
    return {
        "schema_version": "1.0",
        "runtime": "rapidocr-onnxruntime==1.4.4",
        "models": models,
    }


def _write_manifest(path: Path, payload: dict | str) -> Path:
    if isinstance(payload, str):
        path.write_text(payload, encoding="utf-8")
    else:
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def _make_mock_client(
    responses: dict[str, tuple[int, bytes]],
    recorded_requests: list[httpx.Request] | None = None,
) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if recorded_requests is not None:
            recorded_requests.append(request)
        url = str(request.url)
        if url not in responses:
            return httpx.Response(404, content=b"not found")
        status, body = responses[url]
        return httpx.Response(status, content=body)

    return httpx.Client(transport=httpx.MockTransport(handler))


def _default_responses() -> dict[str, tuple[int, bytes]]:
    return {
        f"https://example.org/models/{MODEL_FILENAMES[role]}": (200, data)
        for role, data in MODEL_BYTES.items()
    }


def test_compute_sha256_multi_chunk(tmp_path: Path) -> None:
    """compute_sha256 lê em chunks de 64 KB e calcula SHA-256 exato."""
    sample = b"0123456789abcdef" * 10_000  # 160 KB (> 64 KB chunk)
    target = tmp_path / "sample.onnx"
    target.write_bytes(sample)

    assert compute_sha256(target) == hashlib.sha256(sample).hexdigest()


def test_download_models_success_with_mock_transport(tmp_path: Path) -> None:
    """Baixa det, cls e rec via httpx.MockTransport, grava arquivos e retorna hashes."""
    manifest_path = _write_manifest(tmp_path / "manifest.json", _build_valid_manifest_payload())
    out_dir = tmp_path / "models_out"
    requests_log: list[httpx.Request] = []

    with _make_mock_client(_default_responses(), requests_log) as client:
        hashes = download_models(manifest_path, out_dir, client=client)

    assert len(requests_log) == 3
    assert set(hashes.keys()) == {"det", "cls", "rec"}
    for role, data in MODEL_BYTES.items():
        dest = out_dir / MODEL_FILENAMES[role]
        assert dest.exists()
        assert dest.read_bytes() == data
        assert hashes[role] == _sha256_bytes(data)

    leftover_tmp = list(out_dir.glob("*.tmp"))
    assert leftover_tmp == []


def test_download_models_streams_in_chunks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """INV-08: download processa resposta em streaming por chunks sem exigir buffer único."""
    manifest_path = _write_manifest(tmp_path / "manifest.json", _build_valid_manifest_payload())
    out_dir = tmp_path / "models_out"
    chunk_sizes_observed: list[int] = []

    class ChunkedStream(httpx.SyncByteStream):
        def __init__(self, data: bytes, part_size: int = 16 * 1024) -> None:
            self._data = data
            self._part_size = part_size

        def __iter__(self):
            for offset in range(0, len(self._data), self._part_size):
                chunk = self._data[offset : offset + self._part_size]
                chunk_sizes_observed.append(len(chunk))
                yield chunk

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        for role, data in MODEL_BYTES.items():
            if url.endswith(MODEL_FILENAMES[role]):
                return httpx.Response(200, stream=ChunkedStream(data))
        return httpx.Response(404)

    monkeypatch.setattr("download_models.CHUNK_SIZE", 16 * 1024)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        hashes = download_models(manifest_path, out_dir, client=client)

    assert len(chunk_sizes_observed) > 10
    assert hashes == {role: _sha256_bytes(data) for role, data in MODEL_BYTES.items()}


def test_download_models_hash_mismatch_aborts_and_leaves_no_file(tmp_path: Path) -> None:
    """INV-09: SHA-256 divergente aborta com ModelIntegrityError e remove .tmp sem criar destino."""
    wrong_hash = "0" * 64
    manifest_path = _write_manifest(
        tmp_path / "manifest.json",
        _build_valid_manifest_payload(sha_overrides={"cls": wrong_hash}),
    )
    out_dir = tmp_path / "models_out"

    with (
        _make_mock_client(_default_responses()) as client,
        pytest.raises(ModelIntegrityError, match="cls"),
    ):
        download_models(manifest_path, out_dir, client=client)

    assert not (out_dir / MODEL_FILENAMES["cls"]).exists()
    assert list(out_dir.glob("*.tmp")) == []


def test_download_models_aborts_early_when_stream_exceeds_size_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """INV-08 / INV-09: aborta streaming imediatamente ao ultrapassar size_bytes sem consumir chunks seguintes."""
    expected_bytes = b"A" * 15
    payload = _build_valid_manifest_payload(
        sha_overrides={"det": _sha256_bytes(expected_bytes)},
        size_overrides={"det": len(expected_bytes)},
    )
    manifest_path = _write_manifest(tmp_path / "manifest.json", payload)
    out_dir = tmp_path / "models_out"
    chunks_yielded: list[int] = []

    class OversizedStream(httpx.SyncByteStream):
        def __iter__(self):
            for idx, part in enumerate((b"1" * 10, b"2" * 10, b"3" * 10), start=1):
                chunks_yielded.append(idx)
                yield part

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith(MODEL_FILENAMES["det"]):
            return httpx.Response(200, stream=OversizedStream())
        return httpx.Response(200, content=b"unused")

    monkeypatch.setattr("download_models.CHUNK_SIZE", 10)
    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(ModelIntegrityError, match="excedido"),
    ):
        download_models(manifest_path, out_dir, client=client)

    assert chunks_yielded == [1, 2]
    assert not (out_dir / MODEL_FILENAMES["det"]).exists()
    assert list(out_dir.glob("*.tmp")) == []


def test_download_models_size_mismatch_aborts_and_leaves_no_file(tmp_path: Path) -> None:
    """Divergência de size_bytes aborta com ModelIntegrityError e apaga .tmp."""
    manifest_path = _write_manifest(
        tmp_path / "manifest.json",
        _build_valid_manifest_payload(size_overrides={"rec": 999}),
    )
    out_dir = tmp_path / "models_out"

    with (
        _make_mock_client(_default_responses()) as client,
        pytest.raises(ModelIntegrityError, match="rec"),
    ):
        download_models(manifest_path, out_dir, client=client)

    assert not (out_dir / MODEL_FILENAMES["rec"]).exists()
    assert list(out_dir.glob("*.tmp")) == []


def test_download_models_idempotent_zero_http_when_valid(tmp_path: Path) -> None:
    """Arquivos existentes com SHA-256 válido são reutilizados com 0 requisições HTTP."""
    manifest_path = _write_manifest(tmp_path / "manifest.json", _build_valid_manifest_payload())
    out_dir = tmp_path / "models_out"
    out_dir.mkdir()
    for role, data in MODEL_BYTES.items():
        (out_dir / MODEL_FILENAMES[role]).write_bytes(data)

    requests_log: list[httpx.Request] = []
    with _make_mock_client(_default_responses(), requests_log) as client:
        hashes = download_models(manifest_path, out_dir, client=client)

    assert requests_log == []
    assert hashes == {role: _sha256_bytes(data) for role, data in MODEL_BYTES.items()}


def test_download_models_corrupted_existing_aborts_without_force(tmp_path: Path) -> None:
    """Arquivo pré-existente corrompido aborta com ModelIntegrityError sem sobrescrever quando force=False."""
    manifest_path = _write_manifest(tmp_path / "manifest.json", _build_valid_manifest_payload())
    out_dir = tmp_path / "models_out"
    out_dir.mkdir()
    for role, data in MODEL_BYTES.items():
        (out_dir / MODEL_FILENAMES[role]).write_bytes(data)
    corrupted_bytes = b"corrupted-det"
    (out_dir / MODEL_FILENAMES["det"]).write_bytes(corrupted_bytes)

    requests_log: list[httpx.Request] = []
    with (
        _make_mock_client(_default_responses(), requests_log) as client,
        pytest.raises(ModelIntegrityError, match="det"),
    ):
        download_models(manifest_path, out_dir, force=False, client=client)

    assert requests_log == []
    assert (out_dir / MODEL_FILENAMES["det"]).read_bytes() == corrupted_bytes


def test_download_models_force_overwrites_corrupted_existing(tmp_path: Path) -> None:
    """Com force=True, arquivo pré-existente corrompido é rebaixado e validado."""
    manifest_path = _write_manifest(tmp_path / "manifest.json", _build_valid_manifest_payload())
    out_dir = tmp_path / "models_out"
    out_dir.mkdir()
    for role, data in MODEL_BYTES.items():
        (out_dir / MODEL_FILENAMES[role]).write_bytes(data)
    (out_dir / MODEL_FILENAMES["det"]).write_bytes(b"corrupted-det")

    requests_log: list[httpx.Request] = []
    with _make_mock_client(_default_responses(), requests_log) as client:
        hashes = download_models(manifest_path, out_dir, force=True, client=client)

    assert len(requests_log) == 3
    assert (out_dir / MODEL_FILENAMES["det"]).read_bytes() == MODEL_BYTES["det"]
    assert hashes["det"] == _sha256_bytes(MODEL_BYTES["det"])


def test_verify_only_and_verify_models_without_network(tmp_path: Path) -> None:
    """--verify-only / verify_models validam arquivos locais sem rede e falham se faltar ou divergir."""
    manifest_path = _write_manifest(tmp_path / "manifest.json", _build_valid_manifest_payload())
    out_dir = tmp_path / "models_out"
    out_dir.mkdir()
    for role, data in MODEL_BYTES.items():
        (out_dir / MODEL_FILENAMES[role]).write_bytes(data)

    requests_log: list[httpx.Request] = []
    with _make_mock_client({}, requests_log) as client:
        hashes = download_models(manifest_path, out_dir, verify_only=True, client=client)
    assert requests_log == []
    assert hashes == verify_models(manifest_path, out_dir)

    (out_dir / MODEL_FILENAMES["rec"]).unlink()
    with pytest.raises(ModelIntegrityError, match="rec"):
        verify_models(manifest_path, out_dir)

    (out_dir / MODEL_FILENAMES["rec"]).write_bytes(b"tampered")
    with pytest.raises(ModelIntegrityError, match="rec"):
        verify_models(manifest_path, out_dir)


def test_download_models_http_error_aborts_without_tmp(tmp_path: Path) -> None:
    """Erro HTTP (404/500) aborta sem deixar arquivos .tmp residuais."""
    manifest_path = _write_manifest(tmp_path / "manifest.json", _build_valid_manifest_payload())
    out_dir = tmp_path / "models_out"
    responses = _default_responses()
    responses[f"https://example.org/models/{MODEL_FILENAMES['cls']}"] = (500, b"server error")

    with (
        _make_mock_client(responses) as client,
        pytest.raises(httpx.HTTPStatusError),
    ):
        download_models(manifest_path, out_dir, client=client)

    assert not (out_dir / MODEL_FILENAMES["cls"]).exists()
    assert list(out_dir.glob("*.tmp")) == []


@pytest.mark.parametrize(
    "mutator",
    [
        lambda p: p["models"].pop("cls"),
        lambda p: p["models"]["det"].__setitem__("sha256", "abc123"),
        lambda p: p["models"]["det"].__setitem__("sha256", "A" * 64),
        lambda p: p["models"]["rec"].__setitem__("filename", "../escape.onnx"),
        lambda p: p["models"]["rec"].__setitem__("filename", "nested/rec.onnx"),
        lambda p: p["models"]["rec"].__setitem__("filename", "not_onnx.bin"),
        lambda p: p["models"]["det"].__setitem__("url", "http://insecure.example.org/det.onnx"),
        lambda p: p["models"]["det"].__setitem__("url", "file:///etc/passwd"),
        lambda p: p["models"]["det"].__setitem__("size_bytes", 0),
        lambda p: p["models"]["det"].__setitem__("size_bytes", True),
        lambda p: p.__setitem__("runtime", ""),
    ],
)
def test_load_manifest_rejects_invalid_manifests(tmp_path: Path, mutator) -> None:
    """load_manifest rejeita roles faltantes, sha256 inválido, path traversal e URL não-HTTPS."""
    payload = _build_valid_manifest_payload()
    mutator(payload)
    manifest_path = _write_manifest(tmp_path / "bad_manifest.json", payload)

    with pytest.raises(ManifestError):
        load_manifest(manifest_path)


def test_cli_exit_codes_for_verify_only_and_failures(tmp_path: Path) -> None:
    """CLI retorna exit code 0 em sucesso e != 0 em erro de integridade ou manifesto."""
    manifest_path = _write_manifest(tmp_path / "manifest.json", _build_valid_manifest_payload())
    out_dir = tmp_path / "models_out"
    out_dir.mkdir()
    for role, data in MODEL_BYTES.items():
        (out_dir / MODEL_FILENAMES[role]).write_bytes(data)

    exit_ok = cli_main(
        ["--manifest", str(manifest_path), "--out", str(out_dir), "--verify-only"]
    )
    assert exit_ok == 0

    (out_dir / MODEL_FILENAMES["cls"]).write_bytes(b"corrupted")
    exit_fail = cli_main(
        ["--manifest", str(manifest_path), "--out", str(out_dir), "--verify-only"]
    )
    assert exit_fail != 0


def test_real_repository_manifest_valid_and_pinned() -> None:
    """backend/models/manifest.json real atende ao schema e fixa SHA-256/URLs HTTPS."""
    real_manifest_path = BACKEND_DIR / "models" / "manifest.json"
    assert real_manifest_path.exists(), "backend/models/manifest.json deve existir"

    manifest = load_manifest(real_manifest_path)
    assert manifest["runtime"].startswith("rapidocr-onnxruntime==")
    assert set(manifest["models"].keys()) == {"det", "cls", "rec", "doc_ori"}

    for role in ("det", "cls", "rec", "doc_ori"):
        entry = manifest["models"][role]
        assert entry["role"] == role
        assert entry["filename"].endswith(".onnx")
        assert entry["url"].startswith("https://")
        assert len(entry["sha256"]) == 64
        assert entry.get("size_bytes", 0) > 0


def test_load_manifest_accepts_doc_ori_and_rejects_invalid_doc_ori(tmp_path: Path) -> None:
    """load_manifest aceita role opcional doc_ori (.onnx) e rejeita extensão/caminho inválidos."""
    payload = _build_valid_manifest_payload()
    doc_ori_bytes = b"onnx-doc-ori-header-" + (b"O" * 4096)
    payload["models"]["doc_ori"] = {
        "role": "doc_ori",
        "filename": "doc_ori.onnx",
        "url": "https://example.org/models/doc_ori.onnx",
        "sha256": _sha256_bytes(doc_ori_bytes),
        "size_bytes": len(doc_ori_bytes),
    }
    valid_path = _write_manifest(tmp_path / "manifest_doc_ori.json", payload)
    loaded = load_manifest(valid_path)
    assert "doc_ori" in loaded["models"]
    assert loaded["models"]["doc_ori"]["filename"] == "doc_ori.onnx"

    bad_ext = json.loads(json.dumps(payload))
    bad_ext["models"]["doc_ori"]["filename"] = "doc_ori.bin"
    with pytest.raises(ManifestError):
        load_manifest(_write_manifest(tmp_path / "bad_ext.json", bad_ext))

    bad_path = json.loads(json.dumps(payload))
    bad_path["models"]["doc_ori"]["filename"] = "../doc_ori.onnx"
    with pytest.raises(ManifestError):
        load_manifest(_write_manifest(tmp_path / "bad_path.json", bad_path))


def test_no_secrets_or_dotenv_access_in_download_script_or_manifest() -> None:
    """INV-11: script e manifesto não possuem segredos nem leem .env / Authorization."""
    script_text = (SCRIPTS_DIR / "download_models.py").read_text(encoding="utf-8")
    manifest_text = (BACKEND_DIR / "models" / "manifest.json").read_text(encoding="utf-8")

    for forbidden in (".env", "OPENROUTER_API_KEY", "CLOUDFLARE_API_TOKEN", "sk-or-v1-", "cfut_"):
        assert forbidden not in script_text
        assert forbidden not in manifest_text
    assert "Authorization" not in script_text


def test_dockerfile_builds_model_layer_without_tests() -> None:
    """Dockerfile instala fecho lockfile com opencv-python-headless, valida imports e copia manifest para /app/models."""
    dockerfile_text = (BACKEND_DIR / "Dockerfile").read_text(encoding="utf-8")
    lock_text = (BACKEND_DIR / "requirements.lock.txt").read_text(encoding="utf-8")
    assert "pip install --no-cache-dir --no-deps -r requirements.lock.txt" in dockerfile_text
    assert "opencv-python-headless==5.1.0.95" in lock_text
    assert "\nopencv-python==" not in f"\n{lock_text}"
    assert 'python -c "import cv2, onnxruntime, rapidocr_onnxruntime"' in dockerfile_text
    assert "COPY models/manifest.json /app/models/manifest.json" in dockerfile_text
    assert (
        "RUN python build/download_models.py --manifest /app/models/manifest.json --out /app/models"
        in dockerfile_text
    )
    assert "OMP_NUM_THREADS=1" in dockerfile_text
    assert "COPY ./tests" not in dockerfile_text
