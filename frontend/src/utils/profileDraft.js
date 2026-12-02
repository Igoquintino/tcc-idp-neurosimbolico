export const DATA_TYPES = [
  'integer',
  'decimal',
  'date',
  'text',
  'tally_square_sum',
];

export const EXTRACTORS = ['ppocr_onnx', 'vlm_tally'];

export const ROW_MODES = ['dynamic', 'fixed'];

export const EXPORT_MODES = ['layout_papel', 'tabular_tidy'];

export const RULE_SEVERITIES = ['warning', 'error'];

export const SEARCH_ZONES = [
  'top_header',
  'left_margin_vertical',
  'document_title_area',
];

export const JEV_GRANULARITIES = ['row', 'cell', 'block'];

export function createEmptyColumn() {
  return {
    canonical_name: '',
    aliasesText: '',
    data_type: 'integer',
    extractor: 'ppocr_onnx',
    required: true,
    empty_default: '',
    regex: '',
    range_min: '',
    range_max: '',
    tally_rules: null,
  };
}

export function createEmptyRule() {
  return {
    rule_id: '',
    expression: '',
    severity: 'warning',
    auto_correct: false,
    message: '',
  };
}

export function createEmptyPeripheralField() {
  return {
    field: '',
    search_zones: ['top_header'],
    regex: '',
    propagate_to_rows: true,
  };
}

export function createEmptyProfileDraft() {
  return {
    profile_id: '',
    schema_version: '1.0',
    domain: '',
    document_title: '',
    export_mode: 'layout_papel',
    confidence_threshold: '0.85',
    layout: {
      multi_block: false,
      row_mode: 'dynamic',
      expected_rows_per_block: '',
      block_anchor_header: '',
      footer_anchors_text: 'OBS',
      peripheral_metadata: [],
      vision: null,
    },
    columns: [createEmptyColumn()],
    validation_rules: [],
    jev: {
      enabled: true,
      granularity: 'row',
      question_templates_text: 'value_plausible',
    },
  };
}

export function suggestNextProfileVersion(profileId) {
  const cleaned = String(profileId || '').trim();
  if (!cleaned) {
    return 'novo_perfil_v1';
  }
  const match = cleaned.match(/^(.*)_v(\d+)$/);
  if (match) {
    const nextVersion = Number.parseInt(match[2], 10) + 1;
    return `${match[1]}_v${nextVersion}`;
  }
  return `${cleaned}_v1`;
}

function splitCommaList(value) {
  return String(value || '')
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);
}

function parseOptionalNumber(raw) {
  if (raw === '' || raw === null || raw === undefined) {
    return null;
  }
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? parsed : raw;
}

function parseOptionalScalar(raw, dataType) {
  if (raw === '' || raw === null || raw === undefined) {
    return undefined;
  }
  const text = String(raw).trim();
  if (!text) {
    return undefined;
  }
  if (dataType === 'integer' || dataType === 'tally_square_sum') {
    const num = Number(text);
    if (Number.isInteger(num)) {
      return num;
    }
  }
  if (dataType === 'decimal') {
    const num = Number(text.replace(',', '.'));
    if (Number.isFinite(num)) {
      return num;
    }
  }
  return text;
}

