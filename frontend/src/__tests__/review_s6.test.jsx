import { MemoryRouter } from 'react-router-dom';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import AuditTable from '../components/AuditTable.jsx';
import ImageViewer from '../components/ImageViewer.jsx';
import ProcessingStatus from '../components/ProcessingStatus.jsx';
import useJobPolling from '../hooks/useJobPolling.js';
import ReviewPage from '../pages/ReviewPage.jsx';

function buildFullDocumentFixture() {
  return {
    job_id: 'job-s6-01',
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
              OVOS_INT: {
                cell_id: 'b1-r1-OVOS_INT',
                column: 'OVOS_INT',
                raw_value: '5',
                parsed_value: 5,
                human_value: null,
                extractor_used: 'vlm_tally',
                confidence: 0.94,
                extractor_confidence: 0.94,
                needs_review: false,
                reviewed: false,
                subgroups_detected: 2,
                alerts: [],
                crop_coordinates: [300, 80, 440, 130],
              },
              OVOS_QUEB: {
                cell_id: 'b1-r1-OVOS_QUEB',
                column: 'OVOS_QUEB',
                raw_value: null,
                parsed_value: 0,
                human_value: null,
                extractor_used: 'empty_default',
                confidence: 1.0,
                extractor_confidence: 1.0,
                needs_review: false,
                reviewed: false,
                subgroups_detected: null,
                alerts: [],
                crop_coordinates: [460, 80, 600, 130],
              },
            },
          },
          {
            row_index: 2,
            alerts: [],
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
              N_AVES: {
                cell_id: 'b1-r2-N_AVES',
                column: 'N_AVES',
                raw_value: '6',
                parsed_value: 6,
                human_value: 7,
                extractor_used: 'human',
                confidence: 1.0,
                extractor_confidence: 0.89,
                needs_review: false,
                reviewed: true,
                subgroups_detected: null,
                alerts: [],
                crop_coordinates: [160, 150, 280, 200],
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
                    rule_id: 'acumulo_coleta_ovos',
                    severity: 'warning',
                    source: 'rule',
                    message: 'Total de ovos excede nº de aves',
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
      {
        block_index: 2,
        metadata: { data_coleta: '15/11/26', grupo: '2' },
        metadata_cells: {},
        bbox: [0, 300, 800, 600],
        rows: [
          {
            row_index: 1,
            alerts: [],
            cells: {
              GAIOLA: {
                cell_id: 'b2-r1-GAIOLA',
                column: 'GAIOLA',
                raw_value: '1',
                parsed_value: 1,
                human_value: null,
                extractor_used: 'ppocr_onnx',
                confidence: 0.99,
                extractor_confidence: 0.99,
                needs_review: false,
                reviewed: false,
                subgroups_detected: null,
                alerts: [],
                crop_coordinates: [20, 340, 140, 390],
              },
              N_AVES: {
                cell_id: 'b2-r1-N_AVES',
                column: 'N_AVES',
                raw_value: '5',
                parsed_value: 5,
                human_value: null,
                extractor_used: 'ppocr_onnx',
                confidence: 0.95,
                extractor_confidence: 0.95,
                needs_review: false,
                reviewed: false,
                subgroups_detected: null,
                alerts: [],
                crop_coordinates: [160, 340, 280, 390],
              },
              OVOS_INT: {
                cell_id: 'b2-r1-OVOS_INT',
                column: 'OVOS_INT',
                raw_value: '4',
                parsed_value: 4,
                human_value: null,
                extractor_used: 'vlm_tally',
                confidence: 0.95,
                extractor_confidence: 0.95,
                needs_review: false,
                reviewed: false,
                subgroups_detected: 1,
                alerts: [],
                crop_coordinates: [300, 340, 440, 390],
              },
              OVOS_QUEB: {
                cell_id: 'b2-r1-OVOS_QUEB',
                column: 'OVOS_QUEB',
                raw_value: null,
                parsed_value: 0,
                human_value: null,
                extractor_used: 'empty_default',
                confidence: 1.0,
                extractor_confidence: 1.0,
                needs_review: false,
                reviewed: false,
                subgroups_detected: null,
                alerts: [],
                crop_coordinates: [460, 340, 600, 390],
              },
            },
          },
        ],
      },
    ],
    footer_notes: {},
    document_alerts: [],
    stats: {
      total_cells: 13,
      empty_cells: 2,
      ocr_cells: 6,
      vlm_cells: 4,
      vlm_calls: 1,
      jev_calls: 1,
      flagged_cells: 3,
      rotation_applied: 0,
      tables_detected: 2,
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

function PollingHarness({ jobId, options }) {
  const { job, loading, error, retry } = useJobPolling(jobId, options);
  return (
    <div>
      <span data-testid="loading-state">{String(loading)}</span>
      <ProcessingStatus status={job} error={error} onRetry={retry} />
    </div>
  );
}

describe('Sessão S6 — T7.3, T7.4 e T7.5 (TDD)', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  // =========================================================================
  // T7.3: useJobPolling + ProcessingStatus
  // =========================================================================
  it('T7.3: polling avança queued -> processing (vision -> extraction) -> review_pending, atualiza progressbar e para ao concluir', async () => {
    vi.useFakeTimers();

    const doc = buildFullDocumentFixture();
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ job_id: 'job-s6-01', status: 'queued', stage: null, progress: 0, error: null, result: null }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ job_id: 'job-s6-01', status: 'processing', stage: 'vision', progress: 0.25, error: null, result: null }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ job_id: 'job-s6-01', status: 'processing', stage: 'extraction', progress: 0.5, error: null, result: null }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ job_id: 'job-s6-01', status: 'review_pending', stage: 'done', progress: 1.0, error: null, result: doc }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      );

    render(
      <MemoryRouter>
        <PollingHarness jobId="job-s6-01" />
      </MemoryRouter>
    );

    // Chamada 1 imediata -> queued (0%)
    await act(async () => {
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/documents/job-s6-01', expect.any(Object));
    const liveContainer = screen.getByRole('progressbar').closest('[aria-live="polite"]');
    expect(liveContainer).toBeInTheDocument();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0');
    expect(screen.getByText('Visão')).toBeInTheDocument();
    expect(screen.getByText('Extração')).toBeInTheDocument();
    expect(screen.getByText('Validação')).toBeInTheDocument();
    expect(screen.getByText('Decisão')).toBeInTheDocument();

    // Chamada 2 após 1500ms -> processing/vision (25%)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '25');
    expect(screen.getByText('25%')).toBeInTheDocument();

    // Chamada 3 após 2250ms (backoff 1.5x) -> processing/extraction (50%)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2250);
    });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '50');
    expect(screen.getByText('50%')).toBeInTheDocument();

    // Chamada 4 após 3375ms -> review_pending (100%)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3375);
    });
    expect(fetchMock).toHaveBeenCalledTimes(4);
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '100');

    // Não deve disparar mais requisições após estado terminal
    await act(async () => {
      await vi.advanceTimersByTimeAsync(20000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  it('T7.3: aplica backoff progressivo (1500ms -> 2250ms -> 3375ms -> 5000ms) e cancela timer no unmount', async () => {
    vi.useFakeTimers();

    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(() =>
      Promise.resolve(
        new Response(
          JSON.stringify({ job_id: 'job-backoff', status: 'processing', stage: 'vision', progress: 0.25, error: null, result: null }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      )
    );

    const { unmount } = render(
      <MemoryRouter>
        <PollingHarness jobId="job-backoff" />
      </MemoryRouter>
    );

    // Chamada 1 imediata
    await act(async () => {
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // Não chama antes de 1500ms
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1499);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // Chamada 2 exatamente em 1500ms
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);

    // Não chama antes de 2250ms
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2249);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);

    // Chamada 3 em 2250ms
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(fetchMock).toHaveBeenCalledTimes(3);

    // Chamada 4 em 3375ms
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3375);
    });
    expect(fetchMock).toHaveBeenCalledTimes(4);

    // Chamada 5 limitada ao teto de 5000ms (não 5063ms)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(5);

    // Unmount cancela timers pendentes
    unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(5);
  });

  it('T7.3: erro grid_not_detected (422), job_not_found (404) e job failed exibem role="alert" acionável e permitem retry', async () => {
    vi.useFakeTimers();

    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            code: 'grid_not_detected',
            message: 'Nenhuma grade detectada.',
            details: null,
          }),
          { status: 422, headers: { 'Content-Type': 'application/json' } }
        )
      );

    const { unmount } = render(
      <MemoryRouter>
        <PollingHarness jobId="job-sem-grade" />
      </MemoryRouter>
    );

    await act(async () => {
      await Promise.resolve();
    });

    const gridAlert = screen.getByRole('alert');
    expect(gridAlert).toHaveTextContent(
      /Não encontramos a tabela\. Fotografe a folha inteira, com boa luz e sem cortar as bordas\./i
    );
    expect(screen.getByRole('link', { name: /enviar nova foto/i })).toHaveAttribute('href', '/');

    // Polling deve parar em erro 422
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    unmount();

    // Caso job_not_found (404)
    fetchMock.mockReset();
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          code: 'job_not_found',
          message: 'Job não encontrado.',
          details: null,
        }),
        { status: 404, headers: { 'Content-Type': 'application/json' } }
      )
    );

    const notFoundView = render(
      <MemoryRouter>
        <PollingHarness jobId="job-inexistente" />
      </MemoryRouter>
    );

    await act(async () => {
      await Promise.resolve();
    });

    const notFoundAlert = screen.getByRole('alert');
    expect(notFoundAlert).toHaveTextContent(/Documento não encontrado/i);
    expect(screen.getByRole('link', { name: /enviar nova foto/i })).toHaveAttribute('href', '/');
    notFoundView.unmount();

    // Caso job failed + retry manual
    fetchMock.mockReset();
    fetchMock
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            job_id: 'job-falhou',
            status: 'failed',
            stage: 'extraction',
            progress: 0.5,
            error: 'Falha ao ler recorte da célula',
            result: null,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            job_id: 'job-falhou',
            status: 'processing',
            stage: 'vision',
            progress: 0.25,
            error: null,
            result: null,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      );

    render(
      <MemoryRouter>
        <PollingHarness jobId="job-falhou" />
      </MemoryRouter>
    );

    await act(async () => {
      await Promise.resolve();
    });

    const failedAlert = screen.getByRole('alert');
    expect(failedAlert).toHaveTextContent(/Falha ao ler recorte da célula/i);
    const retryBtn = screen.getByRole('button', { name: /tentar novamente/i });
    expect(screen.getByRole('link', { name: /enviar nova foto/i })).toHaveAttribute('href', '/');

    await act(async () => {
      fireEvent.click(retryBtn);
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  // =========================================================================
  // T7.4: AuditTable (estados acessíveis, filtro, metadados, INV-01 & INV-04)
  // =========================================================================
  it('T7.4: renderiza tabelas por bloco com caption, metadados revisáveis, filtro flagged/all e 5 estados semânticos sem emojis', () => {
    const doc = buildFullDocumentFixture();
    const onSelect = vi.fn();

    const { rerender } = render(
      <AuditTable
        blocks={doc.blocks}
        filter="flagged"
        selectedCellId="b1-r2-OVOS_INT"
        onSelect={onSelect}
      />
    );

    // No modo flagged: Bloco 1 tem metadado pendente + linha 2; Bloco 2 não tem pendências
    const tablesFlagged = screen.getAllByRole('table');
    expect(tablesFlagged).toHaveLength(1);
    const caption = tablesFlagged[0].querySelector('caption');
    expect(caption).toHaveTextContent(/Bloco 1/i);
    expect(caption).toHaveTextContent(/14\/11\/26/);

    // Container com overflow-x: auto (classe audit-table-scroll)
    expect(tablesFlagged[0].closest('.audit-table-scroll')).toBeInTheDocument();

    // Metadado revisável clicável
    const metaBtn = screen.getByRole('button', {
      name: /data_coleta.*14\/11\/26.*precisa revisão.*Data com baixa confiança de OCR/i,
    });
    fireEvent.click(metaBtn);
    expect(onSelect).toHaveBeenCalledWith(doc.blocks[0].metadata_cells.data_coleta);

    // Estado 1: Editada pelo humano (N_AVES na linha 2 -> human_value=7)
    const editedBtn = screen.getByRole('button', {
      name: /N_AVES, linha 2, GAIOLA 2: 7, corrigida pelo revisor/i,
    });
    expect(editedBtn).toHaveClass('cell-state--edited');
    expect(editedBtn.querySelector('svg')).toBeInTheDocument();

    // Estado 3: Alerta / Baixa confiança (OVOS_INT na linha 2 -> 9, selecionada)
    const warnBtn = screen.getByRole('button', {
      name: /OVOS_INT, linha 2, GAIOLA 2: 9, precisa revisão.*Total de ovos excede nº de aves/i,
    });
    expect(warnBtn).toHaveClass('cell-state--warn');
    expect(warnBtn).toHaveAttribute('aria-pressed', 'true');

    // Estado 2: Erro / Ilegível (OVOS_QUEB na linha 2 -> exibe '?')
    const errorBtn = screen.getByRole('button', {
      name: /OVOS_QUEB, linha 2, GAIOLA 2: \?, erro, precisa revisão.*Célula ilegível no recorte/i,
    });
    expect(errorBtn).toHaveClass('cell-state--error');
    expect(within(errorBtn).getByText('?')).toBeInTheDocument();

    // Alterna para 'all': exibe ambos os blocos e estados OK (4) e Vazia padrão (5)
    rerender(
      <AuditTable
        blocks={doc.blocks}
        filter="all"
        selectedCellId={null}
        onSelect={onSelect}
      />
    );

    const tablesAll = screen.getAllByRole('table');
    expect(tablesAll).toHaveLength(2);

    const okBtn = within(tablesAll[0]).getByRole('button', {
      name: /OVOS_INT, linha 1, GAIOLA 1: 5, validada/i,
    });
    expect(okBtn).toHaveClass('cell-state--ok');

    const emptyBtn = within(tablesAll[0]).getByRole('button', {
      name: /OVOS_QUEB, linha 1, GAIOLA 1: 0, vazia padrão, validada/i,
    });
    expect(emptyBtn).toHaveClass('cell-state--empty');

    // Estado vazio no filtro flagged quando nenhuma célula está pendente
    const cleanBlocks = structuredClone(doc.blocks);
    cleanBlocks[0].metadata_cells.data_coleta.needs_review = false;
    cleanBlocks[0].rows[1].cells.OVOS_INT.needs_review = false;
    cleanBlocks[0].rows[1].cells.OVOS_QUEB.needs_review = false;

    rerender(
      <AuditTable
        blocks={cleanBlocks}
        filter="flagged"
        selectedCellId={null}
        onSelect={onSelect}
      />
    );
    expect(screen.getByText(/Nenhuma célula pendente de revisão/i)).toBeInTheDocument();

    // Linha com row.alerts deve aparecer em 'flagged' mesmo sem células individuais sinalizadas
    const rowAlertBlocks = structuredClone(cleanBlocks);
    rowAlertBlocks[1].rows[0].alerts = [
      {
        rule_id: 'soma_inconsistente',
        severity: 'warning',
        source: 'rule',
        message: 'Soma da linha diverge do esperado',
      },
    ];
    rerender(
      <AuditTable
        blocks={rowAlertBlocks}
        filter="flagged"
        selectedCellId={null}
        onSelect={onSelect}
      />
    );
    expect(screen.getByText(/Soma da linha diverge do esperado/i)).toBeInTheDocument();
  });

  it('T7.4 [INV-04] e [INV-01]: suporta colunas arbitrárias (AMOSTRA_ID, PESO_LIQ) e não muta blocks/raw_value', () => {
    const syntheticBlocks = [
      {
        block_index: 1,
        metadata: { lote: 'L-99' },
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
                alerts: [
                  {
                    rule_id: 'peso_fora_faixa',
                    severity: 'warning',
                    source: 'rule',
                    message: 'Peso líquido abaixo do esperado',
                  },
                ],
                crop_coordinates: [220, 40, 400, 100],
              },
            },
          },
        ],
      },
    ];

    const snapshot = structuredClone(syntheticBlocks);
    const onSelect = vi.fn();

    const { rerender } = render(
      <AuditTable
        blocks={syntheticBlocks}
        filter="flagged"
        selectedCellId="b1-r1-PESO_LIQ"
        onSelect={onSelect}
      />
    );

    expect(screen.getByRole('columnheader', { name: 'AMOSTRA_ID' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'PESO_LIQ' })).toBeInTheDocument();

    const btn = screen.getByRole('button', {
      name: /PESO_LIQ, linha 1, AMOSTRA_ID A-01: 12\.4, precisa revisão/i,
    });
    fireEvent.click(btn);

    rerender(
      <AuditTable
        blocks={syntheticBlocks}
        filter="all"
        selectedCellId="b1-r1-AMOSTRA_ID"
        onSelect={onSelect}
      />
    );
    fireEvent.click(
      screen.getByRole('button', { name: /AMOSTRA_ID, linha 1, AMOSTRA_ID A-01: A-01, validada/i })
    );

    // Prova INV-01: nenhuma mutação em syntheticBlocks nem raw_value
    expect(syntheticBlocks).toEqual(snapshot);
    expect(syntheticBlocks[0].rows[0].cells.PESO_LIQ.raw_value).toBe('12,4');
  });

  // =========================================================================
  // T7.5: ImageViewer + Integração em ReviewPage
  // =========================================================================
  it('T7.5: ImageViewer controla zoom (+, -, Ajustar), pan por arrasto e centraliza bbox', () => {
    const onZoom = vi.fn();
    const { rerender } = render(
      <ImageViewer
        src="/api/documents/job-s6-01/image"
        alt="Ficha normalizada"
        highlightBbox={[100, 100, 200, 180]}
        selectedCellId="b1-r1-GAIOLA"
        onZoom={onZoom}
      />
    );

    const stage = screen.getByTestId('image-viewer-stage');
    const viewport = screen.getByTestId('image-viewer-viewport');
    const bbox = screen.getByTestId('bbox-highlight');

    expect(stage).toHaveAttribute('data-zoom', '1');
    const initialPanX = Number(stage.getAttribute('data-pan-x'));
    const initialPanY = Number(stage.getAttribute('data-pan-y'));
    const initialLeft = bbox.style.left;

    // Zoom +
    fireEvent.click(screen.getByRole('button', { name: /aumentar zoom/i }));
    expect(Number(stage.getAttribute('data-zoom'))).toBeGreaterThan(1);
    expect(onZoom).toHaveBeenCalled();

    // Zoom -
    const zoomed = Number(stage.getAttribute('data-zoom'));
    fireEvent.click(screen.getByRole('button', { name: /diminuir zoom/i }));
    expect(Number(stage.getAttribute('data-zoom'))).toBeLessThan(zoomed);

    // Respeita limites mínimo (0.5) e máximo (4)
    const zoomOutBtn = screen.getByRole('button', { name: /diminuir zoom/i });
    const zoomInBtn = screen.getByRole('button', { name: /aumentar zoom/i });
    for (let i = 0; i < 4; i++) {
      fireEvent.click(zoomOutBtn);
    }
    expect(stage).toHaveAttribute('data-zoom', '0.5');
    expect(zoomOutBtn).toBeDisabled();

    for (let i = 0; i < 16; i++) {
      fireEvent.click(zoomInBtn);
    }
    expect(stage).toHaveAttribute('data-zoom', '4');
    expect(zoomInBtn).toBeDisabled();

    // Ajustar imagem reseta zoom para 1
    fireEvent.click(screen.getByRole('button', { name: /ajustar imagem/i }));
    expect(stage).toHaveAttribute('data-zoom', '1');
    expect(onZoom).toHaveBeenLastCalledWith(1);

    // Pan por arrasto
    const panBeforeDragX = Number(stage.getAttribute('data-pan-x'));
    const panBeforeDragY = Number(stage.getAttribute('data-pan-y'));
    fireEvent.mouseDown(viewport, { clientX: 100, clientY: 100 });
    fireEvent.mouseMove(viewport, { clientX: 160, clientY: 135 });
    fireEvent.mouseUp(viewport);
    expect(Number(stage.getAttribute('data-pan-x'))).toBe(panBeforeDragX + 60);
    expect(Number(stage.getAttribute('data-pan-y'))).toBe(panBeforeDragY + 35);

    // Troca da highlightBbox reposiciona bbox e recentraliza pan
    rerender(
      <ImageViewer
        src="/api/documents/job-s6-01/image"
        alt="Ficha normalizada"
        highlightBbox={[560, 360, 720, 440]}
        selectedCellId="b1-r2-OVOS_QUEB"
        onZoom={onZoom}
      />
    );
    const updatedBbox = screen.getByTestId('bbox-highlight');
    expect(updatedBbox.style.left).not.toBe(initialLeft);
    expect(Number(stage.getAttribute('data-pan-x'))).not.toBe(initialPanX);
    expect(Number(stage.getAttribute('data-pan-y'))).not.toBe(initialPanY);
  });

  it('T7.5: ReviewPage integra polling, contador, filtro Só sinalizadas padrão, Próxima sinalizada e sincroniza bbox no ImageViewer', async () => {
    const doc = buildFullDocumentFixture();
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          job_id: 'job-s6-01',
          status: 'review_pending',
          stage: 'done',
          progress: 1.0,
          error: null,
          result: doc,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      )
    );

    // Renderiza ReviewPage dentro de rota simulando /documentos/job-s6-01
    const { AppRoutes } = await import('../App.jsx');
    render(
      <MemoryRouter initialEntries={['/documentos/job-s6-01']}>
        <AppRoutes />
      </MemoryRouter>
    );

    // Cabeçalho visível e filtro Só sinalizadas ligado por padrão
    expect(await screen.findByText('Ficha de controle semanal')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /voltar/i })).toHaveAttribute('href', '/');

    const flaggedBtn = screen.getByRole('button', { name: /só sinalizadas/i });
    const allBtn = screen.getByRole('button', { name: /todas/i });
    expect(flaggedBtn).toHaveAttribute('aria-pressed', 'true');
    expect(allBtn).toHaveAttribute('aria-pressed', 'false');

    // Contador em aria-live="polite" (3 pendentes, 10 validadas)
    const counterRegion = screen.getByText(/para revisar/i).closest('[aria-live="polite"]');
    expect(counterRegion).toHaveTextContent(/3\s*para revisar/i);
    expect(counterRegion).toHaveTextContent(/10\s*validadas/i);

    // Primeira célula pendente selecionada automaticamente (b1-meta-data_coleta)
    const stage = screen.getByTestId('image-viewer-stage');
    const firstPanX = stage.getAttribute('data-pan-x');
    const firstBboxLeft = screen.getByTestId('bbox-highlight').style.left;

    // Avança com "Próxima sinalizada" -> b1-r2-OVOS_INT
    const nextFlaggedBtn = screen.getByRole('button', { name: /próxima sinalizada/i });
    fireEvent.click(nextFlaggedBtn);
    const secondBboxLeft = screen.getByTestId('bbox-highlight').style.left;
    expect(secondBboxLeft).not.toBe(firstBboxLeft);
    expect(stage.getAttribute('data-pan-x')).not.toBe(firstPanX);

    // Clica diretamente em outra célula da AuditTable -> b1-r2-OVOS_QUEB
    const errorCellBtn = screen.getByRole('button', {
      name: /OVOS_QUEB, linha 2, GAIOLA 2: \?/i,
    });
    fireEvent.click(errorCellBtn);
    expect(screen.getByTestId('bbox-highlight').style.left).not.toBe(secondBboxLeft);

    // Alterna filtro para "Todas" -> passa a exibir Bloco 2 também
    fireEvent.click(allBtn);
    expect(allBtn).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getAllByRole('table')).toHaveLength(2);
  });
});
