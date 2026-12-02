import { useState } from 'react';
import { CircleCheck, Download, FileSpreadsheet, TriangleAlert } from 'lucide-react';

export default function ExportBar({
  jobId,
  status,
  pendingCount = 0,
  mode = 'layout_papel',
  onModeChange,
  isBusy = false,
  error = null,
  lastDownloadedFilename = null,
  onApproveAndExport,
  onDownloadCsv,
}) {
  const [confirmOpen, setConfirmOpen] = useState(false);
  const isApproved = status === 'approved';
  const radioGroupName = `export-mode-${jobId || 'doc'}`;

  function handlePrimaryApproveClick() {
    if (isBusy || isApproved) {
      return;
    }
    if (pendingCount > 0) {
      setConfirmOpen(true);
      return;
    }
    onApproveAndExport?.(mode);
  }

  function handleConfirmPendingApprove() {
    setConfirmOpen(false);
    onApproveAndExport?.(mode);
  }

  const pendingWarningText =
    pendingCount === 1
      ? 'Ainda há 1 célula sinalizada. Aprovar mesmo assim?'
      : `Ainda há ${pendingCount} células sinalizadas. Aprovar mesmo assim?`;

  return (
    <section className="export-bar" aria-label="Exportação e aprovação do documento">
      <div className="export-bar-main">
        <fieldset className="export-mode-group">
          <legend className="export-mode-legend">
            <FileSpreadsheet size={15} aria-hidden="true" />
            <span>Formato do CSV</span>
          </legend>

          <label className="export-mode-option">
            <input
              type="radio"
              name={radioGroupName}
              value="layout_papel"
              checked={mode === 'layout_papel'}
              disabled={isBusy}
              onChange={() => onModeChange?.('layout_papel')}
            />
            <span>Layout do papel (padrão)</span>
          </label>

          <label className="export-mode-option">
            <input
              type="radio"
              name={radioGroupName}
              value="tabular_tidy"
              checked={mode === 'tabular_tidy'}
              disabled={isBusy}
              onChange={() => onModeChange?.('tabular_tidy')}
            />
            <span>Tabular (séries temporais)</span>
          </label>
        </fieldset>

        <div className="export-bar-actions">
          {isApproved ? (
            <>
              <span className="export-approved-badge" role="status">
                <CircleCheck size={16} aria-hidden="true" />
                <span>Documento aprovado</span>
              </span>
              <button
                type="button"
                className="btn btn-primary"
                disabled={isBusy}
                onClick={() => onDownloadCsv?.(mode)}
              >
                <Download size={16} aria-hidden="true" />
                <span>{isBusy ? 'Baixando...' : 'Baixar CSV'}</span>
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={isBusy}
                onClick={() => onDownloadCsv?.(mode)}
              >
                <Download size={16} aria-hidden="true" />
                <span>Baixar prévia CSV</span>
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={isBusy}
                onClick={handlePrimaryApproveClick}
              >
                <CircleCheck size={16} aria-hidden="true" />
                <span>{isBusy ? 'Processando...' : 'Aprovar e baixar CSV'}</span>
              </button>
            </>
          )}
        </div>
      </div>

      {confirmOpen && !isApproved && (
        <div
          className="export-confirm-dialog"
          role="alertdialog"
          aria-label="Confirmar aprovação com pendências"
        >
          <div className="export-confirm-message">
            <TriangleAlert size={16} aria-hidden="true" />
            <span>{pendingWarningText}</span>
          </div>
          <div className="export-confirm-actions">
            <button
              type="button"
              className="btn btn-secondary btn-compact"
              onClick={() => setConfirmOpen(false)}
            >
              Cancelar
            </button>
            <button
              type="button"
              className="btn btn-primary btn-compact"
              disabled={isBusy}
              onClick={handleConfirmPendingApprove}
            >
              Confirmar aprovação e baixar
            </button>
          </div>
        </div>
      )}

      {error && (
        <p className="alert alert-error export-bar-feedback" role="alert">
          {error}
        </p>
      )}

      {lastDownloadedFilename && !error && (
        <p className="export-bar-status" aria-live="polite">
          Arquivo gerado: <span className="tabular-num">{lastDownloadedFilename}</span>
        </p>
      )}
    </section>
  );
}
