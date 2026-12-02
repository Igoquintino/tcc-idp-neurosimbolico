# MEMORY.md — Memória Operacional de Sessões (`tcc-idp-neurosimbolico`)

> **Função:** caderno vivo de aprendizados práticos, correções do autor e armadilhas técnicas descobertas durante o desenvolvimento.
> **Não confundir com:** `docs/registro_modificacoes.md` (histórico de arquivos) nem `auditoria_tcc.md` (decisões científicas do TCC).
> **Regra de manutenção:** manter enxuto (idealmente < 120 linhas). Registrar apenas regras acionáveis que evitam repetir um erro na próxima sessão.

---

## 1. Preferências do autor (nunca violar)

- **CSS puro no frontend:** nunca sugerir nem instalar Tailwind CSS ou bibliotecas de UI pesadas; usar `tokens.css` e `components.css`.
- **Sem auto-correção silenciosa:** sempre preservar `raw_value` intacto e emitir alertas (`warning`/`error`) em vez de alterar valores automaticamente.
- **Imagens reais de teste:** nunca versionar JPEGs de `backend/docs/image/` no Git (permanecem apenas locais por LGPD).
- **Perguntar antes de grandes mudanças estruturais:** não alterar a árvore congelada sem aprovação explícita.
- **Execução em linha sem subagentes (troca manual de modelo):** nunca abrir subagentes (`invoke_subagent`) no fluxo padrão; o Agente Chefe sempre escreve o plano detalhado antes e **para** com o aviso `🔄 TROCA DE MODELO` para o autor trocar o modelo manualmente antes da execução (executor aplica o plano + roda apenas o teste rápido da task) e antes da revisão crítica/fechamento (Revisor Crítico roda a suíte completa e audita os 12 Invariantes).

---

## 2. Armadilhas técnicas descobertas (Backend & Docker)

- **Python 3.12.3 único:** o ambiente local e o `.venv` operam em Python 3.12.3 (paridade com `python:3.12.3-slim`); não gerar lockfile em outra versão.
- **Modo mock no Docker:** `backend/Dockerfile` não copia `tests/` para a imagem; rodar com `MOCK_EXTERNAL_APIS=true` no container exige o volume `./backend/tests:/app/tests`.
- **Validação de perfis sem pacote extra:** `profile_loader.py` foi implementado com stdlib + Pydantic, dispensando a dependência `jsonschema`.
- **OCR local sem PaddlePaddle:** usar exclusivamente `rapidocr-onnxruntime` (`det`, `cls`, `rec` em ONNX) para respeitar o limite de RAM < 512 MB.

---

## 3. Armadilhas técnicas descobertas (Frontend & Testes)

- **Self-host estrito (LGPD):** fontes Fira Sans / Fira Code entram via `@fontsource/*`; nunca adicionar links de Google Fonts ou CDNs externos.
- **Testes Vitest/RTL:** ao testar rotas que disparam `useJobPolling` (ex.: `/documentos/:jobId`), mockar `fetch` explicitamente para evitar avisos de `act(...)`.
- **Acessibilidade em tabela e upload:** nunca indicar estado apenas por cor (usar ícone Lucide + cor + `aria-label`); atenção a foco duplo em `.sr-only-input` e contraste de `--color-primary` no modo escuro.

---

## 4. Lições de sessões recentes (append contínuo)

