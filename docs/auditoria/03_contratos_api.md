# 03 — Contratos: API REST, Schemas, Perfil JSON e APIs Externas

> Convenções: prefixo `/api`, JSON em `snake_case`, datas ISO-8601, erros no formato `ErrorResponse`. O nome `POST /processar` do `pipeline_tcc.md` continua como **alias** de `POST /api/documents`, para manter a especificação original válida.

---

## 1. Tabela de rotas do backend

| Método | Rota | Descrição | Request | Response | MVP 1 |
|--------|------|-----------|---------|----------|:-----:|
| GET | `/api/health` | Liveness + versões e modelos carregados | — | `HealthResponse` | ✅ |
| GET | `/api/profiles` | Lista de perfis para o `ProfileSelector` | — | `ProfileSummary[]` | ✅ |
| GET | `/api/profiles/{profile_id}` | Perfil completo (somente leitura) | — | `dict` (perfil validado) | ✅ |
| POST | `/api/profiles/validate` | Valida um perfil JSON contra o `profile.schema.json`, AST whitelist e regras semânticas | `dict` | `ProfileValidationResponse` (`{valid, errors[]}`) | ✅ |
| POST | `/api/profiles` | Cria novo perfil imutável (editor visual de `/perfis`) | `dict` | `201 ProfileSummary` | ✅ |
| POST | `/api/documents` (alias `/processar`) | Upload + início assíncrono do pipeline | `multipart/form-data`: `file`, `profile_id`, `force_rotation?` | `202 JobCreated` | ✅ |
| GET | `/api/documents/{job_id}` | Status/progresso; quando pronto, inclui `result` | — | `JobStatus` | ✅ |
| GET | `/api/documents/{job_id}/image` | Imagem **normalizada** (já rotacionada), usada pelo `ImageViewer` | — | `image/jpeg` | ✅ |
| GET | `/api/documents/{job_id}/cells/{cell_id}/crop` | Recorte ampliado da célula | `?pad=8` | `image/png` | ✅ |
| PATCH | `/api/documents/{job_id}/cells/{cell_id}` | Correção ou confirmação humana | `CellCorrection` | `CellResult` atualizado | ✅ |
| POST | `/api/documents/{job_id}/approve` | Fecha a revisão (`status=approved`) | `{reviewer?: str}` | `JobStatus` | ✅ |
| GET | `/api/documents/{job_id}/export` | CSV determinístico | `?mode=layout_papel\|tabular_tidy` | `text/csv` (attachment) | ✅ |
| GET | `/api/documents/{job_id}/corrections` | Log de correções (ground truth) | — | `CorrectionLogEntry[]` | ✅ |
| GET | `/api/documents` | Histórico de jobs | `?limit=20` | `JobSummary[]` | 🟡 |
| DELETE | `/api/documents/{job_id}` | Remove o job e a imagem (direito de exclusão, LGPD) | — | `204` | 🟡 |

**Identificador de célula:** `cell_id = "b{block}-r{row}-{COLUMN}"`, por exemplo `b2-r5-OVOS_INT`. É estável, legível e serve de chave no log de correções.

### Códigos de erro

| HTTP | `code` | Quando |
|------|--------|--------|
| 400 | `invalid_image` | Arquivo não decodificável, ou acima de `MAX_UPLOAD_MB` (padrão 15) |
| 404 | `profile_not_found` / `job_not_found` / `cell_not_found` | — |
| 409 | `job_not_ready` | Exportar ou editar antes de `review_pending` |
| 409 | `job_locked` | Editar com o job `approved` (é preciso reabrir antes) |
| 409 | `profile_already_exists` | Criar perfil com `profile_id` já existente em disco (INV-09) |
| 422 | `invalid_profile` | Perfil JSON viola `profile.schema.json`, AST whitelist ou validações semânticas (`details.errors`) |
| 422 | `grid_not_detected` | Nenhuma grade encontrada (`RuntimeError` do `vision_grid`) |
| 502 | `upstream_error` | Falha na Cloudflare ou na OpenRouter depois das tentativas (a célula vira `needs_review`, o job **não** falha) |

---

## 2. Schemas Pydantic (contrato unificado para substituir o `schemas.py` atual)

