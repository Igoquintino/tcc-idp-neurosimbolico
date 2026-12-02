# `tcc-idp-neurosimbolico`

Sistema de **IDP (Intelligent Document Processing) neuro-simbólico** para digitalização de fichas de papel manuscritas (MVP 1: *Ficha de controle semanal* da Zootecnia — gaiolas, aves e ovos), com revisão humana (*Human-in-the-Loop*) e exportação CSV determinística fiel ao papel.

> **Quer usar a ferramenta no navegador e configurar perfis?**
> Depois de subir os servidores abaixo, siga o tutorial prático em **[`docs/guia_uso_navegador.md`](./docs/guia_uso_navegador.md)** (inclui fluxo de processamento, revisão HITL, atalhos de teclado, editor visual de perfis e o que já funciona antes da integração completa do pipeline).

---

## Estado atual para testes no navegador

Todos os módulos individuais do pipeline (`vision_grid.py`, `extractors.py`, `symbolic_filter.py`, `jev_decider.py`, `csv_exporter.py`) e a interface web estão implementados e testados (backlog oficial 73/73 concluído).

Atualmente, o orquestrador assíncrono (`backend/app/services/orchestrator.py`) ainda executa o **modo *stub* guiado pelo perfil** (`build_stub_document_response`) — ou seja, **ainda sem ligar as etapas reais `2 → 3 → 4 → 5` sobre os pixels da imagem**. Mesmo assim, você já consegue testar no navegador, de ponta a ponta e **sem gastar créditos de API**:

- upload e normalização/rotação real da imagem enviada;
- criação, validação no backend e uso imediato de novos perfis JSON em `/perfis`;
- revisão HITL completa (tabela, visualizador com zoom, recortes `/crop` da sua foto, `PATCH` otimista com preservação de `raw_value` e `corrections.jsonl`);
- aprovação (`review_metrics.jsonl`) e download de CSV real (`layout_papel` e `tabular_tidy`).

---

## Como ligar os dois servidores

### 1. Preparar o `.env` (apenas na primeira vez)

Copie o modelo de variáveis na raiz do repositório (**nunca versione o `.env` real**):

```bash
cp .env.example .env
```

Com `APP_ENV=development` e `MOCK_EXTERNAL_APIS=true` (padrões do `.env.example`), o sistema funciona **100% offline**, sem necessidade de chaves da OpenRouter ou da Cloudflare.

---

### Opção A — Rodar localmente (sem Docker)

Requer **Python 3.12.3** (no `.venv` da raiz) e **Node.js 24.15.0** (`frontend/`).

#### Terminal 1 — Backend (FastAPI na porta `8000`)

Execute **a partir da raiz do repositório** (para carregar o `.env` da raiz e usar `backend/data` e `backend/models` no lugar de `/app/*`):

```bash
APP_ENV=development \
MOCK_EXTERNAL_APIS=true \
DATA_DIR=./backend/data \
MODELS_DIR=./backend/models \
.venv/bin/uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

#### Terminal 2 — Frontend (React + Vite na porta `5173`)

Em outro terminal, na raiz do repositório:

```bash
cd frontend
npm ci   # apenas na primeira vez (ou se package-lock.json mudar)
VITE_API_PROXY_TARGET=http://127.0.0.1:8000 npm run dev
```

> **Atenção:** fora do Docker, **`VITE_API_PROXY_TARGET=http://127.0.0.1:8000` é obrigatório** — sem ele, o proxy `/api` do Vite tenta conectar no hostname interno do Docker Compose (`http://backend:8000`).

---

### Opção B — Rodar com Docker Compose (servidor / máquina com Docker)

```bash
# Backend + Frontend juntos (API em :8000, Web em :5173)
docker compose --profile full up --build

# Ou somente backend (API em :8000)
docker compose up --build backend
```

Para simular o ambiente de produção (`APP_ENV=production`, `mem_limit: 512m`, container não-root `appuser`, sem volume de código/testes):

```bash
docker compose -f docker-compose.prod.yml up --build -d
```

