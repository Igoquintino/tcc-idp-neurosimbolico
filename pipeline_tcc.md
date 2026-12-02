# Guia Técnico e Pipeline Completo — `tcc-idp-neurosimbolico`

**Projeto:** Processamento Inteligente de Documentos (IDP) Manuscritos e Tabulares com Arquitetura Neuro-Simbólica Dirigida por Esquema (*Schema-Driven*)

**Estudo de Caso (MVP 1):** Laboratório de Zootecnia — UFOPA (`Ficha_de_controle_semanal.jpeg` / `IMG_20261123_110117568_HDR.jpg`)

**Alvo Científico:** CSBC 2027 (Manaus — Agosto/2027)

## 1. Premissas Arquiteturais do Pipeline

Todo o fluxo abaixo foi desenhado para atender a **cinco restrições inegociáveis** levantadas durante a fase de diagnóstico, análise das fichas reais e revisão bibliográfica:

1. **Arquitetura Neuro-Simbólica:** Combina algoritmos clássicos determinísticos (rápidos, auditáveis e custo zero) com modelos neurais modernos apenas onde há ambiguidade visual ou semântica.
2. **Generalização Dirigida por Esquema (*Schema-Driven*):** O motor em Python é $100\%$ agnóstico ao domínio. Todas as regras específicas (Zootecnia, Saúde, Agro) e o formato de saída ficam isolados em arquivos externos de configuração (**Perfis JSON**).
3. **Fidelidade Estrita ao Papel (`"auto_correct": false`):** O sistema **nunca altera silenciosamente** o dado escrito pelo pesquisador. Inconsistências de contagem, escala ou unidade geram exclusivamente alertas visuais (*soft warnings*) para decisão humana, evitando erros semânticos silenciosos (Carvalho et al., 2026).
4. **Privacidade por Construção (LGPD):** Apenas recortes anônimos de células de dados trafegam para a VLM em nuvem (Cloudflare Workers AI, respaldada por política contratual de *Zero Data Retention* e não treinamento com conteúdo do cliente); cabeçalhos identificáveis e dados numéricos padrão rodam localmente.
5. **Infraestrutura Leve e Baixo Custo:** O backend empacotado em Docker (`python:3.12.3-slim`) deve consumir menos de $512\text{ MB}$ de RAM para operar em tiers gratuitos de nuvem, utilizando cliente HTTP leve (`httpx`) e custo residual apenas nas chamadas pontuais de API.

## 2. Fluxograma Completo (Entrada à Saída)

