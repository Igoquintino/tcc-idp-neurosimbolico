import { useCallback, useMemo, useState } from 'react';
import { ArrowLeft, ArrowRight, CircleCheck, TriangleAlert } from 'lucide-react';
import { Link, useParams } from 'react-router-dom';

import { imageUrl } from '../api/client.js';
import AuditTable from '../components/AuditTable.jsx';
import ImageViewer from '../components/ImageViewer.jsx';
import ProcessingStatus from '../components/ProcessingStatus.jsx';
import useJobPolling from '../hooks/useJobPolling.js';

function collectOrderedCells(blocks) {
  const ordered = [];
  for (const block of blocks || []) {
    for (const metaCell of Object.values(block.metadata_cells || {})) {
      if (metaCell) {
        ordered.push(metaCell);
      }
    }
    for (const row of block.rows || []) {
      for (const cell of Object.values(row.cells || {})) {
        if (cell) {
          ordered.push(cell);
        }
      }
    }
  }
  return ordered;
}

function isPendingCell(cell) {
  return Boolean(cell?.needs_review && !cell?.reviewed);
}

export default function ReviewPage() {
  const { jobId } = useParams();
  const { job, error, retry } = useJobPolling(jobId);

  const [filter, setFilter] = useState('flagged');
  const [selectedCellId, setSelectedCellId] = useState(null);

  const documentResult = job?.result ?? null;

  const { allCells, pendingCells, cellById } = useMemo(() => {
    if (!documentResult) {
      return { allCells: [], pendingCells: [], cellById: new Map() };
    }
    const ordered = collectOrderedCells(documentResult.blocks);
    const pending = ordered.filter(isPendingCell);
    const lookup = new Map(ordered.map((cell) => [cell.cell_id, cell]));
    return { allCells: ordered, pendingCells: pending, cellById: lookup };
  }, [documentResult]);

  const effectiveSelectedCellId = useMemo(() => {
    if (!documentResult) {
      return null;
    }
    if (selectedCellId && cellById.has(selectedCellId)) {
      return selectedCellId;
    }
    return (pendingCells[0] ?? allCells[0] ?? null)?.cell_id ?? null;
  }, [documentResult, selectedCellId, cellById, pendingCells, allCells]);

  const handleSelectCell = useCallback((cell) => {
    if (cell?.cell_id) {
      setSelectedCellId(cell.cell_id);
    }
  }, []);

  function handleNextFlagged() {
    if (pendingCells.length === 0) {
      return;
    }
    const currentIndex = pendingCells.findIndex(
      (cell) => cell.cell_id === effectiveSelectedCellId
    );
    const nextIndex = currentIndex >= 0 ? (currentIndex + 1) % pendingCells.length : 0;
    setSelectedCellId(pendingCells[nextIndex].cell_id);
  }

  const pendingCount = pendingCells.length;
  const validatedCount = allCells.length - pendingCount;
  const selectedCell = effectiveSelectedCellId
    ? cellById.get(effectiveSelectedCellId) ?? null
    : null;

  return (
    <section className="card review-page">
      <div className="page-header review-header">
        <div>
          <Link className="btn btn-secondary" to="/">
            <ArrowLeft size={16} aria-hidden="true" />
            Voltar
          </Link>
          <h1 className="page-title" style={{ marginTop: 'var(--space-3)' }}>
            {documentResult?.document_title || 'Revisão do documento'}
          </h1>
          <p className="page-subtitle">
            Job <span className="tabular-num">{jobId}</span>
          </p>
        </div>

        {documentResult && (
          <div className="review-counters" aria-live="polite">
            <span className="review-counter review-counter--pending">
              <TriangleAlert size={16} aria-hidden="true" />
              <strong className="tabular-num">{pendingCount}</strong> para revisar
            </span>
            <span className="review-counter review-counter--ok">
              <CircleCheck size={16} aria-hidden="true" />
              <strong className="tabular-num">{validatedCount}</strong> validadas
            </span>
          </div>
        )}
      </div>

      {!documentResult ? (
        <ProcessingStatus status={job} error={error} onRetry={retry} />
      ) : (
        <>
          <div className="review-toolbar">
            <div className="review-filter-group" role="group" aria-label="Filtro de células">
              <button
                type="button"
                className={`btn btn-compact ${
                  filter === 'flagged' ? 'btn-primary' : 'btn-secondary'
                }`}
                aria-pressed={filter === 'flagged'}
                onClick={() => setFilter('flagged')}
              >
                Só sinalizadas
              </button>
              <button
                type="button"
                className={`btn btn-compact ${
                  filter === 'all' ? 'btn-primary' : 'btn-secondary'
                }`}
                aria-pressed={filter === 'all'}
                onClick={() => setFilter('all')}
              >
                Todas
              </button>
            </div>

            <button
              type="button"
              className="btn btn-secondary btn-compact"
              disabled={pendingCount === 0}
              onClick={handleNextFlagged}
            >
              <span>Próxima sinalizada</span>
              <ArrowRight size={16} aria-hidden="true" />
            </button>
          </div>

          <div className="review-workspace">
            <ImageViewer
              src={imageUrl(jobId)}
              alt={`Imagem normalizada: ${documentResult.document_title || jobId}`}
              highlightBbox={selectedCell?.crop_coordinates ?? null}
              selectedCellId={selectedCell?.cell_id ?? null}
            />

            <AuditTable
              blocks={documentResult.blocks}
              filter={filter}
              selectedCellId={effectiveSelectedCellId}
              onSelect={handleSelectCell}
            />
          </div>
        </>
      )}
    </section>
  );
}
