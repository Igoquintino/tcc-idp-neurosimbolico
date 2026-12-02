# Histórico de Auditoria do Projeto — TCC / CSBC 2027
**Projeto:** `tcc-idp-neurosimbolico`  
**Área:** Inteligência Artificial e Ciência de Dados (Processamento Inteligente de Documentos)  
**Instituição:** UFOPA  
**Alvo de Publicação:** CSBC 2027 (Manaus - Agosto/2027)  

---

## Estrutura de Diretórios Congelada (Referência Oficial)

```text
tcc-idp-neurosimbolico/
├── backend/
│   ├── app/
│   │   ├── main.py                  # API FastAPI (endpoints de upload, perfis e exportação CSV)
│   │   ├── schemas.py               # Modelos Pydantic (estrutura tipada e scores de confiança)
│   │   ├── pipeline/
│   │   │   ├── vision_grid.py       # OpenCV puro + classificador de orientação ONNX PP-LCNet_x1_0_doc_ori (D2 fechada no Log #34)
│   │   │   ├── extractors.py        # Roteador: OCR local via rapidocr-onnxruntime (det, cls e rec em ONNX) vs. VLM (contagem de riscos)
│   │   │   ├── symbolic_filter.py   # Camada clássica: Regex, Jaro-Winkler, TF-IDF e Regras JSON (sem auto-correção)
│   │   │   ├── jev_decider.py       # Integração Jev 1.14 via OpenRouter Decisions API (typesafe/jev-1.14) (decisão estruturada + probabilidades calibradas)
│   │   │   └── csv_exporter.py      # Exportação determinística para CSV compatível com Excel
│   ├── profiles/
│   │   └── zootecnia_controle_semanal.json  # Perfil JSON #01 (alvo do MVP 1)
│   ├── tests/
│   │   └── evaluate_metrics.py      # Cálculo de CER (jiwer), TEC, Precisão, Revocação e F1-Score para o artigo
│   ├── requirements.txt
│   └── Dockerfile                   # Imagem leve (Python slim + ONNX Runtime, < 512MB RAM)
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   │   ├── ProfileSelector.jsx  # Seletor de Perfil JSON (Dropdown)
│   │   │   ├── ImageUpload.jsx      # Upload / visualização da ficha com zoom
│   │   │   └── AuditTable.jsx       # Grade Human-in-the-Loop (destaca alertas e baixa confiança)
│   │   ├── styles/
│   │   │   └── main.css             # CSS puro modularizado e limpo
│   │   ├── App.jsx
│   │   └── main.jsx
│   └── package.json
└── docker-compose.yml
```

---

## Nota de Referência — Tipos de Pergunta na OpenRouter Decisions API (Jev 1.14)

Na integração com o modelo `typesafe/jev-1.14` (`POST https://openrouter.ai/api/alpha/decisions`), cada item de `questions` utiliza um dos três tipos suportados pela API:
* **`noul`:** avalia a verossimilhança/confiança calibrada de uma afirmação ou leitura proposta (retorna probabilidade contínua em `answers[q].noul`, utilizada pelo pipeline para calibrar `confidence` das linhas sinalizadas).
* **`choice`:** seleciona uma alternativa discreta dentre um conjunto finito de opções definidas na pergunta (também devolve `probabilities` por opção).
* **`score`:** classifica a resposta numa escala ordinal definida pela lista de critérios informada na pergunta.

---

## Registros Cronológicos de Auditoria

### Log #01
* **Data:** 19/11/2026
* **Dia da semana:** Quinta-feira
* **Hora:** 12h49
* **Status:** Inicialização da orientação
* **Acrescentado:**
  * Definição do escopo de orientação na área de Inteligência Artificial e Dados.
  * Estabelecimento das 5 diretrizes de trabalho (fidelidade estrita ao conteúdo trazido pelo aluno, direcionamento de ferramentas/produtos, tomada de decisão baseada em perguntas objetivas, manutenção de auditoria cronológica e uso de exemplos apenas como referência para validação de pesquisa).
  * Envio das 4 perguntas iniciais de diagnóstico (Problema, Dados, Entregável e Restrições).
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Nenhum item.

---

### Log #02
* **Data:** 19/11/2026
* **Dia da semana:** Quinta-feira
* **Hora:** 13h47
* **Status:** Diagnóstico inicial concluído; definição de escopo preliminar e arquitetura de baixo custo
* **Acrescentado:**
  * **Problema definido:** Digitalização e estruturação de documentos físicos manuscritos (tabelas numéricas e formulários) que hoje são transcritos manualmente para planilhas.
  * **Fonte de dados definida:** Dados reais do laboratório de Zootecnia da UFOPA (pesquisas com codornas — tabelas numéricas com inteiros/decimais de mestrando e graduandos, além de possibilidade futura de formulários qualitativos).
  * **Produto definido:** Aplicação Web em nuvem (custo zero / tier gratuito) com interface simples para upload, conferência e exportação em **CSV** compatível com Excel.
  * **Meta acadêmica:** Desenvolvimento de protótipo funcional no próximo semestre para submissão de artigo científico em evento da **SBC (Sociedade Brasileira de Computação)** em coorientação com o Prof. Sandro.
  * **Parecer do orientador:** Recomendação de priorizar inicialmente os dados tabulares numéricos das codornas para viabilizar métricas objetivas (acurácia de extração e ganho de tempo) dentro do prazo de um semestre, deixando formulários qualitativos como segunda etapa ou extensão.
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Nenhum item.

---

### Log #03
* **Data:** 19/11/2026
* **Dia da semana:** Quinta-feira
* **Hora:** 17h11
* **Status:** Definição da stack tecnológica, arquitetura de validação e meta de publicação (CSBC 2027)
* **Acrescentado:**
  * **Stack definida:** Frontend em **React + Vite**; Backend em **Python** conteinerizado com **Docker**.
  * **Proposta de pipeline trazida pelo aluno:** `Imagem -> OCR -> Modelo JEV (System one model) -> LLM -> CSV`.
  * **Estrutura física dos documentos detalhada:** Tabelas padronizadas com colunas nomeadas e linhas numeradas, preenchidas majoritariamente à mão (cursiva) com inteiros e decimais, além de metadados opcionais ("informações especiais" como data e descrição de experimento).
  * **Alvo de publicação definido:** **CSBC (Congresso da Sociedade Brasileira de Computação)** em Manaus (agosto de 2027), com abertura para eventos anteriores da SBC caso surjam oportunidades.
  * **Critérios de sucesso definidos pelos stakeholders:** Redução drástica do volume de papel acumulado (demanda da professora) e precisão próxima a 100% com confiabilidade para evitar conferência manual exaustiva (demanda do mestrando).
  * **Parecer e decisões do orientador:**
    * Manter o container Docker leve para compatibilidade com tiers gratuitos de nuvem.
    * Adoção do fluxo *Human-in-the-Loop* focado apenas em células de baixa confiança/fora de faixa para atender à exigência de confiabilidade do mestrando.
    * Uso do fluxo atual do mestrando (manual + ChatGPT) como *baseline* comparativo para o artigo.
    * Solicitação de fundamentação/referência sobre o modelo "JEV" antes de fixá-lo na arquitetura.
* **Modificado:** Escopo técnico refinado de "aplicação web genérica" para arquitetura específica React/Vite + Python/Docker com validação orientada a domínio.
* **Deletado / Descartado:** Nenhum item.

---

