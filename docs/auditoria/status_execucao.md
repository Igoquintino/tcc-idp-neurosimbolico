# Status de Execução e Registro de Invariantes (`tcc-idp-neurosimbolico`)

> **Função:** concentra o estado dinâmico do projeto (achados resolvidos/abertos e histórico de toques em invariantes), mantendo o `agente.md` (`AGENTS.md`) enxuto (< 200 linhas).
> **Atualizado por:** `orquestrador` ao fechar cada sessão (protocolo 10.6 do `agente.md`).

---

## 1. Status dos achados da auditoria (atualizado em 30/11/2026)

### Resolvidos

| Achado | Resolução |
|--------|-----------|
| **M4 / T2.9** Limiares *hardcoded* em `vision_grid.py` | Todos os 10 limiares de visão (`empty_ink_threshold`, `min_cell_px`, `multi_table_min_area_ratio`, `margin_rotation_candidates`, `cell_padding_px`, `max_long_edge_px`, `row_projection_ratio_threshold`, `col_projection_ratio_threshold`, `ink_inner_margin_ratio`, `ink_min_std_dev`) lidos e validados de `profile.layout.vision` e `profile.schema.json` (`d657783`, `0172415`) |
| **T3.5** Mosaico *few-shot* das 6 notações versionado | `tally_mosaic.py` + `backend/profiles/assets/tally_few_shot_v1.png` (`|`, `L`, `⊔`, `□`, `⧄`, `□ |`) referenciado por `few_shot_mosaic_path` em `tally_rules` de `OVOS_INT` e `OVOS_QUEB` no Perfil #01 (`0172415`) |
| **T7.9** Página `/perfis` somente leitura | `ProfilesPage.jsx` em CSS puro com lista selecionável, resumo de colunas e regras (`auto_correct: false`), JSON formatado, download local via `Blob` e estados de erro/recuperação + mock de `fetch` em `routing_and_lgpd.test.jsx` (`0db3733`) |
| **C5 (parcial) / T2.1** Detecção de múltiplas tabelas separadas | `detect_tables`/`_detect_table_structures` detectam todos os contornos de grade `>= multi_table_min_area_ratio` (lido de `profile.layout.vision`), ordenam por Y com `x_lines`/`y_lines` independentes por tabela (compensação angular 1D na máscara auxiliar e mesclagem de fragmentos contíguos), numeram `table_index=1..N` / `block_index=1..M` com barreira `min_prev_block_bottom_y` e emitem alertas `source="vision"` por tabela (`6665216`; resta apenas `T2.2` para `ink_outside_grid`) |
| **A3 / T2.3** Índice de coluna desalinhado por faixas estreitas | `_build_valid_intervals` filtra faixas `< min_cell_px` antes de enumerar `r_idx`/`c_idx`; `GridRowCrops.get_cell(0)` e alertas `source="vision"` (`missing_anchor_column`, `unanchored_rows_detected`, `no_logical_blocks_detected`) implementados em `vision_grid.py` (`bf67c32`) |
| **M1 / T2.7** Padding do recorte invadindo células vizinhas | `GridCellCrop.crop_bbox` validada por `@model_validator` e `compute_inward_crop_bbox`/`crop_cell` com padding estritamente para dentro (`cell_padding_px=3`), provado por teste de pixel sentinela e overlay (`bf67c32`) |
| **T2.11 + Ressalva S5 (normalização de imagem)** Redução `<= 2500 px`, `VisionResult` e `force_rotation`/PNG/WebP → JPEG | `normalize_image`/`encode_jpeg_bytes`/`process` retornando `VisionResult` com pico de RAM `< 300 MB` (`bf67c32`), persistência de `force_rotation` em `storage.py` e normalização condicional em `orchestrator.py` preservando JPEG válido byte a byte (`4742932`) |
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
| C5 | 🟠 | Múltiplas tabelas (`T2.1`) resolvido (`6665216`); resta apenas o alerta `ink_outside_grid` para tinta manuscrita fora de qualquer grade | T2.2 |
| A2 | 🟠 | Sem auto-orientação nem deskew (foto a 180° falha) | T2.4, T2.5 |
| A4 | 🟠 | Não existe `column_map` (`col_idx` → `canonical_name`) | T2.6 |
| A5 | 🟠 | Avaliador de regras seguro inexistente | T4.1 |
| A7 | 🟠 | `requirements.txt` ainda congelado no ambiente 3.13 anterior (D5/T0.3 resolvidos: local e `.venv` já operam em 3.12.3) | T0.4, T9.1 |
| M2 | 🟡 | Histograma de projeção citado no TCC não está implementado | T2.10 |
| M3 | 🟡 | Margem vertical fixa em 90° (testar 90° e 270°) | T2.8 |
| M10/M11 | 🟡 | `requirements` com pacotes sem uso (`asarPy`, `cloudpickle`, `opentelemetry-api`, `scikit-learn`/`scipy` pesados); `pandas` citado mas desnecessário (usar `csv` da stdlib) | T0.4 |
| M12 | 🟡 | Confirmar se a Cloudflare aceita `seed` e `response_format` | T3.7 |
| — | 🔵 | `auditoria_tcc.md`: reavaliar o Log #04 (o Jev aceita `image_url`) | T5.4 |
| — | 🟡 | EXIF/GPS dos JPEG de teste não verificado; origem e consentimento a confirmar pelo autor (revisão S1) | autor |
| — | 🟡 | Fixtures do mock em `backend/tests/fixtures` (fora da imagem Docker): exigência do volume `./backend/tests:/app/tests` documentada; caminho configurável no `config.py` agendado para a F9 (decisão do autor, 26/11) | F9 |
| — | 🔵 | Ressalvas S2: na F9, produção exigirá `MOCK_EXTERNAL_APIS` explícito (ou padrão `false`) para não rodar simulado sem aviso (decisão do autor, 26/11); placeholder comparado com maiúsculas/minúsculas; `env_file=.env` relativo ao diretório de trabalho *(nota sobre fontes self-hosted resolvida na T7.1 `61b17a3`)* | F9 |
| — | 🔵 | Ressalvas do S1: dia da semana do Log #31 (25/11 = quarta); texto de `score` (critérios ordinais) e `probabilities` do `choice`; identificadores indiretos (disciplina/grupo, mão/roupa) no README das imagens; grep de segredo com padrão `cfut_[A-Za-z0-9]{20}` | próximo lote N1 |
| — | 🔵 | Ressalvas S5: parada dupla de `Tab`/foco em `.sr-only-input` e reset de rotação/`dragLeave` em `ImageUpload.jsx` (`T7.7`/F7); contraste de `--color-primary` no modo escuro/hover em `tokens.css` (F7) *(repasse de `force_rotation` e conversão PNG/WebP → JPEG na normalização de imagem resolvidos na T2.11 `4742932`)* | F7 |
| — | 🔵 | Ressalvas S6: exibir `document_alerts` e `footer_notes` em `ReviewPage.jsx` (`T7.6`/`T7.8`); listener `wheel` não-passivo opcional em `ImageViewer.jsx` (`T7.7`) *(mock de `fetch` em `routing_and_lgpd.test.jsx` resolvido na T7.9 `0db3733`)* | F7 |
---

