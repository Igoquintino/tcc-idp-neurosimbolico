import { MemoryRouter } from 'react-router-dom';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AppRoutes } from '../App.jsx';
import CellInspector from '../components/CellInspector.jsx';
import {
  applyCellUpdateInJob,
  buildOptimisticCell,
  coerceEditedValue,
  collectReviewItems,
  findFieldSpec,
  getInitialDraftValue,
  isPendingCell,
  validateDraftValue,
} from '../utils/reviewState.js';

function buildDocumentFixture() {
  return {
    job_id: 'job-s20-01',
    profile_id: 'zootecnia_controle_semanal_v1',
    document_title: 'Ficha de controle semanal',
    export_mode: 'layout_papel',
    blocks: [
      {
        block_index: 1,
        metadata: { data_coleta: '14/11/26', grupo: '2' },
        metadata_cells: {
          data_coleta: {
            cell_id: 'b1-meta-data_coleta',
            column: 'data_coleta',
            raw_value: '14/11/26',
            parsed_value: '14/11/26',
            human_value: null,
            extractor_used: 'ppocr_onnx',
            confidence: 0.72,
            extractor_confidence: 0.72,
            needs_review: true,
            reviewed: false,
            subgroups_detected: null,
            alerts: [
              {
                rule_id: 'low_conf_date',
                severity: 'warning',
                source: 'extractor',
                message: 'Data com baixa confiança de OCR',
              },
            ],
            crop_coordinates: [40, 20, 180, 56],
          },
        },
        bbox: [0, 0, 800, 300],
        rows: [
          {
            row_index: 1,
            alerts: [],
            cells: {
              GAIOLA: {
                cell_id: 'b1-r1-GAIOLA',
                column: 'GAIOLA',
                raw_value: '1',
                parsed_value: 1,
                human_value: null,
                extractor_used: 'ppocr_onnx',
                confidence: 0.98,
                extractor_confidence: 0.98,
                needs_review: false,
                reviewed: false,
                subgroups_detected: null,
                alerts: [],
                crop_coordinates: [20, 80, 140, 130],
              },
              N_AVES: {
                cell_id: 'b1-r1-N_AVES',
                column: 'N_AVES',
                raw_value: '6',
                parsed_value: 6,
                human_value: null,
                extractor_used: 'ppocr_onnx',
                confidence: 0.96,
                extractor_confidence: 0.96,
                needs_review: false,
                reviewed: false,
                subgroups_detected: null,
                alerts: [],
                crop_coordinates: [160, 80, 280, 130],
              },
            },
          },
          {
            row_index: 2,
            alerts: [
              {
                rule_id: 'acumulo_coleta_ovos',
                severity: 'warning',
                source: 'rule',
                message: 'Total de ovos excede o nº de aves',
              },
            ],
            cells: {
              GAIOLA: {
                cell_id: 'b1-r2-GAIOLA',
                column: 'GAIOLA',
                raw_value: '2',
                parsed_value: 2,
                human_value: null,
                extractor_used: 'ppocr_onnx',
                confidence: 0.97,
                extractor_confidence: 0.97,
                needs_review: false,
                reviewed: false,
                subgroups_detected: null,
                alerts: [],
                crop_coordinates: [20, 150, 140, 200],
              },
              OVOS_INT: {
                cell_id: 'b1-r2-OVOS_INT',
                column: 'OVOS_INT',
                raw_value: '9',
                parsed_value: 9,
                human_value: null,
                extractor_used: 'vlm_tally',
                confidence: 0.62,
                extractor_confidence: 0.85,
                needs_review: true,
                reviewed: false,
                subgroups_detected: 3,
                alerts: [
                  {
                    rule_id: 'multiplos_subgrupos_risco',
                    severity: 'warning',
                    source: 'rule',
                    message: '3 ou mais colunas de riscos detectadas',
                  },
                ],
                crop_coordinates: [300, 150, 440, 200],
              },
              OVOS_QUEB: {
                cell_id: 'b1-r2-OVOS_QUEB',
                column: 'OVOS_QUEB',
                raw_value: null,
                parsed_value: null,
                human_value: null,
                extractor_used: 'vlm_tally',
                confidence: 0.35,
                extractor_confidence: 0.35,
                needs_review: true,
                reviewed: false,
                subgroups_detected: null,
                alerts: [
                  {
                    rule_id: 'vlm_invalid_output',
                    severity: 'error',
                    source: 'extractor',
                    message: 'Célula ilegível no recorte',
                  },
                ],
                crop_coordinates: [560, 360, 720, 440],
              },
            },
          },
        ],
      },
    ],
    footer_notes: {},
    document_alerts: [],
    stats: {
      total_cells: 6,
      empty_cells: 0,
      ocr_cells: 4,
      vlm_cells: 2,
      vlm_calls: 1,
      jev_calls: 1,
      flagged_cells: 3,
      rotation_applied: 0,
      tables_detected: 1,
      timings_ms: { vision: 10, extraction: 20, symbolic: 5, decision: 15 },
    },
    provenance: {
      pipeline_version: '0.1.0',
      profile_id: 'zootecnia_controle_semanal_v1',
      profile_sha256: 'abc123',
      vlm_model: '@cf/google/gemma-4-26b-a4b-it',
      jev_model: 'typesafe/jev-1.14',
      ocr_models_sha256: {},
      seed: 42,
      temperature: 0,
      mock_mode: true,
    },
  };
}

