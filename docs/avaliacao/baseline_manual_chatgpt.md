# Protocolo de Baseline Comparativo — Manual + ChatGPT vs. Pipeline HITL (Task T8.5)

> **Objetivo:** Cronometrar e medir erros nas mesmas fichas avaliadas (`N >= 20`, mesmo conjunto de `T8.1`) comparando o fluxo atual do pesquisador (**digitação manual** e **ChatGPT avulso**) contra o **pipeline neuro-simbólico HITL**, garantindo anonimização LGPD (`INV-05`).

---

## 1. Condições Experimentais (mesmas fichas de `T8.1`)

| Método (`metodo`) | O que medir | O que cronometrar (`duracao_s`) |
|-------------------|-------------|---------------------------------|
| `manual` | Transcrição direta da ficha física/foto para planilha Excel sem auxílio de IA | Do início da leitura da ficha até o término da digitação/conferência |
| `chatgpt` | Envio da imagem para ChatGPT avulso + cópia da tabela gerada + revisão manual completa | Do upload da imagem no chat até a correção manual final da planilha |
| `pipeline_hitl` | Upload na interface do sistema + processamento + revisão seletiva (`needs_review = true`) + exportação CSV | `duration_ms / 1000` registrado em `review_metrics.jsonl` + tempo de processamento |

> **Aviso LGPD (`INV-05`):** Ao testar ChatGPT avulso, utilizar **exclusivamente** imagens já anonimizadas (`0` tags EXIF/GPS, sem nomes/PII) e identificar cada linha na planilha apenas por código sintético (`ficha_001`, `ficha_002`, …).

---

## 2. Preenchimento da Planilha (`baseline_tempos_template.csv`)

1. Copiar `docs/avaliacao/baseline_tempos_template.csv` para um arquivo local em `backend/data/ground_truth/baseline_coleta.csv` (fora do Git).
2. Abrir diretamente no Excel pt-BR (UTF-8 com BOM, separador `;`, vírgula decimal `,`).
3. Preencher uma linha por `(ficha_id, metodo)` mantendo as colunas:
   - `ficha_id`: código anônimo (`ficha_001`, …)
   - `metodo`: `manual`, `chatgpt`, `pipeline_hitl` (ou outro método de referência)
   - `duracao_s`: tempo total em segundos
   - `total_celulas`: total de células esperadas na ficha
   - `erros_celulas`: quantidade de células divergentes do *ground truth* (`T8.1`)
   - `cer` e `f1`: calculados via `evaluate_metrics.py` (`T8.2`)
   - `custo_usd`: custo estimado por ficha em USD (`0,0000` para manual)
   - `observacoes`: notas qualitativas (ex.: deslocamento de coluna vazia, erro em marca de contagem)

---

## 3. Consolidação Programática

```python
from pathlib import Path
from tests.evaluate_metrics import summarize_baseline_csv, format_baseline_markdown

summary = summarize_baseline_csv(Path("backend/data/ground_truth/baseline_coleta.csv"))
print(format_baseline_markdown(summary))
```