## 2. Registro de toques em invariantes (antiga tabela 10.5)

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
| 27/11/2026 | 19:58 | T2.3 | 🛡️ INV-03, INV-04, INV-10 | `_build_valid_intervals` filtra faixas `< min_cell_px` antes de indexar `col_idx`; `segment_logical_blocks` lê `row.get_cell(0)` e emite alertas `source="vision"` (`missing_anchor_column`, `unanchored_rows_detected`, `no_logical_blocks_detected`) sem literais de domínio | `test_vision_grid.py` (15 passed); revisão S7 APROVADO; commit `bf67c32` |
| 27/11/2026 | 19:58 | T2.7 | 🛡️ INV-05 | `GridCellCrop.crop_bbox` validada por `@model_validator` e `compute_inward_crop_bbox`/`crop_cell` com padding estritamente para dentro (`cell_padding_px=3`), impedindo vazamento de pixels vizinhos/linhas da grade | `test_vision_grid.py` (pixel sentinela + overlay); revisão S7 APROVADO; commit `bf67c32` |
| 27/11/2026 | 19:58 | T2.11 | 🛡️ INV-08, INV-11, INV-12 | `normalize_image`/`encode_jpeg_bytes`/`process` reduzindo para `<= 2500 px` e retornando `VisionResult` (`< 300 MB` RAM), persistência de `force_rotation` em `storage.py` e normalização condicional em `orchestrator.py` preservando JPEG válido byte a byte | `test_vision_grid.py`, `test_storage.py`, `test_api.py` (143 passed); revisão S7 APROVADO; commits `bf67c32`, `4742932` |
| 30/11/2026 | 11:40 | Engenharia de contexto | 🛡️ INV-12 | Criados `MEMORY.md` e `docs/auditoria/status_execucao.md`, enxugando `agente.md` (< 200 linhas) e conectando o loop de memória nos subagentes sem mover nem renomear arquivos congelados | `git status` + revisão S7 APROVADO; commit `be72e6e` |
| 30/11/2026 | 12:32 | T2.1 | 🛡️ INV-03, INV-04, INV-05, INV-08, INV-10, INV-12 | `detect_tables` com `multi_table_min_area_ratio` de `profile.layout.vision`, ordenação por Y, `x_lines` independentes por tabela com compensação angular na máscara auxiliar, barreira `min_prev_block_bottom_y` entre tabelas, alertas `source="vision"` por tabela e liberação explícita de buffers (`< 300 MB` RAM) | `test_vision_grid.py` (21 passed, 147 total, incluindo 3 tabelas em `Outra_ficha_de_controle_semanal.jpeg` e 1 tabela em `Ficha_de_controle_semanal_2.jpeg`); revisão S8 APROVADO; commit `6665216` |
| 30/11/2026 | 13:58 | T2.9 | 🛡️ INV-04, INV-05, INV-08 | Todos os 10 limiares de `vision_grid.py` lidos e validados de `profile.layout.vision` e `profile.schema.json`, sem literais *hardcoded* nos métodos de visão | `test_vision_grid.py` (22 passed), `test_profile_loader.py` (34 passed, 150 total); revisão S9 APROVADO; commits `d657783`, `0172415` |
| 30/11/2026 | 14:01 | T3.5 | 🛡️ INV-04 | Gerador determinístico `tally_mosaic.py` e asset `backend/profiles/assets/tally_few_shot_v1.png` com as 6 notações (`|`, `L`, `⊔`, `□`, `⧄`, `□ |`) referenciado por `few_shot_mosaic_path` em `tally_rules` no Perfil #01 | `test_profile_loader.py` (34 passed); revisão S9 APROVADO; commit `0172415` |
| 30/11/2026 | 13:58 | T7.9 | 🛡️ INV-05, INV-12 | `ProfilesPage.jsx` preenchida no local em CSS puro com lista selecionável, resumo de colunas e regras (`auto_correct: false`), JSON formatado e download via `Blob`, sem URLs externas | `profiles_page.test.jsx` (6 passed, 23 total) + `vite build` + inspeção A11y via Playwright MCP; revisão S9 APROVADO; commit `0db3733` |
