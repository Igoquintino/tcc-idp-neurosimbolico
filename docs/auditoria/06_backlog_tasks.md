# 06 — Backlog de Tasks (Plano de Implementação)

> Estruturado com a skill *superpowers / writing-plans*: tasks pequenas e verificáveis, cada uma com **critério de aceite objetivo** e **teste** (TDD sempre que possível). Prioridade: **P0** bloqueia tudo · **P1** caminho crítico do MVP 1 · **P2** necessário para o artigo · **P3** extensão.
> Estimativa em dias ideais (d) de um desenvolvedor. **Total MVP 1 (P0 + P1): ~28 d · com P2: ~40 d.**

---

## 0. Decisões da auditoria (registrar como Log #31+)

| ID | Pergunta | Status | Decisão / Recomendação | Bloqueia |
|----|----------|--------|------------------------|----------|
| **D1** | Runtime de OCR local | ✅ Fechada (Log #32) | **Decidido (27/11/2026):** adoção do **`rapidocr-onnxruntime`** como motor de OCR local (`det`, `cls` e `rec` em ONNX, sem dependência do `paddlepaddle`). *(Opções anteriores: rapidocr-onnxruntime · pesos PP-OCRv6 em ONNX com pré/pós-processamento próprio · PaddleOCR completo.)* | ~~F0/F3~~ (desbloqueadas) |
| **D2** | PP-StructureV3 | ✅ Fechada (Log #34) | **Decidido (01/12/2026):** removido `PP-StructureV3`; adotado **OpenCV puro + classificador de orientação ONNX** (`PP-LCNet_x1_0_doc_ori.onnx` via `onnxruntime` + fallback 0/90/180/270 schema-driven). Desbloqueia `T2.4` (✅ concluída) e `T9.5`. | ~~F2 / T9.5~~ (desbloqueadas) |
| **D3** | Persistência | ✅ Fechada (Log #36) | **Decidido (02/12/2026):** arquivos JSON/JSONL em volume (`backend/data/`), sem banco de dados no MVP 1. | ~~F1~~ (desbloqueada) |
| **D4** | Sync × async | ✅ Fechada (Log #36) | **Decidido (02/12/2026):** `BackgroundTasks` + polling (sem infraestrutura extra, tolera latência da VLM). | ~~F1, F7~~ (desbloqueadas) |
| **D5** | Versão do Python | ✅ Fechada (Log #32) | **Decidido (27/11/2026):** ambiente local e `.venv` já utilizam exclusivamente **Python 3.12.3**, alinhados à imagem `python:3.12.3-slim` (`T0.3` ✅; recongelar `requirements.txt` em `T0.4`/`T9.1`). | ~~F0~~ (desbloqueada) |
| **D6** | Granularidade do Jev | ✅ Fechada (Log #36) | **Decidido (02/12/2026):** por linha, só para linhas com alerta ou baixa confiança. | ~~F5~~ (desbloqueada) |
| **D7** | Formato regional do CSV | ✅ Fechada (Log #36) | **Decidido (02/12/2026):** `;` + vírgula decimal + UTF-8 com BOM (Excel pt-BR abre direto). | ~~F6~~ (desbloqueada) |

---

## 1. Grafo de dependências entre fases

```mermaid
flowchart LR
    F0["F0 Saneamento (P0)"] --> F1["F1 Contratos + API esqueleto"]
    F1 --> F2["F2 Visão"]
    F1 --> F7["F7 Frontend"]
    F2 --> F3["F3 Extração OCR/VLM"]
    F3 --> F4["F4 Camada simbólica"]
    F4 --> F5["F5 Jev"]
    F4 --> F6["F6 CSV"]
    F5 --> F6
    F6 --> F7
    F2 --> F8["F8 Dataset + Métricas"]
    F7 --> F8
    F8 --> F9["F9 Deploy + Documentação"]
```
F7 (frontend) pode começar logo depois de F1 usando `MOCK_EXTERNAL_APIS=true` e *fixtures*, **em paralelo** com F2 a F6.

---

## F0 — Saneamento (P0, ~2 d)

| ID | Task | Arquivos | Critério de aceite |
|----|------|----------|--------------------|
| T0.1 | **Revogar e regenerar** as 3 chaves expostas; apagá-las de `organização.txt` e `teste_api.py` | painéis OpenRouter/Cloudflare, `.env` | `grep -rE "sk-or-v1-[0-9a-f]{20}\|cfut_" --exclude=.env .` sem resultados; chaves antigas retornam 401 |
| T0.2 | Remover `.gitignore` de dentro do `.gitignore`, acrescentar as novas regras (doc 05 §1) e commitar | `.gitignore` | `git ls-files .gitignore` lista o arquivo |
| T0.3 ✅ | Resolver D5 (Python 3.12.3 local) e recriar o `.venv` | `.venv` | `.venv/bin/python --version` → `Python 3.12.3` (verificado em 27/11/2026; D5 fechada no Log #32) |
| T0.4 | Separar `requirements.txt` / `requirements-dev.txt`; remover pacotes sem uso; adicionar `rapidocr-onnxruntime` (D1 fechada — Log #32: `det`, `cls` e `rec` em ONNX sem `paddlepaddle`) e recongelar em Python 3.12.3 | `backend/requirements*.txt` | `docker build` OK; `pip check` sem conflitos |
| T0.5 | Substituir `main.py` por um app FastAPI mínimo com `/api/health` | `backend/app/main.py`, `config.py` | `docker compose up backend` + `curl :8000/api/health` → 200 |
| T0.6 | Criar `package.json`, `index.html`, `vite.config.js` e um `App.jsx` mínimo | `frontend/` | `docker compose --profile full up` sobe o Vite em :5173 |
| T0.7 | Versionar 3 a 5 imagens reais **anonimizadas** em `backend/docs/image/` (as citadas no Log #23) | `backend/docs/image/` | Imagens presentes; README com a origem e o consentimento |
| T0.8 | Atualizar a árvore e os comentários de `auditoria_tcc.md` (Jev via OpenRouter); padronizar os cabeçalhos dos logs; remover `[cite: …]`; registrar o Log #31 com esta auditoria | `auditoria_tcc.md` | Revisão visual |

## F1 — Contratos e esqueleto da API (P1, ~4 d)

| ID | Task | Critério de aceite |
|----|------|--------------------|
| T1.1 | Reescrever `schemas.py` conforme o doc 03 §2 (com `Literal`s) e mover os modelos de visão para a seção interna | `pytest tests/test_schemas.py`: serialização ida e volta de um `DocumentResponse` de exemplo |
| T1.2 | `config.py` com `pydantic-settings` (todas as variáveis do doc 05 §6) | App falha rápido com mensagem clara se faltar chave e `MOCK_EXTERNAL_APIS=false` |
| T1.3 | `profile.schema.json` + `profile_loader.py` (validação, cache e hash SHA-256) | Perfil #01 válido; perfil com `auto_correct: true` é **rejeitado** |
| T1.4 | Aplicar os ajustes do Perfil #01 (doc 01 §4) | Validação T1.3 passa |
| T1.5 | `storage.py` (D3): criar job, salvar input, `result.json`, `corrections.jsonl` (append-only) | Testes unitários com `tmp_path` |
| T1.6 | Routers `health`, `profiles` e `documents` com **todas** as rotas MVP do doc 03 §1, devolvendo dados de *fixture* | `tests/test_api.py` cobre cada rota e cada código de erro |
| T1.7 | `orchestrator.py` com etapas *stub* + `BackgroundTasks` + atualização de `stage/progress` | Job passa por `queued → processing → review_pending` no teste |
| T1.8 | CORS configurável + limite de upload + validação de MIME | Upload de 20 MB → 400 `invalid_image` |
| T1.9 | Alias `POST /processar` | Teste chama o alias e recebe 202 |

## F2 — Visão computacional (P1, ~6 d)

| ID | Task | Critério de aceite |
|----|------|--------------------|
| T2.1 | **Múltiplas tabelas (C5):** detectar todos os contornos de grade acima de `multi_table_min_area_ratio`, ordenar por Y e calcular `x_lines` por tabela | `IMG_…_110102147_HDR.jpg` → 3 tabelas detectadas |
| T2.2 | Alerta `ink_outside_grid` quando houver tinta relevante fora de qualquer grade (exceto zonas periféricas) | Teste com imagem sintética |
| T2.3 | **Índice de coluna (A3):** filtrar faixas estreitas **antes** de indexar; usar `col_idx` em todo lugar | Teste sintético com borda dupla: a âncora é lida na coluna certa |
| T2.4 | **Auto-orientação (A2):** classificador ONNX (D2) com fallback de varredura 0/90/180/270 pela confiança do OCR na âncora `GAIOLA` | `IMG_…_110341747.jpg` (180°) → `rotation_applied=180` |
| T2.5 | **Deskew / perspectiva** pelos 4 cantos da grade (`getPerspectiveTransform`), **sem dilatação** em traços | Linhas da grade com inclinação residual < 0,5° nas imagens de teste |
| T2.6 | **Mapeamento de colunas (A4):** OCR da linha de cabeçalho + Jaro-Winkler contra `aliases` → `column_map {col_idx: canonical_name}`; alerta se alguma coluna obrigatória ficar sem match | Perfil #01 → 5 colunas mapeadas nas 3 imagens |
| T2.7 | Recorte sem invadir células vizinhas (M1): padding só para dentro ou remoção das linhas da grade da máscara | Inspeção do overlay de debug + teste de pixel |
| T2.8 | Margem vertical com rotação 90°/270° (M3) e escolha pela confiança | Datas `15/11/26`… lidas corretamente nas imagens de teste |
| T2.9 | Limiares lidos de `profile.layout.vision` (M4) | Nenhum número mágico no `vision_grid.py` além dos padrões |
| T2.10 | Decidir e implementar ou documentar o histograma de projeção (M2) | Texto do `pipeline_tcc.md` coerente com o código |
| T2.11 | Redimensionar a entrada para no máximo ~2500 px e expor `VisionResult` como contrato | RAM de pico < 300 MB só na etapa de visão |

## F3 — Extração roteada (P1, ~5 d)

| ID | Task | Critério de aceite |
|----|------|--------------------|
| T3.1 | `download_models.py` + `models/manifest.json` com SHA-256 dos pesos ONNX (`det`, `cls`, `rec`) usados pelo `rapidocr-onnxruntime` (D1) | Build da imagem baixa e verifica; hash errado aborta |
| T3.2 | Wrapper OCR ONNX (`rapidocr-onnxruntime`, singleton lazy; `det`, `cls` e `rec` em ONNX sem `paddlepaddle`): `read(crop) -> (text, score)` | Dígitos de teste lidos; RAM do processo < 512 MB |
| T3.3 | Roteador `extractors.py`: `empty → empty_default`, `ppocr_onnx`, `vlm_tally` conforme o perfil | Contadores em `ProcessingStats` batem com as células |
| T3.4 | Cliente Cloudflare (`httpx.AsyncClient`): lote, retries, timeout e validação `VlmTallyBatch` (doc 03 §4.1) | Teste com `respx`/mock: 429 → retry; JSON inválido → `vlm_invalid_output` |
| T3.5 | Mosaico *few-shot* (imagem de legenda das 6 notações, incluindo `□ \|`) versionado | Arquivo em `backend/profiles/assets/` referenciado pelo perfil |
| T3.6 | Teste de **LGPD**: nenhum recorte periférico ou `ppocr_onnx` enviado à nuvem | Teste de propriedade passa |
| T3.7 | Confirmar suporte a `seed` e `response_format` na Cloudflare (M12) e registrar o resultado | Nota no `auditoria_tcc.md` |
| T3.8 | Modo mock com *fixtures* determinísticas | Pipeline completo roda offline |

## F4 — Camada simbólica (P1, ~4 d)

| ID | Task | Critério de aceite |
|----|------|--------------------|
| T4.1 | `rule_engine.py`: parser seguro (AST whitelist), suporte a `COL_subgroups`, retorno `None` se não avaliável | Expressões maliciosas (`__import__`) rejeitadas no carregamento |
| T4.2 | Regex por `data_type` e coluna + sanitizador de unidades (`23g`, `1,346 Kg`) **só em `parsed_value`** | `raw_value` intacto (teste de propriedade) |
| T4.3 | Jaro-Winkler (RapidFuzz) para cabeçalhos e aliases (reusado de T2.6) | `OV INT` → `OVOS_INT` |
| T4.4 | Regras de linha (`acumulo_coleta_ovos`, `multiplos_subgrupos_risco`) e de faixa (`range`) | Casos do Log #16 geram `warning`, nunca bloqueio |
| T4.5 | Propagação de metadados de bloco (`data_coleta`, `grupo`) com validação por regex | Bloco sem data → alerta + célula de metadado `needs_review` |
| T4.6 | `footer_notes` (OBS) lidas localmente, sem correção | Presentes no `DocumentResponse` |
| T4.7 | TF-IDF para OBS (**P3**, opcional) | — |

## F5 — Decisão calibrada / Jev (P1, ~3 d)

| ID | Task | Critério de aceite |
|----|------|--------------------|
| T5.1 | Cliente da Decisions API (`httpx`), perguntas `noul` por célula sinalizada, agrupadas por linha (D6) | Teste com mock: `answers[q].noul` → `confidence` |
| T5.2 | Templates de pergunta parametrizados pelo perfil (`jev.question_templates`) | Nenhum texto de domínio *hardcoded* no `jev_decider.py` |
| T5.3 | Aplicar a regra única de `needs_review` (doc 03 §2) e contabilizar `jev_calls` | Células sem alerta e com confiança alta: **0 chamadas** |
| T5.4 | (**P2**) Experimento: enviar o recorte no `state` (`image_url`) e comparar a calibração | Resultado registrado para o artigo |
| T5.5 | Falha no upstream: célula `needs_review` com alerta `jev_unavailable`, sem derrubar o job | Teste com mock 500 |

## F6 — Exportação CSV (P1, ~1,5 d)

| ID | Task | Critério de aceite |
|----|------|--------------------|
| T6.1 | `layout_papel` e `tabular_tidy` conforme o doc 03 §5 | *Golden files* byte a byte |
| T6.2 | Precedência `human_value ?? parsed_value`; vazio → `""` ou `empty_default` | Teste unitário |
| T6.3 | Rota `/export` com `Content-Disposition` e nome sanitizado | Abre no Excel pt-BR sem assistente de importação (verificação manual) |

## F7 — Frontend (P1, ~7 d; pode correr em paralelo a partir de F1)

| ID | Task | Critério de aceite |
|----|------|--------------------|
| T7.1 | Base: Vite + React Router + `tokens.css` + fontes self-host + `api/client.js` | Rotas `/`, `/documentos/:id`, `/perfis` navegáveis |
| T7.2 | `ProfileSelector` + `ImageUpload` (drag e botão, validação, girar) | Checklist de acessibilidade do doc 04 §6 |
| T7.3 | `useJobPolling` + `ProcessingStatus` com etapas reais e erros acionáveis | Fluxo completo em modo mock |
| T7.4 | `AuditTable` por bloco, estados ícone + cor + `aria-label`, filtro "só sinalizadas" | Sinalizadas destacadas; contador correto |
| T7.5 | `ImageViewer` com zoom/pan e destaque da `crop_coordinates` sincronizado | Selecionar célula → foto centraliza na bbox |
| T7.6 | `CellInspector` (recorte ampliado, motivos, confirmar e editar, validação no blur) | `PATCH` reflete na tabela; rollback em erro |
| T7.7 | Navegação completa por teclado (Tab/J/K/Enter/E/Esc) | Revisar uma ficha inteira sem mouse |
| T7.8 | `ExportBar`: aprovar (com confirmação se houver pendências) + download nos 2 modos | CSV baixado igual ao *golden file* |
| T7.9 | `/perfis` somente leitura (lista + JSON formatado + exportar) | — |
| T7.10 | Eventos de tempo de revisão para a Etapa 8 (doc 04 §7) | Gravados no log do job |
| T7.11 | (**P3**) Editor visual de perfis + `POST /api/profiles/validate` | — |

## F8 — Dataset e avaliação científica (P2, ~6 d)

| ID | Task | Critério de aceite |
|----|------|--------------------|
| T8.1 | Protocolo de *ground truth*: transcrição manual dupla de N fichas (meta ≥ 20) em JSON no formato `DocumentResponse` | `backend/data/ground_truth/*.json` + concordância entre anotadores |
| T8.2 | `evaluate_metrics.py` (CLI): CER (`jiwer`), TEC, Precisão, Revocação e F1 por coluna; tempo por etapa | `python -m tests.evaluate_metrics --gt … --pred …` gera tabela CSV/Markdown |
| T8.3 | Métricas de calibração: ECE/Brier do `confidence` frente aos acertos reais; taxa de células sinalizadas × erros capturados | Gráfico de confiabilidade para o artigo |
| T8.4 | *Ablation*: (a) sem camada simbólica, (b) sem Jev, (c) VLM para tudo, (d) CNN leve (Log #10, opcional) | Tabela comparativa |
| T8.5 | *Baseline* do mestrando (manual + ChatGPT): cronometrar e medir os erros nas mesmas fichas | Planilha de tempos |
| T8.6 | Custo: chamadas a Neurons/OpenRouter por ficha | Linha de custo na tabela de resultados |

## F9 — Deploy e documentação (P2, ~2 d)

| ID | Task | Critério de aceite |
|----|------|--------------------|
| T9.1 | Dockerfile e compose de produção (doc 05 §4/§5), `requirements.lock.txt` congelado no container, caminho das fixtures configurável em `config.py` e exigência explícita de `MOCK_EXTERNAL_APIS` (ou padrão `false`) em produção | `docker stats` < 512 MB processando uma ficha; produção falha se `MOCK_EXTERNAL_APIS` não estiver explícito / chaves ausentes |
| T9.2 | Escolher o host gratuito (backend) e um host estático (frontend) e configurar CORS | URL pública funcional |
| T9.3 | CI simples (GitHub Actions): ruff + pytest em modo mock + build da imagem | Badge verde |
| T9.4 | `README.md` raiz: como rodar, arquitetura, variáveis e aviso de LGPD | — |
| T9.5 | Atualizar `pipeline_tcc.md` (matriz de versões final, D1/D2, rotas reais) e a matriz de versionamento com os hashes ONNX | Revisão do orientador |

---

## 2. Definição de pronto (vale para toda task)

- [ ] Testes escritos **antes** ou junto com o código (TDD), passando em `MOCK_EXTERNAL_APIS=true`.
- [ ] `raw_value` nunca é alterado (teste de propriedade em todo módulo que toca células).
- [ ] Nenhum segredo, número mágico de domínio ou texto de domínio no motor: tudo vem do perfil.
- [ ] Contrato do doc 03 respeitado; qualquer mudança é refletida nele.
- [ ] Entrada nova em `auditoria_tcc.md` quando a task muda uma decisão de arquitetura.
- [ ] Verificação real executada (comando + saída) antes de marcar como concluída (*superpowers / verification-before-completion*).

## 3. Primeira sprint sugerida (2 semanas)

1. T0.1 → T0.8 (saneamento completo)
2. Fechar D1 a D7 com o orientador *(D1–D7 100% fechadas nos Logs #32, #34 e #36)*
3. T1.1 → T1.9 (API com fixtures, de ponta a ponta)
4. T7.1 → T7.3 em paralelo (frontend consumindo os mocks)
5. T2.1 + T2.3 (os dois bugs de visão que causam perda silenciosa de dados)

**Marco de saída da sprint:** subir o compose, enviar uma foto, ver o progresso, abrir a revisão com dados de fixture e baixar um CSV válido, tudo em modo mock.
