# 05 — Infraestrutura, Dependências, Segredos e LGPD

---

## 1. Segredos: ação imediata 🔴

| Onde | Conteúdo | Ação |
|------|----------|------|
| `organização.txt` | 2 chaves OpenRouter (`sk-or-v1-…`) + 1 token Cloudflare (`cfut_…`) | **Revogar as 3 credenciais** nos painéis, gerar novas só no `.env` e apagar as chaves do arquivo |
| `teste_api.py` | Chave OpenRouter *hardcoded* | Trocar por `os.environ["OPENROUTER_API_KEY"]` (com `python-dotenv`) |
| `.env` | Chaves reais (correto) | Manter fora do git. Já está ignorado |

> Os arquivos **não estão no histórico do git** (verificado), então não é preciso reescrever o histórico. Mas as chaves ficaram em texto puro no disco e foram lidas por ferramentas automáticas durante esta auditoria. Por isso trate-as como comprometidas e faça a rotação.

**Corrigir o `.gitignore`:** remover a linha `.gitignore`. Hoje o próprio arquivo de regras não é versionado, então um clone novo do repositório não tem proteção nenhuma e o `.env` pode ser commitado por engano. Adicionar também:
```gitignore
backend/data/
backend/models/*.onnx
debug_overlay_*.jpg
frontend/.env*
!.env.example
```

---

## 2. Dependências (`backend/requirements.txt`)