export function profileJsonToDraft(profileJson) {
  const src = profileJson && typeof profileJson === 'object' ? profileJson : {};
  const srcLayout = src.layout && typeof src.layout === 'object' ? src.layout : {};
  const srcColumns = Array.isArray(src.columns) ? src.columns : [];
  const srcRules = Array.isArray(src.validation_rules) ? src.validation_rules : [];
  const srcMeta = Array.isArray(srcLayout.peripheral_metadata)
    ? srcLayout.peripheral_metadata
    : [];
  const srcJev = src.jev && typeof src.jev === 'object' ? src.jev : null;

  return {
    profile_id: typeof src.profile_id === 'string' ? src.profile_id : '',
    schema_version: typeof src.schema_version === 'string' ? src.schema_version : '1.0',
    domain: typeof src.domain === 'string' ? src.domain : '',
    document_title: typeof src.document_title === 'string' ? src.document_title : '',
    export_mode: typeof src.export_mode === 'string' ? src.export_mode : 'layout_papel',
    confidence_threshold:
      src.confidence_threshold !== undefined && src.confidence_threshold !== null
        ? String(src.confidence_threshold)
        : '0.85',
    layout: {
      multi_block: Boolean(srcLayout.multi_block),
      row_mode: typeof srcLayout.row_mode === 'string' ? srcLayout.row_mode : 'dynamic',
      expected_rows_per_block:
        srcLayout.expected_rows_per_block !== undefined &&
        srcLayout.expected_rows_per_block !== null
          ? String(srcLayout.expected_rows_per_block)
          : '',
      block_anchor_header:
        typeof srcLayout.block_anchor_header === 'string' ? srcLayout.block_anchor_header : '',
      footer_anchors_text: Array.isArray(srcLayout.footer_anchors)
        ? srcLayout.footer_anchors.join(', ')
        : '',
      peripheral_metadata: srcMeta.map((item) => ({
        field: typeof item?.field === 'string' ? item.field : '',
        search_zones: Array.isArray(item?.search_zones) ? [...item.search_zones] : [],
        regex: typeof item?.regex === 'string' ? item.regex : '',
        propagate_to_rows:
          item?.propagate_to_rows !== undefined ? Boolean(item.propagate_to_rows) : true,
      })),
      vision:
        srcLayout.vision && typeof srcLayout.vision === 'object'
          ? structuredClone(srcLayout.vision)
          : null,
    },
    columns:
      srcColumns.length > 0
        ? srcColumns.map((col) => ({
            canonical_name: typeof col?.canonical_name === 'string' ? col.canonical_name : '',
            aliasesText: Array.isArray(col?.aliases) ? col.aliases.join(', ') : '',
            data_type: typeof col?.data_type === 'string' ? col.data_type : 'integer',
            extractor: typeof col?.extractor === 'string' ? col.extractor : 'ppocr_onnx',
            required: col?.required !== undefined ? Boolean(col.required) : false,
            empty_default:
              col?.empty_default !== undefined && col?.empty_default !== null
                ? String(col.empty_default)
                : '',
            regex: typeof col?.regex === 'string' ? col.regex : '',
            range_min:
              col?.range && col.range.min !== undefined && col.range.min !== null
                ? String(col.range.min)
                : '',
            range_max:
              col?.range && col.range.max !== undefined && col.range.max !== null
                ? String(col.range.max)
                : '',
            tally_rules:
              col?.tally_rules && typeof col.tally_rules === 'object'
                ? structuredClone(col.tally_rules)
                : null,
          }))
        : [createEmptyColumn()],
    validation_rules: srcRules.map((rule) => ({
      rule_id: typeof rule?.rule_id === 'string' ? rule.rule_id : '',
      expression: typeof rule?.expression === 'string' ? rule.expression : '',
      severity: typeof rule?.severity === 'string' ? rule.severity : 'warning',
      auto_correct: rule && 'auto_correct' in rule ? rule.auto_correct : false,
      message: typeof rule?.message === 'string' ? rule.message : '',
    })),
    jev: srcJev
      ? {
          enabled: Boolean(srcJev.enabled),
          granularity: typeof srcJev.granularity === 'string' ? srcJev.granularity : 'row',
          question_templates_text: Array.isArray(srcJev.question_templates)
            ? srcJev.question_templates.join(', ')
            : '',
        }
      : {
          enabled: false,
          granularity: 'row',
          question_templates_text: '',
        },
  };
}