<!-- Formato: - **[DD/MM/AAAA | Tema]:** regra curta e acionável. -->
- **[27/11/2026 | Visão/Storage]:** Ao normalizar imagens (`T2.11`), preservar JPEG válido byte a byte quando não houver rotação, conversão PNG/WebP nem redimensionamento > 2500 px.
- **[30/11/2026 | Testes de RAM / Linux `ru_maxrss`]:** Ao medir `ru_maxrss` (`RUSAGE_SELF`) de uma etapa isolada em subprocesso chamado pelo `pytest` no Linux, usar um processo *launcher* Python intermediário limpo (`python -c` chamando `subprocess.run`) para evitar que o `hiwater_rss` acumulado da suíte do `pytest` seja herdado pelo processo filho.
- **[30/11/2026 | Visão Multi-Tabela (`T2.1` / OpenCV)]:** Em fichas reais com leve inclinação (~1–2°) ou falhas pontuais de impressão na borda vertical, usar pré-dilatação anisotrópica leve (`(1, 3)` horizontal / `(3, 1)` vertical) **apenas na máscara binária auxiliar** combinada com compensação angular na projeção 1D (`_project_table_lines`) e mesclagem de fragmentos contíguos (`x_overlap >= 0.85` e `v_gap <= max(38 px, 1.8 * avg_row_h)`), distinguindo sub-tabelas fundidas de sub-tabelas separadas sem borrar traços manuscritos.
- **[30/11/2026 | Vitest/jsdom (`URL.createObjectURL`) e Foco CSS]:** O `jsdom` (v31) não implementa `URL.createObjectURL`/`URL.revokeObjectURL` nativamente (definir/restaurar mocks diretamente em `URL` nos testes de download via `Blob`); no CSS puro, usar `border-left-width` em `.is-selected` em vez de `box-shadow` para não encobrir `--focus-ring` de `button:focus-visible`.
- **[01/12/2026 | `rapidocr-onnxruntime` × OpenCV headless]:** `rapidocr-onnxruntime==1.4.4` declara `opencv-python` (GUI/Qt5/`libGL.so.1`, ~203 MB em `opencv_python.libs`) como dependência obrigatória; após `pip install -r requirements.txt` (em Docker e no `.venv`), sobrescrever o binário com `pip install --no-cache-dir --force-reinstall --no-deps opencv-python-headless==5.1.0.95` (mantendo `pip check` válido) e validar `import cv2` — em `T9.1`, auditar o tamanho da camada e evitar duplicação da versão do OpenCV entre `requirements.txt` e `Dockerfile`.
- **[01/12/2026 | Download de pesos ONNX (`T3.1`)]:** Sempre validar `size_bytes` dentro do loop de streaming (`total_bytes > expected_size`) antes de gravar o chunk excedente, evitando exaustão de disco/RAM antes da verificação SHA-256.
- **[01/12/2026 | RapidOCR ONNX (`T3.2`) — RAM e `det+cls+rec`]:** Fixar `OMP_NUM_THREADS=1` + `intra_op_num_threads=1` + `inter_op_num_threads=1` reduz o pico de RAM do `RapidOCR` de ~450 MB para ~293 MB; usar `use_det=True, use_cls=True, use_rec=True` por padrão (com fallback `rec_only` apenas quando `det` retornar vazio) evita alucinação de ideogramas em recortes curtos com margem branca larga. Além disso, `backend/app/` não deve importar `backend/scripts/` (ausente no `/app` da imagem Docker).
- **[01/12/2026 | Cabeçalhos Jaro-Winkler (`T2.6`)]:** Normalizar `º`/`°`/`ª` + `NFKD` + `max(spaced, compact)` separa nitidamente cabeçalhos reais (`>= 0.89`) de colunas extras/ruídos (`<= 0.73`) com `header_match_threshold=0.80`; em fichas levemente inclinadas (sem deskew), checar a linha adjacente `header_row_idx - 1` quando `header_row_idx` tem lacunas resgata todas as 5 colunas. Note que o teste OCR real sobre as 3 fichas leva ~2–3 min em `OMP_NUM_THREADS=1`.
- **[01/12/2026 | Deskew Projetivo (`T2.5`) — OLS vs `HoughLinesP`]:** Em máscaras morfológicas de grade (espessura 3–7 px), `cv2.HoughLinesP` sofre viés angular ao extrair diagonais internas em faixas retas; usar `cv2.connectedComponentsWithStats` + regressão OLS por componente (`0.0000°` sem viés em grades retas e ~7× mais rápido), exigir `R² >= 0.35` e variação `>= 0.8°` antes de ativar convergência trapezoidal, e compor eventual refinamento (`H2 @ H1`) para aplicar um único `cv2.warpPerspective` sobre `img` (sem dilatação e sem dupla interpolação).
- **[01/12/2026 | Pydantic v2 `StrictInt` em validadores (`T3.4`)]:** Em validadores Pydantic v2, apenas `ValueError`/`AssertionError` são convertidos em `ValidationError` (`TypeError` escapa); para rejeitar booleanos em campos inteiros sem infringir `TRY004` do `ruff`, declarar o campo diretamente como `StrictInt`.
- **[01/12/2026 | Auto-orientação ONNX + fallback RapidOCR (`T2.4` / `D2`)]:** `PP-LCNet_x1_0_doc_ori.onnx` (role `doc_ori`) retorna probabilidades pós-softmax `[0, 90, 180, 270]` no sentido de rotação detectada CW, exigindo `correction_cw = (360 - angle) % 360`; no fallback OCR 0°/90°/180°/270°, chamar `ocr.read_lines(..., use_cls=False)` (para `cls` não desvirar silenciosamente páginas a 180°) e combinar `document_title`/âncora/aliases com bônus estrutural `has_valid_table` (impedindo que caixas verticais giradas pelo detector DB façam `270°` sem grade vencer `180°`).
- **[01/12/2026 | Roteador de Extração (`T3.3` / `T3.6`)]:** Ao agrupar lotes `vlm_tally` entre colunas diferentes, usar como chave apenas `few_shot_mosaic_path` + `stroke_values` (ignorando regras simbólicas como `flag_if_subgroups_gte`). *(Nota resolvida em S27/`T5.3`: `compute_needs_review` foi extraída para o módulo folha `app/pipeline/review_rules.py` e re-exportada em `orchestrator.py`, eliminando ciclos de importação.)*
- **[01/12/2026 | Cloudflare Workers AI Gemma 4 (`T3.7` / `M12`)]:** `@cf/google/gemma-4-26b-a4b-it` aceita `seed` e `response_format={"type":"json_object"}` (`HTTP 200`), mas com determinismo apenas *best-effort* (`system_fingerprint=null`) e pode esgotar `max_tokens` em raciocínio interno devolvendo `HTTP 200` com `content=""`; manter `max_tokens >= 1200`, retry exponencial em `content` vazio e exemplo explícito com `subgroups` preenchidos no prompt.
- **[02/12/2026 | Frontend HITL (`T7.6`/`T7.7`) e Proxy Vite local]:** No `ReviewPage.jsx`, restringir o atalho `Tab` a origens específicas (`body`, `.audit-cell-btn` ou `[data-review-shortcut-zone]`) evita prender o foco dentro do `CellInspector`/toolbar; e em testes locais fora do Docker, `vite.config.js` faz proxy de `/api` para `http://backend:8000` (definir `VITE_API_PROXY_TARGET=http://127.0.0.1:8000` ao testar localmente sem compose). Além disso, o Playwright MCP no host atual aborta se `/opt/google/chrome/chrome-sandbox` não tiver SUID root — compensar com RTL/Vitest + checagem direta da API ao vivo.

