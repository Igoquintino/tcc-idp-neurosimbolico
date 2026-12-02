import { MemoryRouter } from 'react-router-dom';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AppRoutes } from '../App.jsx';
import ExportBar from '../components/ExportBar.jsx';
import {
  createReviewMetricsState,
  finalizeReviewMetrics,
  recordInteraction,
} from '../utils/reviewMetrics.js';

function makeCell(cellId, column, overrides = {}) {
  return {
    cell_id: cellId,
    column,
    raw_value: '1',
    parsed_value: 1,
    human_value: null,
    extractor_used: 'ppocr_onnx',
    confidence: 0.96,
    extractor_confidence: 0.96,
    needs_review: false,
    reviewed: false,
    subgroups_detected: null,
    alerts: [],
    crop_coordinates: [10, 10, 80, 40],
    ...overrides,
  };
}

function buildGenericDocument({
  jobId = 'job-s22-01',
  pending = true,
  documentAlerts = [],
  footerNotes = {},
} = {}) {
  return {
    job_id: jobId,
    profile_id: 'lab_amostras_v1',
    document_title: 'Planilha de amostras',
    export_mode: 'layout_papel',
    blocks: [
      {
        block_index: 1,
        metadata: { lote: 'L-42', operador: 'Ana' },
        metadata_cells: {},
        bbox: [0, 0, 600, 300],
        rows: [
          {
            row_index: 1,
            alerts: [],
            cells: {
              AMOSTRA_ID: makeCell('b1-r1-AMOSTRA_ID', 'AMOSTRA_ID', {
                raw_value: 'A-01',
                parsed_value: 'A-01',
              }),
              PESO_LIQ: makeCell('b1-r1-PESO_LIQ', 'PESO_LIQ', {
                raw_value: '12,4',
                parsed_value: 12.4,
                confidence: pending ? 0.62 : 0.95,
                needs_review: pending,
                alerts: pending
                  ? [
                      {
                        rule_id: 'low_conf',
                        severity: 'warning',
                        source: 'extractor',
                        message: 'Baixa confiança de leitura',
                      },
                    ]
                  : [],
              }),
            },
          },
          {
            row_index: 2,
            alerts: [],
            cells: {
              AMOSTRA_ID: makeCell('b1-r2-AMOSTRA_ID', 'AMOSTRA_ID', {
                raw_value: 'A-02',
                parsed_value: 'A-02',
              }),
              PESO_LIQ: makeCell('b1-r2-PESO_LIQ', 'PESO_LIQ', {
                raw_value: '8,0',
                parsed_value: 8.0,
                confidence: pending ? 0.58 : 0.95,
                needs_review: pending,
                alerts: pending
                  ? [
                      {
                        rule_id: 'low_conf',
                        severity: 'warning',
                        source: 'extractor',
                        message: 'Confirmar dígito decimal',
                      },
                    ]
                  : [],
              }),
            },
          },
        ],
      },
    ],
    footer_notes: footerNotes,
    document_alerts: documentAlerts,
    stats: {
      total_cells: 4,
      empty_cells: 0,
      ocr_cells: 4,
      vlm_cells: 0,
      vlm_calls: 0,
      jev_calls: 0,
      flagged_cells: pending ? 2 : 0,
      rotation_applied: 0,
      tables_detected: 1,
      timings_ms: { vision: 5, extraction: 5, symbolic: 2, decision: 1 },
    },
    provenance: {
      pipeline_version: '0.1.0',
      profile_id: 'lab_amostras_v1',
      profile_sha256: 'abc123',
      vlm_model: '@cf/google/gemma-4-26b-a4b-it',
      jev_model: 'typesafe/jev-1.14',
      ocr_models_sha256: {},
      seed: 42,
      temperature: 0.0,
      mock_mode: true,
    },
  };
}

