# Registro de modificações

> **Regra (desde 25/11/2026 23:24):** toda modificação no repositório ganha uma linha aqui, com **data, hora e motivo**. Isso inclui código, configuração, documentação, perfis, agentes e o próprio `agente.md`. Vale para pessoas, para o orquestrador e para os subagentes.
>
> - **Só acrescente.** Nunca apague nem edite linhas antigas. Se algo estiver errado, acrescente uma linha nova de correção.
> - Linha nova vai **no fim** da tabela, em ordem cronológica.
> - **Hora:** horário local (America/Sao_Paulo), formato `HH:MM`. Pegue com `date '+%d/%m/%Y %H:%M'`. Não invente.
> - **Motivo:** o *porquê*, não o *o quê*. Cite o pedido do autor, a task (`Tx.y`), o achado (`C5`, `A2`…) ou a decisão (`D*`).
> - **Invariante:** se tocou algum, coloque `🛡️ INV-xx` e preencha também a tabela 10.5 do `agente.md`.
> - **Commit:** preencha quando houver; até lá, `pendente`.
> - Linhas marcadas com *(reconstituído)* vieram de horário de arquivo ou de histórico de conversa, de antes de a regra existir.

| Data | Hora | Quem | Arquivo(s) | O que mudou | Motivo | Task / pedido | Invariante | Commit |
|------|------|------|------------|-------------|--------|---------------|------------|--------|
| 24/11/2026 | 16:55 | autor | `backend/app/pipeline/vision_grid.py` | Implementação inicial do pipeline de visão (+356 linhas) | *(reconstituído)* Motivo não registrado; anterior à regra | — | — | pendente |
| 24/11/2026 | 17:57–18:02 | agente | `docs/auditoria/README.md`, `01`…`06` | Auditoria técnica completa (diagnóstico, arquitetura, contratos, frontend, infra, backlog) | *(reconstituído)* Pedido de auditoria do estado do projeto | auditoria | — | pendente |
| 24/11/2026 | 18:18 | autor | `backend/app/main.py` | Arquivo ficou vazio (−59 linhas) | *(reconstituído)* Motivo não registrado; anterior à regra | — | — | pendente |
| 25/11/2026 | 11:27 | autor | `backend/profiles/zootecnia_controle_semanal.json` | Perfil reestruturado | *(reconstituído)* Motivo não registrado; anterior à regra | — | — | pendente |
| 25/11/2026 | 17:31 | autor | `backend/app/schemas.py` | Substituído pela versão sugerida na auditoria | *(reconstituído)* Alinhar ao contrato do doc 03 | pedido do autor | — | pendente |
| 25/11/2026 | 17:36 | agente | `.gitignore` | Removida a linha que ignorava o próprio arquivo; passa a ignorar `.env*` (menos `.env.example`), `backend/data/`, `*.onnx`, overlays de debug e `frontend/.env*` | *(reconstituído)* Proteger segredos e dados; `.gitignore` não estava versionado | T0.1 / T0.2 | 🛡️ INV-11 | pendente |
| 25/11/2026 | 17:36 | agente | `.dockerignore   ` (raiz) → removido; `backend/.dockerignore` criado | Arquivo vazio e com espaços no nome trocado por um no contexto de build correto | *(reconstituído)* Deixar `tests/`, `data/`, `*.onnx` e `.env` fora da imagem | T0.1 / T0.2 | 🛡️ INV-11 | pendente |
| 25/11/2026 | 17:36 | agente | `backend/Dockerfile` | Removido `COPY ./tests` | *(reconstituído)* Quebraria o build com o novo `.dockerignore`; testes entram por volume no compose | T0.1 / T0.2 | — | pendente |
| 25/11/2026 | 17:36 | agente | `.env.example` | Todas as variáveis previstas pela auditoria (timeouts, seed, CORS, CSV) | *(reconstituído)* Documentar a configuração sem expor chaves | T0.1 / T0.2 | 🛡️ INV-11 | pendente |
| 25/11/2026 | 17:36 | agente | `teste_api.py` | Passa a ler a `OPENROUTER_API_KEY` do ambiente | *(reconstituído)* Chave estava escrita no código; chaves rotacionadas pelo autor | T0.1 / T0.2 | 🛡️ INV-11 | — (arquivo ignorado) |
| 25/11/2026 | 17:37 | agente | `agente.md` | Criado a partir das 6 auditorias | *(reconstituído)* Pedido do autor: guia único de consulta | pedido do autor | — | pendente |
| 25/11/2026 | 18:02 | agente | `agente.md` (seções 2, 9 e 10) | IDs `INV-01`…`INV-12`; matriz de complexidade 10.2; sessões em lote 10.3; protocolo 10.4; registro 10.5 | *(reconstituído)* Pedido do autor: mapear tasks por complexidade e sinalizar invariantes | pedido do autor | — | pendente |
| 25/11/2026 | 18:15 | agente | `.agents/agents/executor-leve.md`, `executor-medio.md`, `revisor-critico.md` | Frontmatter corrigido (`subagent`, `mainAgent`, `tools`) e instruções alinhadas à matriz 10.2 e ao protocolo 10.4 | *(reconstituído)* Pedido do autor: revisar os agentes para o papel de orquestrador | pedido do autor | — | pendente |
| 25/11/2026 | 23:21 | orquestrador | `agente.md` (seção 10.6) | Nova seção: qual subagente executa cada nível e o fluxo de revisão e commit | Completar a revisão dos agentes interrompida na sessão anterior | pedido do autor | — | pendente |
| 25/11/2026 | 23:24 | orquestrador | `docs/registro_modificacoes.md` (novo), `agente.md` (cabeçalho, 9, 10.1, 10.5, 10.7), `.agents/agents/*.md` | Criado este registro; regra de data, hora e motivo em toda modificação; coluna Hora no registro 10.5; agentes obrigados a registrar | Pedido do autor: ter visão de tudo o que muda, com data, hora e motivo | pedido do autor | — | pendente |