```python
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

Severity = Literal["warning", "error"]
AlertSource = Literal["vision", "extractor", "regex", "rule", "jev", "human"]
ExtractorName = Literal["empty_default", "ppocr_onnx", "vlm_tally", "human"]
JobState = Literal["queued", "processing", "review_pending", "approved", "failed"]
Stage = Literal["vision", "extraction", "symbolic", "decision", "done"]
ExportMode = Literal["layout_papel", "tabular_tidy"]
BBox = tuple[int, int, int, int]  # (x1, y1, x2, y2) na imagem NORMALIZADA

class Alert(BaseModel):
    rule_id: str
    severity: Severity = "warning"
    source: AlertSource
    message: str

class CellResult(BaseModel):
    cell_id: str                          # "b2-r5-OVOS_INT"
    column: str                           # canonical_name
    raw_value: Optional[str] = None       # IMUTÁVEL: o que o extrator leu
    parsed_value: Optional[int | float | str] = None
    human_value: Optional[int | float | str] = None
    extractor_used: ExtractorName
    confidence: float = Field(ge=0.0, le=1.0)   # final (Jev ou extrator)
    extractor_confidence: Optional[float] = Field(default=None, ge=0, le=1)
    needs_review: bool
    reviewed: bool = False
    subgroups_detected: Optional[int] = None
    alerts: list[Alert] = Field(default_factory=list)
    crop_coordinates: BBox                # obrigatório (Etapa 1 do pipeline)

class RowResult(BaseModel):
    row_index: int                        # 1..n dentro do bloco
    cells: dict[str, CellResult]          # chave = canonical_name
    alerts: list[Alert] = Field(default_factory=list)  # regras de linha

class BlockResult(BaseModel):
    block_index: int
    metadata: dict[str, Any] = Field(default_factory=dict)        # {"data_coleta": "15/11/26", "grupo": "2"}
    metadata_cells: dict[str, CellResult] = Field(default_factory=dict)  # metadados também são revisáveis
    bbox: BBox
    rows: list[RowResult]

class ProcessingStats(BaseModel):
    total_cells: int
    empty_cells: int
    ocr_cells: int
    vlm_cells: int
    vlm_calls: int
    jev_calls: int
    flagged_cells: int
    rotation_applied: int                 # 0 | 90 | 180 | 270
    tables_detected: int
    timings_ms: dict[str, int]            # por etapa

class Provenance(BaseModel):
    pipeline_version: str
    profile_id: str
    profile_sha256: str
    vlm_model: str
    jev_model: str
    ocr_models_sha256: dict[str, str]
    seed: int
    temperature: float
    mock_mode: bool

class DocumentResponse(BaseModel):
    job_id: str
    profile_id: str
    document_title: str
    export_mode: ExportMode
    blocks: list[BlockResult]
    footer_notes: dict[str, str] = Field(default_factory=dict)   # OBS (lido localmente, nunca auto-corrigido)
    document_alerts: list[Alert] = Field(default_factory=list)   # ex.: "tinta fora de qualquer grade"
    stats: ProcessingStats
    provenance: Provenance

# ---- Envelopes de API ----
class JobCreated(BaseModel):
    job_id: str
    status: JobState = "queued"

class JobStatus(BaseModel):
    job_id: str
    status: JobState
    stage: Optional[Stage] = None
    progress: float = Field(0.0, ge=0, le=1)
    error: Optional[str] = None
    result: Optional[DocumentResponse] = None   # presente a partir de review_pending

class CellCorrection(BaseModel):
    action: Literal["confirm", "edit"]
    value: Optional[int | float | str] = None   # obrigatório se action == "edit"
    note: Optional[str] = None

class CorrectionLogEntry(BaseModel):
    timestamp: str
    job_id: str
    cell_id: str
    raw_value: Optional[str]
    previous_value: Optional[int | float | str]
    new_value: Optional[int | float | str]
    action: Literal["confirm", "edit"]
    confidence_before: float
    alerts_before: list[str]                    # rule_ids

class ProfileSummary(BaseModel):
    profile_id: str
    domain: str
    document_title: str
    columns: list[str]
    export_mode: ExportMode

class ProfileValidationResponse(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)

class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    mock_mode: bool
    ocr_loaded: bool

class ErrorResponse(BaseModel):
    code: str
    message: str
    details: Optional[dict] = None
```

