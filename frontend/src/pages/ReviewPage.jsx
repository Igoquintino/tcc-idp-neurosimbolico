import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, CircleCheck, TriangleAlert } from 'lucide-react';
import { Link, useParams } from 'react-router-dom';

import { cropUrl, getProfile, imageUrl, patchCell } from '../api/client.js';
import AuditTable from '../components/AuditTable.jsx';
import CellInspector from '../components/CellInspector.jsx';
import ImageViewer from '../components/ImageViewer.jsx';
import ProcessingStatus from '../components/ProcessingStatus.jsx';
import useJobPolling from '../hooks/useJobPolling.js';
import {
  applyCellUpdateInJob,
  buildOptimisticCell,
  collectReviewItems,
  findFieldSpec,
  isPendingCell,
} from '../utils/reviewState.js';

function isEditableElement(el) {
  if (!el) {
    return false;
  }
  const tag = el.tagName?.toUpperCase();
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || Boolean(el.isContentEditable);
}

function isTabShortcutOrigin(el) {
  if (!el || el === document.body || el === document.documentElement) {
    return true;
  }
  if (el.classList?.contains('audit-cell-btn')) {
    return true;
  }
  return Boolean(el.closest?.('[data-review-shortcut-zone="true"]'));
}

function isEnterShortcutOrigin(el) {
  if (!el || el === document.body || el === document.documentElement) {
    return true;
  }
  if (el.classList?.contains('audit-cell-btn')) {
    return true;
  }
  const tag = el.tagName?.toUpperCase();
  if (tag === 'A' || tag === 'BUTTON') {
    return false;
  }
  return true;
}

function isPrintableShortcutOrigin(el) {
  if (!el || el === document.body || el === document.documentElement) {
    return true;
  }
  return Boolean(el.classList?.contains('audit-cell-btn'));
}

