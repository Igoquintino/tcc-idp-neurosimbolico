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
    B -->|"POST /processar (Imagem + profile_id)"| C["🚀 Backend FastAPI (Python 3.12.3)<br/>main.py + schemas.py"]

    %% Etapa 2: Visão
    C --> D["👁️ Camada de Visão e Grade<br/>vision_grid.py (OpenCV + PP-StructureV3 3.7.0)"]
    D --> D0["0. Auto-Orientação (0°, 90°, 180°, 270°)<br/>+ Correção de perspectiva (SEM dilatação)"]
    D0 --> D1["1. Fatiamento Atômico Global por Linhas<br/>(Matriz única de interseções H/V)"]
    D1 --> D2["2. Quebra Lógica por Âncora 'GAIOLA'<br/>+ Varredura de Margens (Datas verticais / Rasuras)"]
    D2 --> D3["3. Histograma de Projeção Vertical (Otsu)<br/>Filtro Determinístico de Célula Vazia"]

    %% Decisão de Célula Vazia
    D3 -->|"Célula Vazia"| E0["⚡ Preenchimento Determinístico<br/>empty_default = 0 (Custo Zero)"]
    D3 -->|"Célula Preenchida (Recorte Anônimo)"| R{"🔀 Roteador por Tipo<br/>extractors.py"}

    %% Etapa 3: Roteamento de Extração
    R -->|"extractor: ppocr_onnx<br/>(Dígitos / Cabeçalhos)"| E1["💻 RapidOCR (rapidocr-onnxruntime)<br/>det + cls + rec em ONNX Local (CPU / LGPD-Safe)"]
    R -->|"extractor: vlm_tally<br/>(Riscos e Quadrados)"| E2["☁️ Cloudflare Workers AI (via httpx)<br/>@cf/google/gemma-4-26b-a4b-it (temp=0, seed fixo)<br/>Batch Multi-Imagem + Zero Data Retention"]

    %% Convergência para Camada Simbólica
    E0 --> F
    E1 --> F
    E2 --> F

    %% Etapa 4: Camada Simbólica
    F["🧮 Camada Simbólica Clássica<br/>symbolic_filter.py"]
    F --> F1["Jaro-Winkler: Alinhamento de cabeçalhos/sinônimos"]
    F1 --> F2["Regex (DFA): Validação sintática (Datas, Inteiros, Unidades)"]
    F2 --> F3["Regras de Produção JSON: Checagem de domínio<br/>(auto_correct = false | warning vs. error)"]

    %% Etapa 5: Decisão Calibrada
    F3 --> G["🧠 Camada de Decisão Calibrada<br/>jev_decider.py (via httpx)"]
    G --> G0["POST https://openrouter.ai/api/alpha/decisions<br/>model: typesafe/jev-1.14 (state + questions)"]
    G0 --> G1["Saída Tipada (0% erro de esquema)<br/>+ Probabilidades Calibradas por Célula"]

    %% Roteamento de Confiança
    G1 --> H{"Confiança >= 0.85<br/>e sem Alertas?"}
    H -->|"Sim"| I1["✅ Célula Validada<br/>(needs_review = false)"]
    H -->|"Não"| I2["⚠️ Célula Sinalizada<br/>(needs_review = true + Motivo)"]

    %% Etapa 6: Human-in-the-Loop
    I1 --> J["🖥️ Interface Human-in-the-Loop<br/>AuditTable.jsx (React)"]
    I2 --> J
    J -->|"Conferência Seletiva apenas nas sinalizadas"| K{"Usuário Aprovou?"}
    K -->|"Edição Manual"| K1["💾 Log de Correção Humana<br/>(Ciclo Virtuoso / Dataset Validado)"]
    K1 --> L
    K -->|"Aprovado"| L

    %% Etapa 7 e 8: Saída e Métricas
    L["📊 Exportação Determinística<br/>csv_exporter.py (Python Puro)<br/>Modos: layout_papel (padrão) ou tabular_tidy"] --> M["📁 Saída Final: arquivo.csv<br/>(Pronto para Excel)"]
    K1 -.->|"Comparação vs. Ground Truth"| N["📈 Avaliação Científica (CSBC 2027)<br/>evaluate_metrics.py (CER, TEC, F1, Tempo)"]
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