export function draftToProfileJson(draft) {
  const layoutDraft = draft?.layout || {};
  const expectedRowsRaw = String(layoutDraft.expected_rows_per_block ?? '').trim();
  const expectedRows =
    layoutDraft.row_mode === 'dynamic'
      ? null
      : expectedRowsRaw === ''
        ? null
        : Number.parseInt(expectedRowsRaw, 10);

  const layoutObj = {
    multi_block: Boolean(layoutDraft.multi_block),
    row_mode: layoutDraft.row_mode || 'dynamic',
    expected_rows_per_block: Number.isNaN(expectedRows) ? expectedRowsRaw : expectedRows,
    block_anchor_header: String(layoutDraft.block_anchor_header || '').trim(),
    footer_anchors: splitCommaList(layoutDraft.footer_anchors_text),
  };

  const peripheralMeta = (layoutDraft.peripheral_metadata || []).map((item) => ({
    field: String(item.field || '').trim(),
    search_zones: Array.isArray(item.search_zones) ? [...item.search_zones] : [],
    regex: String(item.regex || '').trim(),
    propagate_to_rows: Boolean(item.propagate_to_rows),
  }));
  if (peripheralMeta.length > 0) {
    layoutObj.peripheral_metadata = peripheralMeta;
  }

  if (layoutDraft.vision && typeof layoutDraft.vision === 'object') {
    layoutObj.vision = structuredClone(layoutDraft.vision);
  }

  const columns = (draft?.columns || []).map((col) => {
    const entry = {
      canonical_name: String(col.canonical_name || '').trim(),
      aliases: splitCommaList(col.aliasesText),
      data_type: col.data_type || 'integer',
      extractor: col.extractor || 'ppocr_onnx',
      required: Boolean(col.required),
    };

    const emptyDefault = parseOptionalScalar(col.empty_default, entry.data_type);
    if (emptyDefault !== undefined) {
      entry.empty_default = emptyDefault;
    }

    const regexVal = String(col.regex || '').trim();
    if (regexVal) {
      entry.regex = regexVal;
    }

    const minVal = parseOptionalNumber(col.range_min);
    const maxVal = parseOptionalNumber(col.range_max);
    if (minVal !== null || maxVal !== null) {
      entry.range = {};
      if (minVal !== null) {
        entry.range.min = minVal;
      }
      if (maxVal !== null) {
        entry.range.max = maxVal;
      }
    }

    if (col.tally_rules && typeof col.tally_rules === 'object') {
      const cleanedTally = {};
      if (col.tally_rules.stroke_values && typeof col.tally_rules.stroke_values === 'object') {
        cleanedTally.stroke_values = structuredClone(col.tally_rules.stroke_values);
      }
      if (typeof col.tally_rules.sum_horizontal_subgroups === 'boolean') {
        cleanedTally.sum_horizontal_subgroups = col.tally_rules.sum_horizontal_subgroups;
      }
      if (
        col.tally_rules.flag_if_subgroups_gte !== undefined &&
        col.tally_rules.flag_if_subgroups_gte !== '' &&
        col.tally_rules.flag_if_subgroups_gte !== null
      ) {
        const parsedFlag = Number.parseInt(String(col.tally_rules.flag_if_subgroups_gte), 10);
        cleanedTally.flag_if_subgroups_gte = Number.isNaN(parsedFlag)
          ? col.tally_rules.flag_if_subgroups_gte
          : parsedFlag;
      }
      const mosaicPath = String(col.tally_rules.few_shot_mosaic_path || '').trim();
      if (mosaicPath) {
        cleanedTally.few_shot_mosaic_path = mosaicPath;
      }
      if (Object.keys(cleanedTally).length > 0) {
        entry.tally_rules = cleanedTally;
      }
    }

    return entry;
  });

  const validationRules = (draft?.validation_rules || []).map((rule) => ({
    rule_id: String(rule.rule_id || '').trim(),
    expression: String(rule.expression || '').trim(),
    severity: rule.severity || 'warning',
    auto_correct: 'auto_correct' in rule ? rule.auto_correct : false,
    message: String(rule.message || '').trim(),
  }));

  const thresholdRaw = String(draft?.confidence_threshold ?? '').trim();
  const thresholdParsed = thresholdRaw === '' ? '' : Number(thresholdRaw);

  const result = {
    profile_id: String(draft?.profile_id || '').trim(),
    schema_version: String(draft?.schema_version || '').trim(),
    domain: String(draft?.domain || '').trim(),
    document_title: String(draft?.document_title || '').trim(),
    layout: layoutObj,
    columns,
    confidence_threshold: Number.isFinite(thresholdParsed) ? thresholdParsed : thresholdRaw,
    export_mode: draft?.export_mode || 'layout_papel',
  };

  if (validationRules.length > 0) {
    result.validation_rules = validationRules;
  }

  const jevDraft = draft?.jev;
  if (jevDraft) {
    const templates = splitCommaList(jevDraft.question_templates_text);
    const jevObj = {
      enabled: Boolean(jevDraft.enabled),
      granularity: jevDraft.granularity || 'row',
    };
    if (templates.length > 0) {
      jevObj.question_templates = templates;
    }
    result.jev = jevObj;
  }

  return result;
}

export function parseImportedProfileText(rawText) {
  try {
    const parsed = JSON.parse(String(rawText || ''));
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return {
        ok: false,
        data: null,
        error: 'JSON inválido: o perfil precisa ser um objeto JSON na raiz.',
      };
    }
    return { ok: true, data: parsed, error: null };
  } catch (err) {
    return {
      ok: false,
      data: null,
      error: `JSON inválido: ${err?.message || 'erro de sintaxe ao ler o arquivo.'}`,
    };
  }
}

export async function readLocalJsonFile(file) {
  if (!file) {
    return '';
  }
  if (typeof file.text === 'function') {
    return file.text();
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('Não foi possível ler o arquivo selecionado.'));
    reader.readAsText(file, 'utf-8');
  });
}
