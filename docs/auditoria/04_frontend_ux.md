# 04 — Frontend: Rotas, Telas, Componentes e UX (Human-in-the-Loop)

> Feito com a skill **ui-ux-pro-max**: design system gerado com `--design-system` (consulta: *"data review tool scientific research dashboard table"*), guias de UX (`--domain ux`) e regras da stack React (`--stack react`). O padrão de página sugerido pela ferramenta, "Enterprise Gateway" (landing page comercial), **foi descartado** por não servir a uma ferramenta de trabalho. Aproveitei o **estilo** (*Data-Dense Dashboard*), a **paleta** e a **tipografia**.

**Stack (fixada no pipeline):** React + Vite, Node v24.15.0, **CSS puro** (sem Tailwind).
**Dependências JS mínimas recomendadas:** `react`, `react-dom`, `react-router-dom` (rotas `/`, `/documentos/:id`, `/perfis`), `vite`, `@vitejs/plugin-react`, `lucide-react` (ícones SVG, sem emojis na UI). Para testes: `vitest` + `@testing-library/react`.

---

## 1. Usuários e contexto de uso

| Persona | Objetivo | Restrição |
|---------|----------|-----------|
| **Mestrando (operador diário)** | Digitalizar a ficha semanal e exportar o CSV com confiança | Não quer conferir todas as linhas, só as sinalizadas |
| **Professora (stakeholder)** | Reduzir o papel acumulado | Usa pouco e precisa de fluxo óbvio |
| **Desenvolvedor / pesquisador (você)** | Criar perfis e extrair métricas para o artigo | Quer ver JSON, `provenance` e o log de correções |

Uso principal em **desktop/notebook** no laboratório (≥ 1280 px). O layout precisa funcionar em 1024 px e ter um modo degradado legível em 768 px. O mobile fica fora do MVP: foto pelo celular e revisão no computador.

---

## 2. Mapa de rotas

```mermaid
flowchart LR
    A["/ Processar"] -->|"upload + perfil"| B["Processando (mesma tela)"]
    B -->|"status=review_pending"| C["/documentos/:jobId Revisão"]
    C -->|"aprovar"| D["Exportar CSV (layout_papel / tabular_tidy)"]
    C -->|"voltar"| A
    A -.-> E["/perfis Perfis"]
    A -.-> F["/historico (Fase 2)"]
```

