# Guia de Uso no Navegador — `tcc-idp-neurosimbolico`

Este guia explica passo a passo como usar a aplicação pelo navegador, como configurar e criar novos **perfis de documento** pela interface e o que esperar ao testar o sistema **antes da integração fim-a-fim do pipeline no orquestrador**.

> **Precisa ligar os servidores primeiro?** Veja o passo a passo (sem Docker e com Docker Compose) em [`README.md`](../README.md#como-ligar-os-dois-servidores).
> Resumo rápido (dois terminais na raiz do repositório):
> - **Backend (`:8000`):** `APP_ENV=development MOCK_EXTERNAL_APIS=true DATA_DIR=./backend/data MODELS_DIR=./backend/models .venv/bin/uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000`
> - **Frontend (`:5173`):** `cd frontend && VITE_API_PROXY_TARGET=http://127.0.0.1:8000 npm run dev`
> - **Acesso no navegador:** `http://localhost:5173`

---

## 1. O que você consegue testar hoje (antes da integração completa)

Os módulos científicos do pipeline (`vision_grid.py`, `extractors.py`, `symbolic_filter.py` e `jev_decider.py`) já estão implementados e testados individualmente, mas o orquestrador assíncrono (`backend/app/services/orchestrator.py`) ainda executa o **modo *stub* guiado pelo perfil** (`build_stub_document_response`).

Na prática, isso permite testar **toda a experiência do usuário no navegador sem gastar créditos de API**:

| Parte do fluxo | Status no navegador hoje | Como se comporta |
|---|---|---|
| Upload, validação de MIME/tamanho e rotação manual | **Real (ponta a ponta)** | Salva `input.jpg` em `backend/data/jobs/{job_id}/` e aplica `VisionGridProcessor.normalize_image()` quando há rotação forçada, formato != JPEG ou lado > 2500 px |
| Criação, validação e listagem de perfis (`/perfis`) | **Real (ponta a ponta)** | Valida JSON Schema + regras AST (`INV-06`) + `auto_correct: false` (`INV-02`) no backend e grava em `backend/profiles/{profile_id}.json` |
| Estágios de processamento (`vision → extraction → symbolic → decision`) | **Simulado (*stub*) guiado pelo perfil** | Gera blocos, linhas, colunas, metadados periféricos e alertas dinamicamente a partir do **perfil selecionado** + fixtures de `backend/tests/fixtures/` |
| Visualização da foto + recortes ampliados (`/crop`) | **Real sobre sua foto** | A foto exibida e os recortes `/crop` vêm da imagem que você enviou (usando as `bbox` geradas pelo *stub*) |
| Revisão humana (`PATCH`), preservação de `raw_value` e rollback | **Real (ponta a ponta)** | Persiste cada correção em `corrections.jsonl` (*append-only*) sem alterar `raw_value` (`INV-01`) |
| Aprovação (`POST /approve`) e métricas de tempo | **Real (ponta a ponta)** | Trava o job como `approved` e registra tempo/interações em `review_metrics.jsonl` |
| Exportação CSV (`layout_papel` e `tabular_tidy`) | **Real (ponta a ponta)** | Gera CSV determinístico (UTF-8 com BOM, `;`, vírgula decimal) usando `human_value ?? parsed_value ?? ""` |

---

## 2. Fluxo 1 — Processar uma ficha (`/`)

1. Abra `http://localhost:5173` no navegador (menu **Processar**).
2. **Selecione o perfil de ficha** (por padrão, `zootecnia_controle_semanal_v1` — ou qualquer perfil novo criado por você em `/perfis`).
3. **Envie uma imagem** (JPEG, PNG ou WEBP, até `15 MB`). Como o orquestrador ainda está em modo *stub*, você pode testar tanto com uma foto real de ficha quanto com qualquer imagem JPEG/PNG de exemplo.
4. *(Opcional)* Use os controles de **rotação** (`0°`, `90°`, `180°`, `270°`) para testar a normalização da orientação aplicada pelo backend.
5. Clique em **Processar ficha**:
   - O frontend envia `POST /api/documents` (retorna `202 Accepted` + `job_id`) e redireciona para `/documentos/{job_id}`.
   - A tela consulta o status automaticamente (*polling* a cada `1,5 s`) passando pelos estágios `vision → extraction → symbolic → decision → done` até abrir a interface de revisão.

---

## 3. Fluxo 2 — Revisar e exportar CSV (`/documentos/:jobId`)

A tela de revisão (*Human-in-the-Loop*) reúne três painéis sincronizados: **Tabela de auditoria**, **Visualizador da ficha** e **Inspetor de célula**.

### 3.1 Navegar e corrigir células

- **Filtro de exibição:** comece em **Pendentes** (foca nas células sinalizadas com `needs_review = true`) ou alterne para **Todas** para inspecionar a ficha inteira.
- **Estados das células:** sempre exibidos com **ícone + cor + texto acessível** (nunca apenas cor).
- **Inspetor de célula (à direita):**
  - Mostra o **recorte ampliado** da região da foto (`/api/documents/{job_id}/cells/{cell_id}/crop`).
  - Exibe separadamente o valor **Lido** (`raw_value`, imutável — `INV-01`) e o campo **Corrigido por você** (`human_value`).
  - Exibe alertas simbólicos/Jev associados à célula (sempre apenas sinalização; o sistema nunca altera valores sozinho — `INV-02`).
- **Salvamento otimista (`PATCH`):** ao confirmar ou editar uma célula, a tabela atualiza imediatamente e envia `PATCH /api/documents/{job_id}/cells/{cell_id}`. Se ocorrer erro de rede ou de API, o estado anterior é restaurado automaticamente (*rollback*) com aviso na tela.

### 3.2 Atalhos de teclado (revisão rápida)

Quando o foco não estiver dentro de um campo de texto editável:

| Tecla | Ação |
|---|---|
| `j` ou `Tab` | Avança para a próxima célula da fila de revisão |
| `k` ou `Shift + Tab` | Volta para a célula anterior |
| `Enter` | Confirma o valor atual da célula selecionada |
| `e` | Abre o campo de edição no Inspetor de célula |
| Qualquer caractere (ex.: `0`–`9`, letras) | Abre a edição no Inspetor já iniciando com o caractere digitado |
| `Esc` | Cancela a edição aberta e devolve o foco para a tabela |

### 3.3 Aprovar e baixar o CSV

1. Na barra inferior/superior de exportação (**ExportBar**), escolha o modo desejado:
   - **`layout_papel`**: preserva o formato visual de blocos/linhas semelhante à ficha de papel.
   - **`tabular_tidy`**: uma linha por observação com metadados de bloco repetidos em colunas (ideal para análise em R, Python/pandas ou planilhas).
2. Clique para **Aprovar e baixar CSV** (ou apenas baixar caso o documento já esteja aprovado):
   - O botão envia `POST /api/documents/{job_id}/approve` com as métricas de tempo de revisão, muda o status do job para `approved` (bloqueando novas edições) e dispara o download de `GET /api/documents/{job_id}/export?mode=...`.
   - O arquivo `.csv` sai em **UTF-8 com BOM**, separador `;` e vírgula decimal `,` (abre direto com acentos corretos no Excel pt-BR).

---

## 4. Fluxo 3 — Configurar e criar perfis (`/perfis`)

O sistema é **orientado a perfil (`INV-04`)**: toda a estrutura de colunas, tipos de dado, extratores e regras de validação fica em arquivos JSON em `backend/profiles/`.

> **Regra importante de imutabilidade (`INV-09`):** perfis já salvos não podem ser sobrescritos (`409 Conflict`), para preservar o hash SHA-256 de auditoria de documentos já processados. Para evoluir um perfil existente, crie uma **nova versão** (por exemplo, `zootecnia_controle_semanal_v2`).

### 4.1 Como abrir o editor em `/perfis`

Acesse `http://localhost:5173/perfis` (menu **Perfis**). Você tem três caminhos:

1. **Duplicar para editar *(recomendado para começar)*:** selecione um perfil existente na lista (ex.: `zootecnia_controle_semanal_v1`) e clique em **Duplicar para editar**. O editor abre preenchido e já sugere automaticamente o próximo número de versão no `profile_id` (ex.: `_v2`).
2. **Novo perfil:** abre o formulário guiado em branco para modelar um documento totalmente novo.
3. **Importar JSON:** carrega um arquivo `.json` do seu computador diretamente para o editor (também é possível clicar em **Exportar JSON** em qualquer perfil salvo para usá-lo como modelo offline).

### 4.2 O que configurar no Editor Visual

O editor oferece duas abas sincronizadas — **Formulário guiado** e **JSON**:

- **Identificação e limiares:**
  - `profile_id`: obrigatório no formato `^[a-z0-9_]+_v\d+$` (letras minúsculas, números, `_` e sufixo `_v<número>`, ex.: `controle_estufa_v1`).
  - `domain`, `document_title`, `confidence_threshold` (ex.: `0.85`) e `export_mode` (`layout_papel` ou `tabular_tidy`).
- **Layout (`layout`):**
  - `multi_block` (`true` se a folha tiver várias tabelas/blocos repetidos), `row_mode` (`fixed` ou `dynamic`), `expected_rows_per_block`, `block_anchor_header`, `footer_anchors` e `peripheral_metadata` (campos fora da grade, como data ou grupo).
- **Colunas (`columns[]`):**
  - Para cada coluna da ficha: `name` (identificador estável), `header_aliases` (variações do texto no cabeçalho), `data_type` (`integer`, `decimal`, `text`, `date`, `tally_square_sum`), `extractor` (`ppocr_onnx` para dígitos/texto local ou `vlm_tally` para marcas de contagem), `regex`, `range` (`min`/`max`), `required` e `empty_default`.
- **Regras simbólicas (`validation_rules[]`):**
  - Expressões seguras avaliadas por AST (`INV-06`, sem `eval()`), severidade (`warning` ou `error`) e mensagem ao revisor.
  - O campo `auto_correct` permanece obrigatoriamente `false` (`INV-02`): regras só sinalizam, nunca alteram valores.
- **Calibração Jev (`jev`):**
  - Habilitar/desabilitar (`enabled`), granularidade (`row`), templates de pergunta (`question_templates`) e envio opcional de recortes (`include_cell_crops`, padrão `false` por LGPD).

### 4.3 Validar, salvar e testar o novo perfil imediatamente

1. Clique em **Validar no backend** (`POST /api/profiles/validate`) para conferir o JSON Schema, regexes, faixas e expressões AST antes de gravar.
2. Clique em **Salvar perfil** (`POST /api/profiles`). O backend salva atomicamente em `backend/profiles/{profile_id}.json`.
3. Volte para **Processar (`/`)**, selecione seu novo perfil no dropdown e envie uma imagem de teste:
   - Mesmo antes da integração fim-a-fim do pipeline no `orchestrator.py`, o modo *stub* lê o seu novo perfil dinamicamente — você já verá na tela de revisão **suas colunas, seus blocos, seus metadados periféricos e o CSV exportado** com o novo esquema.

---

## 5. Onde conferir os arquivos gerados durante os testes

Com `DATA_DIR=./backend/data`, cada ficha processada cria uma pasta em `backend/data/jobs/{job_id}/`:

- `input.jpg` — foto original (ou normalizada, se rotacionada/redimensionada).
- `status.json` — estado atual do job (`queued`, `processing`, `review_pending`, `approved`, `failed`).
- `result.json` — payload completo (`blocks`, células com `raw_value`/`parsed_value`/`human_value`, `stats` e `provenance`).
- `corrections.jsonl` — histórico *append-only* de todas as correções feitas na tela de revisão.
- `review_metrics.jsonl` — métricas de tempo e interações registradas ao aprovar.

Os novos perfis criados pela interface ficam salvos em `backend/profiles/{profile_id}.json`.

---

## 6. Solução rápida de problemas no navegador

| Sintoma | Causa provável | Como resolver |
|---|---|---|
| Tela `/` diz que não conseguiu carregar perfis (`502` / `ECONNREFUSED` no terminal do Vite) | Frontend rodando fora do Docker sem `VITE_API_PROXY_TARGET` (o padrão aponta para `http://backend:8000`) | Reinicie o frontend com `VITE_API_PROXY_TARGET=http://127.0.0.1:8000 npm run dev` |
| Erro `PermissionError` ou `FileNotFoundError` ao enviar imagem no backend local | `DATA_DIR=/app/data` do `.env` aponta para pasta de container | Suba o backend com `DATA_DIR=./backend/data MODELS_DIR=./backend/models` |
| Backend recusa iniciar pedindo `OPENROUTER_API_KEY` ou `CORS_ORIGINS` | `APP_ENV=production` ou `MOCK_EXTERNAL_APIS=false` ativo no `.env` | Para testes locais offline, use `APP_ENV=development` e `MOCK_EXTERNAL_APIS=true` |
| Erro `409 Conflict` ao salvar perfil em `/perfis` | Já existe um perfil com o mesmo `profile_id` | Altere o sufixo de versão do `profile_id` (ex.: `_v1` → `_v2`) |
| Erro de CORS no console do navegador | Acessando o frontend por outra porta/IP diferente de `http://localhost:5173` | Adicione a origem exata em `CORS_ORIGINS` (separadas por `,`, sem `/` no final) e reinicie o backend |
