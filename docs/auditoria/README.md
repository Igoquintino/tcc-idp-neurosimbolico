# Auditoria Técnica — `tcc-idp-neurosimbolico`

**Data:** 24/11/2026 (terça-feira, 17h56)
**Commit auditado:** `b635bfe` — *chore: estrutura inicial congelada, infraestrutura Docker e documentacao do pipeline*
**Fontes lidas:** `pipeline_tcc.md`, `auditoria_tcc.md`, `backend/requirements.txt`, `backend/Dockerfile`, `docker-compose.yml`, `.env.example`, `.gitignore`, todo o código em `backend/` e `frontend/`, `teste_api.py`, `organização.txt`.
**Método:** skills *superpowers* (brainstorming → writing-plans → verification-before-completion) para estruturar o diagnóstico e o backlog; *ui-ux-pro-max* (design system + guias de UX + stack React) para a especificação do frontend.

---

## Índice dos documentos

| # | Documento | Conteúdo |
|---|-----------|----------|
| 01 | [01_diagnostico_estado_atual.md](./01_diagnostico_estado_atual.md) | Estado real de cada arquivo, achados por severidade, divergências entre documentação e código |
| 02 | [02_arquitetura_organizacao.md](./02_arquitetura_organizacao.md) | Árvore-alvo do repositório, responsabilidades por módulo, fluxo de dados e orquestração |
| 03 | [03_contratos_api.md](./03_contratos_api.md) | Rotas REST, schemas Pydantic, contrato do Perfil JSON, contratos das APIs externas (Cloudflare / OpenRouter) |
| 04 | [04_frontend_ux.md](./04_frontend_ux.md) | Rotas do React, telas, componentes, design system, acessibilidade e fluxo Human-in-the-Loop |
| 05 | [05_infra_seguranca.md](./05_infra_seguranca.md) | Dockerfile, docker-compose, dependências, variáveis de ambiente, segredos e LGPD |
| 06 | [06_backlog_tasks.md](./06_backlog_tasks.md) | Backlog completo por fase: IDs, dependências, critérios de aceite e definição de pronto |

---

## Resumo executivo

A **especificação** (`pipeline_tcc.md` + `auditoria_tcc.md`) está madura: premissas claras, pipeline em 8 etapas, versões fixadas e justificativas científicas. A **implementação** ainda está no começo: cerca de **10% do código** existe. Só `vision_grid.py` (parcial), `schemas.py` (parcial) e o Perfil JSON #01 têm conteúdo de verdade.

### Placar por camada

| Camada | Especificado | Implementado | Situação |
|--------|:-----------:|:------------:|----------|
| Perfil JSON (Etapa 0) | ✅ | ✅ | Aprovado, faltam ajustes pequenos |
| API FastAPI (Etapa 1) | ✅ | ❌ | `main.py` tem um **exemplo copiado da OpenRouter** e nem compila |
| Schemas Pydantic | ✅ | 🟡 | Não bate com o contrato do `pipeline_tcc.md` |
| Visão / Grade (Etapa 2) | ✅ | 🟡 | Fatiamento e células vazias funcionam; **faltam auto-orientação, deskew e o caso de tabelas separadas** |
| Extratores OCR/VLM (Etapa 3) | ✅ | ❌ | Arquivo vazio; **não há runtime de OCR nas dependências** |
| Camada simbólica (Etapa 4) | ✅ | ❌ | Arquivo vazio |
| Jev / Decisão (Etapa 5) | ✅ | ❌ | Arquivo vazio; o contrato das perguntas não foi desenhado |
| Frontend HITL (Etapa 6) | 🟡 | ❌ | Todos os arquivos vazios, `package.json` também (o `npm install` falha) |
| Exportação CSV (Etapa 7) | ✅ | ❌ | Arquivo vazio |
| Métricas (Etapa 8) | ✅ | ❌ | Arquivo vazio; não há *ground truth* nem imagens no repositório |
| Infra Docker | ✅ | 🟡 | Funcional, mas com divergência de versão do Python e sem os modelos ONNX |
| Segurança / segredos | ✅ | 🔴 | **Chaves reais em texto puro** fora do `.env` |

### Os 5 bloqueios críticos (ver detalhes no doc 01)

1. 🔴 **Chaves de API reais em texto puro** (`organização.txt`, `teste_api.py`). Precisam ser **revogadas e regeneradas**.
2. 🔴 **`backend/app/main.py` não é uma API FastAPI.** É um trecho da documentação da OpenRouter e a primeira linha (`export ...`) é um erro de sintaxe. Do jeito que está, o container não sobe.
3. 🔴 **Não existe motor de OCR nas dependências.** O `requirements.txt` não tem PaddleOCR, RapidOCR nem pesos ONNX. O `.gitignore` ignora `*.onnx` e o Dockerfile não baixa nenhum modelo.
4. 🔴 **Contradição sobre o PP-StructureV3.** A especificação usa `PP-StructureV3`, mas o Log #14 proíbe o PaddlePaddle no container, e o PP-StructureV3 depende dele. É preciso decidir isso.
5. 🔴 **`vision_grid.py` só pega o maior contorno da página.** Quando as tabelas estão separadas por espaço em branco (`IMG_..._110102147_HDR.jpg`), só a maior é processada e **as outras somem sem aviso**. Isso fere a premissa de fidelidade.

### Decisões da auditoria (detalhes no doc 06, seção 0)

| ID | Decisão | Status | Resolução / Recomendação |
|----|---------|--------|--------------------------|
| D1 | Runtime de OCR local | ✅ Fechada (Log #32, 27/11/2026) | Adotado **`rapidocr-onnxruntime`** como motor de OCR local (`det`, `cls` e `rec` em ONNX, **sem** dependência do `paddlepaddle`). Desbloqueia `T0.4`, `T3.1` e `T3.2` |
| D2 | Substituto do PP-StructureV3 | ✅ Fechada (Log #34, 01/12/2026) | Removido `PP-StructureV3`; adotado **OpenCV puro + classificador de orientação ONNX** (`PP-LCNet_x1_0_doc_ori.onnx` + fallback 0/90/180/270 schema-driven) |
| D3 | Persistência de documentos e do log de correções | ✅ Fechada (Log #36, 02/12/2026) | Arquivos JSON/JSONL em volume (`backend/data/`), sem banco de dados no MVP 1 |
| D4 | Processamento síncrono ou assíncrono | ✅ Fechada (Log #36, 02/12/2026) | Assíncrono com FastAPI `BackgroundTasks`, `job_id` e *polling* (tolera latência da VLM e tier gratuito) |
| D5 | Versão do Python | ✅ Fechada (Log #32, 27/11/2026) | Ambiente local e `.venv` já operam exclusivamente em **Python 3.12.3**, alinhados à imagem `python:3.12.3-slim` (`T0.3` ✅; limpeza/recongelamento de `requirements.txt` em `T0.4`/`T9.1`) |
| D6 | Granularidade das chamadas ao Jev | ✅ Fechada (Log #36, 02/12/2026) | Uma chamada por **linha** com perguntas `noul` agrupadas, somente para linhas com alerta ou baixa confiança |
| D7 | Formato regional do CSV | ✅ Fechada (Log #36, 02/12/2026) | UTF-8 com BOM, separador `;` e vírgula decimal `,` (Excel pt-BR abre direto) |
