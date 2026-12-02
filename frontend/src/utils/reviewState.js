export function isPendingCell(cell) {
  return Boolean(cell?.needs_review && !cell?.reviewed);
}

function getRowPrimaryLabel(row) {
  const entries = Object.entries(row?.cells || {});
  if (entries.length === 0) {
    return null;
  }
  const [firstColName, firstCell] = entries[0];
  if (!firstCell) {
    return null;
  }
  const val = firstCell.human_value ?? firstCell.parsed_value ?? firstCell.raw_value;
  if (val === null || val === undefined || String(val) === '') {
    return null;
  }
  return `${firstColName} ${val}`;
}

export function collectReviewItems(blocks) {
  const ordered = [];
  for (const block of blocks || []) {
    for (const [metaKey, metaCell] of Object.entries(block.metadata_cells || {})) {
      if (!metaCell) {
        continue;
      }
      ordered.push({
        cell: metaCell,
        blockIndex: block.block_index,
        rowIndex: null,
        isMetadata: true,
        metaKey,
        contextLabel: `Bloco ${block.block_index} · Metadado · ${metaCell.column || metaKey}`,
        rowAlerts: [],
      });
    }

    for (const row of block.rows || []) {
      const primaryLabel = getRowPrimaryLabel(row);
      const rowSuffix = primaryLabel
        ? `linha ${row.row_index} (${primaryLabel})`
        : `linha ${row.row_index}`;

      for (const cell of Object.values(row.cells || {})) {
        if (!cell) {
          continue;
        }
        ordered.push({
          cell,
          blockIndex: block.block_index,
          rowIndex: row.row_index,
          isMetadata: false,
          metaKey: null,
          contextLabel: `Bloco ${block.block_index} · ${rowSuffix} · ${cell.column}`,
          rowAlerts: row.alerts || [],
        });
      }
    }
  }
  return ordered;
}

export function findFieldSpec(profile, cell, isMetadata = false) {
  if (!profile || !cell?.column) {
    return null;
  }
  if (isMetadata) {
    const metaList = profile.layout?.peripheral_metadata || [];
    const found = metaList.find((item) => item?.field === cell.column);
    return found
      ? {
          regex: found.regex,
          required: Boolean(found.required),
          data_type: found.data_type || 'text',
        }
      : null;
  }
  const colList = profile.columns || [];
  const found = colList.find((col) => col?.canonical_name === cell.column);
  return found
    ? {
        data_type: found.data_type,
        regex: found.regex,
        range: found.range,
        required: Boolean(found.required),
      }
    : null;
}

export function getInitialDraftValue(cell) {
  if (!cell) {
    return '';
  }
  const value = cell.human_value ?? cell.parsed_value ?? cell.raw_value;
  if (value === null || value === undefined) {
    return '';
  }
  return String(value);
}

const INTEGER_RE = /^-?\d+$/;
const DECIMAL_RE = /^-?\d+([.,]\d+)?$/;

export function validateDraftValue(rawInput, fieldSpec) {
  const trimmed = String(rawInput ?? '').trim();
  if (!fieldSpec) {
    return null;
  }

  if (fieldSpec.required && trimmed === '') {
    return 'Campo obrigatório sem valor. Você ainda pode salvar se confirmar o papel.';
  }

  if (trimmed === '') {
    return null;
  }

  if (fieldSpec.regex) {
    try {
      const pattern = new RegExp(fieldSpec.regex);
      if (!pattern.test(trimmed)) {
        return `Valor fora do padrão esperado (${fieldSpec.regex}). Você ainda pode salvar porque a decisão final é sua.`;
      }
    } catch {
      // Regex inválida no perfil não deve travar o revisor.
    }
  }

  const dataType = fieldSpec.data_type;
  if ((dataType === 'integer' || dataType === 'tally_square_sum') && !INTEGER_RE.test(trimmed)) {
    return 'Esperado número inteiro. Você ainda pode salvar se o papel contiver outro formato.';
  }

  if (dataType === 'decimal' && !DECIMAL_RE.test(trimmed)) {
    return 'Esperado número decimal. Você ainda pode salvar se o papel contiver outro formato.';
  }

  if (fieldSpec.range && (fieldSpec.range.min != null || fieldSpec.range.max != null)) {
    const numeric = Number(trimmed.replace(',', '.'));
    if (Number.isFinite(numeric)) {
      const belowMin = fieldSpec.range.min != null && numeric < fieldSpec.range.min;
      const aboveMax = fieldSpec.range.max != null && numeric > fieldSpec.range.max;
      if (belowMin || aboveMax) {
        const minLabel = fieldSpec.range.min ?? '−∞';
        const maxLabel = fieldSpec.range.max ?? '+∞';
        return `Valor fora da faixa esperada (${minLabel} a ${maxLabel}). Você ainda pode salvar.`;
      }
    }
  }

  return null;
}

