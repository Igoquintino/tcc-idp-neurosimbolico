# 01 — Diagnóstico do Estado Atual

> Severidade: 🔴 Crítico (bloqueia execução, segurança ou integridade científica) · 🟠 Alto (quebra requisito do pipeline) · 🟡 Médio (dívida técnica / inconsistência) · 🔵 Baixo (higiene)

---

## 1. Inventário arquivo a arquivo

| Arquivo | Linhas | Estado | Observação |
|---------|-------:|--------|------------|
| `backend/app/main.py` | 58 | 🔴 Inválido | Exemplo copiado da doc da OpenRouter (bicicleta vintage), usa `requests` e começa com `export OPENROUTER_API_KEY=...`, o que é `SyntaxError` |
| `backend/app/schemas.py` | 72 | 🟡 Parcial | Modelos existem, mas os nomes e campos divergem do `pipeline_tcc.md` (§3, Etapa 1) |
| `backend/app/pipeline/vision_grid.py` | 355 | 🟡 Parcial | Grade, células vazias, blocos por âncora e recortes periféricos feitos. Faltam auto-orientação, deskew e múltiplas tabelas |
| `backend/app/pipeline/extractors.py` | 0 | ❌ Vazio | — |
| `backend/app/pipeline/symbolic_filter.py` | 0 | ❌ Vazio | — |
| `backend/app/pipeline/jev_decider.py` | 0 | ❌ Vazio | — |
| `backend/app/pipeline/csv_exporter.py` | 0 | ❌ Vazio | — |
| `backend/tests/evaluate_metrics.py` | 0 | ❌ Vazio | — |
| `backend/profiles/zootecnia_controle_semanal.json` | 90 | ✅ OK | Aprovado (Log #29). Ajustes menores na seção 4 |
| `backend/requirements.txt` | 44 | 🟠 Incompleto | Sem runtime de OCR; inclui pacotes desnecessários |
| `backend/Dockerfile` | 23 | 🟡 Funcional | Roda como root, sem modelos ONNX, sem healthcheck |
| `backend/docs/image/`, `backend/docs/response/` | — | ❌ Vazios | Não há imagens de teste nem respostas de referência versionadas |
| `docker-compose.yml` | 28 | 🟡 Funcional | Volumes de dev sem `--reload`; o frontend sobe com `package.json` vazio |
| `.env.example` | 11 | 🟡 OK | Faltam variáveis (seed, timeouts, CORS, limiar); sem quebra de linha final |
| `.gitignore` | 34 | 🟠 Erro | Ignora **a si mesmo** (`.gitignore` na linha 31), por isso não está versionado |
| `frontend/package.json` | 0 | 🔴 Vazio | `npm install` falha, então o serviço `frontend` do compose quebra |
| `frontend/src/**/*.jsx`, `main.css` | 0 | ❌ Vazios | — |
| `frontend/index.html`, `vite.config.js` | — | ❌ Inexistentes | Obrigatórios para o Vite |
| `teste_api.py` | 33 | 🔴 Segredo | Chave OpenRouter real *hardcoded* |
| `organização.txt` | 47 | 🔴 Segredo | Duas chaves OpenRouter e um token Cloudflare reais em texto puro |

---

## 2. Achados por severidade

### 🔴 Críticos

**C1 — Segredos expostos em texto puro**
- `organização.txt` tem 2 chaves `sk-or-v1-…` e 1 token `cfut_…`. `teste_api.py` tem outra chave *hardcoded*.
- Os dois arquivos estão no `.gitignore` e **não foram commitados** (verificado com `git ls-files` e `git log -S`), mas ficam legíveis por qualquer ferramenta, agente ou backup local.
- **Ação:** revogar e regenerar as 3 credenciais nos painéis da OpenRouter e da Cloudflare, mover as novas só para o `.env`, apagar as chaves dos arquivos e fazer `teste_api.py` ler de `os.environ`.

**C2 — `main.py` não é a API**
- O arquivo não define `app = FastAPI()`. O `CMD` do Dockerfile (`uvicorn app.main:app`) falha na importação.
- Ele usa `requests`, contrariando a premissa 5 do pipeline (cliente único `httpx`).

**C3 — Sem motor de OCR local**
- A Etapa 3 (Rota A) exige `PP-OCRv6` via ONNX Runtime. O `onnxruntime==1.32.0` está instalado, mas faltam: (a) os pesos `.onnx` (det, rec e cls), (b) o dicionário de caracteres, (c) o pré-processamento (resize/normalize) e o pós-processamento (DB e decodificação CTC).
- O `.gitignore` bloqueia `*.onnx` e o Dockerfile não baixa nada. Não existe nenhum script `download_models`.
- **Atualização (Log #32, 27/11/2026 — D1 fechada):** Adotado oficialmente o **`rapidocr-onnxruntime`** como motor de OCR local (`det`, `cls` e `rec` em ONNX, sem dependência do `paddlepaddle`). A implementação segue nas tasks `T0.4` (dependências), `T3.1` (download + verificação SHA-256 dos pesos ONNX) e `T3.2` (wrapper *lazy singleton*).

**C4 — Contradição PP-StructureV3 × "sem PaddlePaddle"**
- O `pipeline_tcc.md` (Etapa 2 e matriz de versões) usa `PP-StructureV3 3.7.0` para estrutura e orientação. O Log #14 descarta o PaddlePaddle completo no container. O PP-StructureV3 é um *pipeline* do PaddleOCR que depende do PaddlePaddle.
- **Ação:** fixar a decisão D2 (OpenCV puro para a grade + classificador de orientação PP-LCNet exportado para ONNX) e atualizar a matriz de versões.

**C5 — Perda silenciosa de tabelas separadas**
- `detect_grid_coordinates()` escolhe `max(contours, key=cv2.contourArea)`. Na imagem `IMG_20261123_110102147_HDR.jpg` (3 tabelas separadas por espaço, Log #23), **só a maior tabela é processada** e as outras são descartadas sem alerta.
- Isso viola a premissa 3 (fidelidade estrita) e a especificação "funciona para tabelas separadas, fundidas ou invertidas".
- **Ação:** iterar sobre **todos** os contornos de grade com área acima de um limiar, ordenados por Y, e calcular `x_lines` **por tabela**. Se sobrar tinta fora de qualquer grade, emitir um alerta.

### 🟠 Altos

**A1 — Schemas divergentes da especificação.** O `pipeline_tcc.md` pede `CellResult`, `RowResult`, `BlockResult` e `DocumentResponse`, com `raw_value`, `parsed_value`, `confidence`, `needs_review`, `alerts[]` e `crop_coordinates`. O código tem `ExtractedCell`, com `display_value` no lugar de `parsed_value`, `warnings` no lugar de `alerts` e **sem `crop_coordinates`**. Sem as coordenadas, o frontend não consegue mostrar o recorte ampliado (Etapa 6). O contrato unificado está no doc 03.

**A2 — Sem auto-orientação nem deskew.** `load_image()` só aceita `force_rotate_deg` manual. A Etapa 2.0 exige detecção automática de 0°/90°/180°/270° e correção de perspectiva. A foto `IMG_20261123_110341747.jpg` (180°) falha.

**A3 — Desalinhamento de índice de coluna.** Em `extract_grid_rows()`, células com largura menor que 12 px são puladas (`continue`), mas `segment_logical_blocks()` lê `row.cells[0]` como "coluna 0". Se a primeira faixa for estreita (borda dupla), a âncora `GAIOLA` é procurada na coluna errada e **todas as colunas deslocam** (o problema que o projeto quer evitar). Use `col_idx` em vez da posição na lista e descarte as faixas estreitas **antes** de indexar.

**A4 — Mapeamento coluna ↔ `canonical_name` inexistente.** Nada liga `col_idx` a `GAIOLA/N_AVES/OVOS_INT…`. A especificação prevê Jaro-Winkler na linha de cabeçalho, mas não há função que leia o cabeçalho e produza o `column_map`. Sem isso o roteador de extratores não sabe qual extrator usar em cada célula.

**A5 — Avaliador de regras sem desenho seguro.** As `validation_rules` usam expressões em string (`"(OVOS_INT + OVOS_QUEB) > N_AVES"`). Isso exige um avaliador **sem `eval()`** (AST *whitelist* ou mini-parser). Também precisa tratar operandos `None` (célula ilegível): a regra deve ficar como "não avaliável", e não virar `False`.

**A6 — Frontend inexistente e compose quebrado.** Com `package.json` vazio, o `docker compose --profile full up` falha.

**A7 — Divergência de versão do Python.** A matriz do TCC fixa `3.12.3` "espelhando o ambiente local", mas o `.venv` e o `python3` local estão em **3.13.16**. O `requirements.txt` foi congelado num ambiente 3.13 e vai ser instalado numa imagem 3.12. Isso compromete a reprodutibilidade declarada no artigo. *(Atualização — Log #32, 27/11/2026: **D5 fechada** e `T0.3` concluída — o ambiente local e o `.venv` já operam exclusivamente em **Python 3.12.3**, em paridade com a imagem `python:3.12.3-slim`; resta apenas limpar e recongelar `backend/requirements.txt` em 3.12.3 nas tasks `T0.4` e `T9.1`.)*

### 🟡 Médios

| ID | Achado | Onde |
|----|--------|------|
| M1 | `cell_padding_px=6` expande o recorte **para dentro das linhas da grade e das células vizinhas**, o que pode levar traços da célula ao lado para a VLM. Recortar com padding só para o lado de dentro, ou apagar as linhas da grade antes | `vision_grid.py` |
| M2 | O histograma de projeção vertical ($P_i$, Santana 2025) citado na especificação não é usado. O código usa razão global de tinta com Otsu. Ou implementar o histograma ou ajustar o texto do TCC | `vision_grid.py` × `pipeline_tcc.md` |
| M3 | A rotação da margem esquerda é fixa em 90° horário. A direção da escrita vertical pode variar: tentar 90° e 270° e ficar com a de maior confiança de OCR | `extract_peripheral_crops` |
| M4 | `empty_ink_threshold=0.010` e os `ratio_thresh` estão *hardcoded*. Para ser *schema-driven*, devem vir do Perfil JSON (`layout.vision`) | `vision_grid.py` |
| M5 | `severity: str` livre. Deveria ser `Literal["warning","error"]`. Também `extractor_used` deveria ser `Literal`, e `"empty_skip"` diverge do `empty_default` da especificação | `schemas.py` |
| M6 | O import `Callable` não é usado em `schemas.py` | `schemas.py` |
| M7 | Não há rota de upload, de perfis nem de exportação, e o pipeline só cita `POST /processar`. O Log #09 exige a rota `/perfis` no frontend, que não tem contrato no backend | doc 03 |
| M8 | Não há persistência para o "Log de Correção Humana" (Etapa 6), que é a **fonte do ground truth** do artigo | doc 02 / D3 |
| M9 | O formato `□ \|` (quadrado seguido de traço = 5, Log #15) não está em `tally_rules` no Perfil | perfil JSON |
| M10 | `requests` está no `requirements.txt` só por causa dos scripts de teste. `asarPy`, `cloudpickle` e `opentelemetry-api` não têm uso aparente. `scikit-learn` + `scipy` pesam cerca de 150 MB e servem só para TF-IDF, que é extensão futura | `requirements.txt` |
| M11 | O pipeline cita `pandas` no `csv_exporter.py`, mas ele não está nas dependências. Recomendo o `csv` da stdlib, que é mais leve | `pipeline_tcc.md` |
| M12 | A especificação diz que a "temperature 0 + seed fixo" garante determinismo, mas é preciso confirmar que o endpoint OpenAI-compatível da Cloudflare aceita `seed`. Se não aceitar, registrar a limitação no artigo | `extractors.py` |

### 🔵 Baixos (higiene documental)

- `auditoria_tcc.md`: os logs #01–#18 usam `###` e os #19–#30 usam `####`. Há marcadores `[cite: 69]`… que sobraram de outra ferramenta. O comentário da árvore ainda diz "Integração TypeSafe Jev", mas desde o Log #20 é via OpenRouter.
- `auditoria_tcc.md` (Log #04) diz que o Jev "não processa imagens", mas o exemplo oficial colado em `main.py` mostra `state` aceitando `image_url`. Vale reavaliar: isso pode mudar a Etapa 5, por exemplo com o Jev conferindo o recorte junto com o valor extraído.
- O tipo `"noul"` do Jev aparece nos testes, mas não está documentado no `pipeline_tcc.md`. Documentar os tipos `noul`, `choice` e `score` (doc 03).
- O `pipeline_tcc.md` cita `Ficha_de_controle_semanal.jpeg` como alvo do MVP 1, mas nenhuma imagem está versionada (`backend/docs/image/` está vazio).

---

## 3. Matriz de divergências: documentação × código

| Tema | `pipeline_tcc.md` / `auditoria_tcc.md` | Código atual | Resolução proposta |
|------|----------------------------------------|--------------|--------------------|
| Nome dos schemas | `CellResult/RowResult/BlockResult/DocumentResponse` | `ExtractedCell/ExtractedRow/DocumentBlock/DocumentExtractionResponse` | Adotar os nomes da especificação (doc 03) |
| Valor normalizado | `parsed_value` | `display_value: str` | `parsed_value: int\|float\|str\|None` + `display_value` opcional |
| Alertas | `alerts[]` | `warnings[]` | `alerts[]` com `rule_id`, `severity`, `message`, `source` |
| Coordenadas | `crop_coordinates` | ausente | `bbox: [x1,y1,x2,y2]` em `CellResult` |
| Estrutura | PP-StructureV3 | OpenCV puro | OpenCV puro (D2) + atualizar a matriz |
| Orientação | Automática 0/90/180/270 | Manual (`force_rotate_deg`) | Classificador ONNX + fallback por varredura das 4 rotações |
| Cliente HTTP | Apenas `httpx` | `requests` em `main.py` e `teste_api.py` | Remover `requests` |
| Python | 3.12.3 local e imagem | 3.13.16 no diagnóstico inicial; **3.12.3** no local e `.venv` desde 27/11/2026 | D5 fechada (Log #32, T0.3 ✅); recongelar `requirements.txt` em T0.4/T9.1 |
| Endpoint de entrada | `POST /processar` | — | Família completa de rotas (doc 03) |
| Rota de perfis (UI) | `/perfis` (Log #09) | — | MVP 1: só leitura; editor visual na fase 2 |
| Empty | `empty_default: 0` | `extractor_used="empty_skip"` | `extractor_used="empty_default"` |

---

## 4. Ajustes recomendados no Perfil JSON #01

```jsonc
{
  "profile_id": "zootecnia_controle_semanal_v1",
  "schema_version": "1.0",                       // NOVO: versão do contrato do perfil
  "layout": {
    "...": "...",
    "vision": {                                  // NOVO: tira os limiares hardcoded do vision_grid.py
      "empty_ink_threshold": 0.010,
      "min_cell_px": 12,
      "multi_table_min_area_ratio": 0.05,
      "margin_rotation_candidates": [90, 270]
    }
  },
  "columns": [
    { "canonical_name": "GAIOLA", "...": "...", "regex": "^\\d{1,3}$" },               // NOVO: regex por coluna
    { "canonical_name": "N_AVES", "...": "...", "range": { "min": 0, "max": 20 } },     // NOVO: faixa plausível -> warning
    { "canonical_name": "OVOS_INT", "tally_rules": {
        "stroke_values": { "...": "...", "square_plus_stroke": 5 }                      // NOVO: variante "□ |" (Log #15)
    }},
    { "canonical_name": "AVES_MORTAS", "...": "...", "required": false }                // explicitar
  ],
  "validation_rules": [ "... (inalteradas)" ],
  "jev": {                                       // NOVO: perguntas tipadas parametrizadas pelo perfil
    "enabled": true,
    "granularity": "row",
    "question_templates": ["value_plausible", "column_consistent"]
  }
}
```
