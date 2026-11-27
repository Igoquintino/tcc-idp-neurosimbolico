# agente.md — Guia de consulta do projeto `tcc-idp-neurosimbolico`

> **Para quem é:** qualquer agente de IA ou pessoa que vá mexer neste repositório.
> **Origem:** juntei a auditoria técnica de 24/11/2026 (`docs/auditoria/01..06`, commit `b635bfe`) com as correções feitas em 25/11/2026.
> **Toda modificação** (código, configuração, docs, perfis, agentes, este arquivo) é registrada com **data, hora e motivo** em [`docs/registro_modificacoes.md`](./docs/registro_modificacoes.md). Veja a seção 10.7.
> **Regra de ouro:** este arquivo é o **resumo** para consulta rápida. Os detalhes completos ficam em [`docs/auditoria/`](./docs/auditoria/README.md), e a especificação científica fica em [`pipeline_tcc.md`](./pipeline_tcc.md) e [`auditoria_tcc.md`](./auditoria_tcc.md) (log de decisões).

---

## 1. O que é o projeto

Um sistema de **IDP (Intelligent Document Processing) neuro-simbólico** que digitaliza fichas de papel manuscritas (MVP 1: *Ficha de controle semanal* da Zootecnia: gaiolas, aves e ovos) e gera um **CSV fiel ao papel**. O pesquisador revisa no meio do caminho (*Human-in-the-Loop*).

**Pipeline (8 etapas):**

| Etapa | Módulo | O que faz |
|-------|--------|-----------|
| 0 | `backend/profiles/*.json` | Perfil JSON descreve o documento (colunas, regras, limiares). **Motor genérico, domínio no perfil** |
| 1 | `app/main.py` + `routers/` | API FastAPI (upload, status, revisão, exportação) |
| 2 | `pipeline/vision_grid.py` | OpenCV: orientação, deskew, grade, células vazias, blocos lógicos, zonas periféricas |
| 3 | `pipeline/extractors.py` | Roteador: vazio → `empty_default`; dígitos → OCR local ONNX via `rapidocr-onnxruntime` (`det`, `cls` e `rec` sem `paddlepaddle`, rota `ppocr_onnx`); marcas de contagem → VLM Gemma 4 na Cloudflare (`vlm_tally`) |
| 4 | `pipeline/symbolic_filter.py` + `rule_engine.py` | Regex, Jaro-Winkler, regras do perfil. **Só alerta, nunca corrige** |
| 5 | `pipeline/jev_decider.py` | Jev 1.14 (OpenRouter Decisions API) calibra a `confidence` só das linhas com alerta |
| 6 | `frontend/` (React + Vite) | Revisão HITL: tabela + foto + recorte ampliado; correções viram *ground truth* |
| 7 | `pipeline/csv_exporter.py` | CSV determinístico (`layout_papel` ou `tabular_tidy`), sem IA |
| 8 | `tests/evaluate_metrics.py` | CER, F1 por coluna, calibração (ECE/Brier), tempo de revisão, *ablation* |

---

## 2. Invariantes (nunca quebrar)

> Cada invariante tem um ID (`INV-01`…`INV-12`) usado na matriz de complexidade (seção 10.2). **Tocar em um invariante exige sinalização explícita** (protocolo 10.4).

