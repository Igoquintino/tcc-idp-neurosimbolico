import { Fragment, memo } from 'react';
import { CircleCheck, CircleX, Pencil, TriangleAlert } from 'lucide-react';

function isCellPending(cell) {
  return Boolean(cell?.needs_review && !cell?.reviewed);
}

function isRowPending(row) {
  const cells = Object.values(row?.cells || {});
  return cells.some(isCellPending) || Boolean(row?.alerts?.length);
}

function deriveBlockColumns(rows) {
  const cols = [];
  const seen = new Set();
  for (const row of rows || []) {
    for (const colName of Object.keys(row?.cells || {})) {
      if (!seen.has(colName)) {
        seen.add(colName);
        cols.push(colName);
      }
    }
  }
  return cols;
}

function getCellVisualState(cell) {
  const hasHumanValue = cell.human_value !== null && cell.human_value !== undefined;
  if (hasHumanValue || cell.extractor_used === 'human') {
    return {
      key: 'edited',
      Icon: Pencil,
      stateLabel: 'corrigida pelo revisor',
      isError: false,
    };
  }

  const pending = isCellPending(cell);
  const hasErrorAlert = (cell.alerts || []).some((alert) => alert.severity === 'error');
  const hasNullNonEmpty =
    cell.parsed_value === null &&
    !hasHumanValue &&
    cell.extractor_used !== 'empty_default';

  if (pending && (hasErrorAlert || hasNullNonEmpty)) {
    return {
      key: 'error',
      Icon: CircleX,
      stateLabel: 'erro, precisa revisão',
      isError: true,
    };
  }

  if (pending) {
    return {
      key: 'warn',
      Icon: TriangleAlert,
      stateLabel: 'precisa revisão',
      isError: false,
    };
  }

  if (cell.extractor_used === 'empty_default' && !hasHumanValue) {
    return {
      key: 'empty',
      Icon: CircleCheck,
      stateLabel: 'vazia padrão, validada',
      isError: false,
    };
  }

  return {
    key: 'ok',
    Icon: CircleCheck,
    stateLabel: 'validada',
    isError: false,
  };
}

function getDisplayedValue(cell, isError) {
  const value = cell.human_value ?? cell.parsed_value ?? cell.raw_value;
  if (value !== null && value !== undefined) {
    return value;
  }
  return isError ? '?' : '';
}

function buildRowContextLabel(row, firstColName) {
  const base = `linha ${row.row_index}`;
  if (!firstColName) {
    return base;
  }
  const firstCell = row.cells?.[firstColName];
  if (!firstCell) {
    return base;
  }
  const firstVal = firstCell.human_value ?? firstCell.parsed_value ?? firstCell.raw_value;
  if (firstVal === null || firstVal === undefined || String(firstVal) === '') {
    return base;
  }
  return `${base}, ${firstColName} ${firstVal}`;
}

function buildCellAriaLabel(cell, contextLabel, displayValue, stateLabel) {
  const valueText =
    displayValue === '' || displayValue === null || displayValue === undefined
      ? 'vazio'
      : String(displayValue);
  const alertMessages = (cell.alerts || [])
    .map((alert) => alert.message)
    .filter(Boolean)
    .join('; ');

  const base = `${cell.column}, ${contextLabel}: ${valueText}, ${stateLabel}`;
  return alertMessages ? `${base} — ${alertMessages}` : base;
}

const AuditCellButton = memo(function AuditCellButton({
  cell,
  contextLabel,
  isSelected,
  isMetadata = false,
  onSelect,
}) {
  const { key, Icon, stateLabel, isError } = getCellVisualState(cell);
  const displayed = getDisplayedValue(cell, isError);
  const displayStr = String(displayed);
  const ariaLabel = buildCellAriaLabel(cell, contextLabel, displayed, stateLabel);

  return (
    <button
      type="button"
      className={`audit-cell-btn cell-state--${key}${isMetadata ? ' audit-meta-cell-btn' : ''}${
        isSelected ? ' is-selected' : ''
      }`}
      data-cell-id={cell.cell_id}
      data-state={key}
      aria-pressed={isSelected}
      aria-label={ariaLabel}
      onClick={() => onSelect?.(cell)}
    >
      <Icon size={14} className="audit-cell-icon" aria-hidden="true" />
      {isMetadata && (
        <>
          <span className="audit-meta-name">{cell.column}:</span>
          {key !== 'edited' && (
            <Pencil size={12} className="audit-meta-pencil" aria-hidden="true" />
          )}
        </>
      )}
      <span className="audit-cell-value tabular-num">{displayStr}</span>
    </button>
  );
});

