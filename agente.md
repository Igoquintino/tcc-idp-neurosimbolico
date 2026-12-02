# agente.md — Guia de consulta do projeto `tcc-idp-neurosimbolico`

> **Para quem é:** qualquer agente de IA ou pessoa que vá mexer neste repositório (`AGENTS.md` é link simbólico deste arquivo).
> **Toda modificação** (código, configuração, docs, perfis, agentes, este arquivo) é registrada com **data, hora e motivo** em [`docs/registro_modificacoes.md`](./docs/registro_modificacoes.md). Veja a seção 10.7.
> **Onde fica cada coisa:** regras fixas aqui; memória de sessões em [`MEMORY.md`](./MEMORY.md); status dos achados e histórico de invariantes em [`docs/auditoria/status_execucao.md`](./docs/auditoria/status_execucao.md); auditoria completa em [`docs/auditoria/`](./docs/auditoria/README.md); especificação científica em [`pipeline_tcc.md`](./pipeline_tcc.md) e [`auditoria_tcc.md`](./auditoria_tcc.md).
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

## 6. Decisões da auditoria (Log #31+; D1–D7 100% fechadas)

| ID | Decisão | Status | Resolução / Recomendação da auditoria |
|----|---------|--------|---------------------------------------|
| D1 | Runtime de OCR local | ✅ Fechada (Log #32) | Adotado **`rapidocr-onnxruntime`** (`det`, `cls` e `rec` em ONNX, sem dependência do `paddlepaddle`) |
| D2 | PP-StructureV3 (depende do PaddlePaddle, que o Log #14 proíbe) | ✅ Fechada (Log #34) | Removido `PP-StructureV3`; adotado **OpenCV puro + classificador de orientação ONNX** (`PP-LCNet_x1_0_doc_ori.onnx` via `onnxruntime` + fallback 0/90/180/270 schema-driven) |
| D3 | Persistência | ✅ Fechada (Log #36) | Arquivos JSON/JSONL em `backend/data/` (sem banco no MVP 1) |
| D4 | Síncrono × assíncrono | ✅ Fechada (Log #36) | `BackgroundTasks` + polling |
| D5 | Versão do Python | ✅ Fechada (Log #32) | Ambiente local (`/usr/bin/python3`) e `.venv` já utilizam exclusivamente **Python 3.12.3**, alinhados à imagem `python:3.12.3-slim` (`T0.3` ✅) |
| D6 | Granularidade do Jev | ✅ Fechada (Log #36) | Por linha, só para linhas com alerta ou baixa confiança |
| D7 | Formato do CSV | ✅ Fechada (Log #36) | `;` + vírgula decimal + UTF-8 com BOM |

---

## 7. Status e 8. Backlog resumido

- **Status dos achados e histórico de invariantes:** ver [`docs/auditoria/status_execucao.md`](./docs/auditoria/status_execucao.md).
- **Backlog completo (73 tasks em F0–F9; ~28 d MVP 1 / ~40 d com P2):** ver [`docs/auditoria/06_backlog_tasks.md`](./docs/auditoria/06_backlog_tasks.md) e matriz 10.2.
- **Fluxo:** `F0 Saneamento → F1 Contratos/API → (F2 Visão → F3 Extração → F4 Simbólica → F5 Jev → F6 CSV) || F7 Frontend → F8 Avaliação → F9 Deploy`.

## 9. Definição de pronto (vale para toda task)

- [ ] Teste escrito antes ou junto com o código (TDD), passando com `MOCK_EXTERNAL_APIS=true`.
- [ ] Teste de propriedade: `raw_value` igual antes e depois de qualquer módulo que toque células.
- [ ] Nenhum segredo, número mágico ou texto de domínio no motor.
- [ ] Contrato do doc 03 respeitado; se mudou, o doc foi atualizado.
- [ ] Mudança de arquitetura registrada como novo Log em `auditoria_tcc.md`.
- [ ] Se tocou um invariante: sinalização 🛡️ feita, teste que prova, tag `[INV-xx]` no commit e linha em `docs/auditoria/status_execucao.md`.
- [ ] Verificação real executada (comando + saída) antes de declarar concluído.
- [ ] Uma linha por modificação em `docs/registro_modificacoes.md` (10.7) e lições aprendidas registradas em `MEMORY.md` (10.1).

---

## 10. Como um agente deve trabalhar aqui

### 10.1 Regras gerais

1. **Leia primeiro:** este arquivo → `MEMORY.md` → `docs/auditoria/status_execucao.md` → o doc da auditoria da área (01–06) → a seção correspondente do `pipeline_tcc.md`.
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
6. **Ao terminar uma task:** atualize `docs/auditoria/status_execucao.md` (achados e invariantes) e marque a task como ✅ na matriz 10.2.
7. **Toda modificação tem data, hora e motivo** em `docs/registro_modificacoes.md` (seção 10.7). Sem linha no registro, a mudança não está pronta.
8. **Uso automático das skills Superpowers (execução em linha por papel):** sempre que uma skill em `/home/igoquintino/.gemini/config/plugins/superpowers/skills/<skill>/SKILL.md` for aplicável à etapa atual, leia o `SKILL.md` e aplique seu processo automaticamente (`using-superpowers`, `writing-plans`, `executing-plans`, `test-driven-development`, `verification-before-completion`, `systematic-debugging`, `requesting-code-review`, `receiving-code-review`). **Não abrir subagentes** (`invoke_subagent`) no fluxo padrão; todas as etapas acontecem em linha na conversa principal com troca manual de modelo pelo autor (seção 10.5).
9. **Loop de memória (`MEMORY.md`):** sempre que o autor corrigir uma abordagem, ou o `revisor-critico` apontar uma ressalva/armadilha recorrente, registre uma regra curta e acionável em `MEMORY.md` antes de encerrar a sessão. Se uma regra de `MEMORY.md` for promovida a decisão oficial ou ficar obsoleta, remova-a para manter o arquivo enxuto.
10. **Uso sob demanda de MCPs:** consulte o MCP `context7` antes de implementar ou revisar integrações com bibliotecas externas (`rapidocr-onnxruntime`, OpenCV, Pydantic, FastAPI, React/Vitest) para confirmar assinaturas atualizadas (🛡️ INV-09), e use o MCP `playwright` para inspecionar acessibilidade/teclado do frontend (`:5173`) nas tasks de UI (`F7`).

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
| T0.4 ✅ | `requirements` prod/dev + `rapidocr-onnxruntime` | N2 | 🛡️ INV-07, INV-08, INV-09 | D1 ✅ (Log #32) |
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
| T2.1 ✅ | Múltiplas tabelas (C5) | N3 | 🛡️ INV-03, INV-04, INV-05, INV-08, INV-10, INV-12 | — |
| T2.2 ✅ | Alerta `ink_outside_grid` | N2 | 🛡️ INV-03, INV-04, INV-08, INV-10, INV-12 | T2.1 ✅ |
| T2.3 ✅ | Índice de coluna por `col_idx` (A3) | N2 | 🛡️ INV-03, INV-04, INV-10 | — |
| T2.4 ✅ | Auto-orientação 0/90/180/270 (A2) | N3 | 🛡️ INV-03, INV-04, INV-05, INV-07, INV-08, INV-09, INV-10, INV-11, INV-12 | D2 ✅ (Log #34), T3.2 ✅ |
| T2.5 ✅ | Deskew / perspectiva sem dilatação | N3 | 🛡️ INV-03, INV-04, INV-08, INV-10, INV-12 | T2.1 ✅ |
| T2.6 ✅ | `column_map` por Jaro-Winkler no cabeçalho (A4) | N3 | 🛡️ INV-03, INV-04, INV-10, INV-12 | T2.3 ✅, T3.2 ✅ |
| T2.7 ✅ | Recorte sem invadir células vizinhas (M1) | N2 | 🛡️ INV-05 | — |
| T2.8 ✅ | Margem vertical 90°/270° (M3) | N2 | 🛡️ INV-04, INV-05, INV-12 | T3.2 ✅ |
| T2.9 ✅ | Limiares de `profile.layout.vision` (M4) | N1 | 🛡️ INV-04, INV-05, INV-08 | T1.4 |
| T2.10 ✅ | Histograma de projeção: implementar ou documentar (M2) | N2 | 🛡️ INV-12 | — |
| T2.11 ✅ | Reduzir para ~2500 px + `VisionResult` | N2 | 🛡️ INV-08, INV-11 | — |
| **F3 — Extração** |||||
| T3.1 ✅ | `download_models.py` + manifest SHA-256 (`det`/`cls`/`rec` ONNX) | N2 | 🛡️ INV-07, INV-08, INV-09, INV-11 | D1 ✅ (Log #32) |
| T3.2 ✅ | Wrapper OCR ONNX (`rapidocr-onnxruntime`, *lazy singleton*) | N3 | 🛡️ INV-05, INV-08, INV-09, INV-11, INV-12 | D1 ✅ (Log #32), T3.1 ✅ |
| T3.3 ✅ | Roteador de extratores | N2 | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-05, INV-07, INV-10, INV-12 | T2.6 ✅, T3.2 ✅ |
| T3.4 ✅ | Cliente Cloudflare em lote (`httpx`, retries) | N3 | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-05, INV-07, INV-09, INV-10, INV-11, INV-12 | T3.8 ✅ |
| T3.5 ✅ | Mosaico *few-shot* versionado | N1 | 🛡️ INV-04 | — |
| T3.6 ✅ | Teste de LGPD (nada periférico vai para a nuvem) | N2 | 🛡️ INV-04, INV-05, INV-07, INV-11 | T3.3 ✅ |
| T3.7 ✅ | Confirmar `seed` e `response_format` na Cloudflare | N1 | 🛡️ INV-02, INV-03, INV-04, INV-09 | chave real (autor ✅, Log #35) |
| T3.8 ✅ | Modo mock com fixtures determinísticas | N1 | — | — |
| **F4 — Simbólica** |||||
| T4.1 ✅ | `rule_engine.py` (AST *whitelist*) | N3 | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-06, INV-10, INV-12 | T1.3 ✅ |
| T4.2 ✅ | Regex + sanitizador só em `parsed_value` | N2 | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-10, INV-12 | — |
| T4.3 ✅ | Jaro-Winkler para cabeçalhos e aliases | N1 | 🛡️ INV-04, INV-12 | T2.6 ✅ |
| T4.4 ✅ | Regras de linha e de faixa (só `warning`) | N2 | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-06, INV-10, INV-12 | T4.1 ✅ |
| T4.5 ✅ | Propagação de metadados de bloco | N2 | 🛡️ INV-01, INV-03, INV-04, INV-05, INV-10, INV-12 | T2.8 ✅ |
| T4.6 ✅ | `footer_notes` (OBS) lidas localmente | N1 | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-05, INV-12 | — |
| T4.7 ✅ | TF-IDF para OBS (P3) | N2 | 🛡️ INV-01, INV-02, INV-04, INV-05, INV-08, INV-12 | — |
| **F5 — Jev** |||||
| T5.1 ✅ | Cliente Decisions (`noul` por linha) | N2 | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-05, INV-07, INV-09, INV-10, INV-11, INV-12 | T3.8 ✅ |
| T5.2 ✅ | Templates de pergunta do perfil | N1 | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-06, INV-12 | T5.1 ✅ |
| T5.3 ✅ | Regra única de `needs_review` + `jev_calls` | N2 | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-10, INV-12 | T5.1 ✅ |
| T5.4 ✅ | Experimento: recorte no `state` do Jev (P2) | N3 | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-05, INV-07, INV-08, INV-09, INV-11, INV-12 | T5.3 ✅ |
| T5.5 ✅ | Falha no upstream → `jev_unavailable` | N1 | 🛡️ INV-01, INV-03, INV-10, INV-12 | T5.1 ✅ |
| **F6 — CSV** |||||
| T6.1 ✅ | `layout_papel` e `tabular_tidy` com golden files | N2 | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-09, INV-12 | D7 ✅ |
| T6.2 ✅ | Precedência `human_value ?? parsed_value` | N1 | 🛡️ INV-01 | — |
| T6.3 ✅ | Rota `/export` com `Content-Disposition` | N1 | 🛡️ INV-01, INV-04, INV-09, INV-11, INV-12 | T6.1 ✅, T1.6 ✅ |
| **F7 — Frontend** |||||
| T7.1 ✅ | Base: Vite + Router + `tokens.css` + fontes self-host | N1 | 🛡️ INV-05 | T0.6 |
| T7.2 ✅ | `ProfileSelector` + `ImageUpload` | N1 | 🛡️ INV-12 | T7.1 |
| T7.3 ✅ | `useJobPolling` + `ProcessingStatus` | N2 | 🛡️ INV-05 | T1.7 |
| T7.4 ✅ | `AuditTable` com estados acessíveis | N2 | 🛡️ INV-01, INV-04, INV-05, INV-12 | T7.3 |
| T7.5 ✅ | `ImageViewer` com zoom e bbox sincronizada | N2 | 🛡️ INV-01, INV-04, INV-05 | T7.4 |
| T7.6 ✅ | `CellInspector` (PATCH otimista + rollback) | N2 | 🛡️ INV-01, INV-02, INV-04, INV-05, INV-12 | T7.4 |
| T7.7 ✅ | Navegação completa por teclado | N2 | 🛡️ INV-01, INV-02, INV-04, INV-05, INV-12 | T7.6 |
| T7.8 ✅ | `ExportBar` (aprovar + baixar) | N1 | 🛡️ INV-01, INV-02, INV-04, INV-05, INV-12 | T6.3 ✅ |
| T7.9 ✅ | `/perfis` somente leitura | N1 | 🛡️ INV-05, INV-12 | T7.1 |
| T7.10 ✅ | Eventos de tempo de revisão | N1 | 🛡️ INV-01, INV-04, INV-05, INV-11, INV-12 | T7.6 ✅ |
| T7.11 ✅ | Editor visual de perfis (P3) | N3 | 🛡️ INV-02, INV-04, INV-05, INV-06, INV-09, INV-11, INV-12 | T1.3 ✅ |
| **F8 — Avaliação** |||||
| T8.1 ✅ | Protocolo de ground truth (≥ 20 fichas) | N2 | 🛡️ INV-01, INV-03, INV-04, INV-05, INV-07, INV-12 | T1.5 ✅ |
| T8.2 ✅ | `evaluate_metrics.py` (CER, F1) | N2 | 🛡️ INV-01, INV-03, INV-04, INV-07, INV-08, INV-12 | T8.1 ✅ |
| T8.3 ✅ | Calibração (ECE/Brier) | N3 | 🛡️ INV-01, INV-03, INV-04, INV-05, INV-08, INV-12 | T8.2 ✅, T5.3 ✅ |
| T8.4 ✅ | *Ablation* | N3 | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-05, INV-08, INV-09, INV-12 | T8.2 ✅ |
| T8.5 ✅ | Baseline manual + ChatGPT | N1 | 🛡️ INV-05, INV-12 | — |
| T8.6 ✅ | Custo por ficha | N1 | 🛡️ INV-01, INV-04, INV-08, INV-12 | T8.2 ✅ |
| **F9 — Deploy** |||||
| T9.1 ✅ | Dockerfile/compose de produção + lock | N2 | 🛡️ INV-08, INV-09, INV-11 | T0.3 ✅ |
| T9.2 ✅ | Host gratuito + CORS | N2 | 🛡️ INV-05, INV-11 | T9.1 ✅ |
| T9.3 ✅ | CI (ruff + pytest mock + build) | N1 | 🛡️ INV-11, INV-12 | — |
| T9.4 ✅ | `README.md` raiz | N1 | — | — |
| T9.5 ✅ | Atualizar `pipeline_tcc.md` (D1 e D2 já fechadas; atualizar matriz/rotas/hashes ONNX) | N1 | 🛡️ INV-09 | D1 ✅, D2 ✅ |

**Contagem (73 tasks):** N1 = 31 · N2 = 31 · N3 = 11, incluindo as já concluídas.

### 10.3 Sessões em lote (um nível por sessão)

**Regras:**
- **Não misture níveis** na mesma sessão. Uma task N1 que depende de uma N2 entra no **próximo** lote N1, depois que a N2 terminar.
- **Planejamento antes da execução (todos os níveis):** o **Agente Chefe** sempre escreve o plano completo da sessão (arquivos, contratos, passos de código, casos de teste e invariantes 🛡️) **antes** de começar a editar código, e **para** para avisar o autor trocar o modelo em linha (seção 10.5).
- **N1:** de 3 a 5 tasks por lote, com um commit por task.
- **N2:** de 2 a 3 tasks da mesma fase ou do mesmo módulo.
- **N3:** uma task por sessão, com plano detalhado do Agente Chefe (`writing-plans`) e auditoria completa no fim (`requesting-code-review`).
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
| S7 | N2 | **T2.3, T2.7, T2.11** | 🛡️ INV-03, INV-04, INV-05, INV-08, INV-10, INV-11, INV-12 | — |
| S8 | N3 | **T2.1** | 🛡️ INV-03, INV-04, INV-05, INV-08, INV-10, INV-12 | S7 |
| S9 | N1 | **T2.9, T3.5, T7.9** *(T0.3 já ✅; T9.5 retida por D2)* | 🛡️ INV-04, INV-05, INV-08, INV-12 | D1 ✅, D5 ✅; falta D2 (para T9.5) |
| S10 | N2 | **T0.4, T3.1** | 🛡️ INV-07, INV-08, INV-09, INV-11 | D1 ✅ (concluída) |
| S11 | N3 | **T3.2** | 🛡️ INV-05, INV-08, INV-09, INV-11, INV-12 | S10 ✅ (concluída) |
| S12 | N3 | **T2.6** | 🛡️ INV-03, INV-04, INV-10, INV-12 | S11 ✅ (concluída) |
| S13 | N3 | **T2.5** | 🛡️ INV-03, INV-04, INV-08, INV-10, INV-12 | S12 ✅ (concluída) |
| S14 | N3 | **T3.4** | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-05, INV-07, INV-09, INV-10, INV-11, INV-12 | S13 ✅ (concluída) |
| S15 | N3 | **T4.1** | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-06, INV-10, INV-12 | S14 ✅ (concluída) |
| S16 | N2 | **T2.10, T2.8, T2.2** (Fase F2 Visão concluída exceto T2.4/D2) | 🛡️ INV-03, INV-04, INV-05, INV-08, INV-10, INV-12 | S15 ✅ (concluída) |
| S17 | N3 | **T2.4** (Fechamento de D2 no Log #34 — **Fase F2 Visão 100% concluída: 11/11**) | 🛡️ INV-03, INV-04, INV-05, INV-07, INV-08, INV-09, INV-10, INV-11, INV-12 | D2 ✅, S16 ✅ (concluída) |
| S18 | N2 | **T3.3, T3.6** (Fase F3 Extração 7/8 — resta apenas T3.7 com chave real) | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-05, INV-07, INV-10, INV-12 | S17 ✅ (concluída) |
| S19 | N1 | **T3.7** (Achado M12 / Log #35 — **Fase F3 Extração 100% concluída: 8/8**) | 🛡️ INV-02, INV-03, INV-04, INV-09 | chave real (autor ✅), S18 ✅ (concluída) |
| S20 | N2 | **T7.6, T7.7** (`CellInspector` + PATCH otimista/rollback + teclado completo; **D3/D4/D6/D7 fechadas no Log #36**) | 🛡️ INV-01, INV-02, INV-04, INV-05, INV-12 | S6 ✅, S19 ✅ (concluída) |
| S21 | N2 | **T6.1** (Exportação CSV `layout_papel` e `tabular_tidy` com *golden files* byte a byte) | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-09, INV-12 | D7 ✅, S20 ✅ (concluída) |
| S22 | N1 | **T6.3, T7.8, T7.10, T9.5** (**Fase F6 CSV 100% concluída: 3/3**; **Fase F7 MVP 1 100% concluída: 10/10**; `pipeline_tcc.md` atualizado com D1–D7 e 4 hashes ONNX) | 🛡️ INV-01, INV-02, INV-04, INV-05, INV-09, INV-11, INV-12 | S21 ✅, D1–D7 ✅ (concluída) |
| S23 | N3 | **T7.11** (Editor visual de perfis em `/perfis` + `POST /api/profiles/validate` + `POST /api/profiles` — **Fase F7 Frontend 100% concluída: 11/11 incluindo P3**) | 🛡️ INV-02, INV-04, INV-05, INV-06, INV-09, INV-11, INV-12 | T1.3 ✅, S22 ✅ (concluída) |
| S24 | N2 | **T4.2, T4.4, T4.5** (`symbolic_filter.py`: regex/unidades só em `parsed_value`, regras de linha/faixa/Log #16 como `warning` via `rule_engine` e propagação local de metadados por bloco) | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-05, INV-06, INV-10, INV-12 | T4.1 ✅, T2.8 ✅, S23 ✅ (concluída) |
| S25 | N1 | **T4.3, T4.6** (`resolve_column_alias` reusando `header_matcher.py` + `extract_footer_notes` locais verbatim — **Fase F4 MVP 1 100% concluída: 6/6**; resta apenas P3 `T4.7`) | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-05, INV-12 | T2.6 ✅, S24 ✅ (concluída) |
| S26 | N2 | **T4.7** (`tfidf_notes.py` TF-IDF + cosseno em Python puro stdlib sem `sklearn`/`scipy` + `footer_notes_analysis` em `symbolic_filter.py` — **Fase F4 Camada Simbólica 100% concluída: 7/7 incluindo P3**) | 🛡️ INV-01, INV-02, INV-04, INV-05, INV-08, INV-12 | S25 ✅ (concluída) |
| S27 | N2 | **T5.1, T5.3** (`review_rules.py` módulo folha sem ciclo de importação + `jev_decider.py` cliente OpenRouter Decisions `noul` por linha via `httpx`, 0 chamadas em linhas limpas, modo mock offline e regra única `needs_review`) | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-05, INV-07, INV-09, INV-10, INV-11, INV-12 | T3.8 ✅, D6 ✅, S26 ✅ (concluída) |
| S28 | N1 | **T5.2, T5.5, T9.3** (templates `profile.jev.question_templates` com renderização segura + alerta consolidado/continuidade `jev_unavailable` — **Fase F5 MVP 1 100% concluída: 4/4 e MVP 1 F0–F7 100%** + CI GitHub Actions em modo mock) | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-06, INV-10, INV-11, INV-12 | T5.1 ✅, S27 ✅ (concluída) |
| S29 | N3 | **T5.4** (`jev.include_cell_crops` opt-in LGPD-safe + `experiment_jev_crops.py` Brier/ECE `512×512 px` + **Log #37** reavaliando Log #04 com evidência empírica real — **Fase F5 Jev 1.14 100% concluída: 5/5 incluindo P2**) | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-05, INV-07, INV-08, INV-09, INV-11, INV-12 | T5.3 ✅, S28 ✅ (concluída) |
| S30 | N2 | **T8.1, T8.2** (protocolo *ground truth* LGPD + `ground_truth.py` com bloqueio PII e Cohen's Kappa + `evaluate_metrics.py` preenchido no local congelado com CER `jiwer`, TEC, Precisão/Revocação/F1, `timings_ms` e CLI Markdown/CSV/JSON) | 🛡️ INV-01, INV-03, INV-04, INV-05, INV-07, INV-08, INV-12 | T1.5 ✅, S29 ✅ (concluída) |
| S31 | N1 | **T8.5, T8.6** (protocolo + planilha pt-BR com BOM de *baseline* manual/ChatGPT + `summarize_baseline_csv` e calculadora de custo por ficha Neurons/OpenRouter integrada a `EvaluationReport`/`format_report_markdown`) | 🛡️ INV-01, INV-04, INV-05, INV-08, INV-12 | T8.2 ✅, S30 ✅ (concluída) |
| S32 | N3 | **T8.3** (`calibration_metrics.py` em stdlib pura: ECE/Brier/MCE pré e pós-Jev, eficiência HITL `flagged_rate × error_capture_rate`/`missed_errors` e gráfico vetorial SVG `--reliability-svg` sem `matplotlib`/CDNs) | 🛡️ INV-01, INV-03, INV-04, INV-05, INV-08, INV-12 | T8.2 ✅, T5.3 ✅, S31 ✅ (concluída) |
| S33 | N3 | **T8.4** (`ablation_study.py` + `protocolo_ablation.md`: estudo comparativo `full` vs. `(a) no_symbolic`, `(b) no_jev`, `(c) vlm_all`, `(d) cnn_light` opcional Log #10 e `full_jev_crops` Log #37, derivação contrafactual preservando `raw_value`, `ProvenanceAudit` + `ablation_manifest_sha256` e CLI Markdown/CSV/JSON — **Fase F8 Avaliação 100% concluída: 6/6**) | 🛡️ INV-01, INV-02, INV-03, INV-04, INV-05, INV-08, INV-09, INV-12 | T8.2 ✅, S32 ✅ (concluída) |
| S34 | N2 | **T9.1 + T9.2** (`Dockerfile` não-root `appuser` + `HEALTHCHECK` + `--workers 1`, `backend/requirements.lock.txt` 38 pacotes Python 3.12.3, `docker-compose.yml` dev + `docker-compose.prod.yml`, `APP_ENV=production` fail-fast + `FIXTURES_DIR`, `render.yaml` + `frontend/public/_redirects` + `resolveApiBase` em `client.js` + `docs/deploy/guia_deploy_free_tier.md` — **Fase F9 Deploy 100%: 5/5 · Backlog oficial 100%: 73/73**) | 🛡️ INV-05, INV-07, INV-08, INV-09, INV-11, INV-12 | T0.3 ✅, T9.3 ✅ (concluída) |
| … | | Backlog oficial 100% concluído (73/73); próximas sessões opcionais de integração/evolução | | |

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
6. **Registro:** acrescente uma linha na tabela 2 de `docs/auditoria/status_execucao.md`.

### 10.5 Execução em linha (sem subagentes) e aviso de troca de modelo

**Regra fixa:** **nunca** abrir subagentes (`invoke_subagent`) no fluxo padrão de desenvolvimento (somente se o autor pedir explicitamente). Todo o trabalho acontece **em linha na mesma conversa**, e o **autor troca o modelo manualmente** a cada transição de etapa. Os arquivos em `.agents/agents/{papel}/agent.md` servem como **checklists de papel em linha** (e o executor nunca faz commit).

**Aviso obrigatório de troca de modelo (Gate de pausa):** antes de iniciar a execução de qualquer tarefa/lote, antes de passar para a revisão crítica/fechamento, ou ao retornar para correções após uma reprovação, o agente **DEVE encerrar o turno sem executar a próxima etapa** e exibir explicitamente este aviso para o autor trocar o modelo:

```text
🔄 TROCA DE MODELO — Próxima etapa: <EXECUÇÃO (N1/N2/N3) | REVISÃO CRÍTICA / FECHAMENTO | CORREÇÃO PÓS-REVISÃO>
Papel/checklist: <.agents/agents/<papel>/agent.md> · Modelo sugerido: <modelo>
Ação: troque o modelo em linha e responda para iniciar.
```

| Etapa / Nível | Papel (checklist em `.agents/agents/`) | Modelo sugerido | Responsabilidade em linha |
|:-------------:|----------------------------------------|-----------------|---------------------------|
| **Planejamento** | **Agente Chefe** (orquestrador) | Forte (Pro / Neon High) | Escolhe a sessão da tabela 10.3, sinaliza 🛡️ (10.4), escreve o **plano completo e acionável** (arquivos, contratos, passos de aplicação e testes previstos) para o executor apenas aplicar, e **emite o aviso `🔄 TROCA DE MODELO`** |
| **Execução N1** | `executor-leve` | Flash ou Hydrogen | Apenas aplica o plano do Agente Chefe (3 a 5 tasks N1), roda a verificação rápida da(s) task(s), registra em `docs/registro_modificacoes.md` e **emite `🔄 TROCA DE MODELO`** para revisão/fechamento |
| **Execução N2** | `executor-medio` | Neon ou Argon | Apenas aplica o plano do Agente Chefe (código + testes previstos no plano, 2 a 3 tasks N2), roda **somente os testes rápidos da(s) task(s)** (sem rodar a suíte completa), registra em `docs/registro_modificacoes.md` e **emite `🔄 TROCA DE MODELO`** para o Revisor Crítico |
| **Execução N3** | `revisor-critico` (modo **IMPLEMENTAR**) | Forte (Pro / Neon High) | Aplica o plano da task N3 (1 por sessão), roda os testes da task, registra em `docs/registro_modificacoes.md` e **emite `🔄 TROCA DE MODELO`** (ou confirmação) para iniciar o Gate de revisão |
| **Gate / Fechamento** | `revisor-critico` (modo **REVISAR**) + **Agente Chefe** | Forte (Pro / Neon High) | Roda a **suíte completa de testes** (`pytest`/`vitest`), lint, `pip check` e audita os **12 Invariantes**; com veredito `APROVADO` (ou `APROVADO COM RESSALVAS`), faz os commits com `[INV-xx]` e atualiza `agente.md`, `docs/auditoria/status_execucao.md`, `MEMORY.md` e `docs/registro_modificacoes.md`. Se `REPROVADO`, lista os ajustes objetivos e **emite `🔄 TROCA DE MODELO`** para o executor corrigir |

**Fluxo resumido:** `Agente Chefe (planeja e sinaliza 🛡️) → ⏸️ avisa troca de modelo → Executor em linha (aplica o plano + teste rápido da task + registro) → ⏸️ avisa troca de modelo → Revisor Crítico / Chefe (suíte completa + auditoria dos 12 Invariantes + commit + fechamento)`.

**Superpowers automáticos por papel** (`/home/igoquintino/.gemini/config/plugins/superpowers/skills/`):
- **Agente Chefe (Planejamento e Fechamento):** `using-superpowers`, `writing-plans`, `requesting-code-review`, `verification-before-completion` e `systematic-debugging`.
- **`executor-leve` (Execução N1 em linha):** `executing-plans`, `verification-before-completion` (na checagem rápida da task) e `systematic-debugging` se algum comando falhar.
- **`executor-medio` (Execução N2 em linha):** `executing-plans`, `test-driven-development` (aplicando código + testes previstos no plano com validação rápida da task), `systematic-debugging` diante de falhas e `receiving-code-review` ao corrigir apontamentos.
- **`revisor-critico` (Execução N3 / Gate em linha):** no modo IMPLEMENTAR, `writing-plans`, `executing-plans`, `test-driven-development`, `systematic-debugging` e `verification-before-completion`; no modo REVISAR, `requesting-code-review` e `verification-before-completion` (suíte completa + 12 Invariantes).

### 10.7 Registro de modificações (data, hora e motivo)

**Vale para tudo e para todos** (autor e todos os papéis em linha): cada arquivo criado, editado, apagado ou movido ganha uma linha em [`docs/registro_modificacoes.md`](./docs/registro_modificacoes.md).

| Coluna | Como preencher |
|--------|----------------|
| Data / Hora | `date '+%d/%m/%Y %H:%M'` (horário local, nunca estimado) |
| Quem | `autor`, `orquestrador`, `executor-leve`, `executor-medio` ou `revisor-critico` |
| Arquivo(s) | Caminho relativo; seção, se for documento |
| O que mudou | Uma frase |
| Motivo | O **porquê**: pedido do autor, task `Tx.y`, achado (`C5`…) ou decisão `D*` |
| Invariante | `🛡️ INV-xx` ou `—` (se tocou, preencha também `docs/auditoria/status_execucao.md`) |
| Commit | Hash curto, ou `pendente` |

- **Só acrescentar.** Linhas antigas não são apagadas nem editadas; correção vira linha nova.
- **Executores em linha** registram as próprias mudanças com `pendente` na coluna Commit. O **Agente Chefe (orquestrador)** confere na etapa de revisão/fechamento, completa a coluna Commit depois de commitar e registra as próprias edições.
- A **mensagem de commit** repete o motivo no corpo (o título segue o padrão da 10.4).