function buildProfileFixture() {
  return {
    profile_id: 'zootecnia_controle_semanal_v1',
    layout: {
      peripheral_metadata: [
        {
          field: 'data_coleta',
          regex: '^\\d{2}/\\d{2}/\\d{2,4}$',
        },
      ],
    },
    columns: [
      {
        canonical_name: 'GAIOLA',
        data_type: 'integer',
        required: true,
        regex: '^\\d{1,3}$',
      },
      {
        canonical_name: 'N_AVES',
        data_type: 'integer',
        required: true,
        range: { min: 0, max: 20 },
      },
      {
        canonical_name: 'OVOS_INT',
        data_type: 'tally_square_sum',
      },
      {
        canonical_name: 'OVOS_QUEB',
        data_type: 'tally_square_sum',
      },
    ],
  };
}

describe('Sessão S20 — Task 1: reviewState (imutabilidade INV-01, validação no blur, coerção)', () => {
  it('collectReviewItems ordena metadados e linhas com contexto schema-driven e rowAlerts', () => {
    const doc = buildDocumentFixture();
    const items = collectReviewItems(doc.blocks);

    expect(items.map((item) => item.cell.cell_id)).toEqual([
      'b1-meta-data_coleta',
      'b1-r1-GAIOLA',
      'b1-r1-N_AVES',
      'b1-r2-GAIOLA',
      'b1-r2-OVOS_INT',
      'b1-r2-OVOS_QUEB',
    ]);

    expect(items[0].isMetadata).toBe(true);
    expect(items[0].metaKey).toBe('data_coleta');
    expect(items[0].contextLabel).toBe('Bloco 1 · Metadado · data_coleta');

    expect(items[4].isMetadata).toBe(false);
    expect(items[4].contextLabel).toBe('Bloco 1 · linha 2 (GAIOLA 2) · OVOS_INT');
    expect(items[4].rowAlerts).toHaveLength(1);
    expect(isPendingCell(items[4].cell)).toBe(true);
    expect(isPendingCell(items[1].cell)).toBe(false);
  });

  it('[INV-01] buildOptimisticCell e applyCellUpdateInJob preservam raw_value e fazem rollback cirúrgico sem afetar outra célula', () => {
    const doc = buildDocumentFixture();
    const initialJob = {
      job_id: 'job-s20-01',
      status: 'review_pending',
      stage: 'done',
      progress: 1.0,
      error: null,
      result: doc,
    };
    const snapshot = structuredClone(initialJob);

    const metaCell = doc.blocks[0].metadata_cells.data_coleta;
    const ovosCell = doc.blocks[0].rows[1].cells.OVOS_INT;

    const optMeta = buildOptimisticCell(metaCell, { action: 'edit', value: '15/11/26' });
    expect(optMeta.raw_value).toBe('14/11/26');
    expect(optMeta.parsed_value).toBe('14/11/26');
    expect(optMeta.human_value).toBe('15/11/26');
    expect(optMeta.reviewed).toBe(true);
    expect(optMeta.needs_review).toBe(false);

    const optOvos = buildOptimisticCell(ovosCell, { action: 'confirm' });
    expect(optOvos.raw_value).toBe('9');
    expect(optOvos.human_value).toBeNull();
    expect(optOvos.reviewed).toBe(true);
    expect(optOvos.needs_review).toBe(false);

    const afterBoth = applyCellUpdateInJob(
      applyCellUpdateInJob(initialJob, optMeta),
      optOvos
    );
    expect(afterBoth.result.blocks[0].metadata.data_coleta).toBe('15/11/26');
    expect(afterBoth.result.blocks[0].metadata_cells.data_coleta.human_value).toBe('15/11/26');
    expect(afterBoth.result.blocks[0].rows[1].cells.OVOS_INT.reviewed).toBe(true);

    // Rollback cirúrgico apenas da célula de metadado preserva a confirmação em OVOS_INT
    const afterRollback = applyCellUpdateInJob(afterBoth, metaCell, {
      restoreMetadataValue: '14/11/26',
    });
    expect(afterRollback.result.blocks[0].metadata.data_coleta).toBe('14/11/26');
    expect(afterRollback.result.blocks[0].metadata_cells.data_coleta.human_value).toBeNull();
    expect(afterRollback.result.blocks[0].metadata_cells.data_coleta.needs_review).toBe(true);
    expect(afterRollback.result.blocks[0].metadata_cells.data_coleta.raw_value).toBe('14/11/26');
    expect(afterRollback.result.blocks[0].rows[1].cells.OVOS_INT.reviewed).toBe(true);

    // Nunca mutou o objeto original
    expect(initialJob).toEqual(snapshot);

    // Mesmo se servidor tentar alterar raw_value, applyCellUpdateInJob preserva raw_value original (INV-01)
    const tampered = { ...optOvos, raw_value: 'CORROMPIDO' };
    const safeJob = applyCellUpdateInJob(initialJob, tampered);
    expect(safeJob.result.blocks[0].rows[1].cells.OVOS_INT.raw_value).toBe('9');
  });

  it('findFieldSpec, getInitialDraftValue, validateDraftValue e coerceEditedValue respeitam o perfil', () => {
    const profile = buildProfileFixture();
    const doc = buildDocumentFixture();
    const metaCell = doc.blocks[0].metadata_cells.data_coleta;
    const ovosCell = doc.blocks[0].rows[1].cells.OVOS_INT;

    const dateSpec = findFieldSpec(profile, metaCell, true);
    expect(dateSpec?.regex).toBe('^\\d{2}/\\d{2}/\\d{2,4}$');
    expect(validateDraftValue('14/11/26', dateSpec)).toBeNull();
    expect(validateDraftValue('data-invalida', dateSpec)).toMatch(/padrão esperado/i);

    const nAvesSpec = findFieldSpec(profile, { column: 'N_AVES' }, false);
    expect(validateDraftValue('', nAvesSpec)).toMatch(/obrigatório/i);
    expect(validateDraftValue('25', nAvesSpec)).toMatch(/faixa esperada/i);
    expect(validateDraftValue('12', nAvesSpec)).toBeNull();

    const ovosSpec = findFieldSpec(profile, ovosCell, false);
    expect(validateDraftValue('abc', ovosSpec)).toMatch(/inteiro/i);
    expect(validateDraftValue('8', ovosSpec)).toBeNull();

    const decimalSpec = { data_type: 'decimal', range: { min: 0, max: 100 } };
    expect(validateDraftValue('12,5', decimalSpec)).toBeNull();
    expect(validateDraftValue('xx', decimalSpec)).toMatch(/decimal/i);

    expect(getInitialDraftValue(ovosCell)).toBe('9');
    expect(coerceEditedValue('8', ovosSpec, ovosCell)).toBe(8);
    expect(coerceEditedValue('8?', ovosSpec, ovosCell)).toBe('8?');
    expect(coerceEditedValue('12,5', decimalSpec, null)).toBe(12.5);
    expect(coerceEditedValue('', ovosSpec, ovosCell)).toBe('');
  });
});