> Os modelos internos de visão (`GridCellCrop`, `GridRowCrops`, `PeripheralZoneCrop` e `LogicalBlockCrops`) continuam como estão, mas passam para `app/pipeline/` ou ficam em uma seção "internos" do `schemas.py`, para não vazar na API pública. `GridCellCrop.col_idx` passa a ser a **única** referência de coluna (achado A3).

### Regra de `needs_review` (fonte única da verdade)

```text
needs_review = (confidence < profile.confidence_threshold)       # 0.85
            OR any(alert.severity in {"warning","error"})
            OR (column.required AND parsed_value is None)
            OR (extractor falhou / upstream_error)
```
Células `empty_default` têm `confidence = 1.0` e só são marcadas se uma regra de linha disparar.

---

## 3. Contrato do Perfil JSON (`profile.schema.json`, resumo)

| Chave | Tipo | Obrigatória | Uso |
|-------|------|:-----------:|-----|
| `profile_id` | string `^[a-z0-9_]+_v\d+$` | ✅ | Identificador e versionamento |
| `schema_version` | string | ✅ (novo) | Compatibilidade do contrato |
| `domain`, `document_title` | string | ✅ | UI e CSV |
| `layout.multi_block` | bool | ✅ | — |
| `layout.row_mode` | `"dynamic" \| "fixed"` | ✅ | — |
| `layout.expected_rows_per_block` | int \| null | ✅ | `null` quando `dynamic` |
| `layout.block_anchor_header` | string | ✅ | Âncora (`GAIOLA`) |
| `layout.footer_anchors` | string[] | ✅ | `OBS`… |
| `layout.peripheral_metadata[]` | `{field, search_zones[], regex, propagate_to_rows}` | — | Zonas: `top_header`, `left_margin_vertical`, `document_title_area` |
| `layout.vision` | objeto | — (novo) | Limiares de visão (doc 01, §4) |
| `columns[]` | `{canonical_name, aliases[], data_type, extractor, required?, empty_default?, regex?, range?, tally_rules?}` | ✅ | `data_type ∈ {integer, decimal, date, text, tally_square_sum}`; `extractor ∈ {ppocr_onnx, vlm_tally}` |
| `validation_rules[]` | `{rule_id, expression, severity, auto_correct:false, message}` | — | `auto_correct` **tem que ser `false`** (o schema usa `const: false`) |
| `confidence_threshold` | number 0..1 | ✅ | 0.85 |
| `export_mode` | `layout_papel \| tabular_tidy` | ✅ | Padrão do CSV |
| `jev` | `{enabled, granularity, question_templates[]}` | — (novo) | Etapa 5 |

**Gramática das expressões de regra** (`rule_engine.py`):
`expr := term (("+"|"-") term)* (("<"|"<="|">"|">="|"=="|"!=") term (("+"|"-") term)*)?` · `term := NUMBER | COLUMN | COLUMN "_subgroups"` · conectores `and`/`or`. Qualquer outro nó do AST gera `ValueError` no carregamento do perfil (falha rápida). Se algum operando for `None`, o resultado é `None` e entra um alerta `rule_not_evaluable` (warning).

---

## 4. Contratos das APIs externas

### 4.1 Cloudflare Workers AI — `vlm_tally` (Etapa 3, Rota B)

```http
POST https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}/ai/v1/chat/completions
Authorization: Bearer {CLOUDFLARE_API_TOKEN}
Content-Type: application/json
```
```jsonc
{
  "model": "@cf/google/gemma-4-26b-a4b-it",
  "temperature": 0,
  "seed": 42,                       // confirmar suporte (achado M12)
  "max_tokens": 600,
  "response_format": { "type": "json_object" },   // confirmar suporte; se não houver, fazer parse tolerante
  "messages": [
    { "role": "system", "content": "Você conta marcas de contagem em células de tabela... Responda APENAS JSON." },
    { "role": "user", "content": [
        { "type": "text", "text": "Legenda few-shot: | =1, L/Γ=2, ⊔/Π=3, □=4, ⧄ ou □| =5. Some subgrupos da esquerda para a direita." },
        { "type": "image_url", "image_url": { "url": "data:image/png;base64,<MOSAICO_FEW_SHOT>" } },
        { "type": "text", "text": "Células (ids na ordem): b1-r1-OVOS_INT, b1-r1-OVOS_QUEB, ..." },
        { "type": "image_url", "image_url": { "url": "data:image/png;base64,<CROP_1>" } },
        { "type": "image_url", "image_url": { "url": "data:image/png;base64,<CROP_2>" } }
    ]}
  ]
}
```
**Resposta esperada (validada com Pydantic `VlmTallyBatch`):**
```json
{ "cells": [ { "cell_id": "b1-r1-OVOS_INT", "total": 7, "subgroups": [4, 3], "legible": true } ] }
```
**Regras do cliente (`httpx.AsyncClient`):** timeout de 30 s; 3 tentativas com backoff exponencial em 429/5xx; lote de no máximo N imagens por chamada (calibrar entre 8 e 12 conforme o limite do modelo); validar que `total == sum(subgroups)` e que todo `cell_id` enviado voltou. Célula faltante ou inválida recebe `raw_value=None`, alerta `vlm_invalid_output` e `needs_review=true`. Nunca inventar um valor.

