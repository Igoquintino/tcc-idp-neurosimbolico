# 02 — Arquitetura e Organização do Projeto

> **Regra de compatibilidade:** a árvore foi **congelada** no Log #18. Este documento **não renomeia nem move** nenhum arquivo congelado. Ele só propõe **acréscimos** (marcados com `+`), que devem ser registrados como um novo Log em `auditoria_tcc.md` se forem aprovados.

---

## 1. Árvore-alvo do repositório

```text
tcc-idp-neurosimbolico/
├── .env.example
├── .gitignore                         # corrigir: remover a linha ".gitignore"
├── + .dockerignore                    # (na raiz do backend, ver doc 05)
├── docker-compose.yml
├── pipeline_tcc.md
├── auditoria_tcc.md
├── + docs/
│   └── + auditoria/                   # ESTA auditoria (README + 01..06)
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── + requirements-dev.txt         # pytest, ruff, requests (só scripts locais)
│   ├── + scripts/
│   │   └── + download_models.py       # baixa e verifica (SHA-256) os pesos ONNX
│   ├── + models/                      # pesos .onnx (ignorados pelo git, baixados no build)
│   ├── + data/                        # volume: jobs, resultados e log de correções (D3)
│   │   ├── + jobs/{job_id}/           #   input.jpg, result.json, corrections.jsonl
│   │   └── + ground_truth/            #   anotações manuais para a Etapa 8
│   ├── docs/
│   │   ├── image/                     # imagens reais anonimizadas de teste
│   │   └── response/                  # respostas JSON de referência (golden files)
│   ├── profiles/
│   │   ├── zootecnia_controle_semanal.json
│   │   └── + profile.schema.json      # JSON Schema que valida qualquer perfil
│   ├── app/
│   │   ├── main.py                    # SÓ a criação do app, CORS e montagem dos routers
│   │   ├── schemas.py                 # contratos Pydantic (doc 03)
│   │   ├── + config.py                # pydantic-settings: lê .env
│   │   ├── + routers/
│   │   │   ├── + health.py
│   │   │   ├── + profiles.py
│   │   │   └── + documents.py         # processar, consultar, revisar, exportar
│   │   ├── + services/
│   │   │   ├── + orchestrator.py      # encadeia as Etapas 2→7 (pipeline sequencial)
│   │   │   ├── + profile_loader.py    # carrega e valida os perfis (cache em memória)
│   │   │   └── + storage.py           # persistência em arquivos JSON (D3)
│   │   └── pipeline/
│   │       ├── vision_grid.py         # Etapa 2
│   │       ├── extractors.py          # Etapa 3 (roteador + RapidOCR ONNX + VLM)
│   │       ├── + ocr_onnx.py          # wrapper do rapidocr-onnxruntime (det, cls e rec em ONNX, sem paddlepaddle); opcional dentro de extractors.py
│   │       ├── symbolic_filter.py     # Etapa 4
│   │       ├── + rule_engine.py       # avaliador seguro de expressões (AST whitelist)
│   │       ├── jev_decider.py         # Etapa 5
│   │       └── csv_exporter.py        # Etapa 7
│   └── tests/
│       ├── evaluate_metrics.py        # Etapa 8 (CLI de métricas do artigo)
│       ├── + conftest.py
│       ├── + test_vision_grid.py
│       ├── + test_symbolic_filter.py
│       ├── + test_rule_engine.py
│       ├── + test_csv_exporter.py
│       ├── + test_api.py              # TestClient do FastAPI com MOCK_EXTERNAL_APIS=true
│       └── + fixtures/                # recortes sintéticos e respostas mock da VLM e do Jev
└── frontend/
    ├── package.json
    ├── + index.html
    ├── + vite.config.js               # proxy /api -> backend:8000
    └── src/
        ├── main.jsx
        ├── App.jsx                    # roteamento (/, /documentos/:id, /perfis)
        ├── + api/client.js            # fetch tipado contra o contrato do doc 03
        ├── + hooks/useJobPolling.js
        ├── + pages/
        │   ├── + ProcessPage.jsx      # "/"
        │   ├── + ReviewPage.jsx       # "/documentos/:jobId"
        │   └── + ProfilesPage.jsx     # "/perfis"
        ├── components/
        │   ├── ProfileSelector.jsx
        │   ├── ImageUpload.jsx
        │   ├── AuditTable.jsx
        │   ├── + CellInspector.jsx    # recorte ampliado, motivo do alerta e edição
        │   ├── + ImageViewer.jsx      # imagem original com zoom e destaque da bbox
        │   ├── + ProcessingStatus.jsx
        │   └── + ExportBar.jsx
        └── styles/
            ├── main.css               # importa os módulos abaixo
            ├── + tokens.css           # design tokens (doc 04)
            └── + components.css
```

---

## 2. Responsabilidades por módulo (contratos internos)