### Diagnóstico
- ✅ Presentes e necessárias: `fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`, `python-multipart` (upload), `httpx`, `opencv-python-headless`, `numpy`, `onnxruntime`, `RapidFuzz` (Jaro-Winkler), `jiwer`, `python-dotenv`, `pillow`.
- ❌ **Faltando instalar (`T0.4`):** o runtime de OCR definido em **D1 (Log #32)** — **`rapidocr-onnxruntime`** (`det`, `cls` e `rec` em ONNX, sem dependência do `paddlepaddle`). *(Nota: a validação de perfis na `T1.3` foi implementada com stdlib + Pydantic, dispensando `jsonschema`.)*
- ⚠️ **Removíveis da imagem de produção:** `requests` (ir para `requirements-dev.txt`), `asarPy`, `cloudpickle`, `opentelemetry-api` (sem uso). `jiwer` só serve à Etapa 8 e pode ir para dev.
- ⚠️ **Peso:** `scikit-learn` + `scipy` somam cerca de 150 MB de disco e uns 80 MB de RAM no import, só para TF-IDF, que é **extensão futura**. Opções: (a) mover para dev/opcional e fazer import *lazy* dentro da função; (b) TF-IDF simples com `numpy` (umas 30 linhas).
- ⚠️ **`requirements.txt` originalmente congelado em Python 3.13:** **D5 fechada (Log #32 / `T0.3` ✅)** — o ambiente local e o `.venv` já operam exclusivamente em **Python 3.12.3**, em paridade com a imagem `python:3.12.3-slim`. Resta apenas limpar e recongelar `requirements.txt` dentro do container 3.12.3 (`T0.4` e `T9.1`).

### Proposta

```text
# requirements.txt (produção, Python 3.12.3)
fastapi==0.165.0
uvicorn[standard]==0.54.0
pydantic==2.14.4
pydantic-settings==2.16.3
python-multipart==0.0.34
httpx==0.28.1
numpy==2.5.5
opencv-python-headless==5.1.0.95
onnxruntime==1.32.0
RapidFuzz==3.14.6
pillow==13.0.0
python-dotenv==1.2.4
# D1 fechada (Log #32) — motor de OCR local (det, cls e rec em ONNX, sem paddlepaddle; fixar na T0.4):
rapidocr-onnxruntime==<fixar>

# requirements-dev.txt
-r requirements.txt
pytest
pytest-asyncio
ruff
jiwer==4.0.0
requests==2.34.2
scikit-learn==1.9.1   # se TF-IDF continuar como extensão
```
**Processo de congelamento reprodutível:**
`docker compose run --rm backend pip freeze > backend/requirements.lock.txt`, gerado **dentro** da imagem 3.12.3 e citado no artigo.

---

## 3. Modelos ONNX (C3 / D1 — `rapidocr-onnxruntime`)

- `backend/scripts/download_models.py` baixa os pesos ONNX de `det`, `cls` e `rec` (e o dicionário de caracteres, quando aplicável) utilizados pelo **`rapidocr-onnxruntime`** (sem `paddlepaddle`) de URLs fixas, **verifica o SHA-256** contra um `models/manifest.json` versionado e grava em `backend/models/`.
- O Dockerfile executa o script no build, numa camada separada para aproveitar o cache.
- O `HealthResponse.ocr_loaded` e o `Provenance.ocr_models_sha256` expõem os hashes. O hash entra na tabela de versionamento do TCC.
- Medir a RAM real com `docker stats` em uma ficha de 36 linhas (meta < 512 MB).

---

## 4. Dockerfile proposto

```dockerfile
FROM python:3.12.3-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    OMP_NUM_THREADS=1            # limita threads do onnxruntime/opencv em tier gratuito

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

# Modelos em camada própria (cache)
COPY scripts/download_models.py models/manifest.json ./build/
RUN python build/download_models.py --manifest build/manifest.json --out /app/models

COPY ./app /app/app
COPY ./profiles /app/profiles

# Usuário sem privilégios
RUN useradd --create-home --uid 1000 appuser && mkdir -p /app/data && chown -R appuser /app/data
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
```
Mudanças em relação ao atual: usuário não-root, healthcheck, modelos no build, `tests/` fora da imagem de produção, `OMP_NUM_THREADS` e worker único (o modelo é carregado uma vez só).

**`backend/.dockerignore`:**
```text
__pycache__/
*.pyc
.pytest_cache/
tests/
docs/
data/
models/*.onnx
.env
```

---

## 5. `docker-compose.yml` proposto

```yaml
services:
  backend:
    build: { context: ./backend, dockerfile: Dockerfile }
    container_name: tcc-idp-backend
    ports: ["8000:8000"]
    env_file: [.env]
    volumes:
      - ./backend/app:/app/app            # dev: hot reload
      - ./backend/profiles:/app/profiles
      - ./backend/data:/app/data          # NOVO: jobs + log de correções (ground truth)
      - ./backend/tests:/app/tests        # só dev
    command: uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload   # dev
    mem_limit: 512m
    restart: unless-stopped

  frontend:
    image: node:24.15.0-slim
    container_name: tcc-idp-frontend
    working_dir: /app
    ports: ["5173:5173"]
    environment:
      - VITE_API_PROXY_TARGET=http://backend:8000
    volumes:
      - ./frontend:/app
      - frontend_node_modules:/app/node_modules   # evita conflito com node_modules do host
    command: sh -c "npm ci && npm run dev -- --host 0.0.0.0"
    depends_on:
      backend: { condition: service_healthy }
    profiles: [full]

volumes:
  frontend_node_modules:
```
Hoje os volumes montam o código, mas o `CMD` não tem `--reload`, então as mudanças não recarregam. O `npm install` sem `package-lock.json` também quebra a reprodutibilidade (use `npm ci` com o lock versionado).

---

## 6. `.env.example` completo

```dotenv
# --- Execução ---
MOCK_EXTERNAL_APIS=true
APP_VERSION=0.1.0
LOG_LEVEL=INFO
CORS_ORIGINS=http://localhost:5173
MAX_UPLOAD_MB=15
DATA_DIR=/app/data
MODELS_DIR=/app/models

# --- Jev 1.14 via OpenRouter ---
OPENROUTER_API_KEY=sua_chave_openrouter_aqui
OPENROUTER_DECISIONS_URL=https://openrouter.ai/api/alpha/decisions
JEV_MODEL_ID=typesafe/jev-1.14
JEV_TIMEOUT_S=30

# --- Gemma 4 via Cloudflare Workers AI ---
CLOUDFLARE_ACCOUNT_ID=seu_account_id_cloudflare_aqui
CLOUDFLARE_API_TOKEN=seu_token_workers_ai_aqui
CLOUDFLARE_VLM_MODEL=@cf/google/gemma-4-26b-a4b-it
VLM_TEMPERATURE=0
VLM_SEED=42
VLM_BATCH_SIZE=10
VLM_TIMEOUT_S=30
HTTP_MAX_RETRIES=3

# --- CSV ---
CSV_DELIMITER=;
```
(Lembrar da quebra de linha no fim do arquivo. A versão atual termina sem `\n`.)

---

## 7. LGPD e ética: controles verificáveis

| Controle | Implementação | Como verificar (teste) |
|----------|---------------|------------------------|
| Só recortes de células `vlm_tally` vão para a nuvem | `extractors.py` filtra por `column.extractor == "vlm_tally"` | Teste com cliente HTTP mock: afirmar que nenhum `PeripheralZoneCrop` nem célula `ppocr_onnx` é enviado |
| Cabeçalhos, datas e títulos processados localmente | Zonas periféricas sempre via `ocr_onnx` | Idem |
| Recortes sem contexto identificável | O recorte é só o miolo da célula, sem metadados no prompt além do `cell_id` | Revisar o prompt no teste de snapshot |
| Sem segredos em logs | Logger com filtro que mascara `Authorization` | Teste de log |
| Direito de exclusão | `DELETE /api/documents/{id}` apaga o diretório do job | Teste de API |
| Retenção local definida | Rotina que limpa jobs com mais de N dias (configurável). Os dados de ground truth ficam em diretório separado e anonimizado | Documentar no TCC |
| Nenhuma auto-correção | `raw_value` imutável; `auto_correct` com `const: false` no JSON Schema | Teste de propriedade: `raw_value` igual antes e depois do `symbolic_filter` |