### Log #04
* **Data:** 19/11/2026
* **Dia da semana:** Quinta-feira
* **Hora:** 17h44
* **Status:** Análise crítica do modelo Jev (TypeSafe AI) e engenharia reversa do esquema real de dados da Zootecnia
* **Acrescentado:**
  * **Parecer sobre o Jev (`typesafe.ai`):** Validado como motor de decisão estruturada e calibração de confiança (*RLCD*), mas identificado que **não processa imagens** (exige OCR/VLM prévio) e **não gera texto livre**.
  * **Análise da planilha real (`DADOS QUALIDADE - Ana Cláudia.xlsx`):** Mapeadas as 11 colunas brutas de entrada manual (`Gaiola/ID`, `trata`, `Peso Ovo`, `GE`, `Pes Gem`, `Pes Cas`, `Esp 1..3`, `Alt Alb`, `cor gem`, `Alt gema`) e as 6 colunas derivadas por fórmulas no Excel (`Pes Alb`, `Média Espes`, `% Gema`, `% Casca`, `% Alb`, `Unid Haugh`).
  * **Mecanismo de validação cruzada:** Definido o uso das restrições físicas/matemáticas entre `Peso Ovo`, `Pes Gem` e `Pes Cas` como camada determinística de detecção de erros de OCR antes da revisão humana.
* **Modificado:**
  * **Arquitetura do pipeline:** Ajustada de `OCR -> Jev -> LLM -> CSV` para `OCR/VLM -> Camada Semântica (Jev + Regras de Domínio Python) -> Human-in-the-Loop -> Exportação Determinística CSV (Python)`, removendo a LLM final para evitar alucinações e latência desnecessária.
* **Deletado / Descartado:** Uso de LLM generativa na etapa final de formatação do CSV.

---

### Log #05
* **Data:** 19/11/2026
* **Dia da semana:** Quinta-feira
* **Hora:** 18h14
* **Status:** Análise de imagem real da ficha de campo (`exemplo_table_cordonas.jpeg`) e redefinição da etapa de visão computacional
* **Acrescentado:**
  * **Evidência visual analisada (`exemplo_table_cordonas.jpeg`):** Ficha impressa intitulada *"FICHA DO CONTROLE DIÁRIO DO MANEJO DAS CODORNAS"*, contendo metadados superiores (`DATA: 30/01/26`), 33 linhas numeradas (`GAIOLA 01` a `33`), colunas (`Nº AVES`, `OVOS INT`, `OVOS QUEB`, `Nº AVES MORTAS`) e campo inferior (`OBS:`).
  * **Descoberta crítica de domínio:** O preenchimento de contagem de ovos utiliza **notação gráfica acumulativa em formato de quadrado** (1 traço = 1 ovo, até 4 traços formando um quadrado fechado `□` = 4 ovos) em vez de algarismos arábicos.
  * **Nova regra preliminar de validação biológica:** Restrição `OVOS INT + OVOS QUEB <= Nº AVES` por gaiola para detecção automática de anomalias de leitura.
  * **Etapa de Visão Computacional (OpenCV):** Adicionada etapa determinística de correção de perspectiva, recorte de células pela grade e detecção de células vazias por densidade de pixels antes da chamada aos modelos de IA.
* **Modificado:**
  * **Camada de extração visual:** Substituição da ideia de "OCR tradicional puro" por uma abordagem híbrida **OpenCV (segmentação de grade e detecção de vazios) + VLM (leitura de dígitos manuscritos e contagem de riscos/quadrados)**, mantendo o **Jev** na camada de decisão semântica estruturada e calibração de confiança.
* **Deletado / Descartado:** Uso exclusivo de OCR convencional (Tesseract/EasyOCR) como único extrator visual, devido à incapacidade de interpretar marcas de contagem em quadrado e células vazias.

---

### Log #06
* **Data:** 19/11/2026
* **Dia da semana:** Quinta-feira
* **Hora:** 18h25
* **Status:** Consultoria metodológica sobre algoritmos clássicos/simbólicos para semântica e eficiência do pipeline
* **Acrescentado:**
  * **Fundamentação Neuro-Simbólica:** Incorporação de algoritmos clássicos determinísticos ao pipeline sequencial para aumentar eficiência, reduzir chamadas de IA e fortalecer a contribuição científica para o CSBC 2027:
    1. *Distância de Edição (Levenshtein / Jaro-Winkler)* para alinhamento aproximado de cabeçalhos e códigos de tratamento.
    2. *Autômatos Finitos / Regex* para validação sintática estrita de datas, identificadores de gaiola e números decimais.
    3. *Dicionário Ontológico / Tabela de Sinônimos* para normalização semântica de abreviações entre fichas e planilhas (ex.: `Peso Ovo` ↔ `Pov`).
    4. *Regras de Produção Determinísticas (Forward Chaining)* para validação biológica/física antes da inferência probabilística.
* **Modificado:**
  * **Fluxo sequencial refinado:** Inserida a camada simbólica determinística entre a extração visual (VLM) e a decisão calibrada (Jev), evitando acionamento desnecessário de modelos neurais em dados já validados matematicamente.
* **Deletado / Descartado:** Nenhum item.

---

### Log #07
* **Data:** 19/11/2026
* **Dia da semana:** Quinta-feira
* **Hora:** 18h38
* **Status:** Definição de generalização arquitetural (*Schema-Driven*) e detalhamento técnico do algoritmo TF-IDF
* **Acrescentado:**
  * **Padrão Arquitetural *Schema-Driven*:** Decisão de manter o motor de processamento simbólico e neural (OpenCV, Regex, Jaro-Winkler, TF-IDF, Motor de Regras e Jev) 100% agnóstico ao domínio, isolando regras específicas (Zootecnia, Saúde, Agro) em arquivos externos de configuração (Perfis JSON/YAML).
  * **Especificação do algoritmo TF-IDF + Similaridade de Cosseno:** Definido seu papel no pipeline para categorização de formulários qualitativos (respostas textuais abertas), padronização do campo `OBS:` das fichas de manejo e alinhamento de cabeçalhos descritivos longos.
* **Modificado:**
  * **Escopo da contribuição de engenharia:** Elevado de um extrator específico para Zootecnia para um framework configurável multi-domínio validado por meio de estudo de caso real na UFOPA.
* **Deletado / Descartado:** Hardcoding de regras específicas de codornas diretamente na lógica central do backend Python.

---

### Log #08
* **Data:** 19/11/2026
* **Dia da semana:** Quinta-feira
* **Hora:** 18h47
* **Status:** Validação do entendimento arquitetural (*Schema-Driven* via JSON de domínio) pelo aluno
* **Acrescentado:**
  * **Consolidação do papel dos Perfis JSON:** Confirmado que o desenvolvedor parametriza as características práticas de cada domínio em arquivos JSON externos, permitindo que o motor híbrido (simbólico + neural) opere com máxima eficiência em diferentes áreas (Zootecnia, Saúde, Agro) sem alteração no código-fonte do backend.
  * **Visão de evolução de produto:** Possibilidade de gerar esses perfis JSON dinamicamente via interface React no futuro para usuários finais de outras áreas.
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Nenhum item.

---

### Log #09
* **Data:** 19/11/2026
* **Dia da semana:** Quinta-feira
* **Hora:** 18h50
* **Status:** Definição da arquitetura de interface web (UX) para operação e configuração de perfis JSON
* **Acrescentado:**
  * **Separação de fluxos na interface React:**
    * *Fluxo de Operação Diária (`/`):* Seletor (Dropdown) de perfis pré-configurados, upload de imagem, grade de conferência *Human-in-the-Loop* com destaque de alertas e exportação em CSV (ocultando a complexidade técnica do JSON do usuário final).
    * *Fluxo de Configuração (`/perfis`):* Formulário visual guiado onde o próprio frontend converte os campos preenchidos em JSON estruturado para o backend, acompanhado de opção avançada (`Importar/Exportar JSON`) para uso do desenvolvedor.
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Ideia de exigir que o usuário final escreva texto livre ou manipule arquivos JSON manualmente na operação diária.