function formatBlockMetadataSummary(metadata) {
  const entries = Object.entries(metadata || {});
  if (entries.length === 0) {
    return '';
  }
  return entries.map(([key, val]) => `${key}: ${val}`).join(' · ');
}

export default function AuditTable({
  blocks = [],
  filter = 'flagged',
  selectedCellId = null,
  onSelect,
}) {
  const renderedBlocks = [];

  for (const block of blocks || []) {
    const allRows = block.rows || [];
    const colNames = deriveBlockColumns(allRows);
    const firstColName = colNames[0] ?? null;
    const metaEntries = Object.entries(block.metadata_cells || {});

    const visibleMetaEntries =
      filter === 'flagged'
        ? metaEntries.filter(([, metaCell]) => isCellPending(metaCell))
        : metaEntries;

    const visibleRows =
      filter === 'flagged' ? allRows.filter(isRowPending) : allRows;

    if (filter === 'flagged' && visibleMetaEntries.length === 0 && visibleRows.length === 0) {
      continue;
    }

    const metaSummary = formatBlockMetadataSummary(block.metadata);
    const captionText = metaSummary
      ? `Bloco ${block.block_index} · ${metaSummary}`
      : `Bloco ${block.block_index}`;

    renderedBlocks.push(
      <section key={block.block_index} className="audit-block">
        {visibleRows.length === 0 && filter !== 'all' && (
          <div className="audit-table-caption">{captionText}</div>
        )}

        {visibleMetaEntries.length > 0 && (
          <div
            className="audit-block-meta-bar"
            role="group"
            aria-label={`Metadados do Bloco ${block.block_index}`}
          >
            {visibleMetaEntries.map(([fieldKey, metaCell]) => (
              <AuditCellButton
                key={metaCell.cell_id || `${block.block_index}-meta-${fieldKey}`}
                cell={metaCell}
                contextLabel={`Bloco ${block.block_index}`}
                isSelected={selectedCellId === metaCell.cell_id}
                isMetadata
                onSelect={onSelect}
              />
            ))}
          </div>
        )}

        {(visibleRows.length > 0 || filter === 'all') && (
          <div className="audit-table-scroll">
            <table className="audit-table">
              <caption className="audit-table-caption">{captionText}</caption>
              <thead>
                <tr>
                  {colNames.map((colName) => (
                    <th key={colName} scope="col">
                      {colName}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {visibleRows.map((row) => {
                  const rowContext = buildRowContextLabel(row, firstColName);
                  return (
                    <Fragment key={`row-group-${block.block_index}-${row.row_index}`}>
                      <tr>
                        {colNames.map((colName) => {
                          const cell = row.cells?.[colName];
                          if (!cell) {
                            return (
                              <td key={`${row.row_index}-${colName}`} className="audit-cell-td">
                                <span className="audit-cell-missing">—</span>
                              </td>
                            );
                          }
                          return (
                            <td key={cell.cell_id} className="audit-cell-td">
                              <AuditCellButton
                                cell={cell}
                                contextLabel={rowContext}
                                isSelected={selectedCellId === cell.cell_id}
                                onSelect={onSelect}
                              />
                            </td>
                          );
                        })}
                      </tr>
                      {row.alerts?.length > 0 && (
                        <tr className="audit-row-alerts-row">
                          <td colSpan={Math.max(1, colNames.length)}>
                            <div className="audit-row-alerts">
                              <TriangleAlert size={14} aria-hidden="true" />
                              <span>
                                {row.alerts.map((alert) => alert.message).filter(Boolean).join(' · ')}
                              </span>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    );
  }

  if (renderedBlocks.length === 0) {
    return (
      <div className="audit-empty-state">
        {filter === 'flagged'
          ? 'Nenhuma célula pendente de revisão.'
          : 'Nenhuma célula disponível para exibição.'}
      </div>
    );
  }

  return <div className="audit-blocks">{renderedBlocks}</div>;
}