describe('Sessão S20 — Task 2: CellInspector (T7.6 — recorte, fidelidade INV-01, blur INV-02, schema-driven INV-04)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('exibe recorte ampliado relativo (INV-05), fallback em erro, Lido (raw_value), Corrigido por você (human_value) e alertas', () => {
    const doc = buildDocumentFixture();
    const cell = {
      ...doc.blocks[0].rows[1].cells.OVOS_INT,
      human_value: 8,
      reviewed: true,
      needs_review: false,
    };
    const rowAlerts = doc.blocks[0].rows[1].alerts;

    render(
      <CellInspector
        cell={cell}
        cropUrl="/api/documents/job-s20-01/cells/b1-r2-OVOS_INT/crop?pad=8"
        contextLabel="Bloco 1 · linha 2 (GAIOLA 2) · OVOS_INT"
        rowAlerts={rowAlerts}
        canSkip
      />
    );

    expect(
      screen.getByRole('heading', { name: /Inspetor da célula — Bloco 1 · linha 2 \(GAIOLA 2\) · OVOS_INT/i })
    ).toBeInTheDocument();

    const cropImg = screen.getByRole('img', { name: /recorte ampliado.*OVOS_INT/i });
    expect(cropImg).toHaveAttribute(
      'src',
      '/api/documents/job-s20-01/cells/b1-r2-OVOS_INT/crop?pad=8'
    );

    // Fidelidade explícita (INV-01): mostra raw_value e human_value juntos
    expect(screen.getByText(/Lido:/i).parentElement).toHaveTextContent(/Lido:\s*9/i);
    expect(screen.getByText(/Corrigido por você:/i)).toHaveTextContent(/Corrigido por você:\s*8/i);
    expect(screen.getByText(/subgrupos:\s*3/i)).toBeInTheDocument();
    expect(screen.getByText(/62%/)).toBeInTheDocument();

    // Alertas da célula e da linha
    expect(screen.getByText(/multiplos_subgrupos_risco/i)).toBeInTheDocument();
    expect(screen.getByText(/acumulo_coleta_ovos/i)).toBeInTheDocument();

    // Fallback em erro no carregamento da imagem de recorte
    fireEvent.error(cropImg);
    expect(screen.getByText(/Recorte indisponível/i)).toBeInTheDocument();
  });

  it('[INV-02] validação inline no blur exibe aviso sem auto-corrigir e sem bloquear Salvar edição', () => {
    const doc = buildDocumentFixture();
    const metaCell = doc.blocks[0].metadata_cells.data_coleta;
    const onEdit = vi.fn();

    render(
      <CellInspector
        cell={metaCell}
        cropUrl="/api/documents/job-s20-01/cells/b1-meta-data_coleta/crop?pad=8"
        contextLabel="Bloco 1 · Metadado · data_coleta"
        fieldSpec={{ regex: '^\\d{2}/\\d{2}/\\d{2,4}$', data_type: 'text', required: true }}
        onEdit={onEdit}
      />
    );

    const input = screen.getByLabelText(/^Valor$/i);
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: '14-nov' } });
    fireEvent.blur(input);

    expect(input).toHaveAttribute('aria-invalid', 'true');
    expect(input).toHaveValue('14-nov');
    expect(screen.getByText(/padrão esperado/i)).toBeInTheDocument();

    const saveBtn = screen.getByRole('button', { name: /salvar edição/i });
    expect(saveBtn).not.toBeDisabled();
    fireEvent.click(saveBtn);

    expect(onEdit).toHaveBeenCalledTimes(1);
    expect(onEdit).toHaveBeenCalledWith(metaCell, '14-nov');
  });

  it('aciona Confirmar, Salvar edição (com coerção inteira) e Pular corretamente', () => {
    const doc = buildDocumentFixture();
    const cell = doc.blocks[0].rows[1].cells.OVOS_INT;
    const onConfirm = vi.fn();
    const onEdit = vi.fn();
    const onSkip = vi.fn();

    render(
      <CellInspector
        cell={cell}
        cropUrl="/api/documents/job-s20-01/cells/b1-r2-OVOS_INT/crop?pad=8"
        contextLabel="Bloco 1 · linha 2 (GAIOLA 2) · OVOS_INT"
        fieldSpec={{ data_type: 'tally_square_sum' }}
        canSkip
        onConfirm={onConfirm}
        onEdit={onEdit}
        onSkip={onSkip}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /confirmar/i }));
    expect(onConfirm).toHaveBeenCalledWith(cell);

    fireEvent.click(screen.getByRole('button', { name: /pular/i }));
    expect(onSkip).toHaveBeenCalledTimes(1);

    const input = screen.getByLabelText(/^Valor$/i);
    fireEvent.change(input, { target: { value: '7' } });
    fireEvent.click(screen.getByRole('button', { name: /salvar edição/i }));
    expect(onEdit).toHaveBeenCalledWith(cell, 7);
  });

  it('[INV-04] funciona com perfil genérico sintético (PESO_LIQ) e respeita estado isLocked', () => {
    const genericCell = {
      cell_id: 'b1-r1-PESO_LIQ',
      column: 'PESO_LIQ',
      raw_value: '12,4',
      parsed_value: 12.4,
      human_value: null,
      extractor_used: 'ppocr_onnx',
      confidence: 0.71,
      extractor_confidence: 0.71,
      needs_review: true,
      reviewed: false,
      subgroups_detected: null,
      alerts: [],
      crop_coordinates: [220, 40, 400, 100],
    };
    const onConfirm = vi.fn();
    const onEdit = vi.fn();

    const { rerender } = render(
      <CellInspector
        cell={genericCell}
        cropUrl="/api/documents/job-gen/cells/b1-r1-PESO_LIQ/crop?pad=8"
        contextLabel="Bloco 1 · linha 1 (AMOSTRA_ID A-01) · PESO_LIQ"
        fieldSpec={{ data_type: 'decimal', regex: '^\\d+([.,]\\d+)?$' }}
        onConfirm={onConfirm}
        onEdit={onEdit}
      />
    );

    const input = screen.getByLabelText(/^Valor$/i);
    fireEvent.change(input, { target: { value: '13,25' } });
    fireEvent.blur(input);
    expect(input).not.toHaveAttribute('aria-invalid', 'true');
    fireEvent.click(screen.getByRole('button', { name: /salvar edição/i }));
    expect(onEdit).toHaveBeenCalledWith(genericCell, 13.25);

    rerender(
      <CellInspector
        cell={genericCell}
        cropUrl="/api/documents/job-gen/cells/b1-r1-PESO_LIQ/crop?pad=8"
        contextLabel="Bloco 1 · linha 1 (AMOSTRA_ID A-01) · PESO_LIQ"
        isLocked
        onConfirm={onConfirm}
        onEdit={onEdit}
      />
    );

    expect(screen.getByText(/aprovado e bloqueado para edição/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Valor$/i)).toBeDisabled();
    expect(screen.getByRole('button', { name: /confirmar/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /salvar edição/i })).toBeDisabled();
  });
});

function createDeferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe('Sessão S20 — Task 3: ReviewPage (T7.6 PATCH otimista/rollback + T7.7 navegação completa por teclado)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('T7.6 [INV-01]: PATCH otimista atualiza contador antes da resposta, reconcilia edição e preserva raw_value', async () => {
    const doc = buildDocumentFixture();
    const profile = buildProfileFixture();
    const patchCalls = [];
    const firstPatchDeferred = createDeferred();

    vi.spyOn(globalThis, 'fetch').mockImplementation((url, init = {}) => {
      const urlStr = String(url);
      if (urlStr.endsWith('/api/documents/job-s20-01') && (!init.method || init.method === 'GET')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: 'job-s20-01',
              status: 'review_pending',
              stage: 'done',
              progress: 1.0,
              error: null,
              result: doc,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      if (urlStr.includes('/api/profiles/zootecnia_controle_semanal_v1')) {
        return Promise.resolve(
          new Response(JSON.stringify(profile), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          })
        );
      }
      if (init.method === 'PATCH') {
        const body = JSON.parse(init.body);
        patchCalls.push({ url: urlStr, body });
        if (urlStr.includes('b1-meta-data_coleta')) {
          return firstPatchDeferred.promise;
        }
        const ovosCell = doc.blocks[0].rows[1].cells.OVOS_INT;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              ...ovosCell,
              human_value: body.value,
              reviewed: true,
              needs_review: false,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${urlStr}`));
    });

    render(
      <MemoryRouter initialEntries={['/documentos/job-s20-01']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByTestId('cell-inspector')).toBeInTheDocument();
    const counterRegion = screen.getByText(/para revisar/i).closest('[aria-live="polite"]');
    expect(counterRegion).toHaveTextContent(/3\s*para revisar/i);

    // Confirma b1-meta-data_coleta: contador cai 3 -> 2 IMEDIATAMENTE (otimista) antes da Promise resolver
    fireEvent.click(screen.getByRole('button', { name: /confirmar/i }));
    expect(counterRegion).toHaveTextContent(/2\s*para revisar/i);
    expect(screen.getByTestId('cell-inspector')).toHaveTextContent('b1-r2-OVOS_INT');

    await act(async () => {
      const metaCell = doc.blocks[0].metadata_cells.data_coleta;
      firstPatchDeferred.resolve(
        new Response(
          JSON.stringify({ ...metaCell, reviewed: true, needs_review: false }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      );
      await firstPatchDeferred.promise;
    });

    // Edita OVOS_INT de 9 para 8
    const input = screen.getByLabelText(/^Valor$/i);
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: '8' } });
    fireEvent.click(screen.getByRole('button', { name: /salvar edição/i }));

    await waitFor(() => {
      expect(patchCalls).toHaveLength(2);
    });
    expect(patchCalls[0]).toEqual({
      url: '/api/documents/job-s20-01/cells/b1-meta-data_coleta',
      body: { action: 'confirm' },
    });
    expect(patchCalls[1]).toEqual({
      url: '/api/documents/job-s20-01/cells/b1-r2-OVOS_INT',
      body: { action: 'edit', value: 8 },
    });
    expect(counterRegion).toHaveTextContent(/1\s*para revisar/i);

    // Seleciona OVOS_INT na aba Todas para comprovar INV-01 (Lido: 9 intacto + Corrigido por você: 8)
    fireEvent.click(screen.getByRole('button', { name: /^todas$/i }));
    fireEvent.click(screen.getByRole('button', { name: /OVOS_INT, linha 2, GAIOLA 2: 8/i }));
    const inspector = screen.getByTestId('cell-inspector');
    expect(inspector).toHaveTextContent(/Lido:\s*9/i);
    expect(inspector).toHaveTextContent(/Corrigido por você:\s*8/i);
  });

  it('T7.6 [INV-01]: rollback cirúrgico em erro HTTP 500 restaura célula, contador e exibe alerta acionável', async () => {
    const doc = buildDocumentFixture();
    const profile = buildProfileFixture();
    const patchDeferred = createDeferred();

    vi.spyOn(globalThis, 'fetch').mockImplementation((url, init = {}) => {
      const urlStr = String(url);
      if (urlStr.endsWith('/api/documents/job-s20-01') && (!init.method || init.method === 'GET')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: 'job-s20-01',
              status: 'review_pending',
              stage: 'done',
              progress: 1.0,
              error: null,
              result: doc,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      if (urlStr.includes('/api/profiles/')) {
        return Promise.resolve(
          new Response(JSON.stringify(profile), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          })
        );
      }
      if (init.method === 'PATCH') {
        return patchDeferred.promise;
      }
      return Promise.reject(new Error(`Unexpected fetch: ${urlStr}`));
    });

    render(
      <MemoryRouter initialEntries={['/documentos/job-s20-01']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByTestId('cell-inspector')).toBeInTheDocument();
    const counterRegion = screen.getByText(/para revisar/i).closest('[aria-live="polite"]');
    expect(counterRegion).toHaveTextContent(/3\s*para revisar/i);

    // Edita data_coleta com atualização otimista
    const input = screen.getByLabelText(/^Valor$/i);
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: '16/11/26' } });
    fireEvent.click(screen.getByRole('button', { name: /salvar edição/i }));

    // Otimista: 2 para revisar e avançou para OVOS_INT
    expect(counterRegion).toHaveTextContent(/2\s*para revisar/i);

    // Servidor retorna HTTP 500 -> rollback!
    await act(async () => {
      patchDeferred.resolve(
        new Response(
          JSON.stringify({ code: 'internal_error', message: 'Falha ao gravar no disco' }),
          { status: 500, headers: { 'Content-Type': 'application/json' } }
        )
      );
      await patchDeferred.promise;
    });

    // Rollback completo: contador volta a 3, re-seleciona b1-meta-data_coleta, raw_value intacto e role="alert"
    expect(counterRegion).toHaveTextContent(/3\s*para revisar/i);
    const inspector = screen.getByTestId('cell-inspector');
    expect(inspector).toHaveTextContent('b1-meta-data_coleta');
    expect(inspector).toHaveTextContent(/Lido:\s*14\/11\/26/i);
    expect(screen.getByRole('alert')).toHaveTextContent(/valor anterior foi restaurado/i);
  });

  it('T7.7: permite revisar ficha inteira (3 -> 0 pendentes) 100% por teclado (J/K/Tab/Shift+Tab/Enter/E/digitação direta/Esc)', async () => {
    const doc = buildDocumentFixture();
    doc.blocks[0].rows[1].alerts = [];
    const profile = buildProfileFixture();
    const patchCalls = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation((url, init = {}) => {
      const urlStr = String(url);
      if (urlStr.endsWith('/api/documents/job-s20-01') && (!init.method || init.method === 'GET')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: 'job-s20-01',
              status: 'review_pending',
              stage: 'done',
              progress: 1.0,
              error: null,
              result: doc,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      if (urlStr.includes('/api/profiles/')) {
        return Promise.resolve(
          new Response(JSON.stringify(profile), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          })
        );
      }
      if (init.method === 'PATCH') {
        const body = JSON.parse(init.body);
        patchCalls.push({ url: urlStr, body });
        const cellId = urlStr.split('/cells/')[1];
        const allCells = [
          doc.blocks[0].metadata_cells.data_coleta,
          ...Object.values(doc.blocks[0].rows[1].cells),
        ];
        const found = allCells.find((c) => c.cell_id === cellId);
        return Promise.resolve(
          new Response(
            JSON.stringify({
              ...found,
              human_value: body.action === 'edit' ? body.value : found.human_value,
              reviewed: true,
              needs_review: false,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${urlStr}`));
    });

    render(
      <MemoryRouter initialEntries={['/documentos/job-s20-01']}>
        <AppRoutes />
      </MemoryRouter>
    );

    const inspector = await screen.findByTestId('cell-inspector');
    const counterRegion = screen.getByText(/para revisar/i).closest('[aria-live="polite"]');
    expect(inspector).toHaveTextContent('b1-meta-data_coleta');

    // Navegação por teclado: J -> OVOS_INT, K -> data_coleta, Tab -> OVOS_INT, Shift+Tab -> data_coleta
    fireEvent.keyDown(window, { key: 'j' });
    expect(inspector).toHaveTextContent('b1-r2-OVOS_INT');

    fireEvent.keyDown(window, { key: 'k' });
    expect(inspector).toHaveTextContent('b1-meta-data_coleta');

    fireEvent.keyDown(window, { key: 'Tab' });
    expect(inspector).toHaveTextContent('b1-r2-OVOS_INT');

    fireEvent.keyDown(window, { key: 'Tab', shiftKey: true });
    expect(inspector).toHaveTextContent('b1-meta-data_coleta');

    // Enter confirma célula 1 (3 -> 2) e avança para OVOS_INT
    fireEvent.keyDown(window, { key: 'Enter' });
    expect(counterRegion).toHaveTextContent(/2\s*para revisar/i);
    expect(inspector).toHaveTextContent('b1-r2-OVOS_INT');

    // E entra em modo edição; digitar 'j'/'k'/'8' dentro do input NÃO dispara navegação; Esc cancela sem PATCH
    fireEvent.keyDown(window, { key: 'e' });
    const input = screen.getByLabelText(/^Valor$/i);
    expect(document.activeElement).toBe(input);

    fireEvent.keyDown(input, { key: 'j' });
    fireEvent.change(input, { target: { value: '8' } });
    expect(inspector).toHaveTextContent('b1-r2-OVOS_INT');

    fireEvent.keyDown(input, { key: 'Escape' });
    expect(input).toHaveValue('9');
    expect(document.activeElement).not.toBe(input);
    expect(patchCalls).toHaveLength(1);

    // Digitação direta ('7') entra em modo edição com '7' e Enter salva PATCH { action: 'edit', value: 7 } (2 -> 1)
    fireEvent.keyDown(window, { key: '7' });
    expect(document.activeElement).toBe(input);
    expect(input).toHaveValue('7');
    fireEvent.keyDown(input, { key: 'Enter' });

    expect(counterRegion).toHaveTextContent(/1\s*para revisar/i);
    expect(inspector).toHaveTextContent('b1-r2-OVOS_QUEB');

    // E + '1' + Enter revisa a última célula (1 -> 0)
    fireEvent.keyDown(window, { key: 'E' });
    fireEvent.change(input, { target: { value: '1' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() => {
      expect(patchCalls).toHaveLength(3);
    });
    expect(counterRegion).toHaveTextContent(/0\s*para revisar/i);
    expect(counterRegion).toHaveTextContent(/6\s*validadas/i);
    expect(screen.getByText(/Nenhuma célula pendente de revisão/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /próxima sinalizada/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /pular/i })).toBeDisabled();

    // Atalhos em fila zerada não lançam erro
    expect(() => {
      fireEvent.keyDown(window, { key: 'j' });
      fireEvent.keyDown(window, { key: 'k' });
      fireEvent.keyDown(window, { key: 'Tab' });
    }).not.toThrow();
  });

  it('T7.6 [INV-04][INV-02]: ReviewPage integra perfil genérico (AMOSTRA_ID/PESO_LIQ), valida regex no blur e salva sem alterar raw_value', async () => {
    const genericDoc = {
      job_id: 'job-gen-01',
      profile_id: 'lab_amostras_v1',
      document_title: 'Planilha de amostras',
      export_mode: 'tabular_tidy',
      blocks: [
        {
          block_index: 1,
          metadata: { lote: 'L-42' },
          metadata_cells: {},
          bbox: [0, 0, 800, 400],
          rows: [
            {
              row_index: 1,
              alerts: [],
              cells: {
                AMOSTRA_ID: {
                  cell_id: 'b1-r1-AMOSTRA_ID',
                  column: 'AMOSTRA_ID',
                  raw_value: 'A-01',
                  parsed_value: 'A-01',
                  human_value: null,
                  extractor_used: 'ppocr_onnx',
                  confidence: 0.99,
                  extractor_confidence: 0.99,
                  needs_review: false,
                  reviewed: false,
                  subgroups_detected: null,
                  alerts: [],
                  crop_coordinates: [20, 40, 200, 100],
                },
                PESO_LIQ: {
                  cell_id: 'b1-r1-PESO_LIQ',
                  column: 'PESO_LIQ',
                  raw_value: '12,4',
                  parsed_value: 12.4,
                  human_value: null,
                  extractor_used: 'ppocr_onnx',
                  confidence: 0.71,
                  extractor_confidence: 0.71,
                  needs_review: true,
                  reviewed: false,
                  subgroups_detected: null,
                  alerts: [],
                  crop_coordinates: [220, 40, 400, 100],
                },
              },
            },
          ],
        },
      ],
      footer_notes: {},
      document_alerts: [],
      stats: {
        total_cells: 2,
        empty_cells: 0,
        ocr_cells: 2,
        vlm_cells: 0,
        vlm_calls: 0,
        jev_calls: 0,
        flagged_cells: 1,
        rotation_applied: 0,
        tables_detected: 1,
        timings_ms: { vision: 5, extraction: 10, symbolic: 2, decision: 0 },
      },
      provenance: {
        pipeline_version: '0.1.0',
        profile_id: 'lab_amostras_v1',
        profile_sha256: 'def456',
        vlm_model: 'none',
        jev_model: 'none',
        ocr_models_sha256: {},
        seed: 42,
        temperature: 0,
        mock_mode: true,
      },
    };
    const genericProfile = {
      profile_id: 'lab_amostras_v1',
      layout: { peripheral_metadata: [] },
      columns: [
        { canonical_name: 'AMOSTRA_ID', data_type: 'text', required: true },
        {
          canonical_name: 'PESO_LIQ',
          data_type: 'decimal',
          regex: '^\\d+([.,]\\d+)?$',
          range: { min: 0, max: 500 },
        },
      ],
    };
    const patchBodies = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation((url, init = {}) => {
      const urlStr = String(url);
      if (urlStr.endsWith('/api/documents/job-gen-01') && (!init.method || init.method === 'GET')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: 'job-gen-01',
              status: 'review_pending',
              stage: 'done',
              progress: 1.0,
              error: null,
              result: genericDoc,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      if (urlStr.endsWith('/api/profiles/lab_amostras_v1')) {
        return Promise.resolve(
          new Response(JSON.stringify(genericProfile), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          })
        );
      }
      if (init.method === 'PATCH') {
        const body = JSON.parse(init.body);
        patchBodies.push(body);
        return Promise.resolve(
          new Response(
            JSON.stringify({
              ...genericDoc.blocks[0].rows[0].cells.PESO_LIQ,
              human_value: body.value,
              reviewed: true,
              needs_review: false,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${urlStr}`));
    });

    render(
      <MemoryRouter initialEntries={['/documentos/job-gen-01']}>
        <AppRoutes />
      </MemoryRouter>
    );

    const inspector = await screen.findByTestId('cell-inspector');
    expect(inspector).toHaveTextContent('Bloco 1 · linha 1 (AMOSTRA_ID A-01) · PESO_LIQ');

    // Aguarda carregamento do perfil genérico e dispara blur com valor inválido
    await waitFor(() => {
      const input = screen.getByLabelText(/^Valor$/i);
      fireEvent.focus(input);
      fireEvent.change(input, { target: { value: '12,4g?' } });
      fireEvent.blur(input);
      expect(input).toHaveAttribute('aria-invalid', 'true');
    });

    // Humano mantém palavra final e salva valor literal (INV-02), preservando raw_value (INV-01)
    fireEvent.click(screen.getByRole('button', { name: /salvar edição/i }));
    await waitFor(() => {
      expect(patchBodies).toEqual([{ action: 'edit', value: '12,4g?' }]);
    });
    expect(inspector).toHaveTextContent(/Lido:\s*12,4/i);
    expect(inspector).toHaveTextContent(/Corrigido por você:\s*12,4g\?/i);
  });

  it('T7.6/T7.7: documento approved bloqueia ações e atalhos sem enviar PATCH', async () => {
    const doc = buildDocumentFixture();
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((url) => {
      const urlStr = String(url);
      if (urlStr.endsWith('/api/documents/job-s20-01')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: 'job-s20-01',
              status: 'approved',
              stage: 'done',
              progress: 1.0,
              error: null,
              result: doc,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
    });

    render(
      <MemoryRouter initialEntries={['/documentos/job-s20-01']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByText(/aprovado e bloqueado para edição/i)).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'Enter' });
    fireEvent.keyDown(window, { key: 'e' });
    fireEvent.keyDown(window, { key: '5' });

    const patchCalls = fetchMock.mock.calls.filter(([, init]) => init?.method === 'PATCH');
    expect(patchCalls).toHaveLength(0);
  });
});
