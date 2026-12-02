import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react';
import {
  CircleCheck,
  CircleX,
  ImageOff,
  Lock,
  Pencil,
  Save,
  SkipForward,
  TriangleAlert,
} from 'lucide-react';

import {
  coerceEditedValue,
  getInitialDraftValue,
  validateDraftValue,
} from '../utils/reviewState.js';

const EXTRACTOR_LABELS = {
  ppocr_onnx: 'OCR local',
  vlm_tally: 'VLM contagem',
  empty_default: 'Vazia padrão',
  human: 'Revisão humana',
};

function formatExtractorLabel(extractorUsed) {
  return EXTRACTOR_LABELS[extractorUsed] || extractorUsed || 'Extrator';
}

const CellInspector = forwardRef(function CellInspector(
  {
    cell,
    cropUrl = null,
    contextLabel = '',
    rowAlerts = [],
    fieldSpec = null,
    isLocked = false,
    isSaving = false,
    saveError = null,
    canSkip = false,
    onConfirm,
    onEdit,
    onSkip,
    onEditModeChange,
    onInputMethod,
  },
  ref
) {
  const inputRef = useRef(null);
  const [draftValue, setDraftValue] = useState(() => getInitialDraftValue(cell));
  const [blurWarning, setBlurWarning] = useState(null);
  const [isEditing, setIsEditing] = useState(false);
  const [cropFailed, setCropFailed] = useState(false);

  const cellId = cell?.cell_id ?? null;
  const persistedHuman = cell?.human_value ?? null;
  const persistedReviewed = cell?.reviewed ?? false;

  useEffect(() => {
    setDraftValue(getInitialDraftValue(cell));
    setBlurWarning(null);
    setIsEditing(false);
    onEditModeChange?.(false, { reason: 'cell-change' });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cellId, persistedHuman, persistedReviewed]);

  useEffect(() => {
    setCropFailed(false);
  }, [cropUrl]);

  useImperativeHandle(
    ref,
    () => ({
      startEdit(initialChar = null) {
        if (!cell || isLocked || isSaving) {
          return;
        }
        setIsEditing(true);
        setBlurWarning(null);
        onEditModeChange?.(true, { reason: 'shortcut' });

        if (initialChar !== null && initialChar !== undefined) {
          setDraftValue(String(initialChar));
        }

        const inputEl = inputRef.current;
        if (inputEl) {
          inputEl.focus();
          if (initialChar === null || initialChar === undefined) {
            inputEl.select();
          }
        }
      },
      cancelEdit() {
        setDraftValue(getInitialDraftValue(cell));
        setBlurWarning(null);
        setIsEditing(false);
        onEditModeChange?.(false, { reason: 'cancel' });
        inputRef.current?.blur();
      },
      isEditing() {
        return isEditing;
      },
    }),
    [cell, isLocked, isSaving, isEditing, onEditModeChange]
  );

  if (!cell) {
    return (
      <section className="cell-inspector cell-inspector--empty" aria-label="Inspetor da célula selecionada">
        <p className="cell-inspector-empty-text">
          Selecione uma célula na tabela para inspecionar o recorte e revisar o valor.
        </p>
      </section>
    );
  }

  const allAlerts = [...(cell.alerts || []), ...(rowAlerts || [])];
  const rawDisplay =
    cell.raw_value !== null && cell.raw_value !== undefined && String(cell.raw_value) !== ''
      ? String(cell.raw_value)
      : 'vazio';
  const hasDistinctParsed =
    cell.parsed_value !== null &&
    cell.parsed_value !== undefined &&
    String(cell.parsed_value) !== String(cell.raw_value ?? '');
  const hasHumanValue = cell.human_value !== null && cell.human_value !== undefined;
  const confidencePct = Math.round((cell.confidence ?? 0) * 100);
  const actionsDisabled = isLocked || isSaving;

  function handleFormSubmit(event) {
    event.preventDefault();
    if (actionsDisabled) {
      return;
    }
    const coerced = coerceEditedValue(draftValue, fieldSpec, cell);
    setIsEditing(false);
    onEditModeChange?.(false, { reason: 'submit' });
    inputRef.current?.blur();
    onInputMethod?.('mouse');
    onEdit?.(cell, coerced);
  }

  function handleInputKeyDown(event) {
    if (event.key === 'Enter') {
      event.preventDefault();
      event.stopPropagation();
      if (!actionsDisabled) {
        const coerced = coerceEditedValue(draftValue, fieldSpec, cell);
        setIsEditing(false);
        onEditModeChange?.(false, { reason: 'submit' });
        inputRef.current?.blur();
        onInputMethod?.('keyboard');
        onEdit?.(cell, coerced);
      }
      return;
    }

    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      setDraftValue(getInitialDraftValue(cell));
      setBlurWarning(null);
      setIsEditing(false);
      inputRef.current?.blur();
      onEditModeChange?.(false, { reason: 'escape' });
    }
  }

  function handleInputBlur() {
    const warning = validateDraftValue(draftValue, fieldSpec);
    setBlurWarning(warning);
    setIsEditing(false);
    onEditModeChange?.(false, { reason: 'blur' });
  }

  const headingContext = contextLabel || cell.column;

  return (
    <section
      className={`cell-inspector${isEditing ? ' is-editing' : ''}`}
      aria-label="Inspetor da célula selecionada"
      data-testid="cell-inspector"
    >
      <div className="cell-inspector-header">
        <h2 className="cell-inspector-title">Inspetor da célula — {headingContext}</h2>
        <span className="cell-inspector-id tabular-num">{cell.cell_id}</span>
      </div>

      {isLocked && (
        <div className="cell-inspector-locked" role="status">
          <Lock size={15} aria-hidden="true" />
          <span>Documento aprovado e bloqueado para edição.</span>
        </div>
      )}

      {saveError && (
        <div className="alert alert-error cell-inspector-save-error" role="alert">
          <CircleX size={16} aria-hidden="true" />
          <span>{saveError}</span>
        </div>
      )}

      <div className="cell-inspector-body">
        <div className="cell-inspector-crop-frame">
          {cropUrl && !cropFailed ? (
            <img
              src={cropUrl}
              alt={`Recorte ampliado da célula ${cell.column} (${cell.cell_id})`}
              className="cell-inspector-crop-img"
              onError={() => setCropFailed(true)}
            />
          ) : (
            <div className="cell-inspector-crop-fallback">
              <ImageOff size={20} aria-hidden="true" />
              <span>Recorte indisponível</span>
            </div>
          )}
        </div>

        <div className="cell-inspector-details">
          <div className="cell-inspector-meta">
            <span className="cell-inspector-meta-item">
              <strong>Lido:</strong>{' '}
              <span className="tabular-num">{rawDisplay}</span>
            </span>

            {hasDistinctParsed && (
              <span className="cell-inspector-meta-item">
                <strong>Interpretado:</strong>{' '}
                <span className="tabular-num">{String(cell.parsed_value)}</span>
              </span>
            )}

            <span className="cell-inspector-meta-item">
              {formatExtractorLabel(cell.extractor_used)}
            </span>

            {cell.subgroups_detected !== null && cell.subgroups_detected !== undefined && (
              <span className="cell-inspector-meta-item tabular-num">
                subgrupos: {cell.subgroups_detected}
              </span>
            )}

            <span className="cell-inspector-meta-item tabular-num">
              Confiança {confidencePct}%
            </span>

            {hasHumanValue && (
              <span className="cell-inspector-human-badge">
                <Pencil size={13} aria-hidden="true" />
                <span>
                  Corrigido por você:{' '}
                  <strong className="tabular-num">{String(cell.human_value)}</strong>
                </span>
              </span>
            )}
          </div>

          {allAlerts.length > 0 ? (
            <ul className="cell-inspector-alerts" aria-label="Motivos de sinalização">
              {allAlerts.map((alert, idx) => {
                const isError = alert.severity === 'error';
                const AlertIcon = isError ? CircleX : TriangleAlert;
                return (
                  <li
                    key={`${alert.rule_id}-${idx}`}
                    className={`cell-inspector-alert-item cell-inspector-alert-item--${
                      isError ? 'error' : 'warning'
                    }`}
                  >
                    <AlertIcon size={15} aria-hidden="true" />
                    <div>
                      <strong className="tabular-num">{alert.rule_id}</strong>
                      <span className="cell-inspector-alert-source"> ({alert.source})</span>
                      <span>: {alert.message}</span>
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : cell.needs_review && !cell.reviewed ? (
            <p className="cell-inspector-note">
              Confiança abaixo do limiar de revisão.
            </p>
          ) : (
            <p className="cell-inspector-note">Sem alertas ativos.</p>
          )}

          <form className="cell-inspector-form" onSubmit={handleFormSubmit} noValidate>
            <div className="cell-inspector-field">
              <label htmlFor="cell-inspector-value" className="field-label">
                Valor
              </label>
              <input
                ref={inputRef}
                id="cell-inspector-value"
                type="text"
                className="field-input cell-inspector-input tabular-num"
                value={draftValue}
                disabled={actionsDisabled}
                aria-invalid={blurWarning ? 'true' : undefined}
                aria-describedby={blurWarning ? 'cell-inspector-validation-msg' : undefined}
                onFocus={() => {
                  setIsEditing(true);
                  onEditModeChange?.(true, { reason: 'focus' });
                }}
                onChange={(event) => {
                  setDraftValue(event.target.value);
                  if (blurWarning) {
                    setBlurWarning(null);
                  }
                }}
                onBlur={handleInputBlur}
                onKeyDown={handleInputKeyDown}
              />
            </div>

            <div className="cell-inspector-actions">
              <button
                type="button"
                className="btn btn-primary btn-compact"
                disabled={actionsDisabled}
                onClick={() => {
                  onInputMethod?.('mouse');
                  onConfirm?.(cell);
                }}
              >
                <CircleCheck size={15} aria-hidden="true" />
                <span>Confirmar</span>
                <kbd className="kbd-key kbd-key--on-primary">Enter</kbd>
              </button>

              <button
                type="submit"
                className="btn btn-secondary btn-compact"
                disabled={actionsDisabled}
              >
                <Save size={15} aria-hidden="true" />
                <span>Salvar edição</span>
              </button>

              <button
                type="button"
                className="btn btn-secondary btn-compact"
                disabled={!canSkip}
                onClick={() => {
                  onInputMethod?.('mouse');
                  onSkip?.();
                }}
              >
                <SkipForward size={15} aria-hidden="true" />
                <span>Pular</span>
                <kbd className="kbd-key">Tab</kbd>
              </button>
            </div>
          </form>

          {blurWarning && (
            <p
              id="cell-inspector-validation-msg"
              className="cell-inspector-warning"
              role="status"
            >
              <TriangleAlert size={15} aria-hidden="true" />
              <span>{blurWarning}</span>
            </p>
          )}
        </div>
      </div>
    </section>
  );
});

export default CellInspector;