> Em `APP_ENV=production`, o backend aplica validação *fail-fast* (`INV-11`): exige `MOCK_EXTERNAL_APIS` explícito, `CORS_ORIGINS` sem wildcard `*` e credenciais válidas quando `MOCK_EXTERNAL_APIS=false`. Veja o guia completo de deploy em [`docs/deploy/guia_deploy_free_tier.md`](./docs/deploy/guia_deploy_free_tier.md).

---

### 2. Verificar se os dois servidores estão no ar

```bash
curl http://127.0.0.1:8000/api/health
```

Resposta esperada em modo mock:

```json
{"status":"ok","version":"0.1.0","mock_mode":true,"ocr_loaded":false}
```

Endereços úteis:

- **Interface Web (Navegador):** `http://localhost:5173`
  - Processar ficha: `http://localhost:5173/`
  - Configurar / criar perfis: `http://localhost:5173/perfis`
- **Documentação interativa da API (Swagger):** `http://127.0.0.1:8000/docs`

> Próximo passo: abra **[`docs/guia_uso_navegador.md`](./docs/guia_uso_navegador.md)** para o tutorial passo a passo de uso no navegador e configuração de perfis.

---

## Como rodar os testes automatizados

```bash
# Backend (suíte completa offline em modo mock)
MOCK_EXTERNAL_APIS=true OMP_NUM_THREADS=1 .venv/bin/pytest backend/tests -q

# Lint do backend (mesma regra do CI)
.venv/bin/ruff check --select E4,E7,E9,F backend/app backend/scripts backend/tests

# Frontend (Vitest + build de produção)
cd frontend && npm test && npm run build
```

---

## Arquitetura resumida (pipeline de 8 etapas)

| Etapa | Módulo | Responsabilidade |
|:-----:|--------|------------------|
| 0 | `backend/profiles/*.json` | Perfil JSON descreve o documento (colunas, tipos, regras, limiares). Motor genérico, domínio no perfil |
| 1 | `backend/app/main.py` + `routers/` | API FastAPI (`/api/*`: saúde, perfis, upload, revisão, exportação) |
| 2 | `backend/app/pipeline/vision_grid.py` | OpenCV + classificador de orientação ONNX: orientação, *deskew*, detecção de grade, células vazias, blocos e zonas periféricas |
| 3 | `backend/app/pipeline/extractors.py` | Roteador: vazio → `empty_default`; dígitos/texto → OCR local ONNX (`rapidocr-onnxruntime`); riscos de contagem → VLM (`vlm_tally`) |
| 4 | `backend/app/pipeline/symbolic_filter.py` | Regex, Jaro-Winkler e avaliador AST seguro de regras do perfil (**só alerta, nunca auto-corrige**) |
| 5 | `backend/app/pipeline/jev_decider.py` | OpenRouter Decisions (`typesafe/jev-1.14`) calibra `confidence` apenas nas linhas sinalizadas |
| 6 | `frontend/` (React + Vite) | Revisão HITL (tabela, foto, recorte ampliado, editor visual de perfis); correções humanas viram *ground truth* |
| 7 | `backend/app/pipeline/csv_exporter.py` | Exportação CSV determinística (`human_value ?? parsed_value ?? ""`), sem IA |
| 8 | `backend/tests/evaluate_metrics.py` | Avaliação científica: CER, F1 por coluna, calibração (ECE/Brier), custos e *ablation* |

---

## Variáveis de ambiente (`.env.example`)

> Todos os valores abaixo são exemplos/padrões do `.env.example`. **Nunca** coloque chaves ou tokens reais em código, documentação ou commits.