| Rota | Página | Fluxo (Log #09) | MVP 1 |
|------|--------|-----------------|:-----:|
| `/` | `ProcessPage` | Operação diária: perfil, upload e status | ✅ |
| `/documentos/:jobId` | `ReviewPage` | Revisão HITL e exportação | ✅ |
| `/perfis` | `ProfilesPage` | Configuração. **MVP 1:** listar e visualizar o JSON, exportar. **Fase 2:** formulário guiado, importação e validação | 🟡 |
| `/historico` | `HistoryPage` | Jobs anteriores | ⏳ |

A rota de revisão é endereçável, então dar F5 ou compartilhar o link não perde o trabalho, porque o estado fica no backend.

---

## 3. Telas (wireframes textuais)

### 3.1 `/` — Processar

```text
┌──────────────────────────────────────────────────────────────────────┐
│ IDP Neuro-Simbólico · UFOPA                         [Perfis] [Hist.] │
├──────────────────────────────────────────────────────────────────────┤
│ 1. Tipo de ficha  [ Ficha de controle semanal (Zootecnia)      ▾ ]   │
│    Colunas: Gaiola · Nº Aves · Ovos Int · Ovos Queb · Aves Mortas    │
│                                                                      │
│ 2. Foto da ficha                                                     │
│ ┌──────────────────────────────────────────────────────────────┐     │
│ │    Arraste a foto aqui ou [Escolher arquivo]                 │     │
│ │    JPG/PNG até 15 MB · pode estar de cabeça para baixo       │     │
│ └──────────────────────────────────────────────────────────────┘     │
│   [miniatura] IMG_2026...jpg · 3,2 MB   Girar: [↺] [↻]  [Remover]    │
│                                                                      │
│                                        [ Processar ficha → ]         │
├──────────────────────────────────────────────────────────────────────┤
│ ProcessingStatus:  ● Visão  ● Extração  ○ Validação  ○ Decisão       │
│ ▓▓▓▓▓▓▓▓▓░░░░░░░░ 52% — Lendo marcas de contagem (lote 2/4)          │
└──────────────────────────────────────────────────────────────────────┘
```
- O botão "Processar" fica desabilitado até haver perfil e arquivo, e a dica do motivo aparece no próprio botão.
- O progresso usa as etapas reais (`stage`), **não** um spinner infinito, porque o processamento pode levar dezenas de segundos.
- Em erro `grid_not_detected`, mostrar uma mensagem acionável: "Não encontramos a tabela. Fotografe a folha inteira, com boa luz e sem cortar as bordas", com exemplo visual.

### 3.2 `/documentos/:jobId` — Revisão (tela principal do TCC)

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ ← Voltar   Ficha de controle semanal · Grupo 2      ⚠ 7 para revisar  ✓ 141  │
│ Filtro: (•) Só sinalizadas  ( ) Todas      [Próxima sinalizada ⇥]            │
├───────────────────────────────┬──────────────────────────────────────────────┤
│ ImageViewer                   │ AuditTable                                   │
│ (imagem normalizada,          │ ▸ Bloco 1 · Data 14/11/26 ✎                  │
│  zoom/pan, destaca a bbox     │ ┌──────┬──────┬────────┬────────┬────────┐   │
│  da célula selecionada)       │ │Gaiola│N Aves│Ovos Int│Ovos Q. │Mortas  │   │
│                               │ ├──────┼──────┼────────┼────────┼────────┤   │
│   ┌───────┐                   │ │ 1    │ 6    │ 5      │ 0      │ 0      │   │
│   │ ▣ bbox│                   │ │ 2    │ 6    │⚠ 9     │ 0      │ 0      │   │
│   └───────┘                   │ │ 3    │✖ ?   │ 4      │ 1      │ 0      │   │
│                               │ └──────┴──────┴────────┴────────┴────────┘   │
│                               │ ▸ Bloco 2 · Data 15/11/26 ...                │
├───────────────────────────────┴──────────────────────────────────────────────┤
│ CellInspector — Bloco 1 · Gaiola 2 · Ovos Int                                │
│ [recorte ampliado 4x]   Lido: 9 (VLM · subgrupos 4+4+1) · Confiança 62%      │
│ ⚠ acumulo_coleta_ovos: total de ovos excede nº de aves (possível soma...)    │
│ ⚠ multiplos_subgrupos_risco: 3 ou mais colunas de riscos...                  │
│ Valor: [ 9 ]   [✓ Confirmar (Enter)]  [Salvar edição]  [Pular (Tab)]         │
├──────────────────────────────────────────────────────────────────────────────┤
│ ExportBar:  Formato (•) Layout do papel ( ) Tabular   [Aprovar e baixar CSV] │
└──────────────────────────────────────────────────────────────────────────────┘
```

**Princípios de UX aplicados:**
1. **Revisão seletiva por padrão** (diferencial frente a Ferreira, 2025). O filtro "Só sinalizadas" já vem ligado e o contador mostra o progresso (`7 → 0`).
2. **Fluxo por teclado:** `Tab`/`J` vai para a próxima sinalizada, `Shift+Tab`/`K` para a anterior, `Enter` confirma, `E` ou começar a digitar abre a edição e `Esc` cancela. O revisor deve conseguir zerar a fila sem usar o mouse.
3. **Contexto visual sincronizado:** ao selecionar a célula, o `ImageViewer` centraliza e destaca a `crop_coordinates`, e o `CellInspector` mostra o recorte ampliado. Isso evita ficar procurando na foto.
4. **Fidelidade explícita:** o inspector mostra sempre "Lido: X" (o `raw_value`) e, se houver correção, "Corrigido por você: Y". Nada muda sem ação humana.
5. **Metadados também são revisáveis:** data, grupo e ração aparecem como células (ícone ✎) com a mesma regra de sinalização.
6. **Aprovar exige fila zerada,** ou confirmação explícita: "Ainda há 2 células sinalizadas. Aprovar mesmo assim?".
7. **Validação no blur** (guia UX *Inline Validation*): ao editar, o valor passa pelo regex da coluna e, se inválido, a mensagem aparece abaixo do campo. Mesmo assim o sistema permite salvar com alerta, porque o humano tem a palavra final.

---

## 4. Componentes e contratos de props

| Componente | Props principais | Responsabilidade |
|------------|------------------|------------------|
| `ProfileSelector` | `profiles: ProfileSummary[]`, `value`, `onChange` | `<select>` nativo acessível com `<label>`. Mostra as colunas do perfil escolhido |
| `ImageUpload` | `file`, `onFile(file)`, `rotation`, `onRotate(deg)`, `maxMb` | Drag-and-drop **e** botão (alternativa ao arrasto), prévia e validação de tipo e tamanho no cliente |
| `ProcessingStatus` | `status: JobStatus` | Etapas com `aria-live="polite"`. Mostra o erro com ação sugerida |
| `ImageViewer` | `src`, `highlightBbox`, `onZoom` | Zoom/pan com CSS transform. Destaque da bbox com contorno **e** sombreamento (não só cor) |
| `AuditTable` | `blocks: BlockResult[]`, `filter`, `selectedCellId`, `onSelect` | `<table>` semântica por bloco (`<caption>` com a data). Estados de célula com ícone + cor + `aria-label` |
| `CellInspector` | `cell: CellResult`, `cropUrl`, `onConfirm`, `onEdit` | Formulário de revisão com foco automático no campo |
| `ExportBar` | `canApprove`, `pendingCount`, `mode`, `onApproveAndExport` | Aprovação + download (`GET /export`) |
| `api/client.js` | — | `getProfiles`, `createJob`, `getJob`, `patchCell`, `approve`, `exportUrl`, `cropUrl` |
| `hooks/useJobPolling` | `jobId` | Polling a cada 1,5 s com backoff até 5 s. Para em `review_pending`, `failed` ou `approved` e cancela no unmount |

**Estado:** `useState`/`useReducer` locais, sem Redux. O estado da revisão é a resposta do backend, e cada `PATCH` devolve a `CellResult` atualizada (atualização otimista com rollback em erro).
**Performance:** cerca de 36 linhas × 5 colunas (~180 células) por ficha. Virtualização é **desnecessária** (a regra da skill vale para listas com mais de 100 *itens* complexos). Usar `React.memo` na célula e chave estável `cell_id`, e medir com o React DevTools Profiler antes de otimizar.

---

## 5. Design system (tokens para `styles/tokens.css`)

Estilo **Data-Dense Dashboard** (ui-ux-pro-max): espaço eficiente, tabela como protagonista, pouca ornamentação. Suporte a modo claro (padrão) e escuro.

```css
:root {
  /* Cores base (paleta gerada pela skill) */
  --color-primary: #1E40AF;      --color-on-primary: #FFFFFF;
  --color-secondary: #3B82F6;
  --color-background: #F8FAFC;   --color-foreground: #0F172A;  /* ajustado: texto mais neutro que #1E3A8A */
  --color-card: #FFFFFF;
  --color-muted: #E9EEF6;        --color-muted-foreground: #475569;
  --color-border: #CBD5E1;       /* ajustado: #DBEAFE tinha contraste baixo para a grade da tabela */

  /* Estados semânticos de revisão (sempre junto com ícone + texto) */
  --state-ok-bg: #F0FDF4;        --state-ok-fg: #166534;        /* ✓ validada */
  --state-warn-bg: #FEF3C7;      --state-warn-fg: #92400E;      /* ⚠ warning / baixa confiança */
  --state-error-bg: #FEE2E2;     --state-error-fg: #991B1B;     /* ✖ ilegível / error */
  --state-edited-bg: #EDE9FE;    --state-edited-fg: #5B21B6;    /* ✎ corrigida pelo humano */
  --state-empty-fg: #94A3B8;     /* vazia (empty_default) */
  --focus-ring: 0 0 0 3px #F59E0B;

  /* Tipografia: Fira Sans (UI) + Fira Code (valores numéricos, alinhamento tabular) */
  --font-ui: "Fira Sans", system-ui, sans-serif;
  --font-data: "Fira Code", ui-monospace, monospace;
  --text-xs: 0.75rem; --text-sm: 0.875rem; --text-md: 1rem; --text-lg: 1.25rem; --text-xl: 1.5rem;

  /* Espaçamento (escala de 4 px) e forma */
  --space-1: 4px; --space-2: 8px; --space-3: 12px; --space-4: 16px; --space-6: 24px; --space-8: 32px;
  --radius-sm: 4px; --radius-md: 8px;
  --shadow-card: 0 1px 2px rgb(15 23 42 / .06), 0 1px 3px rgb(15 23 42 / .1);
  --transition: 150ms ease-out;
}
@media (prefers-color-scheme: dark) { :root { /* espelho escuro: bg #0F172A, card #1E293B, fg #E2E8F0 ... */ } }
@media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important; } }
```

> **Privacidade:** carregar as fontes Fira por **self-host** (`@fontsource/fira-sans`, `@fontsource/fira-code`) em vez do Google Fonts CDN, para não vazar metadados de uso a terceiros. Isso fica coerente com o discurso de LGPD do artigo.

Valores numéricos na tabela usam `font-variant-numeric: tabular-nums` e alinhamento à direita.

---

## 6. Checklist de acessibilidade e qualidade (pré-entrega)

- [ ] Estado de célula **nunca só por cor**: ícone (Lucide `CircleCheck`, `TriangleAlert`, `CircleX`, `Pencil`) + `aria-label="Ovos Int, gaiola 2: 9, precisa revisão: total de ovos excede nº de aves"`.
- [ ] Contraste ≥ 4.5:1 em texto (verificar `--state-warn-fg` sobre `--state-warn-bg`).
- [ ] Foco visível (`--focus-ring`) em todas as células, botões e inputs. Ordem de tabulação lógica.
- [ ] Contador "N para revisar" em região `aria-live="polite"`.
- [ ] Upload com alternativa ao drag-and-drop (botão + `<input type="file" accept="image/*">`).
- [ ] `cursor: pointer` e hover de 150 a 300 ms em elementos clicáveis.
- [ ] Tabela com `overflow-x: auto` em telas estreitas (guia UX *Table Handling*).
- [ ] Sem emojis como ícones na UI final (os emojis deste documento são só ilustrativos).
- [ ] Testado em 1024, 1280 e 1440 px. Modo degradado em 768 px.
- [ ] `prefers-reduced-motion` respeitado.
- [ ] Mensagens de erro acionáveis (o que aconteceu + o que fazer).

---

## 7. Métricas de UX para o artigo (ligadas à Etapa 8)

O frontend deve gravar eventos leves no backend junto com o log de correções:
`review_started_at`, `review_finished_at`, `cells_flagged`, `cells_confirmed`, `cells_edited` e `keyboard_vs_mouse_ratio`.
Com isso dá para medir o **tempo de revisão seletiva** frente ao *baseline* manual + ChatGPT do mestrando (eficiência operacional, `pipeline_tcc.md` §Etapa 8).
