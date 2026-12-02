# Protocolo de Ground Truth e Avaliação Científica (Task T8.1)

> **Objetivo:** Estabelecer o procedimento padrão, reprodutível e aderente à **LGPD (`INV-05`)** para construção do conjunto de *ground truth* (`N >= 20` fichas) utilizado nas métricas do artigo CSBC 2027 (`T8.2`–`T8.6`).

---

## 1. Regras de Armazenamento e Privacidade (LGPD · `INV-05`)

- **Localização local:** `backend/data/ground_truth/<ficha_id>.json` (diretório inteiramente ignorado pelo Git via `.gitignore`).
- **Identificadores anonimizados:** usar exclusivamente códigos sintéticos (`gt_ficha_001.json`, `gt_ficha_002.json`, …). É proibido incluir nomes de pesquisadores, e-mails, CPFs, caminhos locais (`/home/...`, `C:\Users\...`) ou nomes originais de arquivos com contexto pessoal.
- **Metadados EXIF/GPS removidos:** confirmar que todas as fotos de origem possuem `0` tags EXIF/GPS antes da transcrição.
- **Imutabilidade de `raw_value` (`INV-01`):** quando um *ground truth* for derivado de um resultado do sistema (`build_ground_truth_from_job`), a correção humana é gravada em `human_value` e `reviewed=True`, preservando `raw_value` intacto.

---

## 2. Procedimento de Dupla Transcrição Independente

1. **Seleção da amostra (`N >= 20` fichas):** incluir variedade real de condições encontradas em campo (orientações 0°/90°/180°/270°, múltiplas tabelas, células vazias, notações de contagem `|`, `L`, `⊔`, `□`, `⧄`, `□ |` e ocorrências das regras do Log #16).
2. **Anotador A e Anotador B (cegos entre si):**
   - Cada anotador transcreve os valores diretamente olhando a imagem anonimizada (sem ver a transcrição do outro).
   - O arquivo JSON resultante segue estritamente o contrato `DocumentResponse` (`backend/app/schemas.py`).
   - Cada célula deve conter `parsed_value` / `human_value` e `crop_coordinates` compatíveis com o perfil JSON avaliado.
3. **Validação automática:** executar `validate_ground_truth_document` (`backend/tests/ground_truth.py`) sobre os arquivos dos dois anotadores para garantir conformidade com `DocumentResponse` e ausência de PII.

---

## 3. Cálculo de Concordância entre Anotadores e Adjudicação

1. Executar `compute_inter_annotator_agreement(docs_a, docs_b)` (`backend/tests/ground_truth.py`) sobre os dois conjuntos independentes.
2. Registrar no relatório do TCC:
   - **Concordância bruta global** (`overall_agreement`) e por coluna;
   - **Cohen's Kappa** (`overall_cohen_kappa` e por coluna);
   - Lista explícita de divergências (`disagreements[]`, `INV-03`).
3. **Adjudicação:** toda divergência em `disagreements[]` é revisada conjuntamente por consenso (ou pelo especialista de domínio) olhando novamente a imagem original, produzindo o arquivo consolidado final em `backend/data/ground_truth/gt_ficha_XXX.json`.

---

## 4. Execução da Avaliação (`T8.2`)

Com os arquivos consolidados em `backend/data/ground_truth/` e as predições do pipeline em um diretório correspondente (mesmos nomes de arquivo), executar:

```bash
PYTHONPATH=backend .venv/bin/python -m tests.evaluate_metrics \
  --gt backend/data/ground_truth \
  --pred backend/data/predictions \
  --format markdown
```