```mermaid
flowchart TD
    %% Entrada
    A["📄 Entrada Física<br/>Foto/Scan da Ficha Manuscrita<br/>(Separada, Fundida ou Invertida)"] --> B["🌐 Frontend React + Vite (Node v24.15.0)<br/>ProfileSelector.jsx + ImageUpload.jsx"]
    P["⚙️ Perfil de Domínio JSON<br/>profiles/zootecnia_controle_semanal.json"] --> C

    %% API
    B -->|"POST /api/documents (alias POST /processar)"| C["🚀 Backend FastAPI (Python 3.12.3)<br/>main.py + routers/ + services/orchestrator.py<br/>(BackgroundTasks + Polling D4 · JSON/JSONL D3)"]

    %% Etapa 2: Visão
    C --> D["👁️ Camada de Visão e Grade<br/>vision_grid.py (OpenCV headless + PP-LCNet_x1_0_doc_ori.onnx, D2)<br/>+ doc_orientation_onnx.py + header_matcher.py"]
    D --> D0["0. Auto-Orientação (0°, 90°, 180°, 270°)<br/>+ Deskew/Perspectiva projetiva (SEM dilatação)"]
    D0 --> D1["1. Fatiamento Atômico Global por Linhas<br/>(Múltiplas tabelas + interseções H/V)"]
    D1 --> D2["2. Quebra Lógica por Âncora do Perfil ('GAIOLA')<br/>+ Varredura de Margens (90°/270° local)"]
    D2 --> D3["3. Histograma de Projeção Vertical (Otsu)<br/>Filtro Determinístico de Célula Vazia"]

    %% Decisão de Célula Vazia
    D3 -->|"Célula Vazia"| E0["⚡ Preenchimento Determinístico<br/>empty_default = 0 (Custo Zero)"]
    D3 -->|"Célula Preenchida (Recorte Anônimo)"| R{"🔀 Roteador por Tipo<br/>extractors.py"}

    %% Etapa 3: Roteamento de Extração
    R -->|"extractor: ppocr_onnx<br/>(Dígitos / Cabeçalhos)"| E1["💻 RapidOCR (rapidocr-onnxruntime 1.4.4)<br/>det + cls + rec em ONNX Local (CPU / LGPD-Safe)"]
    R -->|"extractor: vlm_tally<br/>(Riscos e Quadrados)"| E2["☁️ Cloudflare Workers AI (via httpx)<br/>@cf/google/gemma-4-26b-a4b-it (temp=0, seed=42 best-effort)<br/>Batch Multi-Imagem + Zero Data Retention"]

    %% Convergência para Camada Simbólica
    E0 --> F
    E1 --> F
    E2 --> F

    %% Etapa 4: Camada Simbólica
    F["🧮 Camada Simbólica Clássica<br/>symbolic_filter.py + rule_engine.py (AST whitelist)"]
    F --> F1["Jaro-Winkler: Alinhamento de cabeçalhos/sinônimos"]
    F1 --> F2["Regex (DFA): Validação sintática (Datas, Inteiros, Unidades)"]
    F2 --> F3["Regras de Produção JSON (sem eval/exec):<br/>auto_correct = false | warning vs. error"]

    %% Etapa 5: Decisão Calibrada
    F3 --> G["🧠 Camada de Decisão Calibrada<br/>jev_decider.py (via httpx · D6 por linha)"]
    G --> G0["POST https://openrouter.ai/api/alpha/decisions<br/>model: typesafe/jev-1.14 (só linhas com alerta/baixa conf.)"]
    G0 --> G1["Saída Tipada (0% erro de esquema)<br/>+ Probabilidades Calibradas (noul -> confidence)"]

    %% Roteamento de Confiança
    G1 --> H{"Confiança >= limiar<br/>e sem Alertas?"}
    H -->|"Sim"| I1["✅ Célula Validada<br/>(needs_review = false)"]
    H -->|"Não"| I2["⚠️ Célula Sinalizada<br/>(needs_review = true + Motivo)"]

    %% Etapa 6: Human-in-the-Loop
    I1 --> J["🖥️ Interface Human-in-the-Loop<br/>ReviewPage.jsx (ImageViewer + AuditTable + CellInspector + ExportBar)"]
    I2 --> J
    J -->|"Conferência Seletiva apenas nas sinalizadas"| K{"Usuário Aprovou?"}
    K -->|"Edição Manual"| K1["💾 Log Append-Only (D3)<br/>corrections.jsonl + review_metrics.jsonl"]
    K1 --> L
    K -->|"Aprovado"| L

    %% Etapa 7 e 8: Saída e Métricas
    L["📊 Exportação Determinística (D7)<br/>csv_exporter.py (Python stdlib csv, sem IA)<br/>UTF-8 com BOM · ';' · vírgula decimal · layout_papel | tabular_tidy"] --> M["📁 Saída Final: arquivo.csv<br/>(Pronto para Excel pt-BR)"]
    K1 -.->|"Comparação vs. Ground Truth"| N["📈 Avaliação Científica (CSBC 2027)<br/>evaluate_metrics.py (CER, TEC, F1, ECE/Brier, Tempo)"]
```

## 3. Especificação Detalhada por Etapa (Mapeada aos Arquivos)