1. **INV-01 · `raw_value` é imutável.** O extrator escreve uma vez. Ao lado dele só existem `parsed_value` (normalização sintática) e `human_value` (correção humana). O CSV exporta `human_value ?? parsed_value ?? ""`.
2. **INV-02 · Nenhuma auto-correção.** `auto_correct` tem que ser `false` em toda regra (o JSON Schema usa `const: false`). A camada simbólica e o Jev **só sinalizam**.
3. **INV-03 · Fidelidade estrita.** Nada some sem aviso: tabela não detectada, tinta fora da grade, coluna sem mapeamento → **alerta**, nunca descarte silencioso.
4. **INV-04 · Schema-driven.** Nenhum texto de domínio, nome de coluna ou número mágico no motor. Tudo vem do perfil (`layout.vision`, `columns[]`, `validation_rules[]`, `jev`).
5. **INV-05 · LGPD.** Só recortes de células `vlm_tally` (sem contexto) saem da máquina. Título, cabeçalho, margem e datas vão **sempre** para o OCR local. Fontes do frontend em *self-host*.
6. **INV-06 · Sem `eval()` / `exec()`.** As regras do perfil passam por um avaliador seguro (AST *whitelist*). Operando `None` → resultado `None` + alerta `rule_not_evaluable`.
7. **INV-07 · Cliente HTTP único: `httpx`.** O `requests` só aparece em scripts locais de teste (`requirements-dev.txt`).
8. **INV-08 · Orçamento de RAM < 512 MB** no container (tier gratuito). Modelo ONNX como *lazy singleton*, imagem reduzida para no máximo ~2500 px, 1 worker.
9. **INV-09 · Reprodutibilidade.** Todo `result.json` grava `pipeline_version`, `profile_id` + hash, IDs de modelo, `seed`, `temperature` e o SHA-256 dos pesos ONNX.
10. **INV-10 · Todo alerta tem origem:** `source ∈ {vision, extractor, regex, rule, jev, human}`.
11. **INV-11 · Segredos só no `.env`.** Nunca em código, `.md`, `.txt` ou log (o logger mascara `Authorization`).
12. **INV-12 · Árvore congelada (Log #18).** Não renomear nem mover arquivos existentes. Só acrescentar, e registrar a mudança em `auditoria_tcc.md`.

---

## 3. Arquitetura-alvo (acréscimos marcados com `+`)

```text
backend/
├── Dockerfile · requirements.txt · + requirements-dev.txt · .dockerignore
├── + scripts/download_models.py      # baixa e verifica (SHA-256) os pesos ONNX
├── + models/                          # *.onnx (ignorados no git)
├── + data/jobs/{job_id}/              # input.jpg, result.json, corrections.jsonl (ignorado)
├── + data/ground_truth/
├── docs/image/  docs/response/        # imagens de teste e golden files
├── profiles/ zootecnia_controle_semanal.json · + profile.schema.json
├── app/
│   ├── main.py (só app, CORS e routers) · schemas.py · + config.py
│   ├── + routers/ health.py · profiles.py · documents.py
│   ├── + services/ orchestrator.py · profile_loader.py · storage.py
│   └── pipeline/ vision_grid · extractors · + ocr_onnx · symbolic_filter · + rule_engine · jev_decider · csv_exporter
└── tests/ evaluate_metrics.py · + conftest · + test_*.py · + fixtures/{vlm,jev}/
frontend/
├── package.json · + index.html · + vite.config.js (proxy /api → backend:8000)
└── src/ App.jsx · + api/client.js · + hooks/useJobPolling.js · + pages/{Process,Review,Profiles}Page.jsx
        components/{ProfileSelector,ImageUpload,AuditTable,+CellInspector,+ImageViewer,+ProcessingStatus,+ExportBar}.jsx
        styles/{main,+tokens,+components}.css
```

**Responsabilidades e o que cada módulo NÃO deve fazer:**

| Módulo | Não deve |
|--------|----------|
| `vision_grid.py` | Chamar OCR/VLM diretamente (recebe `col0_text_reader` injetado); dilatar traços |
| `extractors.py` | Validar regras de domínio ou corrigir valores |
| `symbolic_filter.py` | Alterar `raw_value` |
| `jev_decider.py` | Mudar valores; decidir sem o limiar do perfil |
| `csv_exporter.py` | Usar IA |
| `orchestrator.py` | Ter lógica de visão ou de regra |
| `config.py` | — (é o **único** que lê o `.env`) |

**Job:** `queued → processing (stage: vision → extraction → symbolic → decision) → review_pending ⇄ approved` · `processing → failed`.
Processamento assíncrono com `BackgroundTasks` + *polling* de 1,5 s no frontend.

---

## 4. Contratos essenciais

### 4.1 Rotas (prefixo `/api`; detalhes em `docs/auditoria/03_contratos_api.md`)

`GET /health` · `GET /profiles` · `GET /profiles/{id}` · `POST /documents` (alias `POST /processar`, retorna 202 + `job_id`) · `GET /documents/{job_id}` · `GET /documents/{job_id}/image` · `GET /documents/{job_id}/cells/{cell_id}/crop` · `PATCH /documents/{job_id}/cells/{cell_id}` · `POST /documents/{job_id}/approve` · `GET /documents/{job_id}/export?mode=` · `GET /documents/{job_id}/corrections` · (🟡) `GET /documents`, `DELETE /documents/{job_id}`.

**Erros:** 400 `invalid_image` · 404 `*_not_found` · 409 `job_not_ready` / `job_locked` · 422 `grid_not_detected` · 502 `upstream_error` (a célula vira `needs_review`, o job **não** falha).

**`cell_id`** = `b{bloco}-r{linha}-{COLUNA}` (ex.: `b2-r5-OVOS_INT`).

### 4.2 Schemas (`backend/app/schemas.py`, já no formato do doc 03 §2)

`Alert`, `CellResult`, `RowResult`, `BlockResult`, `DocumentResponse`, `Provenance`, `ProcessingStats`, `JobCreated`, `JobStatus`, `CellCorrection`, `CorrectionLogEntry`, `ProfileSummary`, `HealthResponse`, `ErrorResponse`.
Literais: `ExtractorName = empty_default | ppocr_onnx | vlm_tally | human` · `JobState` · `Stage` · `ExportMode` · `Severity = warning | error`.

### 4.3 Regra única de `needs_review`

```text
needs_review = confidence < profile.confidence_threshold (0.85)
            OR existe alert com severity warning/error
            OR (column.required AND parsed_value is None)
            OR extrator/upstream falhou
```
Células `empty_default` têm `confidence = 1.0`. Linha sem alerta e com confiança alta → **0 chamadas ao Jev**.

### 4.4 APIs externas

- **Cloudflare Workers AI** (`vlm_tally`): `POST .../accounts/{CLOUDFLARE_ACCOUNT_ID}/ai/v1/chat/completions`, modelo `@cf/google/gemma-4-26b-a4b-it`, `temperature 0`, `seed 42` (**suporte a confirmar**, M12), em lote com mosaico *few-shot* das notações (`|`=1, `L/Γ`=2, `⊔/Π`=3, `□`=4, `⧄` ou `□|`=5).
- **OpenRouter Decisions** (Jev 1.14, `typesafe/jev-1.14`): perguntas `noul` agrupadas **por linha**. `answers[q].noul` → `confidence`. Também existem os tipos `choice` e `score`.
- **Modo mock** (`MOCK_EXTERNAL_APIS=true`, padrão de dev/CI): lê `tests/fixtures/{vlm,jev}/*.json`, não precisa de chave.

### 4.5 CSV

UTF-8 **com BOM**, separador `;`, decimal `,` (Excel pt-BR). Nome: `{profile_id}_{grupo}_{primeira_data}_{mode}.csv`. Golden files em `backend/docs/response/`, comparados byte a byte.

### 4.6 Perfil JSON

Chaves obrigatórias: `profile_id` (`^[a-z0-9_]+_v\d+$`), `schema_version`, `domain`, `document_title`, `layout.{multi_block,row_mode,expected_rows_per_block,block_anchor_header,footer_anchors}`, `columns[]`, `confidence_threshold`, `export_mode`. Opcionais novos: `layout.vision`, `columns[].regex/range/required`, `jev.{enabled,granularity,question_templates}`.

---

## 5. Stack e ambiente

| Item | Valor |
|------|-------|
| Python | **3.12.3** no ambiente local (`.venv`) e na imagem Docker (D5 fechada, Log #32) |
| Backend | FastAPI, Pydantic 2, pydantic-settings, httpx, OpenCV headless, numpy, onnxruntime, rapidocr-onnxruntime (D1), RapidFuzz |
| Frontend | React + Vite, Node 24.15.0, **CSS puro**, react-router-dom, lucide-react, vitest |
| Design | *Data-Dense Dashboard*; Fira Sans (UI) + Fira Code (dados); estado de célula = ícone + cor + `aria-label` (nunca só cor) |
| Container | `mem_limit: 512m`; compose com perfil `full` para subir o frontend |
| Variáveis | ver [`.env.example`](./.env.example) (o `.env` real nunca é versionado) |

---

## 6. Decisões da auditoria (Log #31+; pendentes a fechar com o orientador)

| ID | Decisão | Status | Resolução / Recomendação da auditoria |
|----|---------|--------|---------------------------------------|
| D1 | Runtime de OCR local | ✅ Fechada (Log #32) | Adotado **`rapidocr-onnxruntime`** (`det`, `cls` e `rec` em ONNX, sem dependência do `paddlepaddle`) |
| D2 | PP-StructureV3 (depende do PaddlePaddle, que o Log #14 proíbe) | ⏳ Pendente | Remover; OpenCV puro + classificador de orientação ONNX |
| D3 | Persistência | ⏳ Pendente | Arquivos JSON/JSONL em `backend/data/` (sem banco no MVP 1) |
| D4 | Síncrono × assíncrono | ⏳ Pendente | `BackgroundTasks` + polling |
| D5 | Versão do Python | ✅ Fechada (Log #32) | Ambiente local (`/usr/bin/python3`) e `.venv` já utilizam exclusivamente **Python 3.12.3**, alinhados à imagem `python:3.12.3-slim` (`T0.3` ✅) |
| D6 | Granularidade do Jev | ⏳ Pendente | Por linha, só para linhas com alerta ou baixa confiança |
| D7 | Formato do CSV | ⏳ Pendente | `;` + BOM |

---

## 7. Status dos achados da auditoria (atualizado em 27/11/2026)

### Resolvidos

| Achado | Resolução |
|--------|-----------|
| **D1** Runtime de OCR local (decisão arquitetural) | Fechada no Log #32 (`auditoria_tcc.md`): adotado **`rapidocr-onnxruntime`** (`det`, `cls` e `rec` em ONNX sem dependência do `paddlepaddle`), desbloqueando T0.4, T3.1 e T3.2 |
| **D5 / T0.3** Alinhamento do Python local para 3.12.3 | Fechada no Log #32 (`auditoria_tcc.md`): `/usr/bin/python3` e `.venv/bin/python` verificados exclusivamente em **Python 3.12.3**, em paridade com `python:3.12.3-slim` (resta limpar/recongelar `requirements.txt` em T0.4/T9.1) |
| **M9** Variante `□ \|` = 5 nas `tally_rules` | Movido `square_plus_stroke: 5` para `tally_rules.stroke_values` em `OVOS_INT` e adicionado em `OVOS_QUEB` no Perfil #01 (T1.4, `6fa0fb3`) |
| CORS configurável, MIME/limite de upload e alias `/processar` | `create_app()` com `CORSMiddleware` via `Settings`, validação de MIME/formato Pillow e leitura limitada a `max_bytes + 1` (T1.8 `c22ed70`) + alias `POST /processar` (T1.9 `db63d78`) — **Fase F1 100% concluída** |
| Workspace de revisão HITL em modo mock (`useJobPolling`, `ProcessingStatus`, `AuditTable`, `ImageViewer`) | Polling com backoff (1,5 s–5 s), 4 etapas reais e alertas acionáveis (T7.3 `5d692aa`), `AuditTable` schema-driven com 5 estados acessíveis (T7.4 `e6abfc0`) e `ImageViewer` com zoom/pan e centralização sincronizada da `crop_coordinates` em `ReviewPage` (T7.5 `8996426`) |
| Base do Frontend + `ProfileSelector` e `ImageUpload` | Rotas `/`, `/documentos/:jobId`, `/perfis`, `tokens.css`, fontes Fira Sans/Fira Code em *self-host* via `@fontsource/*`, `api/client.js` (T7.1 `61b17a3`) e componentes acessíveis de perfil/upload na página inicial (T7.2 `a5a6e46`) |
| **M7** Rotas da API para revisão e log de correções | `routers/health.py`, `profiles.py`, `documents.py`, `errors.py` (`ErrorResponse`) e `orchestrator.py` *stub* assíncrono com `BackgroundTasks` (T1.6 `d58fbf7`, T1.7 `6ed0868`) |
| Validação e hash de perfis (`profile.schema.json`) | `profile.schema.json` (`auto_correct: const false`) + `profile_loader.py` com cache e SHA-256 (T1.3, `ab9e4a1`) |
| **M8** Persistência de jobs e log de correções | `storage.py` com `status.json`, `result.json` atômico e `corrections.jsonl` append-only preservando `raw_value` (T1.5, `3507e46`) |
| `/api/health` com `mock_mode` fixo e sem teste | `config.py` (pydantic-settings, `SecretStr`, falha rápida) + `test_health.py` (T1.2, `10fdcbe`) |
| **C1** Chaves reais em texto puro | Chaves revogadas e regeneradas pelo autor; as novas estão só no `.env`. O `teste_api.py` lê `OPENROUTER_API_KEY` do ambiente. `organização.txt` e `teste_api.py` continuam no `.gitignore` |
| `.gitignore` ignorava a si mesmo | Linha removida; regras novas: `.env.*` com `!.env.example`, `backend/data/`, `backend/models/*.onnx`, `debug_overlay_*.jpg`, `frontend/.env*`, `.ruff_cache/` |
| `.dockerignore` com nome inválido (espaços no fim) e vazio na raiz | Removido; criado `backend/.dockerignore` (o contexto de build do compose é `./backend`) |
| Dockerfile copiava `tests/` para a imagem | `COPY ./tests` removido (em dev o diretório entra por volume) |
| `.env.example` incompleto e sem quebra de linha final | Completo, conforme o doc 05 §6 |
| **A1 / M5 / M6** Schemas divergentes | `schemas.py` trocado pelo contrato do doc 03 §2 (importação verificada) |
| Sem imagens de teste | 5 imagens em `backend/docs/image/` + README com inventário e regra LGPD (T0.7, `18d1d95`). Os JPEG **não** são versionados até checar o EXIF/GPS e o autor confirmar origem e consentimento |
| **C2** `main.py` vazio | App FastAPI mínimo com `GET /api/health` (T0.5, `0a0cf7d`) |
| **A6** Frontend sem manifesto | `package.json`, `index.html`, `vite.config.js`, `App.jsx` mínimo, sem recurso externo (T0.6, `6e39752`) |
| Higiene do `auditoria_tcc.md` | Cabeçalhos, `[cite]`, árvore e `noul`/`choice`/`score` corrigidos; Log #31 (T0.8, `2394a20`) |
| Arquivos de saneamento sem commit | Commit base `bd59b01` |

### Em aberto (por prioridade)

| ID | Sev. | Achado | Task |
|----|:----:|--------|------|
| C3 | 🔴 | `rapidocr-onnxruntime` definido (D1, Log #32), ainda pendente de instalação em `requirements.txt` + pesos ONNX / `download_models.py` | T0.4, T3.1–T3.2 |
| C4 | 🔴 | Contradição PP-StructureV3 × "sem PaddlePaddle" | D2, T9.5 |
| C5 | 🔴 | `vision_grid` usa só o maior contorno: tabelas separadas somem sem aviso | T2.1, T2.2 |
| A2 | 🟠 | Sem auto-orientação nem deskew (foto a 180° falha) | T2.4, T2.5 |
| A3 | 🟠 | Índice de coluna desalinha quando uma faixa estreita é pulada (`row.cells[0]` ≠ coluna 0) | T2.3 |
| A4 | 🟠 | Não existe `column_map` (`col_idx` → `canonical_name`) | T2.6 |
| A5 | 🟠 | Avaliador de regras seguro inexistente | T4.1 |
| A7 | 🟠 | `requirements.txt` ainda congelado no ambiente 3.13 anterior (D5/T0.3 resolvidos: local e `.venv` já operam em 3.12.3) | T0.4, T9.1 |
| M1 | 🟡 | Padding do recorte invade as células vizinhas | T2.7 |
| M2 | 🟡 | Histograma de projeção citado no TCC não está implementado | T2.10 |
| M3 | 🟡 | Margem vertical fixa em 90° (testar 90° e 270°) | T2.8 |
| M4 | 🟡 | Limiares *hardcoded* no `vision_grid` (mover para `layout.vision`) | T2.9 |
| M10/M11 | 🟡 | `requirements` com pacotes sem uso (`asarPy`, `cloudpickle`, `opentelemetry-api`, `scikit-learn`/`scipy` pesados); `pandas` citado mas desnecessário (usar `csv` da stdlib) | T0.4 |
| M12 | 🟡 | Confirmar se a Cloudflare aceita `seed` e `response_format` | T3.7 |
| — | 🔵 | `auditoria_tcc.md`: reavaliar o Log #04 (o Jev aceita `image_url`) | T5.4 |
| — | 🟡 | EXIF/GPS dos JPEG de teste não verificado; origem e consentimento a confirmar pelo autor (revisão S1) | autor |
| — | 🟡 | Fixtures do mock em `backend/tests/fixtures` (fora da imagem Docker): exigência do volume `./backend/tests:/app/tests` documentada; caminho configurável no `config.py` agendado para a F9 (decisão do autor, 26/11) | F9 |
| — | 🔵 | Ressalvas S2: na F9, produção exigirá `MOCK_EXTERNAL_APIS` explícito (ou padrão `false`) para não rodar simulado sem aviso (decisão do autor, 26/11); placeholder comparado com maiúsculas/minúsculas; `env_file=.env` relativo ao diretório de trabalho *(nota sobre fontes self-hosted resolvida na T7.1 `61b17a3`)* | F9 |
| — | 🔵 | Ressalvas do S1: dia da semana do Log #31 (25/11 = quarta); texto de `score` (critérios ordinais) e `probabilities` do `choice`; identificadores indiretos (disciplina/grupo, mão/roupa) no README das imagens; grep de segredo com padrão `cfut_[A-Za-z0-9]{20}` | próximo lote N1 |
| — | 🔵 | Ressalvas S5: parada dupla de `Tab`/foco em `.sr-only-input` e reset de rotação/`dragLeave` em `ImageUpload.jsx` (`T7.7`/F7); contraste de `--color-primary` no modo escuro/hover em `tokens.css` (F7); repasse de `force_rotation` e conversão PNG/WebP → JPEG na normalização de imagem (`T2.4`/`T2.11`) | F7 / F2 |
| — | 🔵 | Ressalvas S6: exibir `document_alerts` e `footer_notes` em `ReviewPage.jsx` (`T7.6`/`T7.8`); listener `wheel` não-passivo opcional em `ImageViewer.jsx` (`T7.7`); mockar `fetch` no teste legado de `/documentos/:jobId` em `routing_and_lgpd.test.jsx` para silenciar aviso `act(...)` | F7 |

---

## 8. Backlog resumido (completo em `docs/auditoria/06_backlog_tasks.md`)

```text
F0 Saneamento ─▶ F1 Contratos + API esqueleto ─┬─▶ F2 Visão ─▶ F3 Extração ─▶ F4 Simbólica ─┬─▶ F5 Jev ─▶ F6 CSV ─▶ F7
                                               └─▶ F7 Frontend (paralelo, em modo mock)   └────────────▶ F6
F2 + F7 ─▶ F8 Dataset e métricas ─▶ F9 Deploy e documentação
```

| Fase | Prioridade | Esforço | Itens-chave |
|------|:----------:|:-------:|-------------|
| F0 Saneamento | P0 | ~2 d | T0.3 ✅ Python 3.12.3 · T0.4 requirements prod/dev + `rapidocr-onnxruntime` (D1 ✅) · **T0.5 ✅ `main.py` com `/api/health`** · T0.6 ✅ frontend mínimo · T0.7 ✅ README das imagens · T0.8 ✅ higiene do `auditoria_tcc.md` |
| F1 Contratos/API | P1 | ~4 d | `config.py`, `profile.schema.json` + loader, `storage.py`, routers com fixtures, orchestrator *stub*, CORS e limite de upload, alias `/processar` |
| F2 Visão | P1 | ~6 d | Múltiplas tabelas, `ink_outside_grid`, `col_idx`, orientação, deskew, `column_map`, recorte sem vizinhos, limiares do perfil |
| F3 Extração | P1 | ~5 d | `download_models.py` + SHA-256, wrapper ONNX, roteador, cliente Cloudflare em lote, mosaico *few-shot*, teste de LGPD, mock |
| F4 Simbólica | P1 | ~4 d | `rule_engine` (AST), regex/sanitizador só em `parsed_value`, Jaro-Winkler, regras de linha e de faixa, metadados de bloco |
| F5 Jev | P1 | ~3 d | Cliente Decisions, templates do perfil, regra de `needs_review`, falha → `jev_unavailable` |
| F6 CSV | P1 | ~1,5 d | Dois modos, precedência de valores, `Content-Disposition` |
| F7 Frontend | P1 | ~7 d | Rotas, upload, polling, `AuditTable`, `ImageViewer`, `CellInspector`, teclado (Tab/J/K/Enter/E/Esc), `ExportBar`, eventos de UX |
| F8 Avaliação | P2 | ~6 d | Ground truth (≥ 20 fichas, transcrição dupla), CER/F1, ECE/Brier, *ablation*, baseline manual + ChatGPT, custo |
| F9 Deploy | P2 | ~2 d | Dockerfile/compose de produção (usuário não-root, healthcheck), CI (ruff + pytest mock), README, atualizar `pipeline_tcc.md` |

**Total MVP 1 (P0 + P1): ~28 dias ideais. Com P2: ~40 dias.**

**Primeira sprint (marco de saída):** subir o compose, enviar uma foto, ver o progresso, revisar com dados de fixture e baixar um CSV válido, tudo em modo mock.

---

## 9. Definição de pronto (vale para toda task)

- [ ] Teste escrito antes ou junto com o código (TDD), passando com `MOCK_EXTERNAL_APIS=true`.
- [ ] Teste de propriedade: `raw_value` igual antes e depois de qualquer módulo que toque células.
- [ ] Nenhum segredo, número mágico ou texto de domínio no motor.
- [ ] Contrato do doc 03 respeitado; se mudou, o doc foi atualizado.
- [ ] Mudança de arquitetura registrada como novo Log em `auditoria_tcc.md`.
- [ ] Se tocou um invariante: sinalização 🛡️ feita, teste que prova, tag `[INV-xx]` no commit e linha no registro 10.5.
- [ ] Verificação real executada (comando + saída) antes de declarar concluído.
- [ ] Uma linha por modificação em `docs/registro_modificacoes.md`, com data, hora e motivo (seção 10.7).

---

## 10. Como um agente deve trabalhar aqui

### 10.1 Regras gerais

1. **Leia primeiro:** este arquivo → o doc da auditoria da área (01–06) → a seção correspondente do `pipeline_tcc.md`.
2. **Não leia nem imprima** o `.env`. Para testar integrações, use o modo mock ou peça ao autor.
3. **Não mova nem renomeie** arquivos congelados. Acrescente e registre (🛡️ INV-12).
4. **Antes de mexer em `vision_grid.py`**, confira os achados C5, A2, A3, M1–M4.
5. **Comandos úteis:**
   ```bash
   docker compose up backend                 # API em :8000
   docker compose --profile full up          # + frontend em :5173
   curl localhost:8000/api/health
   docker compose run --rm backend pip freeze > backend/requirements.lock.txt   # congelar dentro da imagem 3.12.3
   grep -rE "sk-or-v1-[0-9a-f]{20}|cfut_" --exclude=.env --exclude-dir=.venv --exclude-dir=.git .   # deve voltar vazio
   ```
6. **Ao terminar uma task:** atualize a seção 7 (mova o achado para "Resolvidos"), marque a task como ✅ na matriz 10.2 e, se tocou um invariante, preencha o registro 10.5.
7. **Toda modificação tem data, hora e motivo** em `docs/registro_modificacoes.md` (seção 10.7). Sem linha no registro, a mudança não está pronta.
8. **Uso automático das skills Superpowers (orquestrador e subagentes):** sempre que uma skill em `/home/igoquintino/.gemini/config/plugins/superpowers/skills/<skill>/SKILL.md` for aplicável à tarefa, leia o `SKILL.md` e aplique seu processo automaticamente (`using-superpowers`, `subagent-driven-development`, `test-driven-development`, `verification-before-completion`, `systematic-debugging`, `requesting-code-review`, `receiving-code-review`, `writing-plans`). O orquestrador também deve instruir explicitamente o uso das skills Superpowers em toda chamada de subagente.

### 10.2 Matriz de complexidade das tasks

**Níveis:**

| Nível | Nome | Critério | Como executar |
|:-----:|------|----------|---------------|
| **N1** | Baixa | Escopo fechado e quase mecânico, um módulo, sem algoritmo novo, sem decisão pendente | Em **lote** de 3 a 5 tasks por sessão |
| **N2** | Média | Lógica com testes, contrato entre módulos, integração com mock | 2 ou 3 tasks **da mesma fase ou módulo** por sessão |
| **N3** | Alta | Algoritmo ou ciência (visão, OCR, calibração), depende de decisão D*, risco de perda silenciosa de dados | **1 task por sessão**, com plano escrito antes do código e revisão no fim |

**Legenda:** 🛡️ `INV-xx` = a task toca esse invariante da seção 2 e **exige sinalização** (protocolo 10.4) · `D*` = depende de decisão pendente (seção 6) · ✅ = concluída.

| Task | Resumo | Nível | Invariantes tocados | Depende de |
|------|--------|:-----:|---------------------|------------|
| **F0 — Saneamento** |||||
| T0.1 ✅ | Revogar e regenerar as chaves | N1 | 🛡️ INV-11 | — |
| T0.2 ✅ | Corrigir o `.gitignore` | N1 | 🛡️ INV-11 | — |
| T0.3 ✅ | Python 3.12.3 local + recriar o `.venv` | N1 | 🛡️ INV-09 | D5 ✅ (Log #32) |
| T0.4 | `requirements` prod/dev + `rapidocr-onnxruntime` | N2 | 🛡️ INV-07, INV-08, INV-09 | D1 ✅ (Log #32) |
| T0.5 ✅ | `main.py` mínimo com `/api/health` | N1 | — | — |
| T0.6 ✅ | `package.json`, `index.html`, `vite.config.js`, `App.jsx` mínimo | N1 | — | — |
| T0.7 ✅ | README das imagens de teste (origem, consentimento, anonimização) | N1 | 🛡️ INV-05 | — |
| T0.8 ✅ | Higiene do `auditoria_tcc.md` + Log #31 | N1 | — | — |
| **F1 — Contratos e API** |||||
| T1.1 ✅ | `schemas.py` conforme o doc 03 | N2 | 🛡️ INV-01, INV-10 | — |
| T1.2 ✅ | `config.py` (pydantic-settings, falha rápida) | N1 | 🛡️ INV-11 | — |
| T1.3 ✅ | `profile.schema.json` + `profile_loader.py` (hash) | N2 | 🛡️ INV-02, INV-04, INV-09 | — |
| T1.4 ✅ | Ajustes do Perfil #01 | N1 | 🛡️ INV-04 | T1.3 |
| T1.5 ✅ | `storage.py` (`corrections.jsonl` append-only) | N2 | 🛡️ INV-01, INV-04, INV-11 | — |
| T1.6 ✅ | Routers `health`, `profiles` e `documents` com fixtures | N2 | 🛡️ INV-01, INV-04, INV-11 | T1.5 |
| T1.7 ✅ | `orchestrator.py` *stub* + `BackgroundTasks` | N2 | 🛡️ INV-04, INV-09, INV-10, INV-11 | T1.5 |
| T1.8 ✅ | CORS + limite de upload + MIME | N1 | 🛡️ INV-08, INV-11 | T1.6 |
| T1.9 ✅ | Alias `POST /processar` | N1 | — | T1.6 |
| **F2 — Visão** |||||
| T2.1 | Múltiplas tabelas (C5) | N3 | 🛡️ INV-03 | — |
| T2.2 | Alerta `ink_outside_grid` | N2 | 🛡️ INV-03, INV-10 | T2.1 |
| T2.3 | Índice de coluna por `col_idx` (A3) | N2 | 🛡️ INV-03 | — |
| T2.4 | Auto-orientação 0/90/180/270 (A2) | N3 | 🛡️ INV-08 | D2, T3.2 |
| T2.5 | Deskew / perspectiva sem dilatação | N3 | 🛡️ INV-03 | T2.1 |
| T2.6 | `column_map` por Jaro-Winkler no cabeçalho (A4) | N3 | 🛡️ INV-03, INV-04 | T2.3, T3.2 |
| T2.7 | Recorte sem invadir células vizinhas (M1) | N2 | 🛡️ INV-05 | — |
| T2.8 | Margem vertical 90°/270° (M3) | N2 | 🛡️ INV-05 | T3.2 |
| T2.9 | Limiares de `profile.layout.vision` (M4) | N1 | 🛡️ INV-04 | T1.4 |
| T2.10 | Histograma de projeção: implementar ou documentar (M2) | N2 | — | — |
| T2.11 | Reduzir para ~2500 px + `VisionResult` | N2 | 🛡️ INV-08 | — |
| **F3 — Extração** |||||
| T3.1 | `download_models.py` + manifest SHA-256 (`det`/`cls`/`rec` ONNX) | N2 | 🛡️ INV-09 | D1 ✅ (Log #32) |
| T3.2 | Wrapper OCR ONNX (`rapidocr-onnxruntime`, *lazy singleton*) | N3 | 🛡️ INV-08 | D1 ✅ (Log #32), T3.1 |
| T3.3 | Roteador de extratores | N2 | 🛡️ INV-01, INV-05 | T2.6, T3.2 |
| T3.4 | Cliente Cloudflare em lote (`httpx`, retries) | N3 | 🛡️ INV-05, INV-07, INV-09 | T3.8 |
| T3.5 | Mosaico *few-shot* versionado | N1 | 🛡️ INV-04 | — |
| T3.6 | Teste de LGPD (nada periférico vai para a nuvem) | N2 | 🛡️ INV-05 | T3.3 |
| T3.7 | Confirmar `seed` e `response_format` na Cloudflare | N1 | 🛡️ INV-09 | chave real (autor) |
| T3.8 ✅ | Modo mock com fixtures determinísticas | N1 | — | — |
| **F4 — Simbólica** |||||
| T4.1 | `rule_engine.py` (AST *whitelist*) | N3 | 🛡️ INV-06, INV-02 | T1.3 |
| T4.2 | Regex + sanitizador só em `parsed_value` | N2 | 🛡️ INV-01, INV-02 | — |
| T4.3 | Jaro-Winkler para cabeçalhos e aliases | N1 | 🛡️ INV-04 | T2.6 |
| T4.4 | Regras de linha e de faixa (só `warning`) | N2 | 🛡️ INV-02, INV-03, INV-10 | T4.1 |
| T4.5 | Propagação de metadados de bloco | N2 | 🛡️ INV-03, INV-05 | T2.8 |
| T4.6 | `footer_notes` (OBS) lidas localmente | N1 | 🛡️ INV-02, INV-05 | — |
| T4.7 | TF-IDF para OBS (P3) | N2 | 🛡️ INV-08 | — |
| **F5 — Jev** |||||
| T5.1 | Cliente Decisions (`noul` por linha) | N2 | 🛡️ INV-07 | T3.8 |
| T5.2 | Templates de pergunta do perfil | N1 | 🛡️ INV-04 | T5.1 |
| T5.3 | Regra única de `needs_review` + `jev_calls` | N2 | 🛡️ INV-02 | T5.1 |
| T5.4 | Experimento: recorte no `state` do Jev (P2) | N3 | 🛡️ INV-05 | T5.3 |
| T5.5 | Falha no upstream → `jev_unavailable` | N1 | 🛡️ INV-03, INV-10 | T5.1 |
| **F6 — CSV** |||||
| T6.1 | `layout_papel` e `tabular_tidy` com golden files | N2 | 🛡️ INV-09 | — |
| T6.2 ✅ | Precedência `human_value ?? parsed_value` | N1 | 🛡️ INV-01 | — |
| T6.3 | Rota `/export` com `Content-Disposition` | N1 | — | T6.1, T1.6 |
| **F7 — Frontend** |||||
| T7.1 ✅ | Base: Vite + Router + `tokens.css` + fontes self-host | N1 | 🛡️ INV-05 | T0.6 |
| T7.2 ✅ | `ProfileSelector` + `ImageUpload` | N1 | 🛡️ INV-12 | T7.1 |
| T7.3 ✅ | `useJobPolling` + `ProcessingStatus` | N2 | 🛡️ INV-05 | T1.7 |
| T7.4 ✅ | `AuditTable` com estados acessíveis | N2 | 🛡️ INV-01, INV-04, INV-05, INV-12 | T7.3 |
| T7.5 ✅ | `ImageViewer` com zoom e bbox sincronizada | N2 | 🛡️ INV-01, INV-04, INV-05 | T7.4 |
| T7.6 | `CellInspector` (PATCH otimista + rollback) | N2 | 🛡️ INV-01 | T7.4 |
| T7.7 | Navegação completa por teclado | N2 | — | T7.6 |
| T7.8 | `ExportBar` (aprovar + baixar) | N1 | — | T6.3 |
| T7.9 | `/perfis` somente leitura | N1 | — | T7.1 |
| T7.10 | Eventos de tempo de revisão | N1 | — | T7.6 |
| T7.11 | Editor visual de perfis (P3) | N3 | 🛡️ INV-02, INV-04 | T1.3 |
| **F8 — Avaliação** |||||
| T8.1 | Protocolo de ground truth (≥ 20 fichas) | N2 | 🛡️ INV-05 | T1.5 |
| T8.2 | `evaluate_metrics.py` (CER, F1) | N2 | — | T8.1 |
| T8.3 | Calibração (ECE/Brier) | N3 | — | T8.2, T5.3 |
| T8.4 | *Ablation* | N3 | 🛡️ INV-09 | T8.2 |
| T8.5 | Baseline manual + ChatGPT | N1 | — | — |
| T8.6 | Custo por ficha | N1 | — | T8.2 |
| **F9 — Deploy** |||||
| T9.1 | Dockerfile/compose de produção + lock | N2 | 🛡️ INV-08, INV-09, INV-11 | T0.3 ✅ |
| T9.2 | Host gratuito + CORS | N2 | 🛡️ INV-11 | T9.1 |
| T9.3 | CI (ruff + pytest mock + build) | N1 | 🛡️ INV-11 | — |
| T9.4 ✅ | `README.md` raiz | N1 | — | — |
| T9.5 | Atualizar `pipeline_tcc.md` (D1 já aplicada; pendente D2, rotas e hashes) | N1 | — | D1 ✅, D2 |

**Contagem (73 tasks):** N1 = 31 · N2 = 31 · N3 = 11, incluindo as já concluídas.

### 10.3 Sessões em lote (um nível por sessão)

**Regras:**
- **Não misture níveis** na mesma sessão. Uma task N1 que depende de uma N2 entra no **próximo** lote N1, depois que a N2 terminar.
- **N1:** de 3 a 5 tasks por lote, com um commit por task.
- **N2:** de 2 a 3 tasks da mesma fase ou do mesmo módulo.
- **N3:** uma task por sessão. Escreva o plano antes do código (skill *writing-plans*) e peça revisão no fim (*requesting-code-review*).
- Task com `D*` só entra em lote depois que a decisão estiver registrada no `auditoria_tcc.md`.
- Se um lote tiver uma task com 🛡️, **abra a sessão** listando quais invariantes estão em jogo (protocolo 10.4).

**Sequência sugerida:**

| Sessão | Nível | Lote | Invariantes em jogo | Pré-condição |
|:------:|:-----:|------|---------------------|--------------|
| S1 | N1 | **T0.5, T0.6, T0.8, T0.7** | 🛡️ INV-05 (T0.7) | — |
| S2 | N1 | **T1.2, T3.8, T6.2, T9.4** | 🛡️ INV-11 (T1.2), INV-01 (T6.2) | — |
| S3 | N2 | **T1.3, T1.5** | 🛡️ INV-01, INV-02, INV-04, INV-09, INV-11 | — |
| S4 | N2 | **T1.6, T1.7** | — | S3 |
| S5 | N1 | **T1.4, T1.8, T1.9, T7.1, T7.2** | 🛡️ INV-04 (T1.4), INV-05 (T7.1) | S3, S4 |
| S6 | N2 | **T7.3, T7.4, T7.5** (frontend em modo mock) | 🛡️ INV-01, INV-04, INV-05, INV-12 | S4 |
| S7 | N2 | T2.3, T2.7, T2.11 | 🛡️ INV-03, INV-05, INV-08 | — |
| S8 | N3 | T2.1 | 🛡️ INV-03 | S7 |
| S9 | N1 | T9.5, T3.5, T2.9 *(T0.3 já ✅)* | 🛡️ INV-09, INV-04 | D1 ✅, D5 ✅; falta D2 (para T9.5) |
| S10 | N2 | T0.4, T3.1 | 🛡️ INV-07, INV-08, INV-09 | D1 ✅ (desbloqueada) |
| S11 | N3 | T3.2 | 🛡️ INV-08 | S10 |
| … | | Continuar respeitando a coluna "Depende de" da matriz 10.2 | | |

### 10.4 Protocolo de sinalização de invariantes 🛡️

Sempre que uma task tocar um invariante da seção 2, seja porque a matriz 10.2 aponta ou porque você descobriu no meio do trabalho, siga estes passos:

1. **Antes de editar**, escreva na resposta ou no plano, em linha própria:
   ```text
   🛡️ INVARIANTE INV-xx — <o que a mudança toca> — <como o invariante continua garantido> — <teste que prova>
   ```
2. **Descobriu no meio da task** um invariante que não estava na matriz? **Pare**, sinalize do mesmo jeito e atualize a coluna "Invariantes tocados" da matriz antes de continuar.
3. **Enfraquecer, abrir exceção ou remover** um invariante **nunca** é decisão do agente. Pare e peça aprovação explícita do autor. Se ele aprovar, registre um novo Log no `auditoria_tcc.md` e altere a seção 2.
4. **Prova obrigatória:** um teste que falharia se o invariante fosse violado (por exemplo, o teste de propriedade de `raw_value` para INV-01, ou o teste com cliente HTTP mock para INV-05).
5. **Commit:** inclua a tag no título, por exemplo `feat(storage): corrections append-only [INV-01][INV-11]`.
6. **Registro:** acrescente uma linha na tabela 10.5.

### 10.5 Registro de toques em invariantes

| Data | Hora | Task | Invariante | O que mudou | Evidência (teste / commit) |
|------|------|------|-----------|-------------|-----------------------------|
| 25/11/2026 | 17:36 | T0.1 / T0.2 | 🛡️ INV-11 | Chaves rotacionadas e só no `.env`; `teste_api.py` lê do ambiente; `.gitignore` corrigido | `git check-ignore` + busca de chaves vazia; commit `bd59b01` |
| 26/11/2026 | 00:20 | T0.6 / T0.7 | 🛡️ INV-05 | Frontend sem fontes/CDNs externos; README das imagens com regra LGPD; JPEG fora do git | Revisão revisor-critico (S1, APROVADO COM RESSALVAS); grep de URLs externas no frontend; commits `6e39752`, `18d1d95` |
| 26/11/2026 | 13:03 | T1.2 | 🛡️ INV-11 | `config.py` único leitor do ambiente; segredos em `SecretStr`; falha rápida sem chave com mock desligado | `test_config.py`, `test_health.py` (33 passed); revisão S2 APROVADO; commit `10fdcbe` |
| 26/11/2026 | 13:03 | T6.2 | 🛡️ INV-01 | `export_value` pura (`human ?? parsed ?? ""`), não lê nem muta `raw_value` | `test_csv_value_precedence.py` (teste de propriedade com prova de mutação pelo revisor); commit `5b4cbf6` |
| 26/11/2026 | 13:41 | T1.3 | 🛡️ INV-02, INV-04, INV-09 | `profile.schema.json` com `auto_correct: const false`; `profile_loader.py` genérico e SHA-256 determinístico | `test_profile_loader.py` (31 passed, inclui rejeição de `True`, `0` e ausente); revisão S3 APROVADO; commit `ab9e4a1` |
| 26/11/2026 | 13:41 | T1.5 | 🛡️ INV-01, INV-04, INV-11 | `storage.py` com `corrections.jsonl` append-only, `apply_cell_correction` sem mutar `raw_value`/`parsed_value` e `data_dir` via `Settings` | `test_storage.py` (18 passed, propriedade INV-01 e prefixo byte a byte); revisão S3 APROVADO; commit `3507e46` |
| 26/11/2026 | 14:04 | T1.7 | 🛡️ INV-04, INV-09, INV-10, INV-11 | `orchestrator.py` *stub* assíncrono schema-driven com `compute_needs_review`, `Alert.source` válido e `Provenance` completo | `test_orchestrator.py` (13 passed); revisão S4 APROVADO COM RESSALVAS; commit `6ed0868` |
| 26/11/2026 | 14:04 | T1.6 | 🛡️ INV-01, INV-04, INV-11 | Routers `health`, `profiles` e `documents` com `ErrorResponse`, `PATCH` preservando `raw_value` e `export` usando `export_value` | `test_api.py` (15 passed, 110 total); revisão S4 APROVADO COM RESSALVAS; commit `d58fbf7` |
| 27/11/2026 | 13:00 | T1.4 | 🛡️ INV-04 | Ajustes do Perfil #01 (`square_plus_stroke: 5` em `stroke_values` de `OVOS_INT` e `OVOS_QUEB`, `vision`, `regex`, `range`, `required`, `jev`) validados sem literais de domínio no motor | `test_profile_loader.py` (32 passed); revisão S5 APROVADO COM RESSALVAS; commit `6fa0fb3` |
| 27/11/2026 | 13:00 | T1.8 | 🛡️ INV-08, INV-11 | `create_app()` com `CORSMiddleware` via `Settings`, validação de MIME/Pillow e leitura limitada a `max_bytes + 1` (evitando estouro de RAM) | `test_api.py` (24 passed, 123 total); revisão S5 APROVADO COM RESSALVAS; commit `c22ed70` |
| 27/11/2026 | 13:00 | T7.1 | 🛡️ INV-05 | Fontes Fira Sans e Fira Code empacotadas em *self-host* (`@fontsource/*`), `tokens.css` e rotas React sem URLs/CDNs externos | `routing_and_lgpd.test.jsx` (5 passed) + `vite build`; revisão S5 APROVADO COM RESSALVAS; commit `61b17a3` |
| 27/11/2026 | 13:00 | T7.2 | 🛡️ INV-12 | `ProfileSelector.jsx` e `ImageUpload.jsx` preenchidos no local sem mover nem renomear arquivos congelados | `process_upload.test.jsx` (5 passed) + `git diff --name-status`; revisão S5 APROVADO COM RESSALVAS; commit `a5a6e46` |
| 27/11/2026 | 15:21 | T0.3 / D5 | 🛡️ INV-09, INV-12 | Registrado fechamento de D5 (ambiente local e `.venv` exclusivamente em Python 3.12.3, em paridade com `python:3.12.3-slim`) e D1 (`rapidocr-onnxruntime`: `det`, `cls` e `rec` em ONNX sem `paddlepaddle`) no Log #32, preservando a árvore congelada | `/usr/bin/python3 --version` e `.venv/bin/python --version` → `Python 3.12.3`; `git diff --name-status`; ver commit docs |
| 27/11/2026 | 16:18 | T7.3 | 🛡️ INV-05 | `useJobPolling.js` e `ProcessingStatus.jsx` consumindo apenas `/api/documents/{jobId}` e ícones locais (`lucide-react`), sem URLs externas | `routing_and_lgpd.test.jsx` + `review_s6.test.jsx` (17 passed); revisão S6 APROVADO COM RESSALVAS; commit `5d692aa` |
| 27/11/2026 | 16:18 | T7.4 | 🛡️ INV-01, INV-04, INV-05, INV-12 | `AuditTable.jsx` preenchida no local (árvore congelada), colunas derivadas dinamicamente dos blocos sem literais de domínio e precedência de valor sem mutar `raw_value` | `review_s6.test.jsx` (`structuredClone` deep-equality + perfil sintético `AMOSTRA_ID`/`PESO_LIQ`) + `git diff --name-status`; commit `e6abfc0` |
| 27/11/2026 | 16:18 | T7.5 | 🛡️ INV-01, INV-04, INV-05 | `ImageViewer.jsx` e `ReviewPage.jsx` integrados em modo mock usando apenas rotas relativas `/api/...`, sem mutar células nem fixar colunas de domínio | `review_s6.test.jsx` + `vite build`; revisão S6 APROVADO COM RESSALVAS; commit `8996426` |

### 10.6 Orquestração: quem executa cada nível

O agente principal é o **orquestrador**: escolhe a sessão da tabela 10.3, delega, revisa e faz o commit. Os subagentes ficam em `.agents/agents/{agent_name}/agent.md ` e **nunca** fazem commit.

| Nível | Subagente | Modelo | Lote por chamada |
|:-----:|-----------|--------|------------------|
| N1 | `executor-leve` | Flash ou Hydrogen | 3 a 5 tasks N1 |
| N2 | `executor-medio` | Neon ou Argon | 2 ou 3 tasks da mesma fase ou módulo |
| N3 | `revisor-critico` (modo **IMPLEMENTAR**) | o mesmo do orquestrador | 1 task |
| Gate | `revisor-critico` (modo **REVISAR**, somente leitura) | o mesmo do orquestrador | qualquer entrega com 🛡️ |

**Fluxo:** orquestrador → executor (relatório no formato do agente) → se o lote tocou 🛡️, `revisor-critico` em modo REVISAR → com veredito APROVADO, o orquestrador commita com as tags `[INV-xx]` e atualiza as seções 7, 10.2 e 10.5. Se o veredito for REPROVADO, a task volta para o mesmo executor junto com o relatório do revisor.

**Superpowers automáticos por papel** (`/home/igoquintino/.gemini/config/plugins/superpowers/skills/`):
- **Orquestrador:** `using-superpowers`, `subagent-driven-development`, `requesting-code-review`, `verification-before-completion` e `systematic-debugging`.
- **`executor-leve` (N1):** `verification-before-completion` antes de concluir qualquer lote; `test-driven-development` se a task incluir testes; `systematic-debugging` se algum comando falhar.
- **`executor-medio` (N2):** `test-driven-development` (ciclo RED → GREEN → REFACTOR obrigatório), `verification-before-completion` antes do relatório, `systematic-debugging` diante de falhas e `receiving-code-review` ao corrigir apontamentos.
- **`revisor-critico` (N3 / Gate):** no modo IMPLEMENTAR, `writing-plans`, `test-driven-development`, `systematic-debugging` e `verification-before-completion`; no modo REVISAR, `requesting-code-review` e `verification-before-completion`.

### 10.7 Registro de modificações (data, hora e motivo)

**Vale para tudo e para todos** (autor, orquestrador, subagentes): cada arquivo criado, editado, apagado ou movido ganha uma linha em [`docs/registro_modificacoes.md`](./docs/registro_modificacoes.md).

| Coluna | Como preencher |
|--------|----------------|
| Data / Hora | `date '+%d/%m/%Y %H:%M'` (horário local, nunca estimado) |
| Quem | `autor`, `orquestrador`, `executor-leve`, `executor-medio` ou `revisor-critico` |
| Arquivo(s) | Caminho relativo; seção, se for documento |
| O que mudou | Uma frase |
| Motivo | O **porquê**: pedido do autor, task `Tx.y`, achado (`C5`…) ou decisão `D*` |
| Invariante | `🛡️ INV-xx` ou `—` (se tocou, preencha também a 10.5) |
| Commit | Hash curto, ou `pendente` |

- **Só acrescentar.** Linhas antigas não são apagadas nem editadas; correção vira linha nova.
- **Subagentes** registram as próprias mudanças e repetem as linhas no relatório final. O **orquestrador** confere, completa a coluna Commit depois de commitar e registra as próprias edições.
- A **mensagem de commit** repete o motivo no corpo (o título segue o padrão da 10.4).