---

### Log #10
* **Data:** 20/11/2026
* **Dia da semana:** Sexta-feira
* **Hora:** 17h12
* **Status:** Avaliação técnica sobre viabilidade de Redes Neurais Convolucionais (CNNs) no escopo do TCC
* **Acrescentado:**
  * **Parecer sobre Redes Neurais Convolucionais (CNNs):** Análise de vantagens (custo zero de inferência, baixa latência por célula) e desvantagens (necessidade de grande volume de dados rotulados, dificuldade com decimais/textos livres, quebra da generalização *Schema-Driven* e consumo de RAM em Docker gratuito).
  * **Recomendação metodológica:** Não adotar CNN como motor único do sistema; manter o pipeline híbrido generalizável (`OpenCV + VLM + Camada Simbólica + Jev`) como arquitetura principal e considerar uma CNN leve (via ONNX) apenas como possível modelo de comparação experimental (*ablation study*) para contagem de riscos no artigo do CSBC 2027.
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Nenhum item.

---

### Log #11
* **Data:** 20/11/2026
* **Dia da semana:** Sexta-feira
* **Hora:** 17h21
* **Status:** Análise crítica de referencial bibliográfico (Carvalho, Santana & Calixto, 2026) e consolidação de salvaguardas técnicas e éticas
* **Acrescentado:**
  * **Referência bibliográfica incorporada:** Carvalho, Santana e Calixto (2026) sobre limitações de EasyOCR, TrOCR, pré-processamento OpenCV e pós-processamento lexical em manuscritos brasileiros.
  * **Métrica formal de avaliação:** Adoção da **Taxa de Erro de Caractere (CER)** (biblioteca `jiwer`) somada à acurácia por campo numérico para avaliação quantitativa do TCC/artigo.
  * **Requisito arquitetural de privacidade (LGPD):** Envio exclusivo de recortes celulares anônimos para APIs externas, mantendo metadados identificáveis localmente.
* **Modificado:**
  * **Escopo do OpenCV no pipeline:** Restrito estritamente à correção geométrica, recorte de grade e detecção de células vazias, vetando operações morfológicas de dilatação sobre traços manuscritos para evitar fusão de caracteres.
* **Deletado / Descartado:** Uso de substituição automática por dicionário genérico em campos textuais (`OBS:` / qualitativos), devido ao risco comprovado de introduzir erros semânticos silenciosos.

---

### Log #12
* **Data:** 20/11/2026
* **Dia da semana:** Sexta-feira
* **Hora:** 17h45
* **Status:** Análise comparativa de segundo referencial bibliográfico (Ferreira, 2025) e consolidação das métricas de validação
* **Acrescentado:**
  * **Referência bibliográfica incorporada:** Ferreira (2025) — estudo sobre OCR (`EasyOCR`), `Regex` e `NER` em cartões de visita comerciais (TEC de 75,79%), servindo como contraponto empírico para justificar nossa arquitetura neuro-simbólica orientada por grade e esquema JSON.
  * **Conjunto oficial de métricas do TCC/Artigo consolidado:**
    * *Nível de caractere:* **CER** (*Character Error Rate*, via `jiwer`).
    * *Nível de campo/célula:* **TEC** (Taxa de Extração Correta), **Precisão, Revocação e F1-Score** por coluna.
    * *Nível operacional:* Tempo médio de transcrição + revisão humana vs. baseline manual/ChatGPT do mestrando.
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Nenhum item.

---

### Log #13
* **Data:** 20/11/2026
* **Dia da semana:** Sexta-feira
* **Hora:** 17h58
* **Status:** Análise crítica do terceiro referencial bibliográfico (Santana, 2025 - UNESP) e encerramento da fase inicial de levantamento teórico
* **Acrescentado:**
  * **Referência bibliográfica incorporada:** Santana (2025) — Relatório de Pós-Doutorado (UNESP) sobre extração hierárquica de documentos digitalizados.
  * **Técnicas aproveitadas do relatório para o nosso pipeline:**
    1. *Histograma de projeção vertical* sobre imagem binarizada (Otsu) para detecção de limites de tinta e limpeza de bordas de célula sem Deep Learning.
    2. *Heurística geométrica por posição relativa* para localização determinística de cabeçalhos/rodapés (`DATA:` e `OBS:`).
    3. *Ciclo virtuoso de rotulação via MVP Web Human-in-the-Loop*: armazenamento das correções feitas pelo usuário na interface React para compor o dataset validado do artigo.
  * **Consolidação do tripé bibliográfico para o CSBC 2027:** Carvalho et al. (2026), Ferreira (2025) e Santana (2025).
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Adoção de modelos pesados de Deep Learning supervisionado para detecção de layout (*Faster R-CNN*, *GCNs*), descartados devido à baixa generalização sem grandes volumes de dados rotulados (48% IoU em dados reais segundo Santana, 2025).

---

### Log #14
* **Data:** 20/11/2026
* **Dia da semana:** Sexta-feira
* **Hora:** 18h18
* **Status:** Avaliação técnica e aprovação condicional do **PaddleOCR (v3.7.0)** como motor principal de extração óptica local
* **Acrescentado:**
  * **Motor de OCR definido:** Adoção do **`PP-OCRv6` (`tiny`/`small`) executado via `ONNX Runtime`** para leitura local de dígitos manuscritos e cabeçalhos (garantindo custo zero de API, baixo consumo de RAM em Docker gratuito e conformidade com a LGPD), aliado ao **`PP-StructureV3`** para apoio na detecção de coordenadas de células tabulares.
  * **Roteamento condicional guiado pelo Perfil JSON:** Separação entre células numéricas padrão (processadas localmente pelo `PP-OCRv6`) e células de notação gráfica (`contagem_quadrado` na ficha de manejo), direcionadas a VLM/heurística dedicada.
* **Modificado:**
  * **Camada de extração visual:** Consolidada como arquitetura híbrida **OpenCV / PP-StructureV3 + PP-OCRv6 (ONNX local) + VLM seletiva**, substituindo definitivamente EasyOCR e Tesseract.
* **Deletado / Descartado:** Instalação completa do framework PaddlePaddle pesado ou do modelo `PaddleOCR-VL-1.6 (0.9B)` dentro do container Docker de produção gratuita, para evitar estouro de memória RAM.

---

### Log #15
* **Data:** 23/11/2026
* **Dia da semana:** Segunda-feira
* **Hora:** 14h18
* **Status:** Análise de 4 novas imagens reais de fichas semanais (`Controle_semanal_do_mestrado.jpg`, `Ficha_de_controle_semanal.jpeg`, `Ficha_de_controle_semanal_2.jpg`, `Outra_ficha_de_controle_semanal.jpeg`) e identificação de 5 requisitos críticos de campo
* **Acrescentado:**
  * **Mapeamento de layouts multi-bloco:** Identificado que fichas semanais contêm 3 a 4 sub-tabelas empilhadas por página.
  * **Mapeamento de metadados periféricos:** Datas escritas verticalmente na margem esquerda fora da grade e valores de `Ração Fornecida` posicionados acima de cada sub-tabela.
  * **Variantes da notação de 5 ovos:** Confirmadas duas representações gráficas para 5 ovos — quadrado com diagonal (`⧄` / `⧅`) e quadrado seguido de traço (`□ |`), além de sub-agrupamentos em duas colunas dentro da mesma célula.
  * **Tratamento de unidades e rasuras:** Identificada mistura de unidades nas células (`23g`, `1,346 Kg`), erro humano de escala (`785 Kg` representando gramas) e rasuras fortes com valor corrigido escrito fora da borda direita da tabela.
  * **Novos mecanismos no motor genérico:** Inclusão de *padding*/varredura de margem no recorte OpenCV, sanitizador numérico de unidades via Regex e detector de rasura por densidade de pixels.
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Nenhum item.