describe('Sessão S22 — T7.8 ExportBar + T7.10 Métricas de Revisão + Ressalva S6', () => {
  const origCreateObjectUrl = URL.createObjectURL;
  const origRevokeObjectUrl = URL.revokeObjectURL;

  afterEach(() => {
    vi.restoreAllMocks();
    URL.createObjectURL = origCreateObjectUrl;
    URL.revokeObjectURL = origRevokeObjectUrl;
  });

  it('T7.10 (unit): reviewMetrics contabiliza ações de teclado/mouse, ratio e duração', () => {
    const emptyState = createReviewMetricsState({
      startedAt: '2026-12-02T12:00:00.000Z',
      cellsFlagged: 0,
    });
    const emptyFinal = finalizeReviewMetrics(emptyState, '2026-12-02T12:00:05.000Z');
    expect(emptyFinal.keyboard_vs_mouse_ratio).toBeNull();
    expect(emptyFinal.duration_ms).toBe(5000);

    let state = createReviewMetricsState({
      startedAt: '2026-12-02T12:00:00.000Z',
      cellsFlagged: 3,
    });
    state = recordInteraction(state, { kind: 'navigate', inputMethod: 'keyboard' });
    state = recordInteraction(state, { kind: 'confirm', inputMethod: 'keyboard' });
    state = recordInteraction(state, { kind: 'edit', inputMethod: 'keyboard' });
    state = recordInteraction(state, { kind: 'confirm', inputMethod: 'mouse' });

    const finalized = finalizeReviewMetrics(state, '2026-12-02T12:01:00.000Z');
    expect(finalized).toEqual({
      review_started_at: '2026-12-02T12:00:00.000Z',
      review_finished_at: '2026-12-02T12:01:00.000Z',
      duration_ms: 60000,
      cells_flagged: 3,
      cells_confirmed: 2,
      cells_edited: 1,
      keyboard_actions: 3,
      mouse_actions: 1,
      keyboard_vs_mouse_ratio: 0.75,
    });
  });

  it('T7.8: ExportBar com pendingCount=2 pede confirmação explícita antes de aprovar', () => {
    const onApproveAndExport = vi.fn();
    const onDownloadCsv = vi.fn();

    render(
      <ExportBar
        jobId="job-s22-01"
        status="review_pending"
        pendingCount={2}
        mode="layout_papel"
        onModeChange={vi.fn()}
        onApproveAndExport={onApproveAndExport}
        onDownloadCsv={onDownloadCsv}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /aprovar e baixar csv/i }));

    const dialog = screen.getByRole('alertdialog', {
      name: /confirmar aprovação com pendências/i,
    });
    expect(dialog).toHaveTextContent('Ainda há 2 células sinalizadas. Aprovar mesmo assim?');
    expect(onApproveAndExport).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole('button', { name: /cancelar/i }));
    expect(
      screen.queryByRole('alertdialog', { name: /confirmar aprovação com pendências/i })
    ).not.toBeInTheDocument();
    expect(onApproveAndExport).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: /aprovar e baixar csv/i }));
    fireEvent.click(
      screen.getByRole('button', { name: /confirmar aprovação e baixar/i })
    );
    expect(onApproveAndExport).toHaveBeenCalledTimes(1);
    expect(onApproveAndExport).toHaveBeenCalledWith('layout_papel');
  });

  it('T7.8: pendingCount=0 aprova direto, alterna para tabular_tidy e baixa CSV igual ao golden file', async () => {
    const goldenTabularBytes = new Uint8Array([
      0xef,
      0xbb,
      0xbf,
      ...new TextEncoder().encode(
        'data_coleta;grupo;GAIOLA;N_AVES;OVOS_INT;OVOS_QUEB;AVES_MORTAS\n' +
          '14/11/26;2;1;6;5;0;0\n' +
          '14/11/26;2;2;6;;1;0\n' +
          '16/11/26;2;1;6;8;0;1\n'
      ),
    ]);

    const doc = buildGenericDocument({ jobId: 'job-s22-zero', pending: false });
    let capturedBlob = null;
    let capturedFilename = null;
    URL.createObjectURL = vi.fn((blob) => {
      capturedBlob = blob;
      return 'blob:http://localhost/csv-1';
    });
    URL.revokeObjectURL = vi.fn();

    const origCreateElement = document.createElement.bind(document);
    vi.spyOn(document, 'createElement').mockImplementation((tagName, options) => {
      const el = origCreateElement(tagName, options);
      if (String(tagName).toLowerCase() === 'a') {
        el.click = () => {
          capturedFilename = el.getAttribute('download');
        };
      }
      return el;
    });

    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((url, init = {}) => {
      const urlStr = String(url);
      if (urlStr.endsWith('/api/documents/job-s22-zero')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: 'job-s22-zero',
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
      if (urlStr.endsWith('/api/profiles/lab_amostras_v1')) {
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }
      if (urlStr.endsWith('/api/documents/job-s22-zero/approve') && init.method === 'POST') {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: 'job-s22-zero',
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
      if (urlStr.includes('/api/documents/job-s22-zero/export?mode=tabular_tidy')) {
        return Promise.resolve(
          new Response(goldenTabularBytes, {
            status: 200,
            headers: {
              'Content-Type': 'text/csv; charset=utf-8',
              'Content-Disposition':
                'attachment; filename="zootecnia_controle_semanal_v1_2_14-11-26_tabular_tidy.csv"',
            },
          })
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${urlStr}`));
    });

    render(
      <MemoryRouter initialEntries={['/documentos/job-s22-zero']}>
        <AppRoutes />
      </MemoryRouter>
    );

    const tidyRadio = await screen.findByRole('radio', { name: /tabular/i });
    fireEvent.click(tidyRadio);

    fireEvent.click(screen.getByRole('button', { name: /aprovar e baixar csv/i }));

    expect(
      screen.queryByRole('alertdialog', { name: /confirmar aprovação com pendências/i })
    ).not.toBeInTheDocument();

    await waitFor(() => {
      expect(capturedBlob).not.toBeNull();
    });

    expect(capturedFilename).toBe(
      'zootecnia_controle_semanal_v1_2_14-11-26_tabular_tidy.csv'
    );
    const downloadedBytes = new Uint8Array(await capturedBlob.arrayBuffer());
    expect(downloadedBytes).toEqual(goldenTabularBytes);
    expect(await screen.findByText(/^documento aprovado$/i)).toBeInTheDocument();
    expect(
      fetchMock.mock.calls.some(([u]) => String(u).endsWith('/approve'))
    ).toBe(true);
  });

  it('T7.8: documento já approved permite baixar nos 2 modos sem chamar POST /approve novamente', async () => {
    const doc = buildGenericDocument({ jobId: 'job-s22-approved', pending: false });
    URL.createObjectURL = vi.fn().mockReturnValue('blob:http://localhost/csv-2');
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((url) => {
      const urlStr = String(url);
      if (urlStr.endsWith('/api/documents/job-s22-approved')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: 'job-s22-approved',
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
      if (urlStr.endsWith('/api/profiles/lab_amostras_v1')) {
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }
      if (urlStr.includes('/api/documents/job-s22-approved/export')) {
        return Promise.resolve(
          new Response(new Uint8Array([0xef, 0xbb, 0xbf, 97, 10]), {
            status: 200,
            headers: {
              'Content-Type': 'text/csv; charset=utf-8',
              'Content-Disposition': 'attachment; filename="lab_amostras_v1_L-42.csv"',
            },
          })
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${urlStr}`));
    });

    render(
      <MemoryRouter initialEntries={['/documentos/job-s22-approved']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByText(/^documento aprovado$/i)).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /aprovar e baixar csv/i })
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^baixar csv$/i }));
    await waitFor(() => {
      expect(screen.getByText(/arquivo gerado:/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('radio', { name: /tabular/i }));
    fireEvent.click(screen.getByRole('button', { name: /^baixar csv$/i }));

    await waitFor(() => {
      const exportCalls = fetchMock.mock.calls.filter(([u]) =>
        String(u).includes('/export')
      );
      expect(exportCalls.map(([u]) => String(u))).toEqual([
        '/api/documents/job-s22-approved/export?mode=layout_papel',
        '/api/documents/job-s22-approved/export?mode=tabular_tidy',
      ]);
      expect(screen.getByRole('button', { name: /^baixar csv$/i })).toBeEnabled();
    });

    const approveCalls = fetchMock.mock.calls.filter(([u]) =>
      String(u).endsWith('/approve')
    );
    expect(approveCalls).toHaveLength(0);
  });

  it('T7.10 (integração): ReviewPage envia review_metrics no POST /approve sem inflar contadores em PATCH falho', async () => {
    const doc = buildGenericDocument({ jobId: 'job-s22-metrics', pending: true });
    let approveBody = null;
    let firstPatch = true;

    URL.createObjectURL = vi.fn().mockReturnValue('blob:http://localhost/csv-3');
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

    vi.spyOn(globalThis, 'fetch').mockImplementation((url, init = {}) => {
      const urlStr = String(url);
      if (urlStr.endsWith('/api/documents/job-s22-metrics')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: 'job-s22-metrics',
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
      if (urlStr.endsWith('/api/profiles/lab_amostras_v1')) {
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }
      if (urlStr.includes('/cells/') && init.method === 'PATCH') {
        if (firstPatch) {
          firstPatch = false;
          return Promise.resolve(
            new Response(
              JSON.stringify({ code: 'internal_error', message: 'Falha transitória' }),
              { status: 500, headers: { 'Content-Type': 'application/json' } }
            )
          );
        }
        const body = JSON.parse(init.body);
        const cellId = urlStr.split('/cells/')[1];
        const targetRow = doc.blocks[0].rows.find(
          (r) => r.cells.PESO_LIQ.cell_id === cellId
        );
        const baseCell = targetRow.cells.PESO_LIQ;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              ...baseCell,
              human_value: body.action === 'edit' ? body.value : baseCell.human_value,
              reviewed: true,
              needs_review: false,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      if (urlStr.endsWith('/api/documents/job-s22-metrics/approve') && init.method === 'POST') {
        approveBody = JSON.parse(init.body);
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: 'job-s22-metrics',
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
      if (urlStr.includes('/api/documents/job-s22-metrics/export')) {
        return Promise.resolve(
          new Response(new Uint8Array([0xef, 0xbb, 0xbf, 97, 10]), {
            status: 200,
            headers: {
              'Content-Type': 'text/csv; charset=utf-8',
              'Content-Disposition': 'attachment; filename="lab_amostras_v1_L-42.csv"',
            },
          })
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${urlStr}`));
    });

    render(
      <MemoryRouter initialEntries={['/documentos/job-s22-metrics']}>
        <AppRoutes />
      </MemoryRouter>
    );

    await screen.findByTestId('cell-inspector');

    // 1. Confirmação via teclado que falha (500 -> rollback) NÃO deve incrementar cells_confirmed
    fireEvent.keyDown(window, { key: 'Enter' });
    await screen.findByText(/o valor anterior foi restaurado/i);

    // 2. Confirmação via teclado com sucesso -> cells_confirmed = 1
    fireEvent.keyDown(window, { key: 'Enter' });
    await waitFor(() => {
      expect(screen.getByTestId('cell-inspector')).toHaveTextContent('b1-r2-PESO_LIQ');
    });

    // 3. Edição via mouse na segunda célula -> cells_edited = 1
    const input = screen.getByLabelText(/^Valor$/i);
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: '8.5' } });
    fireEvent.click(screen.getByRole('button', { name: /salvar edição/i }));

    await waitFor(() => {
      expect(screen.getByText(/validadas/i).parentElement).toHaveTextContent('0 para revisar');
    });

    fireEvent.click(screen.getByRole('button', { name: /aprovar e baixar csv/i }));

    await waitFor(() => {
      expect(approveBody).not.toBeNull();
    });

    const metrics = approveBody.review_metrics;
    expect(metrics).toBeDefined();
    expect(typeof metrics.review_started_at).toBe('string');
    expect(typeof metrics.review_finished_at).toBe('string');
    expect(metrics.duration_ms).toBeGreaterThanOrEqual(0);
    expect(metrics.cells_flagged).toBe(2);
    expect(metrics.cells_confirmed).toBe(1);
    expect(metrics.cells_edited).toBe(1);
    expect(metrics.keyboard_actions).toBeGreaterThanOrEqual(1);
    expect(metrics.mouse_actions).toBeGreaterThanOrEqual(1);
    expect(metrics.keyboard_vs_mouse_ratio).toBeGreaterThan(0);
    expect(metrics.keyboard_vs_mouse_ratio).toBeLessThanOrEqual(1);
  });

  it('Ressalva S6: exibe document_alerts e footer_notes (OBS) sem auto-correção (INV-02)', async () => {
    const doc = buildGenericDocument({
      jobId: 'job-s22-obs',
      pending: false,
      documentAlerts: [
        {
          rule_id: 'ink_outside_grid',
          severity: 'warning',
          source: 'vision',
          message: 'Tinta detectada fora da grade principal.',
        },
      ],
      footerNotes: {
        OBS: '12.5g anotado na margem sem conversao',
      },
    });

    vi.spyOn(globalThis, 'fetch').mockImplementation((url) => {
      const urlStr = String(url);
      if (urlStr.endsWith('/api/documents/job-s22-obs')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: 'job-s22-obs',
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
      if (urlStr.endsWith('/api/profiles/lab_amostras_v1')) {
        return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
      }
      return Promise.reject(new Error(`Unexpected fetch: ${urlStr}`));
    });

    render(
      <MemoryRouter initialEntries={['/documentos/job-s22-obs']}>
        <AppRoutes />
      </MemoryRouter>
    );

    const docAlerts = await screen.findByLabelText(/alertas do documento/i);
    expect(docAlerts).toHaveTextContent('ink_outside_grid');
    expect(docAlerts).toHaveTextContent('Tinta detectada fora da grade principal.');

    const footerSection = screen.getByLabelText(/observações da ficha/i);
    expect(footerSection).toHaveTextContent('OBS');
    expect(footerSection).toHaveTextContent('12.5g anotado na margem sem conversao');
  });
});
