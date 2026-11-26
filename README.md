# `tcc-idp-neurosimbolico`

Sistema de **IDP (Intelligent Document Processing) neuro-simbólico** para digitalização de fichas de papel manuscritas (MVP 1: *Ficha de controle semanal* da Zootecnia — gaiolas, aves e ovos), com revisão humana (*Human-in-the-Loop*) e exportação CSV determinística fiel ao papel.

---

## Como rodar

### 1. Configurar variáveis de ambiente

Copie o modelo de variáveis (nunca versione o `.env` real):

```bash
cp .env.example .env
```

Por padrão, `MOCK_EXTERNAL_APIS=true` permite executar o projeto e os testes **offline**, sem chaves reais da OpenRouter ou da Cloudflare.

> **Nota sobre Docker e modo mock:** como o `backend/Dockerfile` não copia `tests/` para a imagem, rodar o container com `MOCK_EXTERNAL_APIS=true` exige o volume `./backend/tests:/app/tests` montado (já configurado no `docker-compose.yml`). O caminho configurável de fixtures no `config.py` e a exigência explícita de `MOCK_EXTERNAL_APIS` (ou padrão `false`) em produção estão agendados para a fase **F9**.

### 2. Subir com Docker Compose

```bash
# Somente backend (API em http://localhost:8000)
docker compose up backend

# Backend + frontend Vite (http://localhost:5173)
docker compose --profile full up
```

Verifique o *healthcheck* da API:

```bash
curl http://localhost:8000/api/health
```

Resposta esperada em modo mock:

```json
{"status":"ok","version":"0.1.0","mock_mode":true,"ocr_loaded":false}
```

### 3. Rodar os testes em modo mock

```bash
cd backend && MOCK_EXTERNAL_APIS=true ../.venv/bin/python -m pytest -q
```

---

## Arquitetura resumida (pipeline de 8 etapas)

| Etapa | Módulo | Responsabilidade |
|:-----:|--------|------------------|
| 0 | `backend/profiles/*.json` | Perfil JSON descreve o documento (colunas, tipos, regras, limiares). Motor genérico, domínio no perfil |
| 1 | `backend/app/main.py` + `routers/` | API FastAPI (`/api/*`: saúde, perfis, upload, revisão, exportação) |
| 2 | `backend/app/pipeline/vision_grid.py` | OpenCV: orientação, *deskew*, detecção de grade, células vazias, blocos e zonas periféricas |
| 3 | `backend/app/pipeline/extractors.py` | Roteador: vazio → `empty_default`; dígitos/texto → OCR local ONNX; riscos de contagem → VLM (`vlm_tally`) |
| 4 | `backend/app/pipeline/symbolic_filter.py` | Regex, Jaro-Winkler e avaliador seguro de regras do perfil (**só alerta, nunca auto-corrige**) |
| 5 | `backend/app/pipeline/jev_decider.py` | OpenRouter Decisions (`typesafe/jev-1.14`) calibra `confidence` apenas nas linhas sinalizadas |
| 6 | `frontend/` (React + Vite) | Revisão HITL (tabela, foto, recorte ampliado); correções humanas viram *ground truth* |
| 7 | `backend/app/pipeline/csv_exporter.py` | Exportação CSV determinística (`human_value ?? parsed_value ?? ""`), sem IA |
| 8 | `backend/tests/evaluate_metrics.py` | Avaliação científica: CER, F1 por coluna, calibração (ECE/Brier) e *ablation* |

---

## Variáveis de ambiente (`.env.example`)

> Todos os valores abaixo são exemplos/padrões do `.env.example`. **Nunca** coloque chaves ou tokens reais em código, documentação ou commits.

| Variável | Padrão / Placeholder | Descrição |
|----------|----------------------|-----------|
| `MOCK_EXTERNAL_APIS` | `true` | Quando `true`, usa fixtures locais em `backend/tests/fixtures/` sem chamar APIs externas (em Docker exige o volume `./backend/tests:/app/tests`; na F9 produção exigirá definição explícita ou padrão `false`) |
| `APP_VERSION` | `0.1.0` | Versão exposta em `/api/health` e na API FastAPI |
| `LOG_LEVEL` | `INFO` | Nível de log da aplicação |
| `CORS_ORIGINS` | `http://localhost:5173` | Origens permitidas no CORS |
| `MAX_UPLOAD_MB` | `15` | Tamanho máximo de upload de imagem (MB) |
| `DATA_DIR` | `/app/data` | Diretório de persistência local dos jobs e logs de correção |
| `MODELS_DIR` | `/app/models` | Diretório dos pesos ONNX locais |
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

- [`agente.md`](./agente.md) — Guia de consulta, invariantes (`INV-01`…`INV-12`) e matriz de tasks
- [`docs/auditoria/README.md`](./docs/auditoria/README.md) — Auditoria técnica completa (`01`…`06`)
- [`pipeline_tcc.md`](./pipeline_tcc.md) — Especificação científica do pipeline
- [`auditoria_tcc.md`](./auditoria_tcc.md) — Log histórico de decisões arquiteturais
- [`docs/registro_modificacoes.md`](./docs/registro_modificacoes.md) — Registro cronológico de todas as alterações
