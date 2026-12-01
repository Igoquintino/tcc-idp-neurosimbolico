FROM python:3.12.3-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OMP_NUM_THREADS=1

WORKDIR /app

# Dependência mínima de sistema para opencv-python-headless
RUN apt-get update && apt-get install -y --no-install-recommends \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt && \
    pip install --no-cache-dir --force-reinstall --no-deps opencv-python-headless==5.1.0.95 && \
    python -c "import cv2, onnxruntime, rapidocr_onnxruntime"

# Pesos ONNX em camada própria para cache de build e validação SHA-256 (T3.1)
COPY scripts/download_models.py ./build/download_models.py
COPY models/manifest.json /app/models/manifest.json
RUN python build/download_models.py --manifest /app/models/manifest.json --out /app/models

COPY ./app /app/app
COPY ./profiles /app/profiles
# tests/ fica fora da imagem (ver .dockerignore); em dev é montado via volume no compose

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