export default function ReviewPage() {
  const { jobId } = useParams();
  const { job, error, retry, setJob } = useJobPolling(jobId);

  const reviewRootRef = useRef(null);
  const inspectorRef = useRef(null);
  const savingCellIdsRef = useRef(new Set());

  const [filter, setFilter] = useState('flagged');
  const [selectedCellId, setSelectedCellId] = useState(null);
  const [profileSpec, setProfileSpec] = useState(null);
  const [savingCellId, setSavingCellId] = useState(null);
  const [saveError, setSaveError] = useState(null);

  const documentResult = job?.result ?? null;
  const isLocked = job?.status === 'approved';

  useEffect(() => {
    const profileId = documentResult?.profile_id;
    if (!profileId) {
      return undefined;
    }
    let cancelled = false;
    getProfile(profileId)
      .then((data) => {
        if (
          !cancelled &&
          data &&
          (Array.isArray(data.columns) || Array.isArray(data.layout?.peripheral_metadata))
        ) {
          setProfileSpec(data);
        }
      })
      .catch(() => {
        // Perfil completo é opcional para validação no blur; degradação segura.
      });
    return () => {
      cancelled = true;
    };
  }, [documentResult?.profile_id]);

  const { allItems, pendingItems, itemById } = useMemo(() => {
    if (!documentResult) {
      return { allItems: [], pendingItems: [], itemById: new Map() };
    }
    const ordered = collectReviewItems(documentResult.blocks);
    const pending = ordered.filter((item) => isPendingCell(item.cell));
    const lookup = new Map(ordered.map((item) => [item.cell.cell_id, item]));
    return { allItems: ordered, pendingItems: pending, itemById: lookup };
  }, [documentResult]);

  const effectiveSelectedCellId = useMemo(() => {
    if (!documentResult) {
      return null;
    }
    if (selectedCellId && itemById.has(selectedCellId)) {
      return selectedCellId;
    }
    return (pendingItems[0] ?? allItems[0] ?? null)?.cell.cell_id ?? null;
  }, [documentResult, selectedCellId, itemById, pendingItems, allItems]);

  const selectedItem = effectiveSelectedCellId
    ? itemById.get(effectiveSelectedCellId) ?? null
    : null;
  const selectedCell = selectedItem?.cell ?? null;

  const focusTableCellButton = useCallback((targetCellId) => {
    if (!targetCellId || !reviewRootRef.current) {
      return;
    }
    const buttons = reviewRootRef.current.querySelectorAll('button[data-cell-id]');
    for (const btn of buttons) {
      if (btn.getAttribute('data-cell-id') === targetCellId) {
        btn.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
        btn.focus();
        return;
      }
    }
  }, []);

  useEffect(() => {
    if (!effectiveSelectedCellId || !reviewRootRef.current) {
      return;
    }
    const buttons = reviewRootRef.current.querySelectorAll('button[data-cell-id]');
    for (const btn of buttons) {
      if (btn.getAttribute('data-cell-id') === effectiveSelectedCellId) {
        btn.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
        return;
      }
    }
  }, [effectiveSelectedCellId]);

  const handleSelectCell = useCallback((cell) => {
    if (cell?.cell_id) {
      setSelectedCellId(cell.cell_id);
      setSaveError(null);
    }
  }, []);

  const navigateCells = useCallback(
    (direction, { focusTableCell = false } = {}) => {
      const targetList =
        pendingItems.length > 0
          ? pendingItems
          : filter === 'all' && allItems.length > 0
            ? allItems
            : [];

      if (targetList.length === 0) {
        return;
      }

      const currentIndex = targetList.findIndex(
        (item) => item.cell.cell_id === effectiveSelectedCellId
      );
      let nextIndex;
      if (currentIndex < 0) {
        nextIndex = direction >= 0 ? 0 : targetList.length - 1;
      } else {
        nextIndex = (currentIndex + direction + targetList.length) % targetList.length;
      }

      const nextId = targetList[nextIndex].cell.cell_id;
      setSelectedCellId(nextId);
      setSaveError(null);

      if (focusTableCell) {
        focusTableCellButton(nextId);
      }
    },
    [pendingItems, allItems, filter, effectiveSelectedCellId, focusTableCellButton]
  );

  const handleNextFlagged = useCallback(() => {
    navigateCells(1, { focusTableCell: false });
  }, [navigateCells]);

  const submitCellCorrection = useCallback(
    async (cell, payload) => {
      if (!cell?.cell_id || !job?.result || isLocked) {
        return;
      }
      if (savingCellIdsRef.current.has(cell.cell_id)) {
        return;
      }

      const targetItem = itemById.get(cell.cell_id) ?? null;
      const previousCell = cell;
      let previousMetaValue;
      if (targetItem?.isMetadata) {
        const block = (job.result.blocks || []).find(
          (b) => b.block_index === targetItem.blockIndex
        );
        previousMetaValue = block?.metadata?.[targetItem.metaKey];
      }

      const wasPending = isPendingCell(previousCell);
      let nextPendingId = null;
      if (wasPending) {
        const currentPendingIdx = pendingItems.findIndex(
          (item) => item.cell.cell_id === previousCell.cell_id
        );
        const remainingPending = pendingItems.filter(
          (item) => item.cell.cell_id !== previousCell.cell_id
        );
        if (remainingPending.length > 0) {
          const nextIdx =
            currentPendingIdx >= 0 ? currentPendingIdx % remainingPending.length : 0;
          nextPendingId = remainingPending[nextIdx].cell.cell_id;
        }
      }

      const optimisticCell = buildOptimisticCell(previousCell, payload);
      savingCellIdsRef.current.add(previousCell.cell_id);
      setSavingCellId(previousCell.cell_id);
      setSaveError(null);

      setJob((currentJob) => applyCellUpdateInJob(currentJob, optimisticCell));

      if (wasPending) {
        setSelectedCellId(nextPendingId ?? previousCell.cell_id);
      }

      try {
        const serverCell = await patchCell(jobId, previousCell.cell_id, payload);
        setJob((currentJob) => applyCellUpdateInJob(currentJob, serverCell));
      } catch (err) {
        setJob((currentJob) =>
          applyCellUpdateInJob(currentJob, previousCell, {
            restoreMetadataValue: previousMetaValue,
          })
        );
        setSelectedCellId(previousCell.cell_id);
        if (err?.code === 'job_locked') {
          setSaveError('Este documento já foi aprovado e está bloqueado para edição.');
        } else {
          const reason = err?.message || 'erro de comunicação';
          setSaveError(
            `Não foi possível salvar a alteração (${reason}). O valor anterior foi restaurado. Tente novamente.`
          );
        }
      } finally {
        savingCellIdsRef.current.delete(previousCell.cell_id);
        setSavingCellId((curr) => (curr === previousCell.cell_id ? null : curr));
      }
    },
    [job, isLocked, itemById, pendingItems, setJob, jobId]
  );

  const handleConfirmCell = useCallback(
    (cell) => {
      submitCellCorrection(cell, { action: 'confirm' });
    },
    [submitCellCorrection]
  );

  const handleEditCell = useCallback(
    (cell, value) => {
      submitCellCorrection(cell, { action: 'edit', value });
    },
    [submitCellCorrection]
  );

  const handleEditModeChange = useCallback(
    (editing, info) => {
      if (!editing && info?.reason === 'escape' && effectiveSelectedCellId) {
        focusTableCellButton(effectiveSelectedCellId);
      }
    },
    [effectiveSelectedCellId, focusTableCellButton]
  );

  useEffect(() => {
    if (!documentResult) {
      return undefined;
    }

    function handleKeyDown(event) {
      if (event.ctrlKey || event.metaKey || event.altKey) {
        return;
      }

      const active = document.activeElement;
      if (isEditableElement(active)) {
        return;
      }

      const key = event.key;
      const lowerKey = key.toLowerCase();

      if (lowerKey === 'j') {
        event.preventDefault();
        navigateCells(1, { focusTableCell: true });
        return;
      }

      if (lowerKey === 'k') {
        event.preventDefault();
        navigateCells(-1, { focusTableCell: true });
        return;
      }

      if (key === 'Tab') {
        if (pendingItems.length > 0 && isTabShortcutOrigin(active)) {
          event.preventDefault();
          navigateCells(event.shiftKey ? -1 : 1, { focusTableCell: true });
        }
        return;
      }

      if (key === 'Enter') {
        if (!isLocked && selectedCell && isEnterShortcutOrigin(active)) {
          event.preventDefault();
          handleConfirmCell(selectedCell);
        }
        return;
      }

      if (lowerKey === 'e') {
        if (!isLocked && selectedCell) {
          event.preventDefault();
          inspectorRef.current?.startEdit();
        }
        return;
      }

      if (key === 'Escape') {
        if (inspectorRef.current?.isEditing()) {
          event.preventDefault();
          inspectorRef.current.cancelEdit();
          if (effectiveSelectedCellId) {
            focusTableCellButton(effectiveSelectedCellId);
          }
        }
        return;
      }

      if (
        key.length === 1 &&
        key !== ' ' &&
        !isLocked &&
        selectedCell &&
        isPrintableShortcutOrigin(active)
      ) {
        event.preventDefault();
        inspectorRef.current?.startEdit(key);
      }
    }

    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [
    documentResult,
    pendingItems.length,
    isLocked,
    selectedCell,
    effectiveSelectedCellId,
    navigateCells,
    handleConfirmCell,
    focusTableCellButton,
  ]);

  const pendingCount = pendingItems.length;
  const validatedCount = allItems.length - pendingCount;
  const selectedFieldSpec = selectedItem
    ? findFieldSpec(profileSpec, selectedItem.cell, selectedItem.isMetadata)
    : null;

  return (
    <section ref={reviewRootRef} className="card review-page">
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

          <div className="keyboard-shortcuts-hint" aria-label="Atalhos de teclado">
            <span className="keyboard-shortcut-item">
              <kbd className="kbd-key">Tab</kbd> / <kbd className="kbd-key">J</kbd> próxima
            </span>
            <span className="keyboard-shortcut-item">
              <kbd className="kbd-key">Shift+Tab</kbd> / <kbd className="kbd-key">K</kbd> anterior
            </span>
            <span className="keyboard-shortcut-item">
              <kbd className="kbd-key">Enter</kbd> confirmar
            </span>
            <span className="keyboard-shortcut-item">
              <kbd className="kbd-key">E</kbd> editar
            </span>
            <span className="keyboard-shortcut-item">
              <kbd className="kbd-key">Esc</kbd> cancelar
            </span>
          </div>

          <div className="review-workspace" data-review-shortcut-zone="true">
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

          <CellInspector
            ref={inspectorRef}
            cell={selectedCell}
            cropUrl={selectedCell ? cropUrl(jobId, selectedCell.cell_id, 8) : null}
            contextLabel={selectedItem?.contextLabel ?? ''}
            rowAlerts={selectedItem?.rowAlerts ?? []}
            fieldSpec={selectedFieldSpec}
            isLocked={isLocked}
            isSaving={Boolean(selectedCell && savingCellId === selectedCell.cell_id)}
            saveError={saveError}
            canSkip={pendingCount > 0}
            onConfirm={handleConfirmCell}
            onEdit={handleEditCell}
            onSkip={handleNextFlagged}
            onEditModeChange={handleEditModeChange}
          />
        </>
      )}
    </section>
  );
}