---

### Log #16
* **Data:** 23/11/2026
* **Dia da semana:** Segunda-feira
* **Hora:** 14h33
* **Status:** Refinamento das regras de negócio de contagem de riscos (múltiplos subgrupos e acúmulo entre dias)
* **Acrescentado:**
  * **Semântica de múltiplos grupos na célula:** Documentado que 2 ou 3 colunas internas de riscos dentro de uma mesma célula representam coletas em turnos distintos (manhã/tarde) ou acúmulo de dias anteriores esquecidos, devendo ser contabilizados como **somatória total** ($\sum \text{grupos}$).
  * **Níveis de severidade no Motor de Regras JSON:** Separação entre `"erro"` (bloqueante) e `"aviso"` (informativo / *soft warning*).
* **Modificado:**
  * **Regra biológica `OVOS_INT + OVOS_QUEB <= N_AVES`:** Alterada de regra de bloqueio rígido para **alerta informativo (`soft warning`)**, garantindo que contagens acumuladas de dias anteriores não sejam barradas pelo sistema.
* **Deletado / Descartado:** Bloqueio determinístico de células onde a quantidade de ovos ultrapassa o número de aves da gaiola.

---

### Log #17
* **Data:** 23/11/2026
* **Dia da semana:** Segunda-feira
* **Hora:** 14h58
* **Status:** Fechamento do escopo do MVP 1, definição da diretriz de não auto-correção e entrega da arquitetura + Perfil JSON #01
* **Acrescentado:**
  * **Alvo oficial do MVP 1 definido:** `Ficha_de_controle_semanal.jpeg`, com expansão posterior de outros modelos via adição de novos arquivos JSON.
  * **Diretriz de fidelidade de dados:** Proibição de alteração/correção automática silenciosa de valores transcritos (`"auto_correct": false`); inconsistências de unidade, escala ou contagem geram exclusivamente alertas visuais para revisão humana.
  * **Especificação completa do repositório (`tcc-idp-neurosimbolico/`) e do Perfil JSON #01 (`zootecnia_controle_semanal.json`):** Contemplando multi-blocos, extração de datas verticais na margem esquerda, somatória de múltiplos subgrupos de riscos na mesma célula e regras de severidade `"warning"`.
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Nenhum item.

---

### Log #18
* **Data:** 23/11/2026
* **Dia da semana:** Segunda-feira
* **Hora:** 15h44
* **Status:** Criação física da estrutura de diretórios pelo aluno e congelamento oficial da arquitetura de arquivos
* **Acrescentado:**
  * **Congelamento da árvore de diretórios e nomes de arquivos (`tcc-idp-neurosimbolico/`):** Todos os caminhos e arquivos (`backend/app/main.py`, `schemas.py`, `vision_grid.py`, `extractors.py`, `symbolic_filter.py`, `jev_decider.py`, `csv_exporter.py`, `profiles/zootecnia_controle_semanal.json`, `tests/evaluate_metrics.py`, `requirements.txt`, `Dockerfile`, `frontend/src/...` e `docker-compose.yml`) estão oficialmente fixados como padrão permanente do projeto.
  * **Compilação consolidada da auditoria:** Histórico completo de Logs #01 a #18 reunido e documentado.
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Nenhum item.

---

### Log #19
* **Data:** 23/11/2026 | **Dia:** Segunda-feira | **Hora:** 18h06
* **Status:** Documentação completa do pipeline técnico e fluxograma ponta a ponta (`pipeline_tcc.md`) finalizada
* **Acrescentado:**
  * Criação do documento mestre **`pipeline_tcc.md`** contendo premissas arquiteturais, fluxograma completo (da foto manuscrita ao CSV e métricas do artigo), especificação técnica mapeada 1-para-1 aos arquivos congelados do repositório e matriz comparativa de justificativas técnicas e científicas.
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Nenhum item.

### Log #20
* **Data:** 23/11/2026 | **Dia:** Segunda-feira | **Hora:** 18h20
* **Status:** Atualização do provedor/versão do modelo Jev (`1.14` via OpenRouter) e abertura do levantamento de versionamento rigoroso para o TCC
* **Acrescentado:**
  * **Versão e provedor do modelo de decisão fixados:** **Jev 1.14** consumido via **OpenRouter API** (pago, custo residual).
  * **Requisito formal de reprodutibilidade:** Criação da matriz de versionamento exato (`X.Y.Z`) de todas as ferramentas, modelos e bibliotecas para documentação oficial no `pipeline_tcc.md` e no TCC/artigo CSBC 2027.
* **Modificado:**
  * **Integração do módulo `backend/app/pipeline/jev_decider.py`:** Alterada de integração direta com a plataforma TypeSafe AI (`TYPESAFE_API_KEY`) para integração via **OpenRouter API (`OPENROUTER_API_KEY`)** apontando explicitamente para o modelo **Jev 1.14**.
* **Deletado / Descartado:** Dependência de liberação na fila de espera (*Early Access*) direta da TypeSafe AI.

### Log #21
* **Data:** 23/11/2026 | **Dia:** Segunda-feira | **Hora:** 18h24
* **Status:** Fixação das versões exatas do ambiente base de execução (Python, Node.js e Docker)
* **Acrescentado:**
  * **Versões oficiais de runtime e infraestrutura registradas:** `Python 3.12.3`, `Node.js v24.15.0` e `Docker 29.9.3 (build 5457199)`.
  * **Imagem base definida para o `backend/Dockerfile`:** `python:3.12.3-slim` (espelhando o ambiente local do aluno para reprodutibilidade científica).
* **Modificado:**
  * **Matriz de versionamento do TCC:** Atualizada com os três componentes base fixados; bibliotecas Python/JS marcadas para congelamento determinístico via `pip freeze` e `package.json`.
* **Deletado / Descartado:** Nenhum item.

### Log #22
* **Data:** 23/11/2026 | **Dia:** Segunda-feira | **Hora:** 18h31
* **Status:** Estabelecimento das diretrizes técnicas e científicas para seleção da VLM gratuita em nuvem
* **Acrescentado:**
  * **6 critérios formais de seleção de VLM para o módulo `extractors.py`:** (1) preservação de detalhes finos para traços de caneta/quadrados, (2) limites RPM/RPD e suporte a multi-imagem (*batching*), (3) suporte a *few-shot* visual e saída JSON estruturada, (4) ID de versão fixo para reprodutibilidade no CSBC 2027, (5) política de retenção de dados / LGPD e (6) compatibilidade de API e latência.
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Nenhum item.