### Etapa 1 — Ingestão e Orquestração (`frontend/` + `backend/app/main.py` + `schemas.py`)

* **Entrada:** O pesquisador escolhe o perfil no `ProfileSelector.jsx` (dropdown) e envia a foto no `ImageUpload.jsx`.
* **API (`main.py`):** Recebe a imagem e o `profile_id`, carrega o JSON correspondente e aciona o pipeline sequencial.
* **Tipagem (`schemas.py`):** Define os modelos Pydantic (`CellResult`, `RowResult`, `BlockResult`, `DocumentResponse`) contendo obrigatoriamente: `raw_value`, `parsed_value`, `confidence`, `needs_review`, `alerts[]` e `crop_coordinates`.

### Etapa 2 — Visão Computacional e Segmentação Multi-Layout (`backend/app/pipeline/vision_grid.py`)

* **Ferramentas:** `opencv-python-headless` + `PP-StructureV3` / detector de orientação PaddleOCR `3.7.0`.
* **Ações executadas (projetadas para lidar com tabelas separadas, fundidas ou invertidas):**
  0. **Auto-Orientação ($0^\circ$, $90^\circ$, $180^\circ$, $270^\circ$) e *Deskew*:** Corrige fotos capturadas de cabeça para baixo (como `IMG_20261123_110341747.jpg`) ou inclinadas na prancheta. **Regra crítica:** Proibido aplicar dilatação morfológica sobre os dígitos/traços (comprovado por Carvalho et al., 2026 que piora o erro ao fundir traços cursivos).
  1. **Fatiamento Atômico Global por Linhas Horizontais e Verticais:** Em vez de procurar caixas externas de tabela (que falham quando sub-tabelas estão soldadas na mesma grade, como em `IMG_20261123_110117568_HDR.jpg`), o OpenCV mapeia todas as interseções de linhas horizontais e verticais da folha como uma matriz única sequencial `(linha_i, coluna_j)`.
  2. **Quebra Lógica por Âncora Semântica (`block_anchor_header`):** O motor lê a Coluna $0$ de cada linha fatiada usando OCR local via `rapidocr-onnxruntime` (`det`, `cls` e `rec` em ONNX, sem `paddlepaddle`) + `Jaro-Winkler`. Toda vez que identifica a âncora `"GAIOLA"`, encerra o sub-bloco anterior e inicia um novo sub-bloco lógico — funcionando tanto para $1$ tabela longa de $25$ linhas quanto para $4$ sub-tabelas coladas de $9$ linhas.
  3. **Extração de Zonas Periféricas e Margens (*Padding*):** Para cada sub-bloco aberto, varre a região imediatamente acima (capturando `Data:` e `Ração Fornecida:`) e a faixa da margem esquerda alinhada às coordenadas $Y$ do bloco, rotacionando-a em $90^\circ$ para ler datas escritas na vertical (`15/11/26`, `16/11/26`, `17/11/26`). Em perfis com rasuras, verifica a margem direita adjacente quando a densidade de pixels escuros indicar borrão.
  4. **Detecção de Célula Vazia e Limpeza de Bordas:** Aplica binarização de Otsu e o **Histograma de Projeção Vertical** (Santana, 2025):

     $$P_i = \frac{1}{H}\sum_{j=1}^{H} I_{i,j}$$

     Se a densidade de tinta interna estiver abaixo do limiar, a célula é marcada como vazia e preenchida instantaneamente com `empty_default: 0`, eliminando custo de API e impedindo deslocamento de colunas.

### Etapa 3 — Extração Visual Roteada (`backend/app/pipeline/extractors.py`)