### 4.2 OpenRouter Decisions API — Jev 1.14 (Etapa 5)

```http
POST https://openrouter.ai/api/alpha/decisions
Authorization: Bearer {OPENROUTER_API_KEY}
Content-Type: application/json
```
Tipos de pergunta (conforme o exemplo oficial e o `teste_api.py`): `noul` (probabilidade 0..1 de "sim"), `choice` (categoria + `probabilities`) e `score` (escala ordinal).

**Proposta de uso por linha (D6):**
```jsonc
{
  "model": "typesafe/jev-1.14",
  "state": "Ficha 'Ficha de controle semanal' (Zootecnia). Bloco 2, data 15/11/26, linha 5. Valores extraídos: GAIOLA=5 (OCR 0.97), N_AVES=6 (OCR 0.91), OVOS_INT=9 (VLM, subgrupos [4,4,1]), OVOS_QUEB=0 (vazio), AVES_MORTAS=0 (vazio). Regras disparadas: acumulo_coleta_ovos (warning), multiplos_subgrupos_risco (warning).",
  "questions": {
    "OVOS_INT_plausivel": {
      "type": "noul",
      "instructions": "O valor OVOS_INT=9 é plausível como leitura correta da célula, considerando as regras disparadas?",
      "criteria": { "true": "Leitura plausível; o alerta se explica por acúmulo de coleta.", "false": "Provável erro de leitura." }
    },
    "N_AVES_plausivel": { "type": "noul", "instructions": "...", "criteria": { "true": "...", "false": "..." } }
  }
}
```
**Resposta usada:** `answers[q].noul`, que vira `confidence` da célula correspondente. Para células **sem** alerta e com confiança do extrator ≥ limiar, **não chamar o Jev** (economia de custo e premissa neuro-simbólica). Registrar `jev_calls` em `stats`.

> ⚠️ O exemplo oficial mostra `state` aceitando `image_url`, o que contradiz o Log #04. Abrir a task **T5.4** para avaliar o envio do recorte junto ao estado (só recortes anônimos, mantendo a LGPD).

### 4.3 Modo mock (`MOCK_EXTERNAL_APIS=true`)

`extractors.py` e `jev_decider.py` leem respostas de `backend/tests/fixtures/{vlm,jev}/*.json`, de forma determinística. Esse é o modo padrão de desenvolvimento, de CI e dos testes da API. Nenhuma chave é necessária.

---

## 5. Contrato do CSV (Etapa 7)

- Codificação **UTF-8 com BOM**, separador `;` e decimal `,` (Excel pt-BR). Tornar configurável via `CSV_DELIMITER`.
- Valor exportado: `human_value ?? parsed_value ?? ""`. **Nunca** `raw_value` sem passar pelo parse.

**`layout_papel`** (padrão):
```text
Data: 14/11/26;Grupo: 2;;;
Gaiola;N_Aves;Ovos_Int;Ovos_Queb;Aves_Mortas
1;6;5;0;0
...
;;;;
Data: 15/11/26;Grupo: 2;;;
Gaiola;N_Aves;Ovos_Int;Ovos_Queb;Aves_Mortas
...
```
**`tabular_tidy`**:
```text
Grupo;Data;Gaiola;N_Aves;Ovos_Int;Ovos_Queb;Aves_Mortas
2;14/11/26;1;6;5;0;0
```
- O nome do arquivo segue `{profile_id}_{grupo}_{primeira_data}_{mode}.csv` (sanitizado).
- O teste de *golden file* compara byte a byte com `backend/docs/response/*.csv`.
