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
| 24/11/2026 | 16:55 | autor | `backend/app/pipeline/vision_grid.py` | Implementação inicial do pipeline de visão (+356 linhas) | *(reconstituído)* Motivo não registrado; anterior à regra | — | — | bd59b01 |
| 24/11/2026 | 17:57–18:02 | agente | `docs/auditoria/README.md`, `01`…`06` | Auditoria técnica completa (diagnóstico, arquitetura, contratos, frontend, infra, backlog) | *(reconstituído)* Pedido de auditoria do estado do projeto | auditoria | — | bd59b01 |
| 24/11/2026 | 18:18 | autor | `backend/app/main.py` | Arquivo ficou vazio (−59 linhas) | *(reconstituído)* Motivo não registrado; anterior à regra | — | — | bd59b01 |
| 25/11/2026 | 11:27 | autor | `backend/profiles/zootecnia_controle_semanal.json` | Perfil reestruturado | *(reconstituído)* Motivo não registrado; anterior à regra | — | — | bd59b01 |
| 25/11/2026 | 17:31 | autor | `backend/app/schemas.py` | Substituído pela versão sugerida na auditoria | *(reconstituído)* Alinhar ao contrato do doc 03 | pedido do autor | — | bd59b01 |
| 25/11/2026 | 17:36 | agente | `.gitignore` | Removida a linha que ignorava o próprio arquivo; passa a ignorar `.env*` (menos `.env.example`), `backend/data/`, `*.onnx`, overlays de debug e `frontend/.env*` | *(reconstituído)* Proteger segredos e dados; `.gitignore` não estava versionado | T0.1 / T0.2 | 🛡️ INV-11 | bd59b01 |
| 25/11/2026 | 17:36 | agente | `.dockerignore   ` (raiz) → removido; `backend/.dockerignore` criado | Arquivo vazio e com espaços no nome trocado por um no contexto de build correto | *(reconstituído)* Deixar `tests/`, `data/`, `*.onnx` e `.env` fora da imagem | T0.1 / T0.2 | 🛡️ INV-11 | bd59b01 |
| 25/11/2026 | 17:36 | agente | `backend/Dockerfile` | Removido `COPY ./tests` | *(reconstituído)* Quebraria o build com o novo `.dockerignore`; testes entram por volume no compose | T0.1 / T0.2 | — | bd59b01 |
| 25/11/2026 | 17:36 | agente | `.env.example` | Todas as variáveis previstas pela auditoria (timeouts, seed, CORS, CSV) | *(reconstituído)* Documentar a configuração sem expor chaves | T0.1 / T0.2 | 🛡️ INV-11 | bd59b01 |
| 25/11/2026 | 17:36 | agente | `teste_api.py` | Passa a ler a `OPENROUTER_API_KEY` do ambiente | *(reconstituído)* Chave estava escrita no código; chaves rotacionadas pelo autor | T0.1 / T0.2 | 🛡️ INV-11 | — (arquivo ignorado) |
| 25/11/2026 | 17:37 | agente | `agente.md` | Criado a partir das 6 auditorias | *(reconstituído)* Pedido do autor: guia único de consulta | pedido do autor | — | bd59b01 |
| 25/11/2026 | 18:02 | agente | `agente.md` (seções 2, 9 e 10) | IDs `INV-01`…`INV-12`; matriz de complexidade 10.2; sessões em lote 10.3; protocolo 10.4; registro 10.5 | *(reconstituído)* Pedido do autor: mapear tasks por complexidade e sinalizar invariantes | pedido do autor | — | bd59b01 |
| 25/11/2026 | 18:15 | agente | `.agents/agents/executor-leve.md`, `executor-medio.md`, `revisor-critico.md` | Frontmatter corrigido (`subagent`, `mainAgent`, `tools`) e instruções alinhadas à matriz 10.2 e ao protocolo 10.4 | *(reconstituído)* Pedido do autor: revisar os agentes para o papel de orquestrador | pedido do autor | — | bd59b01 |
| 25/11/2026 | 23:21 | orquestrador | `agente.md` (seção 10.6) | Nova seção: qual subagente executa cada nível e o fluxo de revisão e commit | Completar a revisão dos agentes interrompida na sessão anterior | pedido do autor | — | bd59b01 |
| 25/11/2026 | 23:24 | orquestrador | `docs/registro_modificacoes.md` (novo), `agente.md` (cabeçalho, 9, 10.1, 10.5, 10.7), `.agents/agents/*.md` | Criado este registro; regra de data, hora e motivo em toda modificação; coluna Hora no registro 10.5; agentes obrigados a registrar | Pedido do autor: ter visão de tudo o que muda, com data, hora e motivo | pedido do autor | — | bd59b01 |
| 26/11/2026 | 00:20 | executor-leve | `backend/app/main.py` | App FastAPI mínimo com rota `GET /api/health` retornando `HealthResponse` (sem `.env`, `config.py` ou CORS) | Criar esqueleto funcional da API na fase de saneamento | T0.5 | — | 0a0cf7d |
| 26/11/2026 | 00:20 | executor-leve | `frontend/package.json` | Manifesto Node/Vite com React 19, Vite 6, `@vitejs/plugin-react`, Vitest e scripts `dev`/`build`/`preview`/`test` | Estruturar build mínimo do frontend compatível com Node 24 | T0.6 | — | 6e39752 |
| 26/11/2026 | 00:20 | executor-leve | `frontend/package-lock.json` | Lockfile gerado por `npm install` (98 pacotes) | Fixar árvore de dependências da verificação de build do frontend | T0.6 | — | 6e39752 |
| 26/11/2026 | 00:20 | executor-leve | `frontend/index.html` | Página HTML inicial (`lang="pt-BR"`) sem fontes ou CDNs externos | Base mínima do Vite respeitando self-host de fontes | T0.6 | 🛡️ INV-05 | 6e39752 |
| 26/11/2026 | 00:20 | executor-leve | `frontend/vite.config.js` | Configuração Vite com plugin React, `host: 0.0.0.0`, porta 5173 e proxy `/api` | Permitir execução em container e proxy para o backend | T0.6 | — | 6e39752 |
| 26/11/2026 | 00:20 | executor-leve | `frontend/src/main.jsx` | Entrypoint React montando `<App />` e importando `styles/main.css` | Inicializar o aplicativo mínimo do frontend | T0.6 | — | 6e39752 |
| 26/11/2026 | 00:20 | executor-leve | `frontend/src/App.jsx` | Componente mínimo que consulta `GET /api/health` e exibe status da API | Verificar integração básica com `/api/health` no esqueleto | T0.6 | — | 6e39752 |
| 26/11/2026 | 00:20 | executor-leve | `frontend/src/styles/main.css` | CSS puro mínimo usando apenas fontes de sistema (sem URLs/fontes externas) | Estilizar o esqueleto sem depender de CDNs externos | T0.6 | 🛡️ INV-05 | 6e39752 |
| 26/11/2026 | 00:20 | executor-leve | `auditoria_tcc.md` | Padronizados cabeçalhos `### Log #NN`, removidos `[cite: …]`, corrigido comentário da árvore para `Jev 1.14 via OpenRouter Decisions API (typesafe/jev-1.14)`, documentados `noul`/`choice`/`score` e adicionado `Log #31` | Higiene documental pós-auditoria de 24–25/11 mantendo D1–D7 pendentes | T0.8 | — | 2394a20 |
| 26/11/2026 | 00:20 | executor-leve | `backend/docs/image/README.md` | Inventário das 5 imagens de teste, relato de dados pessoais visíveis, regra LGPD e vínculo com o Log #23 | Documentar origem/consentimento/anonimização pendentes e proteger dados pessoais | T0.7 | 🛡️ INV-05 | 18d1d95 |
| 26/11/2026 | 12:43 | orquestrador | `docs/registro_modificacoes.md` | Coluna Commit preenchida (`bd59b01` base; `0a0cf7d`, `6e39752`, `18d1d95`, `2394a20` do S1) | Fechar o S1 depois da revisão APROVADO COM RESSALVAS do revisor-critico | S1 | — | ver commit docs |
| 26/11/2026 | 12:43 | orquestrador | `agente.md` (seções 7, 10.2, 10.5) | C2 e A6 movidos para Resolvidos; T0.5–T0.8 marcadas ✅; toque INV-05 do S1 no registro 10.5; ressalvas do revisor viram pendências | Fechar o S1 (protocolo 10.6) | S1 | 🛡️ INV-05 | ver commit docs |
| 26/11/2026 | 12:58 | orquestrador | `.gitignore` | Ignora `backend/docs/image/*` (menos o README) | Decisão do autor: imagens de teste ficam só locais (LGPD) | pedido do autor | 🛡️ INV-05 | pendente |