* **Rota A (`ppocr_onnx` — Local):** Usa **`rapidocr-onnxruntime`** (estágios `det`, `cls` e `rec` executados exclusivamente sobre **`ONNX Runtime`** na CPU, sem dependência do `paddlepaddle`, conforme decisão **D1 / Log #32**) para ler dígitos manuscritos (`GAIOLA`, `N_AVES`, `AVES_MORTAS`) e textos de cabeçalho/data, com pesos ONNX verificados por SHA-256.
* **Rota B (`vlm_tally` — Seletiva em Nuvem via `httpx`):**
  * **Provedor e Modelo:** **Cloudflare Workers AI** (`https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/chat/completions`), modelo fixo **`@cf/google/gemma-4-26b-a4b-it`**.
  * **Parâmetros de Execução:** `temperature: 0`, `seed` fixo, envio em lote (*batching* multi-imagem por sub-tabela) acompanhado de imagem-mosaico *few-shot* da notação de campo:
    * $1$ traço (`|`) $= 1$, $2$ lados (`L`/`Γ`) $= 2$, $3$ lados (`⊔`/`Π`) $= 3$, quadrado fechado (`□`) $= 4$, quadrado com diagonal (`⧄` / `⧅`) $= 5$.
    * Varredura da esquerda para a direita somando todos os subgrupos horizontais ($\sum \text{grupos}$, ex.: `L` + `|` $= 3$) e retornando também a contagem de subgrupos detectados.
  * **Garantia Ética / LGPD:** Opera sob a política padrão *Zero Data Retention* da Cloudflare (sem armazenamento de imagens nem uso para treinamento) e recebe apenas recortes anônimos de células de contagem.

### Etapa 4 — Camada Simbólica Determinística (`backend/app/pipeline/symbolic_filter.py`)

* **Algoritmos Clássicos Aplicados:**
  1. **Jaro-Winkler / Levenshtein:** Faz casamento aproximado entre os cabeçalhos lidos na imagem e a lista de `aliases` do Perfil JSON (ex.: `OV INT` $\rightarrow$ `OVOS_INT`), corrigindo ruídos de leitura de cabeçalho em $< 1\text{ ms}$.
  2. **Expressões Regulares (Autômatos Finitos):** Valida sintaxe estrita de datas (`^\d{2}/\d{2}/\d{2,4}$`), inteiros e (em perfis futuros) separação de unidades como `g` e `Kg`.
  3. **Motor de Regras de Produção (*Forward Chaining*):** Avalia as `validation_rules` do JSON sem alterar o valor original (`"auto_correct": false`):
     * `SE (OVOS_INT + OVOS_QUEB) > N_AVES` $\rightarrow$ anexa `warning` (*possível acúmulo de turnos/dias*).
     * `SE OVOS_INT_subgroups >= 3` $\rightarrow$ anexa `warning` (*possível acúmulo de dia anterior não contado*).
  4. **TF-IDF + Similaridade de Cosseno (Extensão):** Preparado para agrupar semanticamente observações curtas (`OBS:`) e formulários qualitativos futuros sem custo de LLM.

### Etapa 5 — Decisão Estruturada e Calibração (`backend/app/pipeline/jev_decider.py`)

* **Provedor e Endpoint Validado:** **OpenRouter Decisions API** (`POST https://openrouter.ai/api/alpha/decisions`) via `httpx` (`OPENROUTER_API_KEY`).
* **Modelo Fixo:** **`typesafe/jev-1.14`**.
* **Contrato de Payload (`state` + `questions`):**
  * Envia o contexto estruturado no campo `"state"` (valor extraído, coluna, regras simbólicas acionadas e metadados do bloco) e define perguntas tipadas em `"questions"` (com `"type"`, `"instructions"` e `"criteria"`).
  * Recebe saída estritamente tipada ($0\%$ de erro de formato) e probabilidades calibradas (*RLCD*) por célula.
* **Regra de Acionamento Humano:** Toda célula com `confidence < 0.85` OU com qualquer alerta (`warning`/`error`) da Etapa 4 recebe `needs_review = true`.

### Etapa 6 — Conferência *Human-in-the-Loop* (`frontend/src/components/AuditTable.jsx`)

* **Interface:** Exibe a imagem original lado a lado com a tabela extraída estruturada por blocos e datas.
* **Diferencial de Usabilidade:** O mestrando não precisa conferir todas as linhas nem arrastar blocos manualmente (superando o *drag-and-drop* de Ferreira, 2025). O sistema destaca em **amarelo/vermelho apenas as células com `needs_review = true`**, exibindo o recorte ampliado da célula e o motivo do alerta.
* **Ciclo Virtuoso (Santana, 2025):** Cada edição manual feita pelo pesquisador é registrada em log para compor o conjunto de dados validado (*Ground Truth*) usado na avaliação científica do artigo.

### Etapa 7 — Exportação Determinística (`backend/app/pipeline/csv_exporter.py`)

* **Ferramenta:** Python puro (`csv` / `pandas`).
* **Modos de Saída Configuráveis (sem IA):**
  * **`layout_papel` (Padrão do MVP 1):** Espelha a organização visual da ficha física — exibe uma linha de cabeçalho de metadados por sub-tabela (`Data: 14/11/26 | Grupo: 2`), seguida das colunas `Gaiola, N_Aves, Ovos_Int, Ovos_Queb, Aves_Mortas` e das respectivas linhas daquele dia.
  * **`tabular_tidy` (Opcional para séries temporais):** Repete `Grupo` e `Data` como colunas em todas as linhas (`Grupo, Data, Gaiola, N_Aves, Ovos_Int, Ovos_Queb, Aves_Mortas`) caso o pesquisador deseje empilhar múltiplas folhas em uma única base para tabelas dinâmicas e fórmulas `MÉDIASE`/`SOMASE` no Excel.

### Etapa 8 — Avaliação Científica (`backend/tests/evaluate_metrics.py`)

* **Métricas oficiais para o artigo no CSBC 2027:**
  * **CER (*Character Error Rate*):** Calculado via biblioteca `jiwer` (referência: Carvalho et al., 2026).
  * **TEC (Taxa de Extração Correta), Precisão, Revocação e F1-Score por coluna:** Referência: Ferreira (2025).
  * **Eficiência Operacional:** Tempo médio total (upload + processamento + revisão seletiva) comparado ao *baseline* real do mestrando (digitação manual + transcrição avulsa via ChatGPT).

## 4. Matriz Oficial de Versionamento (Reprodutibilidade TCC / CSBC 2027)

| Camada / Componente | Ferramenta / Modelo | Versão / Identificador Fixo | Status |
| :--- | :--- | :--- | :--- |
| **Runtime Backend** | Python (local e imagem `python:3.12.3-slim`) | `3.12.3` | Fixado |
| **Runtime Frontend** | Node.js | `v24.15.0` | Fixado |
| **Conteinerização** | Docker Engine | `29.9.3 (build 5457199)` | Fixado |
| **OCR Local** | `rapidocr-onnxruntime` (`det`, `cls` e `rec` em ONNX, sem `paddlepaddle` — D1 / Log #32) | *[Versão a fixar na T0.4 + SHA-256 dos pesos ONNX na T3.1]* | Decisão fechada (D1) |
| **Estrutura / Orientação** | `OpenCV` + `PP-StructureV3` *(em revisão — decisão D2 pendente)* | `3.7.0` *(provisório — ver D2)* | Pendente (D2) |
| **Extrator Visual de Riscos (VLM)** | Cloudflare Workers AI (`@cf/google/gemma-4-26b-a4b-it`) | `@cf/google/gemma-4-26b-a4b-it` | Fixado |
| **Motor de Decisão (System One)** | OpenRouter Decisions API (`/api/alpha/decisions`) | `typesafe/jev-1.14` | Fixado |
| **Bibliotecas Backend Python** | `fastapi`, `uvicorn`, `pydantic`, `httpx`, `opencv-python-headless`, `onnxruntime`, `rapidocr-onnxruntime`, `scikit-learn`, `jiwer` | *[A congelar via `pip freeze` em Python `3.12.3` (`T0.4`/`T9.1`)]* | Em consolidação |
| **Bibliotecas Frontend JS** | `react`, `vite` | *[A congelar via `package.json` na instalação]* | Pronto p/ código |

## 5. Matriz de Decisão: Por que Cada Ferramenta (e o que Foi Descartado)

| Componente | Escolha Adotada | Justificativa Técnica e Científica | Alternativa Descartada e Motivo |
| :--- | :--- | :--- | :--- |
| **Frontend** | React + Vite (`Node v24.15.0`) + CSS Puro | Domínio prévio do desenvolvedor; leve; hospedagem gratuita; UX reativa para destaque de células. | Flet com *drag-and-drop* (Ferreira, 2025): inviável para tabelas densas de $33+$ linhas. |
| **Backend & Deploy** | Python `3.12.3` + FastAPI + `httpx` + Docker `29.9.3` | Ecossistema nativo de IA/Dados; Swagger automático; cliente HTTP único (`httpx`) para Cloudflare e OpenRouter; container leve ($< 512\text{ MB}$ RAM). | Container com PyTorch/PaddlePaddle completo: estoura limite de memória de servidores gratuitos. |
| **Segmentação de Grade** | OpenCV (`headless`) + `PP-StructureV3` + Âncora `"GAIOLA"` | Resolve fotos invertidas ($180^\circ$), tabelas separadas, tabelas fundidas e células vazias determinísticamente (Santana, 2025). | Detecção de borda externa de tabela (falha em sub-tabelas fundidas); *Faster R-CNN* ($48\%$ IoU); dilatação OpenCV (funde traços cursivos — Carvalho et al., 2026). |
| **OCR Local** | `rapidocr-onnxruntime` (`det`, `cls` e `rec` via `ONNX Runtime`, sem `paddlepaddle` — D1 / Log #32) | Alta precisão em CPU com pré/pós-processamento integrado, baixíssima RAM ($< 512\text{ MB}$), zero dependência do `paddlepaddle`, custo zero por requisição e conformidade total com a LGPD (dados locais). | Framework `paddlepaddle` completo (estoura RAM em tier gratuito); *EasyOCR* ($89{,}76\%$ CER) e *TrOCR* ($105{,}55\%$ WER por viés em inglês — Carvalho et al., 2026). |
| **Leitura de Riscos** | `@cf/google/gemma-4-26b-a4b-it` (Cloudflare Workers AI) | Entende notação gráfica não-alfanumérica (quadrados de $1$ a $5$ lados e subgrupos horizontais) via *few-shot*; $10.000\text{ Neurons/dia}$ grátis ($300\text{ RPM}$); *Zero Data Retention* (LGPD). | CNN treinada do zero (exige milhares de amostras); Qwen 3.8 (alto gasto de tokens de raciocínio); modelos pagos. |
| **Validação Semântica** | Regex + Jaro-Winkler + Regras JSON + TF-IDF | Milissegundos de latência, $100\%$ auditável, generalizável por JSON, sem alterar dados silenciosamente. | Correção lexical automática por dicionário (Carvalho et al., 2026): gera erros semânticos silenciosos. |
| **Decisão & Confiança** | `typesafe/jev-1.14` via OpenRouter (`/api/alpha/decisions`) | Saída estritamente tipada ($0\%$ erro de formato) e probabilidades calibradas (*RLCD*) com custo residual e endpoint já validado. | LLM generativa pura (ex.: ChatGPT avulso): superconfiante mesmo errando e propensa a deslocar colunas vazias. |
| **Exportação CSV** | Python Determinístico (`layout_papel` / `tabular_tidy`) | Preserva fielmente a organização da ficha física sem alucinações, oferecendo opção analítica para séries temporais no Excel. | LLM gerando CSV diretamente: risco de alucinação e latência desnecessária. |