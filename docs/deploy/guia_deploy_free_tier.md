# Guia de Deploy Free-Tier — `tcc-idp-neurosimbolico` (T9.1 e T9.2)

> **Arquitetura recomendada (custo zero no tier gratuito):**
> - **Backend (FastAPI + OpenCV + RapidOCR ONNX):** **Render Free Web Service** (Docker usando `backend/Dockerfile`, ~512 MB RAM, blueprint [`render.yaml`](../../render.yaml)).
> - **Frontend estático (React + Vite):** **Cloudflare Pages** (build estático `npm run build` em `frontend/dist`, fallback SPA em [`frontend/public/_redirects`](../../frontend/public/_redirects), fontes `@fontsource/*` 100% self-host).

---

## 1. Requisitos de Produção e Invariantes

- **Memória (`INV-08`):** o backend em produção roda com `OMP_NUM_THREADS=1`, `--workers 1` e *lazy singleton* ONNX para operar abaixo do limite de **512 MB** de RAM.
- **Fail-fast (`INV-11`):** com `APP_ENV=production`:
  - `MOCK_EXTERNAL_APIS` **deve** ser definida explicitamente (`"false"` em produção real; `"true"` apenas em homologação controlada).
  - `CORS_ORIGINS` **não pode** ficar vazio nem conter wildcard `*`.
  - `OPENROUTER_API_KEY`, `CLOUDFLARE_ACCOUNT_ID` e `CLOUDFLARE_API_TOKEN` são obrigatórios quando `MOCK_EXTERNAL_APIS=false`.
- **Privacidade e LGPD (`INV-05`):**
  - Nunca versione `.env`, imagens reais de `backend/docs/image/` nem logs de `backend/data/`.
  - Apenas recortes anônimos de células `vlm_tally` deixam o servidor; cabeçalhos, margens e metadados rodam 100% no OCR local dentro do container.
  - Em produção em nuvem sem armazenamento persistente, exclua jobs concluídos via `DELETE /api/documents/{job_id}` após a exportação do CSV.

---

## 2. Deploy do Backend (Render Free Web Service)

1. Conecte o repositório no Render usando **Blueprint** ([`render.yaml`](../../render.yaml)) ou crie manualmente um **Web Service (Docker)** apontando `Docker Context` para `backend` e `Dockerfile Path` para `backend/Dockerfile`.
2. Configure o **Health Check Path** para `/api/health`.
3. Defina as variáveis de ambiente privadas no painel do Render (`sync: false` no blueprint):
   - `APP_ENV=production`
   - `MOCK_EXTERNAL_APIS=false`
   - `CORS_ORIGINS=https://seu-projeto.pages.dev` (URL exata do frontend no Cloudflare Pages, sem barra final; múltiplas origens separadas por `,`)
   - `OPENROUTER_API_KEY=...`
   - `CLOUDFLARE_ACCOUNT_ID=...`
   - `CLOUDFLARE_API_TOKEN=...`
4. Aguarde o build (os 4 pesos ONNX são baixados e validados por SHA-256 via `backend/scripts/download_models.py` durante o `docker build`) e confirme `200 OK` em `GET https://<seu-servico>.onrender.com/api/health`.

---

## 3. Deploy do Frontend Estático (Cloudflare Pages)

1. No painel do Cloudflare Pages, selecione o repositório e configure:
   - **Root directory:** `frontend`
   - **Build command:** `npm ci && npm run build`
   - **Build output directory:** `dist`
   - **Node.js version (`NODE_VERSION`):** `24.15.0`
2. Adicione a variável de build:
   - `VITE_API_BASE_URL=https://<seu-servico>.onrender.com` (o helper `resolveApiBase` em `frontend/src/api/client.js` normaliza automaticamente o sufixo `/api`).
3. O arquivo [`frontend/public/_redirects`](../../frontend/public/_redirects) (`/* /index.html 200`) garante que rotas diretas (`/documentos/:id`, `/perfis`) funcionem no refresh do navegador.
4. Após obter o domínio `.pages.dev` final, confira se ele consta exatamente em `CORS_ORIGINS` no backend e teste uma requisição `OPTIONS /api/health`.

---

## 4. Verificação Local de Container e Memória (`docker stats < 512 MB`)

```bash
# 1. Subir ambiente de desenvolvimento (hot reload + frontend :5173)
docker compose --profile full up --build

# 2. Simular imagem e compose de produção (512m limit, APP_ENV=production)
docker compose -f docker-compose.prod.yml up --build -d

# 3. Aferir consumo real de RAM processando uma ficha (meta: < 512 MB)
docker stats tcc-idp-backend-prod --no-stream

# 4. Regenerar o lockfile exato dentro da imagem oficial Python 3.12.3
docker compose run --rm backend pip freeze > backend/requirements.lock.txt
```