| Módulo | Entrada | Saída | Não deve fazer |
|--------|---------|-------|----------------|
| `config.py` | variáveis de ambiente | `Settings` (singleton) | Ler `.env` em outros módulos |
| `profile_loader.py` | `profile_id` | `dict` do perfil validado pelo JSON Schema | Ter regra de domínio no código |
| `vision_grid.py` | `bytes` da imagem + perfil | `VisionResult` (imagem normalizada, `rotation_applied`, `tables[]`, `LogicalBlockCrops[]`, `column_map`) | Chamar OCR ou VLM diretamente (recebe um `col0_text_reader` injetado); dilatar traços |
| `extractors.py` | `LogicalBlockCrops[]` + `column_map` + perfil | `RawCell[]` (`raw_value`, `extractor_used`, `extractor_confidence`, `subgroups_detected`) | Validar regras de domínio; corrigir valores |
| `ocr_onnx.py` (`rapidocr-onnxruntime`, D1) | recorte `np.ndarray` | `(texto, score)` | Rede; depender de `paddlepaddle` |
| `symbolic_filter.py` | `RawCell[]` + perfil | `CellResult[]` com `parsed_value` e `alerts[]`; metadados alinhados | **Alterar `raw_value`** (`auto_correct: false`) |
| `rule_engine.py` | expressão em string + contexto da linha | `True / False / None (não avaliável)` | `eval()` / `exec()` |
| `jev_decider.py` | linhas com alertas + metadados | `confidence` calibrada por célula + `needs_review` | Mudar valores; decidir sem o limiar do perfil |
| `csv_exporter.py` | `DocumentResponse` revisado + `export_mode` | `bytes` CSV (UTF-8 com BOM, `;` para o Excel pt-BR) | Usar IA |
| `orchestrator.py` | `job_id` | Atualiza o status do job e grava `result.json` | Ter lógica de visão ou de regra |
| `storage.py` | objetos Pydantic | arquivos em `data/jobs/{id}/` | Guardar chaves e segredos |

---

## 3. Fluxo de dados ponta a ponta (com estados do job)

```mermaid
sequenceDiagram
    autonumber
    participant U as Pesquisador (React)
    participant API as FastAPI (routers)
    participant O as Orchestrator
    participant V as vision_grid
    participant X as extractors
    participant S as symbolic_filter
    participant J as jev_decider
    participant ST as storage (data/)

    U->>API: POST /api/documents (imagem + profile_id)
    API->>ST: cria job (status=queued) + salva input
    API-->>U: 202 {job_id}
    API->>O: BackgroundTask(job_id)
    O->>V: normaliza, detecta grades, blocos e column_map
    V-->>O: VisionResult (stage=vision)
    O->>X: extrai células preenchidas (OCR local / VLM em lote)
    X-->>O: RawCell[] (stage=extraction)
    O->>S: regex + Jaro-Winkler + regras (sem auto-correção)
    S-->>O: CellResult[] + alerts (stage=symbolic)
    O->>J: só as linhas com alerta ou baixa confiança
    J-->>O: confidence calibrada (stage=decision)
    O->>ST: result.json (status=review_pending)
    loop polling a cada 1,5 s
        U->>API: GET /api/documents/{job_id}
        API-->>U: status + progress
    end
    U->>API: PATCH /api/documents/{job_id}/cells/{cell_id}
    API->>ST: append corrections.jsonl (ground truth)
    U->>API: POST /api/documents/{job_id}/approve
    U->>API: GET /api/documents/{job_id}/export?mode=layout_papel
    API-->>U: arquivo.csv
```

### Máquina de estados do job

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> processing
    processing --> review_pending: pipeline OK
    processing --> failed: erro irrecuperável
    review_pending --> approved: usuário aprova
    approved --> review_pending: reabrir edição
    approved --> [*]
    failed --> [*]
```

`processing` expõe `stage ∈ {vision, extraction, symbolic, decision}` e `progress ∈ [0,1]` para o `ProcessingStatus.jsx`.

---

## 4. Princípios de implementação (derivados das 5 premissas)

1. **Injeção de dependência nos extratores.** `vision_grid` recebe `col0_text_reader` (já é assim) e o `orchestrator` injeta o OCR real ou um mock. Assim todo o pipeline é testável com `MOCK_EXTERNAL_APIS=true`.
2. **`raw_value` é imutável.** Ele é escrito uma vez pelo extrator. Só `parsed_value` (normalização sintática) e `human_value` (correção humana) podem existir ao lado dele. O CSV exporta `human_value ?? parsed_value`.
3. **Todo alerta tem origem.** `alert.source ∈ {vision, extractor, regex, rule, jev, human}`, o que deixa a auditoria rastreável no artigo.
4. **Orçamento de RAM < 512 MB.** O modelo ONNX é carregado **uma vez** (lazy singleton). As imagens são reduzidas para no máximo cerca de 2500 px no maior lado antes do processamento, e os recortes só viram base64 no momento do envio para a VLM.
5. **LGPD.** Só `GridCellCrop` de colunas `vlm_tally` sai da máquina. `document_title_area`, `top_header` e `left_margin_vertical` vão **sempre** para o OCR local.
6. **Reprodutibilidade.** Cada `result.json` grava `pipeline_version`, `profile_id` + hash do perfil, os IDs de modelo, `seed`, `temperature` e o SHA-256 dos pesos ONNX.