export function coerceEditedValue(rawInput, fieldSpec, cell = null) {
  const trimmed = String(rawInput ?? '').trim();
  if (trimmed === '') {
    return '';
  }

  const dataType = fieldSpec?.data_type;
  if (dataType === 'integer' || dataType === 'tally_square_sum') {
    return INTEGER_RE.test(trimmed) ? Number.parseInt(trimmed, 10) : trimmed;
  }

  if (dataType === 'decimal') {
    return DECIMAL_RE.test(trimmed) ? Number.parseFloat(trimmed.replace(',', '.')) : trimmed;
  }

  if (!fieldSpec && typeof cell?.parsed_value === 'number') {
    if (Number.isInteger(cell.parsed_value) && INTEGER_RE.test(trimmed)) {
      return Number.parseInt(trimmed, 10);
    }
    if (DECIMAL_RE.test(trimmed)) {
      return Number.parseFloat(trimmed.replace(',', '.'));
    }
  }

  return trimmed;
}

export function buildOptimisticCell(cell, { action, value }) {
  if (!cell) {
    return cell;
  }
  if (action === 'edit') {
    return {
      ...cell,
      raw_value: cell.raw_value,
      parsed_value: cell.parsed_value,
      human_value: value,
      reviewed: true,
      needs_review: false,
    };
  }
  return {
    ...cell,
    raw_value: cell.raw_value,
    parsed_value: cell.parsed_value,
    reviewed: true,
    needs_review: false,
  };
}

export function applyCellUpdateInJob(job, updatedCell, options = {}) {
  if (!job?.result || !updatedCell?.cell_id) {
    return job;
  }

  const targetId = updatedCell.cell_id;
  let changed = false;

  const nextBlocks = (job.result.blocks || []).map((block) => {
    let blockChanged = false;
    let nextMetadataCells = block.metadata_cells;
    let nextMetadata = block.metadata;

    for (const [metaKey, metaCell] of Object.entries(block.metadata_cells || {})) {
      if (metaCell?.cell_id === targetId) {
        const safeCell = {
          ...updatedCell,
          raw_value: metaCell.raw_value,
        };
        nextMetadataCells = {
          ...block.metadata_cells,
          [metaKey]: safeCell,
        };
        const syncedMetaValue =
          options.restoreMetadataValue !== undefined
            ? options.restoreMetadataValue
            : (safeCell.human_value ?? safeCell.parsed_value ?? block.metadata?.[metaKey]);
        if (syncedMetaValue !== undefined) {
          nextMetadata = {
            ...(block.metadata || {}),
            [metaKey]: syncedMetaValue,
          };
        }
        blockChanged = true;
        break;
      }
    }

    let nextRows = block.rows;
    if (!blockChanged) {
      nextRows = (block.rows || []).map((row) => {
        let rowChanged = false;
        let nextCells = row.cells;
        for (const [colKey, cell] of Object.entries(row.cells || {})) {
          if (cell?.cell_id === targetId) {
            nextCells = {
              ...row.cells,
              [colKey]: {
                ...updatedCell,
                raw_value: cell.raw_value,
              },
            };
            rowChanged = true;
            break;
          }
        }
        if (!rowChanged) {
          return row;
        }
        blockChanged = true;
        return {
          ...row,
          cells: nextCells,
        };
      });
    }

    if (!blockChanged) {
      return block;
    }
    changed = true;
    return {
      ...block,
      metadata: nextMetadata,
      metadata_cells: nextMetadataCells,
      rows: nextRows,
    };
  });

  if (!changed) {
    return job;
  }

  return {
    ...job,
    result: {
      ...job.result,
      blocks: nextBlocks,
    },
  };
}