- **[02/12/2026 | React 19 + Vitest/RTL (`keydown` em `ReviewPage` / callbacks)]:** Anexar listeners globais `window.addEventListener('keydown', ...)` em `useLayoutEffect` (via ref estável) elimina condição de corrida entre `MutationObserver` do `findByTestId` e *flush* assíncrono de `useEffect` no React 19; ao evoluir callbacks já testados com `toHaveBeenCalledWith(...)` (`CellInspector`), usar prop opcional separada (`onInputMethod`) em vez de acrescentar argumentos extras que quebram asserções exatas de sessões anteriores.
- **[02/12/2026 | Perfis mutáveis em testes (`T7.11`)]:** Sempre isolar testes de `POST /api/profiles` configurando `PROFILES_DIR` em `tmp_path` (via `Settings`) + `profile_loader.clear_profile_cache()` para nunca poluir `backend/profiles/`, e manter `save_profile` verificando colisão tanto pelo nome do arquivo quanto pelo `profile_id` interno de arquivos legados (`INV-09`).
- **[02/12/2026 | Tokenização de metadados periféricos (`T4.5`)]:** Ao casar `regex` ancorados (`^...$`) em textos periféricos com rótulo (ex.: `"Relatório - LOTE-42"`, `"Data: 2026-12-02"`), dividir primeiro por `[\s:;,–—]+` com `strip("-")` (preservando hífens internos) e usar split com `-` apenas como fallback secundário para rótulos colados (`"Data-15/11/26"`).
- **[02/12/2026 | Jev 1.14 Multimodal (`T5.4` / Log #37)]:** `typesafe/jev-1.14` só ativa visão com `state` em lista tipada `[{"type": "text", ...}, {"type": "image_url", "image_url": {"url": ...}}]` (dict arbitrário serializa base64 como texto!) e exige dimensão mínima `512×512 px` (`140×76` e `256×256` retornam `HTTP 400 Invalid image dimensions.`); sempre aplicar *letterboxing* ≥ `512×512` em recortes `vlm_tally` antes de enviar.
