FROM python:3.12.3-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    OMP_NUM_THREADS=1 \
    APP_ENV=production

WORKDIR /app

# Dependência mínima de sistema para opencv-python-headless
RUN apt-get update && apt-get install -y --no-install-recommends \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Instala fecho exato de produção (Python 3.12.3) sem GUI opencv-python (INV-08 / INV-09)
COPY requirements.txt requirements.lock.txt ./
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir --no-deps -r requirements.lock.txt && \
    python -c "import cv2, onnxruntime, rapidocr_onnxruntime"

# Pesos ONNX em camada própria para cache de build e validação SHA-256 (T3.1)
COPY scripts/download_models.py ./build/download_models.py
COPY models/manifest.json /app/models/manifest.json
RUN python build/download_models.py --manifest /app/models/manifest.json --out /app/models

COPY ./app /app/app
COPY ./profiles /app/profiles
# tests/ fica fora da imagem de produção (ver .dockerignore); em dev é montado via compose

# Usuário sem privilégios (T9.1)
RUN useradd --create-home --uid 1000 appuser && \
    mkdir -p /app/data && \
    chown -R appuser:appuser /app/data /app/models /app/profiles
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/api/health')" || exit 1

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
