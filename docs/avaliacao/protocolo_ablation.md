# Protocolo Experimental — Estudo de *Ablation* (T8.4 / CSBC 2027)

> **Escopo:** Isolar e quantificar a contribuição individual de cada componente da arquitetura neuro-simbólica (camada simbólica determinística, calibração Jev 1.14, roteamento híbrido OCR local × VLM em nuvem e alternativas opcionais) sobre o mesmo conjunto de fichas de *ground truth* (`N >= 20`, ver [`protocolo_ground_truth.md`](./protocolo_ground_truth.md)).
> **Invariante crítico (`INV-09`):** Toda execução deve preservar integralmente o bloco `provenance` (`pipeline_version`, `profile_id`, `profile_sha256`, `vlm_model`, `jev_model`, `ocr_models_sha256`, `seed`, `temperature`, `mock_mode`) para auditoria automática de consistência e geração do hash `ablation_manifest_sha256`.

---

## 1. Variantes do Estudo

| ID da Variante | Nome no Artigo | Configuração | Origem dos Dados | Exposição LGPD |
|----------------|----------------|--------------|------------------|----------------|
| `full` *(baseline)* | Pipeline Neuro-Simbólico Completo | Visão + OCR local (`ppocr_onnx`) + VLM seletivo (`vlm_tally`) + Simbólica + Jev 1.14 (`text_only`) | Execução real (`recorded`) | Baixa (somente recortes anônimos `vlm_tally`) |
| `no_symbolic` | **(a) Sem camada simbólica** | Desativa validação por regex/faixa/regras AST (`source ∈ {regex, rule}`) antes do Jev | Derivação contrafactual determinística (`--derive-missing`) **ou** execução real | Baixa (mesmo tráfego de extração que `full`) |
| `no_jev` | **(b) Sem Jev 1.14** | Desativa Etapa 5 (`jev_calls = 0`, `jev_model = "disabled"`); usa `extractor_confidence` bruto na regra de `needs_review` | Derivação contrafactual determinística (`--derive-missing`) **ou** execução real | Baixa (elimina envio de texto estruturado ao OpenRouter) |
| `vlm_all` | **(c) VLM para tudo** | Envia todas as células de dados não vazias à VLM (sem roteamento local `ppocr_onnx`) | Execução real controlada (`--variant vlm_all=...`) | **Elevada** — ver restrição LGPD na Seção 2 |
| `cnn_light` *(opcional)* | **(d) CNN leve ONNX (Log #10)** | Substitui `vlm_tally` por classificador CNN leve em ONNX local (opcional; caso omitida, registrada em `optional_variants_skipped`) | Execução opcional (`--variant cnn_light=...`) | Mínima (100% local) |
| `full_jev_crops` *(extensão Log #37)* | Completo + recorte `vlm_tally` no Jev | Ativa `jev.include_cell_crops: true` com *letterboxing* `>= 512×512 px` somente para células `vlm_tally` | Execução opcional (`--variant full_jev_crops=...`) | Baixa (apenas recortes `vlm_tally`, nunca periféricos) |

---

## 2. Regras de Conformidade LGPD (`INV-05`) na Variante `(c) vlm_all`

1. **Nunca enviar PII real à nuvem:** mesmo na variante experimental `vlm_all`, títulos identificáveis, nomes de pesquisadores, datas com identificação pessoal ou margens periféricas (`metadata_cells` / `footer_notes`) **não devem** trafegar sem anonimização/tarja prévia (ver seção de anonimização em [`protocolo_ground_truth.md`](./protocolo_ground_truth.md)).
2. **Isolamento por recorte:** enviar somente recortes individuais de células de dados anonimizadas, medindo explicitamente o aumento de `vlm_calls`, Neurons/ficha, latência e superfície de exposição na tabela comparativa.
3. **Sem auto-correção (`INV-01`/`INV-02`):** nenhuma variante altera `raw_value` nem corrige silenciosamente valores extraídos.

---

## 3. Métricas Comparadas e Hipóteses Testadas

Para cada variante, `backend/tests/ablation_study.py` agrega e calcula deltas (`variante - full`):

- **Qualidade de extração (`T8.2`):** `CER (↓)`, `TEC (↑)`, `Precisão`, `Revocação` e `F1 (↑)`.
- **Calibração e revisão seletiva HITL (`T8.3`):** `Brier Score (↓)`, `ECE (↓)`, `MCE (↓)`, `flagged_rate`, `error_capture_rate (↑)`, `missed_errors (↓)` e `review_effort_saved (↑)`.
  - *Hipótese `(a) no_symbolic`:* remover a camada simbólica aumenta `missed_errors` quando o extrator erra com confiança acima do limiar (`>= 0.85`), mesmo sem alterar o CER bruto.
  - *Hipótese `(b) no_jev`:* remover o Jev 1.14 degrada `Brier Score` e `ECE` nas linhas com alerta/ambiguidade.
- **Custo e latência (`T8.6`):** `vlm_calls/doc`, `jev_calls/doc`, `Neurons/doc`, `custo Jev (USD/doc)` e `latência total média (ms)`.
  - *Hipótese `(c) vlm_all`:* aumenta fortemente `Neurons/doc`, latência e exposição LGPD sem ganho proporcional sobre o OCR ONNX local em dígitos simples.

---

## 4. Como Reproduzir via CLI (`INV-09`)

Execute a partir de `backend/` com o `.venv` ativo:

```bash
# 1. Comparação rápida derivando (a) no_symbolic e (b) no_jev a partir de `full`
cd backend
../.venv/bin/python -m tests.ablation_study \
  --gt data/ground_truth \
  --variant full=data/eval/preds_full \
  --variant vlm_all=data/eval/preds_vlm_all \
  --derive-missing \
  --confidence-threshold 0.85 \
  --format markdown \
  --out data/eval/ablation_report.md

# 2. Exportar CSV determinístico (delimitador ';') e JSON completo com Provenance
../.venv/bin/python -m tests.ablation_study \
  --gt data/ground_truth \
  --variant full=data/eval/preds_full \
  --variant no_symbolic=data/eval/preds_no_symbolic \
  --variant no_jev=data/eval/preds_no_jev \
  --variant vlm_all=data/eval/preds_vlm_all \
  --variant cnn_light=data/eval/preds_cnn_light \
  --format csv \
  --out data/eval/ablation_report.csv
```

### Checklist de Reprodutibilidade (`INV-09`)

- [ ] `provenance_consistent == True` no relatório (mesmo `profile_sha256`, `seed`, `temperature` e `mock_mode` entre todas as variantes comparadas).
- [ ] Cobertura idêntica de documentos (`missing_predictions == []` e `extra_predictions == []` em todas as variantes).
- [ ] Registrar o `ablation_manifest_sha256` gerado pelo comando junto à tabela final do artigo/TCC.
