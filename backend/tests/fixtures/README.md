# Fixtures Mock Determinísticas (`MOCK_EXTERNAL_APIS=true`)

Este diretório armazena respostas JSON pequenas e determinísticas para execução offline dos testes e do modo de desenvolvimento sem chaves reais de API.

## Estrutura

- `vlm/` — Respostas no formato *Chat Completions* da Cloudflare Workers AI (`@cf/google/gemma-4-26b-a4b-it`), em que `choices[0].message.content` contém um JSON `VlmTallyBatch` (`{"cells": [{"cell_id", "total", "subgroups", "legible"}]}`).
- `jev/` — Respostas no formato da OpenRouter Decisions API (`typesafe/jev-1.14`), contendo `answers[question_id].noul` com probabilidade calibrada em `[0.0, 1.0]`.

## Uso

As fixtures são carregadas localmente (sem rede) por `app.services.mock_fixtures`.