### Etapa 0 — Configuração de Domínio (`backend/profiles/zootecnia_controle_semanal.json`)

* **O que faz:** Define o contrato estrutural do documento alvo sem alterar o código-fonte do motor.
* **O que especifica para o MVP 1:**
  * Layout `multi_block: true` e `row_mode: "dynamic"` (`expected_rows_per_block: null`), fatiando sub-tabelas de tamanho variável ancoradas por GAIOLA até encontrar uma nova âncora de cabeçalho, um delimitador de rodapé (OBS) ou o fim físico da grade.

  * Metadados periféricos por bloco: `data_coleta` (buscada no cabeçalho superior do bloco $1$ e na margem lateral esquerda vertical dos blocos $2$ a $4$) e `grupo` (título superior).
  * Mapeamento de colunas e roteamento de extrator (`ppocr_onnx` para `GAIOLA`, `N_AVES`, `AVES_MORTAS`; `vlm_tally` para `OVOS_INT`, `OVOS_QUEB`).
  * Regras de validação não-bloqueantes (`severity: "warning"`, `auto_correct: false`) para soma de ovos acima do número de aves e detecção de $\ge 3$ subgrupos horizontais de riscos.
  * Parâmetro de exportação CSV (`"export_mode": "layout_papel"` como padrão fiel ao documento físico, suportando alternância para `"tabular_tidy"`).

### Etapa 1 — Ingestão, Contratos e Orquestração (`frontend/` + `backend/app/main.py`, `config.py`, `routers/`, `services/`, `schemas.py`)