| Variável | Padrão / Placeholder | Descrição |
|----------|----------------------|-----------|
| `APP_ENV` | `development` | Ambiente (`development`, `test` ou `production`). Em `production`, exige `MOCK_EXTERNAL_APIS` explícito e `CORS_ORIGINS` sem wildcard `*` |
| `MOCK_EXTERNAL_APIS` | `true` | Quando `true`, usa fixtures locais em `backend/tests/fixtures/` sem chamar APIs externas |
| `APP_VERSION` | `0.1.0` | Versão exposta em `/api/health` e na API FastAPI |
| `LOG_LEVEL` | `INFO` | Nível de log da aplicação |
| `CORS_ORIGINS` | `http://localhost:5173` | Origens permitidas no CORS (múltiplas separadas por `,`) |
| `MAX_UPLOAD_MB` | `15` | Tamanho máximo de upload de imagem (MB) |
| `DATA_DIR` | `/app/data` | Diretório de persistência local dos jobs e logs de correção (fora do Docker, use `./backend/data`) |
| `MODELS_DIR` | `/app/models` | Diretório dos pesos ONNX locais (fora do Docker, use `./backend/models`) |
| `FIXTURES_DIR` | *(opcional)* | Diretório customizado das fixtures mock `{vlm,jev}/*.json` (padrão: `backend/tests/fixtures`) |
| `OPENROUTER_API_KEY` | `sua_chave_openrouter_aqui` | Segredo OpenRouter (obrigatório apenas se `MOCK_EXTERNAL_APIS=false`) |
| `OPENROUTER_DECISIONS_URL` | `https://openrouter.ai/api/alpha/decisions` | Endpoint da OpenRouter Decisions API |
| `JEV_MODEL_ID` | `typesafe/jev-1.14` | Modelo de decisão calibrada (Jev) |
| `JEV_TIMEOUT_S` | `30` | Timeout (segundos) para chamadas ao Jev |
| `CLOUDFLARE_ACCOUNT_ID` | `seu_account_id_cloudflare_aqui` | ID da conta Cloudflare (obrigatório apenas se `MOCK_EXTERNAL_APIS=false`) |
| `CLOUDFLARE_API_TOKEN` | `seu_token_workers_ai_aqui` | Token Workers AI (obrigatório apenas se `MOCK_EXTERNAL_APIS=false`) |
| `CLOUDFLARE_VLM_MODEL` | `@cf/google/gemma-4-26b-a4b-it` | Modelo VLM para leitura de marcas de contagem |
| `VLM_TEMPERATURE` | `0` | Temperatura do VLM |
| `VLM_SEED` | `42` | Semente para reprodutibilidade |
| `VLM_BATCH_SIZE` | `10` | Quantidade máxima de recortes por lote na VLM |
| `VLM_TIMEOUT_S` | `30` | Timeout (segundos) para chamadas ao VLM |
| `HTTP_MAX_RETRIES` | `3` | Número de tentativas em falhas transitórias HTTP |
| `CSV_DELIMITER` | `;` | Separador padrão do CSV exportado |

---

## Aviso de LGPD e privacidade

- **Minimização de dados em nuvem:** quando `MOCK_EXTERNAL_APIS=false`, somente recortes isolados de células `vlm_tally` (sem contexto de cabeçalho ou metadados) são enviados ao VLM. Títulos, cabeçalhos, datas, margens e observações são processados **exclusivamente em OCR local**.
- **Fontes e ativos locais:** o frontend utiliza apenas fontes/ativos *self-hosted*, sem chamadas a CDNs externos.
- **Imagens de teste locais:** as fichas reais usadas para testes ficam **apenas no ambiente local** em `backend/docs/image/` e são ignoradas pelo `.gitignore` (não são versionadas no Git). Consulte [`backend/docs/image/README.md`](./backend/docs/image/README.md) para inventário e regras de anonimização.

---

## Documentação relacionada

- **[`docs/guia_uso_navegador.md`](./docs/guia_uso_navegador.md)** — Tutorial prático de uso no navegador, revisão HITL e configuração de perfis
- [`docs/deploy/guia_deploy_free_tier.md`](./docs/deploy/guia_deploy_free_tier.md) — Deploy gratuito (Render + Cloudflare Pages) e verificação de container
- [`agente.md`](./agente.md) — Guia de consulta, invariantes (`INV-01`…`INV-12`) e matriz de tasks
- [`docs/auditoria/README.md`](./docs/auditoria/README.md) — Auditoria técnica completa (`01`…`06`)
- [`pipeline_tcc.md`](./pipeline_tcc.md) — Especificação científica do pipeline
- [`auditoria_tcc.md`](./auditoria_tcc.md) — Log histórico de decisões arquiteturais
- [`docs/registro_modificacoes.md`](./docs/registro_modificacoes.md) — Registro cronológico de todas as alterações