### Log #23
* **Data:** 24/11/2026 | **Dia:** Terça-feira | **Hora:** 00h45
* **Status:** Validação geométrica sobre imagens HDR reais (`IMG_20261123_110102147_HDR.jpg`, `IMG_20261123_110117568_HDR.jpg`, `IMG_20261123_110341747.jpg`) e consolidação da lógica de segmentação multi-layout
* **Acrescentado:**
  * **Evidências visuais em alta resolução incorporadas:**
    * `IMG_20261123_110102147_HDR.jpg` (3 tabelas separadas por espaço em branco com cabeçalhos individuais).
    * `IMG_20261123_110117568_HDR.jpg` (4 sub-tabelas fundidas em grade contínua sem espaço em branco intermediário, separadas apenas pela linha de cabeçalho `GAIOLA`).
    * `IMG_20261123_110341747.jpg` (tabela única contínua de 25 linhas capturada com rotação de 180°).
  * **Especificação fechada do algoritmo de `vision_grid.py`:** Auto-orientação ($0^\circ, 90^\circ, 180^\circ, 270^\circ$), fatiamento matricial global por linhas horizontais/verticais, quebra lógica de blocos via detecção da âncora `"GAIOLA"` na Coluna 0 e varredura espacial relativa (topo e margem lateral esquerda) para metadados periféricos.
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Qualquer abordagem baseada na detecção de contornos externos isolados de tabela para separar sub-blocos, devido à existência de sub-tabelas fundidas em grade única.

### Log #24
* **Data:** 24/11/2026 | **Dia:** Terça-feira | **Hora:** 01h02
* **Status:** Atualização do documento mestre `pipeline_tcc.md` com versionamento exato, provedor OpenRouter para Jev `1.14` e lógica multi-layout
* **Acrescentado:**
  * **Atualização completa do `pipeline_tcc.md`:** Inclusão da **Matriz Oficial de Versionamento** (`Python 3.12.3`, `Node.js v24.15.0`, `Docker 29.9.3 build 5457199`, `Jev 1.14 via OpenRouter API`, `PaddleOCR 3.7.0`).
  * **Provedor VLM em estudo registrado:** **Cloudflare Workers AI** incluída como plataforma candidata em avaliação pelo aluno para o extrator `vlm_tally`.
  * **Detalhamento técnico da Etapa 2 (`vision_grid.py`):** Documentadas formalmente a auto-orientação, o fatiamento atômico global por linhas horizontais/verticais e a quebra lógica por âncora semântica `"GAIOLA"`.
  * **Decisão de processo:** Confirmado pelo aluno que a codificação só iniciará após o fechamento completo de todos os detalhes do `pipeline_tcc.md`.
* **Modificado:**
  * **Provedor do Jev `1.14`:** Atualizado no fluxograma e na especificação do `jev_decider.py` para **OpenRouter API** (já testado e validado com sucesso pelo aluno).
* **Deletado / Descartado:** Nenhum item.

### Log #25
* **Data:** 24/11/2026 | **Dia:** Terça-feira | **Hora:** 13h59
* **Status:** Aprovação da VLM oficial (`@cf/google/gemma-4-26b-a4b-it` via Cloudflare Workers AI) e consolidação dos requisitos de privacidade e determinismo
* **Acrescentado:**
  * **Modelo VLM oficial fixado (`vlm_tally`):** `@cf/google/gemma-4-26b-a4b-it` na **Cloudflare Workers AI** (plano gratuito de 10.000 Neurons/dia, limite de 300 RPM, latência média de ~1–3s e suporte a *batching* multi-imagem).
  * **Parâmetros de execução determinística:** Uso de `temperature: 0` (ou `0.1`), `seed` fixo e estratégia de *few-shot* em lote por sub-tabela para economia de Neurons.
  * **Conformidade LGPD formalizada:** Registro da política padrão *Zero Data Retention* e de não treinamento com conteúdo do cliente da Cloudflare Workers AI como respaldo ético/legal para o artigo do CSBC 2027.
  * **Unificação de cliente HTTP/SDK:** Adoção do endpoint compatível com OpenAI (`https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1`).
* **Modificado:**
  * **Especificação da camada VLM (`backend/app/pipeline/extractors.py`):** Atualizada de "em estudo" para especificação fechada com `@cf/google/gemma-4-26b-a4b-it`.
* **Deletado / Descartado:** Candidatos com alto consumo de tokens de raciocínio interno (ex.: `@cf/qwen/qwen3.8-27b` com `reasoning_effort: xhigh` padrão) e modelos restritos ao plano pago (*Workers Paid plan*).

### Log #26
* **Data:** 24/11/2026 | **Dia:** Terça-feira | **Hora:** 14h01
* **Status:** Revisão de completude do pipeline final e alinhamento técnico de protocolo da API do Jev `1.14`
* **Acrescentado:**
  * **Diagnóstico de prontidão do pipeline:** Confirmado que todas as camadas arquiteturais, versões base e modelos de IA estão definidos.
  * **Cliente HTTP unificado definido:** Adoção de `httpx` para comunicação direta com a *Decisions API* do OpenRouter (`typesafe/jev-1.14`) e com o endpoint compatível da Cloudflare Workers AI (`@cf/google/gemma-4-26b-a4b-it`), mantendo baixo consumo de RAM no container Docker.
* **Modificado:**
  * **Protocolo de integração do `backend/app/pipeline/jev_decider.py`:** Refinado de endpoint genérico de *Chat Completions* para a *Decisions API* estruturada do OpenRouter (`/api/alpha/decisions`), garantindo a captura nativa de `choice`, `probabilities` e `confidence`.
* **Deletado / Descartado:** Nenhum item.

### Log #27
* **Data:** 24/11/2026 | **Dia:** Terça-feira | **Hora:** 14h08
* **Status:** Conclusão definitiva do documento mestre `pipeline_tcc.md` e encerramento da fase de especificação arquitetural
* **Acrescentado:**
  * **Contrato real da API do Jev `1.14` registrado:** Endpoint `POST https://openrouter.ai/api/alpha/decisions` com `"model": "typesafe/jev-1.14"`, payload baseado em `"state"` e `"questions"` (`type`, `instructions`, `criteria`), validado empiricamente pelo aluno.
  * **VLM oficial incorporada ao `pipeline_tcc.md`:** `@cf/google/gemma-4-26b-a4b-it` (Cloudflare Workers AI, $10.000\text{ Neurons/dia}$, $300\text{ RPM}$, `temperature: 0`, `seed` fixo e política contratual de *Zero Data Retention*).
  * **Dualidade de exportação CSV (`csv_exporter.py`):** Definido `"layout_papel"` como modo padrão (cabeçalho de metadados `Data` / `Grupo` por sub-bloco, fiel à ficha física) e `"tabular_tidy"` como modo opcional para análises estatísticas em séries temporais no Excel.
* **Modificado:**
  * **Documento `pipeline_tcc.md`:** Consolidado em sua versão final completa, eliminando todas as pendências de versionamento e especificação de API.
* **Deletado / Descartado:** Nenhum item.

### Log #28
* **Data:** 24/11/2026 | **Dia:** Terça-feira | **Hora:** 14h16
* **Status:** Correção da regra de contagem de linhas nos perfis JSON (`row_mode: "dynamic"`) para suportar tabelas de tamanho variável
* **Acrescentado:**
  * **Delimitadores dinâmicos de bloco (`vision_grid.py` e Perfis JSON):** Inclusão de `"row_mode": "dynamic"` e `"footer_anchors": ["OBS", "OBSERVAÇÕES"]`, permitindo que cada bloco colete linhas continuamente até encontrar uma nova âncora `"GAIOLA"`, uma linha de rodapé `"OBS"` ou o fim físico da grade.
* **Modificado:**
  * **Parâmetro `expected_rows_per_block` no Perfil JSON:** Alterado de valor fixo `9` para `null` (dinâmico) por padrão, garantindo compatibilidade nativa com fichas de 9, 25 e 33 linhas.
* **Deletado / Descartado:** Limite rígido de 9 linhas por sub-tabela na segmentação geométrica.