* **Entrada:** O pesquisador escolhe o perfil no `ProfileSelector.jsx` (dropdown) e envia a foto no `ImageUpload.jsx` via `POST /api/documents` (ou alias legado `POST /processar`), recebendo `202 Accepted` com `job_id`.
* **API & Persistência (`routers/`, `services/orchestrator.py`, `services/storage.py`):** A execução assíncrona usa `BackgroundTasks` do FastAPI + *polling* no frontend (**D4 / Log #36**), e o estado dos jobs (`status.json`, `result.json`, `corrections.jsonl`, `review_metrics.jsonl`) é persistido em arquivos JSON/JSONL em `backend/data/jobs/{job_id}/` (**D3 / Log #36**). Todas as configurações/segredos vêm exclusivamente de `config.py`.
* **Tipagem (`schemas.py`):** Define os modelos Pydantic (`CellResult`, `RowResult`, `BlockResult`, `DocumentResponse`, `Provenance`, `ProcessingStats`, `ReviewMetrics`) contendo obrigatoriamente `raw_value` (imutável), `parsed_value`, `human_value`, `confidence`, `needs_review`, `alerts[]` (com `source` explícito) e `crop_coordinates`.

### Etapa 2 — Visão Computacional e Segmentação Multi-Layout (`backend/app/pipeline/vision_grid.py` + `doc_orientation_onnx.py` + `header_matcher.py`)

* **Ferramentas:** `opencv-python-headless` (`5.1.0.95`) + classificador de orientação `PP-LCNet_x1_0_doc_ori.onnx` via `onnxruntime` (`1.32.0`) e fallback `0°/90°/180°/270°` *schema-driven* (**D2 / Log #34** — `PP-StructureV3` descartado por depender do `paddlepaddle`).
* **Ações executadas (projetadas para lidar com tabelas separadas, fundidas ou invertidas):**
  0. **Normalização, Auto-Orientação ($0^\circ$, $90^\circ$, $180^\circ$, $270^\circ$) e *Deskew*:** Redimensiona entradas acima de `max_long_edge_px` ($\le 2500\text{ px}$), corrige fotos invertidas ou giradas via `doc_orientation_onnx.py` (com fallback OCR `use_cls=False` + bônus estrutural `has_valid_table`) e retifica inclinação/perspectiva via regressão OLS em componentes conectados e `cv2.warpPerspective` único. **Regra crítica:** Proibido aplicar dilatação morfológica sobre os dígitos/traços (comprovado por Carvalho et al., 2026 que piora o erro ao fundir traços cursivos); pré-dilatação anisotrópica ocorre somente em máscara binária auxiliar de grade.
  1. **Detecção de Múltiplas Tabelas e Fatiamento Atômico Global:** Detecta todas as grades válidas (`>= multi_table_min_area_ratio`), mapeia interseções H/V por tabela filtrando faixas menores que `min_cell_px`, sinaliza tinta fora da grade (`ink_outside_grid`, `source="vision"`) e recorta células estritamente para dentro (`cell_padding_px=3`, sem invadir células vizinhas).
  2. **Quebra Lógica por Âncora Semântica (`block_anchor_header`):** O motor lê a Coluna $0$ e a linha de cabeçalho usando o leitor local injetado (`rapidocr-onnxruntime`) + `header_matcher.py` (`Jaro-Winkler` normalizado, gerando `column_map`), dividindo sub-blocos lógicos por âncora com barreira vertical entre tabelas.
  3. **Extração de Zonas Periféricas e Margens (*Padding*):** Para cada sub-bloco aberto, varre a região superior (`top_header`), título (`document_title_area`) e a faixa da margem esquerda (`left_margin_vertical`), testando rotações candidatas (`90°`/`270°`) exclusivamente no OCR local e escolhendo pela maior confiança.
  4. **Detecção de Célula Vazia e Limpeza de Bordas:** Aplica binarização de Otsu e o **Histograma de Projeção Vertical** (Santana, 2025):

     $$P_i = \frac{1}{H}\sum_{j=1}^{H} I_{i,j}$$

     Se a densidade de tinta interna estiver abaixo de `empty_ink_threshold` (lido de `profile.layout.vision`), a célula é marcada como vazia e preenchida instantaneamente com `empty_default: 0`, eliminando custo de API e impedindo deslocamento de colunas.

### Etapa 3 — Extração Visual Roteada (`backend/app/pipeline/extractors.py` + `ocr_onnx.py` + `vlm_client.py` + `tally_mosaic.py`)

* **Rota A (`ppocr_onnx` — Local):** Usa **`rapidocr-onnxruntime==1.4.4`** (*lazy singleton* thread-safe em `ocr_onnx.py` com `intra_op_num_threads=1` e `inter_op_num_threads=1`, executando `det`, `cls` e `rec` exclusivamente sobre **`ONNX Runtime`** na CPU, sem dependência do `paddlepaddle`, conforme decisão **D1 / Log #32**) para ler dígitos manuscritos, cabeçalhos, rodapés e zonas periféricas, com pesos ONNX verificados por SHA-256.
* **Rota B (`vlm_tally` — Seletiva em Nuvem via `httpx`):**
  * **Provedor e Modelo:** **Cloudflare Workers AI** (`https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/chat/completions`), modelo fixo **`@cf/google/gemma-4-26b-a4b-it`**.
  * **Parâmetros de Execução (validados no Log #35 / T3.7):** `temperature: 0`, `seed: 42` (*best-effort*, `system_fingerprint=null`), `response_format: {"type": "json_object"}`, `max_tokens >= 1200` com *retry* exponencial em `429`/`5xx`/timeout ou `HTTP 200` com `content` vazio. Envio em lote (*batching* multi-imagem agrupado por mosaico e regras de traço) acompanhado do mosaico *few-shot* versionado (`backend/profiles/assets/tally_few_shot_v1.png`) com as 6 notações de campo:
    * $1$ traço (`|`) $= 1$, $2$ lados (`L`/`Γ`) $= 2$, $3$ lados (`⊔`/`Π`) $= 3$, quadrado fechado (`□`) $= 4$, quadrado com diagonal (`⧄`/`⧅`) $= 5$ e quadrado + traço (`□ |`) $= 5$.
    * Varredura da esquerda para a direita somando todos os subgrupos horizontais ($\sum \text{grupos}$, ex.: `L` + `|` $= 3$) e retornando também a contagem de subgrupos detectados.
  * **Garantia Ética / LGPD:** Opera sob a política padrão *Zero Data Retention* da Cloudflare (sem armazenamento de imagens nem uso para treinamento) e recebe apenas recortes isolados e anônimos de células `vlm_tally`; nenhuma zona periférica ou célula `ppocr_onnx` deixa a máquina.

### Etapa 4 — Camada Simbólica Determinística (`backend/app/pipeline/symbolic_filter.py` + `rule_engine.py`)

* **Algoritmos Clássicos Aplicados:**
  1. **Jaro-Winkler / RapidFuzz:** Faz casamento aproximado entre os cabeçalhos lidos na imagem e a lista de `aliases` do Perfil JSON (`header_matcher.py`), resolvendo atribuição 1-para-1 em $< 1\text{ ms}$.
  2. **Expressões Regulares (Autômatos Finitos):** Valida sintaxe estrita de datas (`^\d{2}/\d{2}/\d{2,4}$`), inteiros e (em perfis futuros) separação de unidades apenas em `parsed_value`, mantendo `raw_value` intacto.
  3. **Motor Seguro de Regras (`rule_engine.py` — AST *whitelist*):** Avalia as `validation_rules` do JSON sem `eval()`/`exec()` e sem alterar o valor original (`"auto_correct": false`), suportando `COL` e `COL_subgroups` com lógica de 3 valores (operando `None` emite `rule_not_evaluable`):
     * `SE (OVOS_INT + OVOS_QUEB) > N_AVES` $\rightarrow$ anexa `warning` (*possível acúmulo de turnos/dias*).
     * `SE OVOS_INT_subgroups >= 3` $\rightarrow$ anexa `warning` (*possível acúmulo de dia anterior não contado*).
  4. **TF-IDF + Similaridade de Cosseno (Extensão P3):** Preparado para agrupar semanticamente observações curtas (`OBS:`) e formulários qualitativos futuros sem custo de LLM.

### Etapa 5 — Decisão Estruturada e Calibração (`backend/app/pipeline/jev_decider.py`)

* **Provedor e Endpoint Validado:** **OpenRouter Decisions API** (`POST https://openrouter.ai/api/alpha/decisions`) via `httpx` (`OPENROUTER_API_KEY`).
* **Modelo Fixo:** **`typesafe/jev-1.14`**.
* **Granularidade e Contrato de Payload (`state` + `questions`, D6 / Log #36):**
  * Chamado **por linha**, exclusivamente para linhas que tenham ao menos um alerta simbólico ou célula com confiança abaixo do limiar do perfil (linhas sem alerta e com confiança alta fazem **0 chamadas** ao Jev).
  * Envia o contexto estruturado no campo `"state"` e perguntas tipadas `noul` em `"questions"` definidas por `jev.question_templates` do perfil, recebendo `answers[q].noul` como probabilidade calibrada (`confidence`) sem alterar valores.
* **Regra Única de Acionamento Humano (`needs_review`):** Toda célula com `confidence < profile.confidence_threshold` (ex.: `0.85`), OU com qualquer alerta (`warning`/`error`), OU (`required` e `parsed_value is None`), OU falha do extrator/upstream recebe `needs_review = true`.

### Etapa 6 — Conferência *Human-in-the-Loop* (`frontend/src/pages/ReviewPage.jsx` + `ImageViewer.jsx` + `AuditTable.jsx` + `CellInspector.jsx` + `ExportBar.jsx`)

* **Interface:** Exibe a imagem normalizada lado a lado com a tabela extraída estruturada por blocos, painel inspetor com recorte ampliado (`/api/documents/{job_id}/cells/{cell_id}/crop`) e barra de exportação, usando CSS puro e fontes Fira Sans / Fira Code em *self-host* (`@fontsource/*`, sem CDNs externos).
* **Diferencial de Usabilidade:** O mestrando não precisa conferir todas as linhas nem arrastar blocos manualmente (superando o *drag-and-drop* de Ferreira, 2025). O sistema filtra por padrão apenas células com `needs_review = true`, suporta fluxo completo por teclado (`Tab`/`Shift+Tab`/`J`/`K`/`Enter`/`E`/digitação direta/`Esc`), realiza `PATCH` otimista com rollback cirúrgico e exige confirmação explícita ao aprovar com pendências.
* **Ciclo Virtuoso e Métricas UX (Santana, 2025):** Cada confirmação ou edição manual é gravada em `corrections.jsonl` (*append-only*, preservando `raw_value`), e os eventos de tempo de revisão (`review_started_at`, `review_finished_at`, `duration_ms`, `cells_flagged`, `cells_confirmed`, `cells_edited`, `keyboard_vs_mouse_ratio`) são gravados em `review_metrics.jsonl` no `POST /api/documents/{job_id}/approve` para a avaliação científica da Etapa 8.

### Etapa 7 — Exportação Determinística (`backend/app/pipeline/csv_exporter.py` + `GET /api/documents/{job_id}/export`)

* **Ferramenta:** Python puro (`csv` da biblioteca padrão, sem `pandas` e sem IA), com precedência `human_value ?? parsed_value ?? ""` (nunca `raw_value`).
* **Formato Padronizado (D7 / Log #36):** Codificação **UTF-8 com BOM** (`\xef\xbb\xbf`), delimitador `;` (configurável por `CSV_DELIMITER`), separador decimal `,` (pt-BR para abertura direta no Excel sem assistente de importação), quebra de linha `\n` e `Content-Disposition` sanitizado (`{profile_id}_{metadados}_{mode}.csv`), validado byte a byte contra *golden files* em `backend/docs/response/`.
* **Modos de Saída Configuráveis:**
  * **`layout_papel` (Padrão do MVP 1):** Espelha a organização visual da ficha física — exibe uma linha de cabeçalho de metadados por sub-tabela (`data_coleta: 14/11/26;grupo: 2`), seguida das colunas do bloco e suas respectivas linhas.
  * **`tabular_tidy` (Opcional para séries temporais):** Repete os metadados do bloco como colunas em todas as linhas para empilhamento analítico e fórmulas `MÉDIASE`/`SOMASE` no Excel.

### Etapa 8 — Avaliação Científica (`backend/tests/evaluate_metrics.py`)

* **Métricas oficiais para o artigo no CSBC 2027:**
  * **CER (*Character Error Rate*):** Calculado via biblioteca `jiwer` (referência: Carvalho et al., 2026).
  * **TEC (Taxa de Extração Correta), Precisão, Revocação e F1-Score por coluna:** Referência: Ferreira (2025).
  * **Eficiência Operacional:** Tempo médio total (upload + processamento + revisão seletiva) comparado ao *baseline* real do mestrando (digitação manual + transcrição avulsa via ChatGPT).

## 4. Matriz Oficial de Versionamento (Reprodutibilidade TCC / CSBC 2027)

Todas as decisões arquiteturais **D1–D7** foram formalmente fechadas (`auditoria_tcc.md` Logs #32, #34 e #36): **D1** (`rapidocr-onnxruntime`), **D2** (`OpenCV headless + PP-LCNet_x1_0_doc_ori.onnx`), **D3** (JSON/JSONL em `backend/data/`), **D4** (`BackgroundTasks` + polling), **D5** (`Python 3.12.3`), **D6** (Jev 1.14 por linha só em linhas com alerta/baixa confiança) e **D7** (CSV UTF-8 com BOM, `;` e vírgula decimal).

| Camada / Componente | Ferramenta / Modelo | Versão / Identificador Fixo | Status |
| :--- | :--- | :--- | :--- |
| **Runtime Backend** | Python (local `.venv` e imagem `python:3.12.3-slim`) | `3.12.3` (D5 / Log #32) | Fixado |
| **Runtime Frontend** | Node.js | `v24.15.0` | Fixado |
| **Conteinerização** | Docker Engine | `29.9.3 (build 5457199)` | Fixado |
| **OCR Local** | `rapidocr-onnxruntime` (`det`, `cls` e `rec` em ONNX, sem `paddlepaddle`) | `1.4.4` (D1 / Log #32) | Fixado |
| **Visão / Auto-Orientação** | `opencv-python-headless` + `onnxruntime` (`PP-LCNet_x1_0_doc_ori.onnx`) | `5.1.0.95` + `1.32.0` (D2 / Log #34) | Fixado |
| **Extrator Visual de Riscos (VLM)** | Cloudflare Workers AI (`@cf/google/gemma-4-26b-a4b-it`) | `@cf/google/gemma-4-26b-a4b-it` (`seed=42` *best-effort*, Log #35) | Fixado |
| **Motor de Decisão (System One)** | OpenRouter Decisions API (`/api/alpha/decisions`) | `typesafe/jev-1.14` (D6 / Log #36) | Fixado |
| **Bibliotecas Backend Produção** | `fastapi==0.165.0`, `uvicorn[standard]==0.54.0`, `pydantic==2.14.4`, `pydantic-settings==2.16.3`, `python-multipart==0.0.34`, `httpx==0.28.1`, `numpy==2.5.5`, `opencv-python-headless==5.1.0.95`, `onnxruntime==1.32.0`, `RapidFuzz==3.14.6`, `pillow==13.0.0`, `python-dotenv==1.2.4`, `rapidocr-onnxruntime==1.4.4` | `backend/requirements.txt` (lockfile final na T9.1) | Fixado (diretas) |
| **Bibliotecas Backend Dev/Avaliação** | `pytest==9.2.0`, `pytest-asyncio==1.5.0`, `ruff==0.17.6`, `jiwer==4.0.0`, `requests==2.34.2` | `backend/requirements-dev.txt` | Fixado |
| **Bibliotecas Frontend JS** | `react@^19.0.0`, `react-dom@^19.0.0`, `react-router-dom@^7.18.7`, `lucide-react@^1.82.0`, `@fontsource/fira-sans@^5.3.0`, `@fontsource/fira-code@^5.3.0`, `vite@^6.2.0`, `vitest@^3.0.0` | `frontend/package.json` + `package-lock.json` | Fixado |

### Pesos ONNX Locais Verificados (`backend/models/manifest.json`)

| Papel (`role`) | Arquivo | Tamanho (`size_bytes`) | SHA-256 |
| :--- | :--- | ---: | :--- |
| `det` | `ch_PP-OCRv4_det_infer.onnx` | `4745517` | `d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9` |
| `cls` | `ch_ppocr_mobile_v2.0_cls_infer.onnx` | `585532` | `e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c` |
| `rec` | `ch_PP-OCRv4_rec_infer.onnx` | `10857958` | `48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b` |
| `doc_ori` | `PP-LCNet_x1_0_doc_ori.onnx` | `6788069` | `af9a0a4f317ff0709ce752067807f819cb15d883f8ecad89f28df1c6ee2d9c92` |

## 5. Matriz de Decisão: Por que Cada Ferramenta (e o que Foi Descartado)

| Componente | Escolha Adotada | Justificativa Técnica e Científica | Alternativa Descartada e Motivo |
| :--- | :--- | :--- | :--- |
| **Frontend** | React + Vite (`Node v24.15.0`) + CSS Puro + `@fontsource/*` self-host | Domínio prévio do desenvolvedor; leve; hospedagem gratuita; UX reativa e LGPD-safe sem CDNs externos. | Flet com *drag-and-drop* (Ferreira, 2025): inviável para tabelas densas de $33+$ linhas; Tailwind/Google Fonts descartados por peso/privacidade. |
| **Backend & Deploy** | Python `3.12.3` + FastAPI + `httpx` + JSON/JSONL (`D3`) + `BackgroundTasks` (`D4`) + Docker `29.9.3` | Ecossistema nativo de IA/Dados; Swagger automático; cliente HTTP único (`httpx`); persistência simples sem banco no MVP 1; container leve ($< 512\text{ MB}$ RAM). | Container com PyTorch/PaddlePaddle completo: estoura limite de memória de servidores gratuitos. |
| **Segmentação de Grade** | `OpenCV (headless)` + `PP-LCNet_x1_0_doc_ori.onnx` + Âncora do Perfil (`D2 / Log #34`) | Resolve fotos invertidas ($0^\circ/90^\circ/180^\circ/270^\circ$), múltiplas tabelas, tabelas fundidas, deskew projetivo via OLS e células vazias determinísticamente dentro de $< 300\text{ MB}$ RAM (Santana, 2025). | `PP-StructureV3` (exige `paddlepaddle`, violando o limite de $512\text{ MB}$ RAM); detecção apenas de borda externa; *Faster R-CNN* ($48\%$ IoU); dilatação OpenCV sobre traços (Carvalho et al., 2026). |
| **OCR Local** | `rapidocr-onnxruntime==1.4.4` (`det`, `cls` e `rec` via `ONNX Runtime`, sem `paddlepaddle` — D1 / Log #32) | Alta precisão em CPU com pré/pós-processamento integrado, baixíssima RAM ($< 512\text{ MB}$), zero dependência do `paddlepaddle`, custo zero por requisição e conformidade total com a LGPD (dados locais). | Framework `paddlepaddle` completo (estoura RAM em tier gratuito); *EasyOCR* ($89{,}76\%$ CER) e *TrOCR* ($105{,}55\%$ WER por viés em inglês — Carvalho et al., 2026). |
| **Leitura de Riscos** | `@cf/google/gemma-4-26b-a4b-it` (Cloudflare Workers AI) | Entende notação gráfica não-alfanumérica (quadrados de $1$ a $5$ lados, `□ \|` $= 5$ e subgrupos horizontais) via *few-shot*; $10.000\text{ Neurons/dia}$ grátis ($300\text{ RPM}$); *Zero Data Retention* (LGPD). | CNN treinada do zero (exige milhares de amostras); Qwen 3.8 (alto gasto de tokens de raciocínio); modelos pagos. |
| **Validação Semântica** | Regex + Jaro-Winkler (`RapidFuzz`) + `rule_engine.py` (AST *whitelist*) + TF-IDF (P3) | Milissegundos de latência, $100\%$ auditável, generalizável por JSON, sem `eval()`/`exec()` e sem alterar dados silenciosamente. | Correção lexical automática por dicionário (Carvalho et al., 2026): gera erros semânticos silenciosos. |
| **Decisão & Confiança** | `typesafe/jev-1.14` via OpenRouter (`/api/alpha/decisions`, D6 por linha) | Saída estritamente tipada ($0\%$ erro de formato) e probabilidades calibradas (*RLCD*) com custo residual (zero chamadas quando não há alerta/baixa confiança). | LLM generativa pura (ex.: ChatGPT avulso): superconfiante mesmo errando e propensa a deslocar colunas vazias. |
| **Exportação CSV** | Python Determinístico (`csv` stdlib, UTF-8 com BOM, `;`, vírgula decimal — D7) | Preserva fielmente a organização da ficha física (`layout_papel` / `tabular_tidy`) sem alucinações, abrindo direto no Excel pt-BR. | LLM gerando CSV diretamente (risco de alucinação) ou `pandas` (peso desnecessário). |