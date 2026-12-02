# Imagens de Teste — `backend/docs/image/`

> **Regra LGPD (🛡️ INV-05):** Imagens reais de campo só podem permanecer versionadas no repositório se estiverem devidamente **anonimizadas** e com **origem e consentimento confirmados**. Durante o processamento pelo pipeline, **apenas recortes isolados de células `vlm_tally`** (sem título, cabeçalho, datas periféricas ou rodapé) saem da máquina para a VLM em nuvem; metadados identificáveis, margens e campos `OBS:` são processados **exclusivamente** pelo OCR local ONNX.

---

## Inventário das Imagens

| Arquivo (nome exato) | Dimensões (px) | Tamanho | Descrição curta | Origem | Consentimento | Anonimização |
|---|---:|---:|---|---|---|---|
| `Controle_semanal_do_mestrado.jpeg` | 4096 × 2304 | 574.017 B (~561 KiB) | Ficha impressa em branco ("Controle Semanal", 25 linhas, paisagem) com folha de instruções ao lado | ⚠️ a confirmar pelo autor | ⚠️ a confirmar pelo autor | ⚠️ a confirmar pelo autor (sem texto pessoal visível; dedo visível na borda inferior) |
| `exemplo_table_cordonas.jpeg` | 1204 × 1600 | 154.011 B (~150 KiB) | Ficha diária preenchida à mão ("FICHA DO CONTROLE DIÁRIO DO MANEJO DAS CODORNAS", 33 linhas, marcações `□`) | ⚠️ a confirmar pelo autor | ⚠️ a confirmar pelo autor | ⚠️ a confirmar pelo autor (sem nomes/assinaturas visíveis; campo `OBS:` cortado na borda inferior) |
| `Ficha_de_controle_semanal_2.jpeg` | 2304 × 4096 | 516.567 B (~504 KiB) | Ficha semanal preenchida à mão (4 sub-tabelas fundidas de 9 linhas, datas verticais na margem esquerda) | ⚠️ a confirmar pelo autor | ⚠️ a confirmar pelo autor | ⚠️ a confirmar pelo autor (sem nomes/assinaturas visíveis; mão/dedo visível na margem inferior) |
| `Ficha_de _controle_semanal.jpeg` *(nota: contém espaço antes de `_controle_semanal`; não renomear — INV-12)* | 720 × 1280 | 91.000 B (~89 KiB) | Versão em menor resolução da mesma ficha semanal de 4 sub-tabelas fundidas | ⚠️ a confirmar pelo autor | ⚠️ a confirmar pelo autor | ⚠️ a confirmar pelo autor (sem nomes/assinaturas visíveis; mão/dedo visível na margem inferior) |
| `Outra_ficha_de_controle_semanal.jpeg` | 720 × 1280 | 78.048 B (~76 KiB) | Ficha semanal preenchida à mão com 3 sub-tabelas separadas, unidades mistas (`g`/`Kg`) e rasuras no 2º bloco | ⚠️ a confirmar pelo autor | ⚠️ a confirmar pelo autor | ⚠️ a confirmar pelo autor (sem nomes/assinaturas visíveis) |

---

## Inspeção de Dados Pessoais Visíveis (Inspeção Visual)

1. **`Controle_semanal_do_mestrado.jpeg`**: não há nomes de pessoas, assinaturas, matrículas ou telefones visíveis. A ficha está em branco; aparece apenas a ponta de um dedo segurando a margem inferior e uma folha impressa de instruções técnicas ao lado.
2. **`exemplo_table_cordonas.jpeg`**: não há nomes de pessoas, assinaturas, matrículas ou telefones visíveis. Contém apenas a data do registro e contagens manuscritas; o campo `OBS:` no rodapé está cortado pela borda da foto (mostrando apenas o topo de caracteres manuscritos).
3. **`Ficha_de_controle_semanal_2.jpeg`**: não há nomes de pessoas, assinaturas, matrículas ou telefones visíveis. Exibe identificação genérica de disciplina, semestre e grupo no cabeçalho impresso, datas manuscritas na margem esquerda e uma mão/dedo segurando a margem inferior do papel.
4. **`Ficha_de _controle_semanal.jpeg`**: não há nomes de pessoas, assinaturas, matrículas ou telefones visíveis. Trata-se de versão reduzida da mesma cena de `Ficha_de_controle_semanal_2.jpeg`, incluindo a mão/dedo na margem inferior.
5. **`Outra_ficha_de_controle_semanal.jpeg`**: não há nomes de pessoas, assinaturas, matrículas ou telefones visíveis. Exibe apenas a identificação genérica de disciplina, semestre e grupo no cabeçalho impresso e três blocos semanais manuscritos (com rasuras na coluna de sobra de ração do segundo bloco).

### Identificadores indiretos (revisão do gate INV-05, 26/11/2026)

* O cabeçalho impresso ("Disciplina Avicultura 2 – 2026.2 / Grupo 2"), junto com as datas, permite **chegar ao grupo de alunos** que preencheu a ficha. Isso não é dado pessoal direto, mas o autor precisa considerar o ponto ao confirmar o consentimento.
* `Ficha_de_controle_semanal_2.jpeg` mostra a mão inteira e, ao fundo, roupa e pernas de quem segura a ficha (sem rosto).
* **Metadados EXIF/GPS verificados:** nenhum dos 5 JPEG tem tags EXIF (nem GPS nem modelo do aparelho). Verificado com Pillow `getexif()` em 26/11/2026 (00h29) e re-verificado em 02/12/2026 (`exif_tags=0, gps=False` em todos os 5 arquivos); verificação EXIF/GPS confirmada pelo autor (imagens mantidas apenas localmente fora do Git via `.gitignore`, 🛡️ INV-05).

---

## Vínculo com o Log #23 (`auditoria_tcc.md`)

O **Log #23** do `auditoria_tcc.md` documentou a validação geométrica sobre três padrões de layout em imagens HDR (`IMG_20261123_110102147_HDR.jpg`, `IMG_20261123_110117568_HDR.jpg` e `IMG_20261123_110341747.jpg`):
> A correspondência abaixo é **inferida pelo tipo de layout** (layout equivalente a), não pelo nome do arquivo. ⚠️ A confirmar pelo autor.

* **3 sub-tabelas separadas por espaço em branco:** layout equivalente a `Outra_ficha_de_controle_semanal.jpeg`.
* **4 sub-tabelas fundidas em grade contínua (separadas pela âncora `GAIOLA`):** layout equivalente a `Ficha_de_controle_semanal_2.jpeg` e `Ficha_de _controle_semanal.jpeg`.
* **Tabela única contínua de 25 linhas rotacionada a 180° (`IMG_20261123_110341747.jpg`):** ainda **não está presente** neste diretório (verificar com o autor se será adicionada para os testes de auto-orientação T2.4).