### Log #29
* **Data:** 24/11/2026 | **Dia:** Terça-feira | **Hora:** 14h25
* **Status:** Validação do arquivo `zootecnia_controle_semanal.json`, orientação de atualização pontual do `pipeline_tcc.md` e elaboração de síntese didática para apresentação ao coorientador
* **Acrescentado:**
  * **Validação do Perfil JSON #01 (`backend/profiles/zootecnia_controle_semanal.json`):** Arquivo revisado e aprovado pelo orientador, com recomendação de incluir apenas a chave `"export_mode": "layout_papel"` para alinhamento explícito com o `csv_exporter.py`.
  * **Instrução de atualização cirúrgica no `pipeline_tcc.md`:** Documentado o ajuste de `"row_mode": "dynamic"` nas Etapas 0 e 2 sem necessidade de reescrever o documento completo.
  * **Material de apresentação didática:** Elaborado resumo executivo em 5 etapas e estudo de caso ilustrativo (Gaiola 1 de `14/11/26`) para alinhamento presencial com o Prof. Sandro.
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Nenhum item.

### Log #30
* **Data:** 24/11/2026 | **Dia:** Terça-feira | **Hora:** 14h37
* **Status:** Consolidação incremental dos registros de auditoria (Logs #19 a #30) para atualização do arquivo `auditoria_tcc.md`
* **Acrescentado:**
  * **Bloco incremental de auditoria:** Reunião cronológica dos Logs #19 a #30 para incorporação direta no arquivo `auditoria_tcc.md` do repositório `tcc-idp-neurosimbolico/`.
* **Modificado:** Nenhum item.
* **Deletado / Descartado:** Nenhum item.

---

### Log #31
* **Data:** 25/11/2026 | **Dia:** Quarta-feira | **Hora:** 18h02 (horário do evento registrado; o texto deste log foi escrito em 26/11/2026, 00h20)
* **Status:** Registro da auditoria técnica (24/11/2026, commit base `b635bfe`) e das correções iniciais de saneamento e contratos (25/11/2026); decisões D1–D7 permanecem pendentes
* **Acrescentado:**
  * **Auditoria técnica completa (`docs/auditoria/01..06`, realizada em 24/11/2026 sobre o commit `b635bfe`):** Levantamento de diagnóstico de arquitetura, contratos de API, frontend, infraestrutura e backlog priorizado (73 tasks em F0–F9), identificando achados críticos (C1–C5), altos (A1–A7) e médios (M1–M12).
  * **Guia consolidado e governança de invariantes:** Criação de `agente.md` (invariantes `INV-01`…`INV-12`, matriz de complexidade e protocolo de sinalização) e de `docs/registro_modificacoes.md` (trilha cronológica de modificações).
  * **Imagens de teste:** Inclusão de 5 arquivos JPEG em `backend/docs/image/` (documentação de origem, consentimento e anonimização pendente na task T0.7).
* **Modificado (correções aplicadas em 25/11/2026):**
  * **Achado C1 (segredos expostos):** Chaves antigas revogadas e regeneradas pelo autor, mantidas exclusivamente no `.env`; `teste_api.py` atualizado para ler `OPENROUTER_API_KEY` do ambiente.
  * **Higiene de versionamento e container:** `.gitignore` corrigido (removida a regra que ignorava a si mesmo e adicionadas regras para `.env*` com exceção de `.env.example`, `backend/data/`, `backend/models/*.onnx`, `debug_overlay_*.jpg`, `frontend/.env*`, `.ruff_cache/`); `.dockerignore` inválido na raiz substituído por `backend/.dockerignore`; `COPY ./tests` removido do `backend/Dockerfile`; `.env.example` completado conforme `docs/auditoria/05`.
  * **Achados A1 / M5 / M6 (contratos):** `backend/app/schemas.py` atualizado para o contrato definido em `docs/auditoria/03_contratos_api.md` (§2).
* **Decisões pendentes (NÃO fechadas nesta etapa — aguardando definição com o orientador):**
  * **D1:** Runtime de OCR local (`rapidocr-onnxruntime` vs. pesos ONNX com pré/pós-processamento próprio vs. PaddleOCR completo).
  * **D2:** Remoção ou manutenção do `PP-StructureV3` frente à restrição de não usar PaddlePaddle (Log #14).
  * **D3:** Estratégia de persistência (arquivos JSON/JSONL vs. SQLite vs. Postgres).
  * **D4:** Modelo de execução (síncrono vs. `BackgroundTasks` + polling vs. fila).
  * **D5:** Alinhamento da versão do Python local (`.venv` em 3.13.16 vs. imagem `3.12.3`).
  * **D6:** Granularidade das chamadas ao Jev (por célula vs. por linha vs. por bloco).
  * **D7:** Formato regional do CSV (`;` + BOM vs. `,` + ponto).
* **Deletado / Descartado:** Nenhum item.

---

### Log #32
* **Data:** 27/11/2026 | **Dia:** Sexta-feira | **Hora:** 15h21
* **Status:** Fechamento das decisões **D1** (runtime de OCR local) e **D5** (versão do Python local); decisões **D2, D3, D4, D6 e D7** permanecem pendentes
* **Acrescentado:**
  * **Decisão D1 fechada — Runtime de OCR local:** Adoção oficial do **`rapidocr-onnxruntime`** como motor de OCR local, executando as etapas de detecção (`det`), classificação de orientação de texto (`cls`) e reconhecimento (`rec`) exclusivamente em **ONNX Runtime**, sem dependência do framework `paddlepaddle` (em conformidade com a restrição de memória RAM `< 512 MB` do Log #14, a privacidade/LGPD e a reprodutibilidade via pesos ONNX verificados por SHA-256). Desbloqueia as tasks `T0.4`, `T3.1` e `T3.2`.
  * **Decisão D5 fechada — Versão do Python (`T0.3` concluída):** Verificado e confirmado que o ambiente local do projeto conta exclusivamente com **`Python 3.12.3`** (`/usr/bin/python3 --version` e `.venv/bin/python --version` → `Python 3.12.3`), em paridade com a imagem base `python:3.12.3-slim` fixada no Log #21 (🛡️ INV-09). A limpeza e o recongelamento de `backend/requirements.txt` em Python 3.12.3 seguem nas tasks `T0.4` e `T9.1`.
* **Modificado:**
  * **Comentário da árvore congelada (`extractors.py`):** Atualizado neste documento para refletir o uso de `rapidocr-onnxruntime` (`det`, `cls` e `rec` em ONNX local), preservando todos os caminhos congelados do Log #18 (🛡️ INV-12).
  * **Documentos de auditoria e governança (`docs/auditoria/README.md`, `01`, `02`, `05`, `06` e `agente.md`):** Atualizados com o fechamento de **D1** e **D5**, marcação de `T0.3` como concluída e desbloqueio das dependências de `D1` no backlog.
* **Decisões ainda pendentes:** **D2** (`PP-StructureV3` vs. OpenCV puro + classificador de orientação ONNX), **D3** (persistência), **D4** (síncrono vs. assíncrono), **D6** (granularidade das chamadas ao Jev) e **D7** (formato regional do CSV).
* **Deletado / Descartado:** Qualquer dependência do framework `paddlepaddle` no runtime de OCR local; alternativa de migrar a matriz de versionamento do TCC para Python 3.13.

---

### Log #33
* **Data:** 27/11/2026 | **Dia:** Sexta-feira | **Hora:** 15h28
* **Status:** Atualização pontual do `pipeline_tcc.md` para refletir a decisão **D1** (`rapidocr-onnxruntime`); task `T9.5` permanece aberta aguardando **D2**, rotas finais e hashes SHA-256 dos pesos ONNX
* **Acrescentado:**
  * **Separação explícita na Matriz Oficial de Versionamento (`pipeline_tcc.md` §4):** Linha dedicada para **OCR Local** (`rapidocr-onnxruntime` — `det`, `cls` e `rec` em ONNX sem `paddlepaddle`, versão e hashes SHA-256 a fixar em `T0.4`/`T3.1`) e linha separada para **Estrutura / Orientação** (`PP-StructureV3` mantido como provisório até fechamento de **D2**).
* **Modificado:**
  * **Fluxograma (§2), Etapa 2 (quebra lógica por âncora), Etapa 3 (Rota A — `ppocr_onnx`) e Matriz de Decisão (§5) do `pipeline_tcc.md`:** Atualizados de `PP-OCRv6` para `rapidocr-onnxruntime` (`det`, `cls` e `rec` via `ONNX Runtime`, sem dependência do `paddlepaddle`), e incluído `rapidocr-onnxruntime` na lista de bibliotecas Python em consolidação (`Python 3.12.3`).
* **Deletado / Descartado:** Menções a `PP-OCRv6` como runtime direto nas seções de OCR local do `pipeline_tcc.md`.

---

### Log #34
* **Data:** 01/12/2026
* **Dia da semana:** Terça-feira
* **Hora:** 16h53
* **Status:** Fechamento da decisão **D2** (remoção do `PP-StructureV3` em favor de OpenCV puro + classificador de orientação ONNX `PP-LCNet_x1_0_doc_ori`), conclusão de **T2.4** (100% da Fase F2 — Visão concluída) e desbloqueio de `T9.5`; decisões **D3, D4, D6 e D7** permanecem pendentes
* **Acrescentado:**
  * **Decisão D2 fechada — Estrutura e Auto-orientação (Achados C4 e A2):** Aprovada pelo autor a remoção definitiva do `PP-StructureV3` (incompatível com a proibição de `paddlepaddle` do Log #14 e com o limite de RAM `< 512 MB`), adotando **OpenCV puro** para detecção de grades/tabelas/deskew/células e o classificador de orientação documental **`PP-LCNet_x1_0_doc_ori.onnx`** via `onnxruntime` (~6,47 MB, 4 classes `0°/90°/180°/270°`, URL imutável de commit `7330ab7039123e46af2dc03154b9969aa412c61d` e SHA-256 `af9a0a4f317ff0709ce752067807f819cb15d883f8ecad89f28df1c6ee2d9c92` fixados como role `doc_ori` em `backend/models/manifest.json`), combinado com fallback schema-driven de varredura `0°/90°/180°/270°` via OCR local (`use_cls=False`) orientado pelo título/âncora/aliases do perfil JSON.
  * **Acréscimos à árvore (preservando INV-12):** Criados `backend/app/pipeline/doc_orientation_onnx.py` (*lazy singleton* thread-safe desacoplado de `vision_grid.py`) e `backend/tests/test_doc_orientation_onnx.py`, implementados no commit `84a3738` (suíte completa: 267 testes passando; pico de RAM `< 512 MB` verificado em subprocesso limpo carregando `DocOrientationClassifier` + `OcrOnnxEngine` + `VisionGridProcessor` simultaneamente).
  * **Parâmetros schema-driven (`layout.vision`):** Inclusão de `auto_orientation_enabled` (`true`) e `orientation_confidence_threshold` (`0.70`) em `backend/profiles/profile.schema.json` e `backend/profiles/zootecnia_controle_semanal.json`.
* **Modificado:**
  * **Comentário da árvore congelada (`vision_grid.py`):** Atualizado neste documento para refletir OpenCV puro + classificador ONNX `PP-LCNet_x1_0_doc_ori`, sem mover ou renomear arquivos congelados (🛡️ INV-12).
  * **Documentos de governança e backlog (`agente.md`, `docs/auditoria/status_execucao.md`, `docs/auditoria/06_backlog_tasks.md`):** Atualizados com o fechamento de **D2**, conclusão de **T2.4** (Fase F2 11/11) e desbloqueio da task documental `T9.5`.
* **Decisões ainda pendentes:** **D3** (persistência), **D4** (síncrono vs. assíncrono), **D6** (granularidade das chamadas ao Jev) e **D7** (formato regional do CSV).
* **Deletado / Descartado:** Uso do `PP-StructureV3` como dependência de visão/orientação no pipeline.

---

### Log #35
* **Data:** 01/12/2026
* **Dia da semana:** Terça-feira
* **Hora:** 17h56
* **Status:** Validação empírica de `seed` e `response_format` na Cloudflare Workers AI (**Task `T3.7` / Achado `M12` concluídos — Fase F3 Extração 100% concluída: 8/8**)
* **Acrescentado:**
  * **Sondagem empírica real contra Cloudflare Workers AI (`POST .../ai/v1/chat/completions`, modelo `@cf/google/gemma-4-26b-a4b-it`, payload completo com `temperature=0.0`, `seed=42`, `response_format={"type":"json_object"}` e recorte sintético anônimo `□` = 4, respeitando 🛡️ INV-05 e 🛡️ INV-11):**
    * **Aceitação dos parâmetros:** as 3 execuções consecutivas retornaram **`HTTP 200`** (nenhuma rejeição HTTP 400 para `seed` ou `response_format`).
    * **Formato JSON:** as execuções 1 e 2 (`12719 ms` e `9932 ms`) devolveram JSON puro válido (`{"cells":[{"cell_id":"b1-r1-SYNTH_TALLY","total":4,"subgroups":[],"legible":true}]}`), acertando `total=4` sem necessidade de parser de cercas Markdown na saída.
    * **Limitações observadas para o artigo (🛡️ INV-09 / M12):** o endpoint retornou `system_fingerprint: null` e `IDENTICAL_ACROSS_3_RUNS: False` — a execução 3 (`19202 ms`) retornou `HTTP 200` com `content: ""` (indicando exaustão do orçamento anterior de `max_tokens=600` por tokens internos de raciocínio do modelo MoE), e as execuções 1 e 2 omitiram os elementos de `subgroups` (`[]`) espelhando o placeholder anterior do prompt. Confirma-se que `seed=42` + `temperature=0.0` atuam apenas como determinismo *best-effort* na inferência serverless em GPU da Cloudflare, reforçando a necessidade da validação simbólica (`VlmTallyItem`) e da revisão HITL.
* **Modificado:**
  * **Endurecimento cirúrgico em `backend/app/pipeline/vlm_client.py`:** `_SYSTEM_PROMPT` atualizado (sem termos de domínio, 🛡️ INV-04) para exemplificar `"subgroups":[4,3]` com instrução explícita de `sum(subgroups) == total` (mantendo a validação estrita sem auto-correção em `VlmTallyItem`, 🛡️ INV-02); orçamento `max_tokens` ampliado de `600` para `1200`; e tratamento de `HTTP 200` com `content` vazio/em branco convertido em retry com backoff exponencial até `HTTP_MAX_RETRIES`, emitindo `vlm_invalid_output` (`source="extractor"`) se persistir vazio (🛡️ INV-03).
* **Deletado / Descartado:** Suposição de determinismo estrito garantido por `seed` na Workers AI sem validação/retry na camada cliente.

---

### Log #36
* **Data:** 02/12/2026
* **Dia da semana:** Quarta-feira
* **Hora:** 11h33
* **Status:** Fechamento definitivo das decisões **D3, D4, D6 e D7** (100% das decisões **D1–D7** da auditoria agora fechadas), confirmação do autor sobre verificação **EXIF/GPS** das imagens locais e fechamento da Sessão **S20 (`T7.6` + `T7.7`)**
* **Acrescentado:**
  * **Decisão D3 fechada — Persistência:** Confirmada pelo autor a recomendação da auditoria: arquivos **JSON/JSONL em volume (`backend/data/jobs/{job_id}/`)**, sem banco de dados no MVP 1 (`status.json`, `result.json` atômico e `corrections.jsonl` append-only já implementados em `backend/app/services/storage.py`).
  * **Decisão D4 fechada — Síncrono × Assíncrono:** Confirmada pelo autor a recomendação da auditoria: processamento **assíncrono via FastAPI `BackgroundTasks` + *polling*** de `1,5 s` com *backoff* até `5 s` (`POST /api/documents` retornando `202 Accepted` + `job_id`, já implementado em `orchestrator.py` e `useJobPolling.js`).
  * **Decisão D6 fechada — Granularidade das chamadas ao Jev 1.14:** Confirmada pelo autor a recomendação da auditoria: **uma chamada por linha** com perguntas `noul` agrupadas, disparada **somente** para linhas com alerta ou baixa confiança (0 chamadas ao Jev em linhas limpas).
  * **Decisão D7 fechada — Formato regional do CSV:** Confirmada pelo autor a recomendação da auditoria: **UTF-8 com BOM, separador `;` e vírgula decimal `,`**, para abertura direta no Excel pt-BR sem assistente de importação.
  * **Verificação EXIF/GPS (🛡️ INV-05):** Re-verificado em 02/12/2026 via Pillow `getexif()` que todos os 5 JPEG locais em `backend/docs/image/` possuem `0` tags EXIF e `gps=False`; uso/verificação EXIF/GPS confirmado pelo autor (imagens seguem fora do Git via `.gitignore`).
  * **Acréscimos à árvore na Sessão S20 (`T7.6` + `T7.7`, commit `a9541c8`, preservando 🛡️ INV-12):** Criados `frontend/src/utils/reviewState.js`, `frontend/src/components/CellInspector.jsx` e `frontend/src/__tests__/review_s20.test.jsx` (`35/35` testes Vitest passando + `vite build` OK + validação ao vivo de `GET /crop` e `PATCH`).
* **Modificado:**
  * **Documentos de governança e auditoria (`agente.md`, `docs/auditoria/README.md`, `docs/auditoria/06_backlog_tasks.md`, `docs/auditoria/status_execucao.md`, `backend/docs/image/README.md`):** Atualizados com o fechamento de **D3, D4, D6 e D7**, confirmação EXIF/GPS e marcação de `T7.6 ✅` e `T7.7 ✅`.
* **Deletado / Descartado:** Alternativas de banco relacional (SQLite/Postgres no MVP 1), endpoint síncrono bloqueante, chamadas ao Jev por célula individual e CSV com vírgula/ponto decimal no padrão US.


---

### Log #37
* **Data:** 02/12/2026
* **Dia da semana:** Quarta-feira
* **Hora:** 16h34
* **Status:** Reavaliação empírica do **Log #04** (`typesafe/jev-1.14` multimodal) e conclusão da **Task `T5.4` (N3, P2)** — **Fase F5 (Jev 1.14) 100% concluída: 5/5 incluindo P2**
* **Acrescentado:**
  * **Reavaliação do Log #04 (suporte multimodal no Jev 1.14):** A afirmação original do Log #04 (19/11/2026) de que o modelo Jev *"não processa imagens"* referia-se a versões anteriores somente-texto (`jev-1.13`). Em sondagem empírica real contra `POST https://openrouter.ai/api/alpha/decisions` (`typesafe/jev-1.14-20261014`, provedor `TypeSafe`), comprovou-se que **`typesafe/jev-1.14` aceita imagens (`image_url` em `data:image/png;base64,...` ou JPEG)** quando o campo `state` é enviado como lista multimodal `[{"type": "text", "text": "..."}, {"type": "image_url", "image_url": {"url": "..."}}]`.
  * **Restrições empíricas descobertas para engenharia e artigo:**
    1. **Dimensão mínima obrigatória (`512×512 px`):** recortes de `140×76 px` e `256×256 px` (PNG ou JPEG) foram rejeitados pela API com `HTTP 400 Invalid image dimensions.`; imagens de `512×512 px` (PNG/JPEG) retornaram `HTTP 200` com `~1089 input_tokens` (~`$0,000046`/chamada). Recortes nativos menores de células de tabela exigem *letterboxing* em canvas ≥ `512×512 px` antes do envio.
    2. **Armadilha de serialização em dicionário:** passar `{"image_url": "data:image/..."}` dentro de um objeto JSON arbitrário em `state` retorna `HTTP 200`, mas serializa a string base64 como texto (`~2264 input_tokens`) em vez de acionar o codificador visual — apenas a lista tipada `[{"type": "text", ...}, {"type": "image_url", ...}]` ativa a visão real do modelo.
  * **Resultado do experimento comparativo A/B (`backend/scripts/experiment_jev_crops.py --live`, 8 casos sintéticos anônimos e cegos — 4 acertos e 4 erros de leitura de marcas de contagem em `512×512 px`, `unavailable_count=0`, `16/16 HTTP 200`):**
    * **`text_only`** (`include_cell_crops=False`, `crops_sent=0`): Brier Score = **`0,3541`**, ECE = **`0,3313`**, confiança média em acertos = **`0,1775`**, confiança média em erros = **`0,1600`** (separação `+0,0175`), latência média = `681,6 ms`.
    * **`multimodal_crop`** (`include_cell_crops=True`, `crops_sent=8`): Brier Score = **`0,1030`** (**Δ = `-0,2511`**, redução de **70,9%**), ECE = **`0,1613`** (**Δ = `-0,1700`**, redução de **51,3%**), confiança média em acertos = **`0,7000`** (`S01=0,94`, `S02=0,97`, `S03=0,76`, `S04=0,13`), confiança média em erros = **`0,0225`** (`0,00`, `0,01`, `0,01`, `0,07` — separação **`+0,6775`**), latência média = `671,2 ms`.
  * **Suporte opt-in LGPD-safe e acréscimos à árvore (🛡️ INV-05 / INV-12):**
    * Adicionada propriedade opcional `jev.include_cell_crops` (`boolean`, padrão `false` quando ausente) em `backend/profiles/profile.schema.json`.
    * Implementados `filter_lgpd_allowed_crops`, `build_row_state_payload` e `JevDecisionResult.crops_sent` em `backend/app/pipeline/jev_decider.py`, restringindo o envio estritamente a recortes `data:image/...;base64,...` de células cuja coluna no perfil e `cell.extractor_used` sejam `vlm_tally` (bloqueando `ppocr_onnx`, `empty_default`, `metadata_cells`, zonas periféricas e URLs externas).
    * Criados `backend/scripts/experiment_jev_crops.py` (métricas Brier/ECE em stdlib pura, benchmark sintético 512×512 e relatório Markdown/JSON) e `backend/tests/test_jev_crops_experiment.py`.
* **Modificado:**
  * **Decisão arquitetural sobre `include_cell_crops`:** Mantido como **`false` por padrão** nos perfis de produção (Perfil #01) no MVP 1, habilitável por perfil para o estudo de *ablation*/calibração em fichas reais na Fase F8 (`T8.3` e `T8.4`), preservando o fluxo OCR/VLM → simbólica → Jev do Log #04 sem eliminar a etapa extratora dedicada.
* **Deletado / Descartado:** Suposição de que `typesafe/jev-1.14` não aceita imagens no `state`; envio direto de recortes nativos `< 512 px` sem *letterboxing* ou de recortes `ppocr_onnx`/periféricos.
