import { useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Code2,
  FileUp,
  Plus,
  Save,
  ShieldCheck,
  SlidersHorizontal,
  Trash2,
  X,
} from 'lucide-react';

import { createProfile, validateProfile } from '../api/client.js';
import {
  DATA_TYPES,
  EXPORT_MODES,
  EXTRACTORS,
  JEV_GRANULARITIES,
  ROW_MODES,
  RULE_SEVERITIES,
  SEARCH_ZONES,
  createEmptyColumn,
  createEmptyPeripheralField,
  createEmptyProfileDraft,
  createEmptyRule,
  draftToProfileJson,
  parseImportedProfileText,
  profileJsonToDraft,
  readLocalJsonFile,
} from '../utils/profileDraft.js';

export default function ProfileEditor({
  initialProfile = null,
  modeTitle = 'Novo perfil de documento',
  onCancel,
  onSaved,
}) {
  const [draft, setDraft] = useState(() =>
    initialProfile ? profileJsonToDraft(initialProfile) : createEmptyProfileDraft()
  );
  const [activeTab, setActiveTab] = useState('form');
  const [jsonText, setJsonText] = useState(() =>
    JSON.stringify(
      initialProfile ? initialProfile : draftToProfileJson(createEmptyProfileDraft()),
      null,
      2
    )
  );
  const [jsonParseError, setJsonParseError] = useState(null);

  const [validationState, setValidationState] = useState(null);
  const [submitError, setSubmitError] = useState(null);
  const [isValidating, setIsValidating] = useState(false);
  const [isSaving, setIsSaving] = useState(false);

  const importInputRef = useRef(null);

  function clearFeedback() {
    setValidationState(null);
    setSubmitError(null);
    setJsonParseError(null);
  }

  function resolveCurrentPayload() {
    if (activeTab === 'json') {
      const parsed = parseImportedProfileText(jsonText);
      if (!parsed.ok) {
        setJsonParseError(parsed.error);
        return null;
      }
      setJsonParseError(null);
      return parsed.data;
    }
    return draftToProfileJson(draft);
  }

  function handleTabSwitch(nextTab) {
    if (nextTab === activeTab) {
      return;
    }
    if (nextTab === 'json') {
      const payload = draftToProfileJson(draft);
      setJsonText(JSON.stringify(payload, null, 2));
      setJsonParseError(null);
      setActiveTab('json');
      return;
    }
    const parsed = parseImportedProfileText(jsonText);
    if (!parsed.ok) {
      setJsonParseError(parsed.error);
      return;
    }
    setDraft(profileJsonToDraft(parsed.data));
    setJsonParseError(null);
    setActiveTab('form');
  }

  function updateRootField(key, value) {
    clearFeedback();
    setDraft((prev) => ({ ...prev, [key]: value }));
  }

  function updateLayoutField(key, value) {
    clearFeedback();
    setDraft((prev) => ({
      ...prev,
      layout: {
        ...prev.layout,
        [key]: value,
        ...(key === 'row_mode' && value === 'dynamic' ? { expected_rows_per_block: '' } : {}),
      },
    }));
  }

  function updatePeripheralField(index, patch) {
    clearFeedback();
    setDraft((prev) => ({
      ...prev,
      layout: {
        ...prev.layout,
        peripheral_metadata: prev.layout.peripheral_metadata.map((item, idx) =>
          idx === index ? { ...item, ...patch } : item
        ),
      },
    }));
  }

  function togglePeripheralZone(index, zone) {
    clearFeedback();
    setDraft((prev) => ({
      ...prev,
      layout: {
        ...prev.layout,
        peripheral_metadata: prev.layout.peripheral_metadata.map((item, idx) => {
          if (idx !== index) {
            return item;
          }
          const exists = item.search_zones.includes(zone);
          const nextZones = exists
            ? item.search_zones.filter((z) => z !== zone)
            : [...item.search_zones, zone];
          return { ...item, search_zones: nextZones };
        }),
      },
    }));
  }

  function addPeripheralField() {
    clearFeedback();
    setDraft((prev) => ({
      ...prev,
      layout: {
        ...prev.layout,
        peripheral_metadata: [...prev.layout.peripheral_metadata, createEmptyPeripheralField()],
      },
    }));
  }

  function removePeripheralField(index) {
    clearFeedback();
    setDraft((prev) => ({
      ...prev,
      layout: {
        ...prev.layout,
        peripheral_metadata: prev.layout.peripheral_metadata.filter((_, idx) => idx !== index),
      },
    }));
  }

  function updateColumn(index, patch) {
    clearFeedback();
    setDraft((prev) => ({
      ...prev,
      columns: prev.columns.map((col, idx) => (idx === index ? { ...col, ...patch } : col)),
    }));
  }

  function updateColumnTally(index, patch) {
    clearFeedback();
    setDraft((prev) => ({
      ...prev,
      columns: prev.columns.map((col, idx) => {
        if (idx !== index) {
          return col;
        }
        return {
          ...col,
          tally_rules: {
            ...(col.tally_rules || {}),
            ...patch,
          },
        };
      }),
    }));
  }

  function addColumn() {
    clearFeedback();
    setDraft((prev) => ({
      ...prev,
      columns: [...prev.columns, createEmptyColumn()],
    }));
  }

  function removeColumn(index) {
    clearFeedback();
    setDraft((prev) => ({
      ...prev,
      columns: prev.columns.filter((_, idx) => idx !== index),
    }));
  }

  function updateRule(index, patch) {
    clearFeedback();
    setDraft((prev) => ({
      ...prev,
      validation_rules: prev.validation_rules.map((rule, idx) =>
        idx === index ? { ...rule, ...patch } : rule
      ),
    }));
  }

  function addRule() {
    clearFeedback();
    setDraft((prev) => ({
      ...prev,
      validation_rules: [...prev.validation_rules, createEmptyRule()],
    }));
  }

  function removeRule(index) {
    clearFeedback();
    setDraft((prev) => ({
      ...prev,
      validation_rules: prev.validation_rules.filter((_, idx) => idx !== index),
    }));
  }

  function updateJevField(key, value) {
    clearFeedback();
    setDraft((prev) => ({
      ...prev,
      jev: {
        ...prev.jev,
        [key]: value,
      },
    }));
  }

  async function handleImportFile(event) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) {
      return;
    }
    clearFeedback();
    try {
      const rawText = await readLocalJsonFile(file);
      const parsed = parseImportedProfileText(rawText);
      if (!parsed.ok) {
        setSubmitError({ message: parsed.error, errors: [] });
        return;
      }
      setDraft(profileJsonToDraft(parsed.data));
      setJsonText(JSON.stringify(parsed.data, null, 2));
    } catch (err) {
      setSubmitError({
        message: err?.message || 'Não foi possível ler o arquivo JSON.',
        errors: [],
      });
    }
  }

  async function handleValidateBackend() {
    setSubmitError(null);
    const payload = resolveCurrentPayload();
    if (!payload) {
      return;
    }
    setIsValidating(true);
    try {
      const res = await validateProfile(payload);
      setValidationState({
        valid: Boolean(res?.valid),
        errors: Array.isArray(res?.errors) ? res.errors : [],
      });
    } catch (err) {
      setValidationState(null);
      setSubmitError({
        message: err?.message || 'Não foi possível validar o perfil no backend.',
        errors: Array.isArray(err?.details?.errors) ? err.details.errors : [],
      });
    } finally {
      setIsValidating(false);
    }
  }

  async function handleSaveProfile(event) {
    event.preventDefault();
    setSubmitError(null);
    const payload = resolveCurrentPayload();
    if (!payload) {
      return;
    }
    setIsSaving(true);
    try {
      const created = await createProfile(payload);
      if (typeof onSaved === 'function') {
        onSaved(created);
      }
    } catch (err) {
      setSubmitError({
        message: err?.message || 'Não foi possível salvar o perfil.',
        errors: Array.isArray(err?.details?.errors) ? err.details.errors : [],
      });
    } finally {
      setIsSaving(false);
    }
  }

  const visionKeysCount =
    draft.layout.vision && typeof draft.layout.vision === 'object'
      ? Object.keys(draft.layout.vision).length
      : 0;
  const isBusy = isValidating || isSaving;

  return (
    <form className="profile-editor" onSubmit={handleSaveProfile} noValidate>
      <div className="profile-editor-header">
        <div>
          <h2 className="profiles-section-heading">{modeTitle}</h2>
          <p className="profiles-muted-note">
            Validado pelo backend contra <code className="tabular-num">profile.schema.json</code> e
            AST whitelist das regras simbólicas.
          </p>
        </div>

        <div className="profile-editor-header-actions">
          <input
            ref={importInputRef}
            type="file"
            accept=".json,application/json"
            className="sr-only-input"
            tabIndex={-1}
            aria-hidden="true"
            onChange={handleImportFile}
          />
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            disabled={isBusy}
            onClick={() => importInputRef.current?.click()}
          >
            <FileUp size={15} aria-hidden="true" />
            <span>Importar JSON</span>
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            disabled={isBusy}
            onClick={onCancel}
          >
            <X size={15} aria-hidden="true" />
            <span>Cancelar</span>
          </button>
        </div>
      </div>

      <div className="profile-editor-tabs" role="tablist" aria-label="Modo de edição do perfil">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'form'}
          className={`profile-editor-tab${activeTab === 'form' ? ' is-active' : ''}`}
          onClick={() => handleTabSwitch('form')}
        >
          <SlidersHorizontal size={15} aria-hidden="true" />
          <span>Formulário guiado</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'json'}
          className={`profile-editor-tab${activeTab === 'json' ? ' is-active' : ''}`}
          onClick={() => handleTabSwitch('json')}
        >
          <Code2 size={15} aria-hidden="true" />
          <span>JSON avançado</span>
        </button>
      </div>

      {jsonParseError && (
        <div role="alert" className="alert-error profile-editor-alert">
          <AlertCircle size={18} aria-hidden="true" />
          <span>{jsonParseError}</span>
        </div>
      )}

      {validationState?.valid && (
        <div role="status" className="profile-validation-ok">
          <CheckCircle2 size={18} aria-hidden="true" />
          <span>
            Perfil válido conforme <code className="tabular-num">profile.schema.json</code> e AST
            whitelist. Pronto para salvar.
          </span>
        </div>
      )}

      {validationState && !validationState.valid && (
        <div role="alert" className="alert-error profile-validation-errors">
          <div className="profile-validation-errors-title">
            <AlertCircle size={18} aria-hidden="true" />
            <span>
              Validação encontrou {validationState.errors.length} inconsistência(s):
            </span>
          </div>
          <ul className="profile-errors-list">
            {validationState.errors.map((err, idx) => (
              <li key={`${idx}-${err}`} className="tabular-num">
                {err}
              </li>
            ))}
          </ul>
        </div>
      )}

      {submitError && (
        <div role="alert" className="alert-error profile-validation-errors">
          <div className="profile-validation-errors-title">
            <AlertCircle size={18} aria-hidden="true" />
            <span>{submitError.message}</span>
          </div>
          {submitError.errors.length > 0 && (
            <ul className="profile-errors-list">
              {submitError.errors.map((err, idx) => (
                <li key={`${idx}-${err}`} className="tabular-num">
                  {err}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {activeTab === 'json' ? (
        <div className="profile-editor-section">
          <label htmlFor="profile-editor-raw-json" className="field-label">
            JSON do perfil
          </label>
          <textarea
            id="profile-editor-raw-json"
            className="profile-json-textarea tabular-num"
            rows={22}
            value={jsonText}
            onChange={(e) => {
              clearFeedback();
              setJsonText(e.target.value);
            }}
            spellCheck={false}
          />
        </div>
      ) : (
        <div className="profile-editor-sections">
          <section className="profile-editor-section" aria-labelledby="editor-ident-heading">
            <h3 id="editor-ident-heading" className="profile-editor-subheading">
              1. Identificação e exportação
            </h3>
            <div className="profile-editor-grid">
              <div className="profile-field">
                <label htmlFor="pe-profile-id" className="field-label">
                  Identificador do perfil
                </label>
                <input
                  id="pe-profile-id"
                  type="text"
                  className="text-input tabular-num"
                  placeholder="ex.: meu_formulario_v1"
                  value={draft.profile_id}
                  onChange={(e) => updateRootField('profile_id', e.target.value)}
                />
                <span className="field-hint">
                  Padrão obrigatório: minúsculas, números e sublinhado terminando em{' '}
                  <code className="tabular-num">_vN</code>.
                </span>
              </div>

              <div className="profile-field">
                <label htmlFor="pe-schema-version" className="field-label">
                  Versão do schema
                </label>
                <input
                  id="pe-schema-version"
                  type="text"
                  className="text-input tabular-num"
                  value={draft.schema_version}
                  onChange={(e) => updateRootField('schema_version', e.target.value)}
                />
              </div>

              <div className="profile-field">
                <label htmlFor="pe-domain" className="field-label">
                  Domínio
                </label>
                <input
                  id="pe-domain"
                  type="text"
                  className="text-input"
                  placeholder="ex.: Laboratório - Ensaios"
                  value={draft.domain}
                  onChange={(e) => updateRootField('domain', e.target.value)}
                />
              </div>

              <div className="profile-field">
                <label htmlFor="pe-document-title" className="field-label">
                  Título do documento
                </label>
                <input
                  id="pe-document-title"
                  type="text"
                  className="text-input"
                  placeholder="ex.: Planilha de registro"
                  value={draft.document_title}
                  onChange={(e) => updateRootField('document_title', e.target.value)}
                />
              </div>

              <div className="profile-field">
                <label htmlFor="pe-export-mode" className="field-label">
                  Modo de exportação
                </label>
                <select
                  id="pe-export-mode"
                  className="select-input tabular-num"
                  value={draft.export_mode}
                  onChange={(e) => updateRootField('export_mode', e.target.value)}
                >
                  {EXPORT_MODES.map((mode) => (
                    <option key={mode} value={mode}>
                      {mode}
                    </option>
                  ))}
                </select>
              </div>

              <div className="profile-field">
                <label htmlFor="pe-confidence-threshold" className="field-label">
                  Limiar de confiança (0 a 1)
                </label>
                <input
                  id="pe-confidence-threshold"
                  type="number"
                  step="0.01"
                  min="0"
                  max="1"
                  className="text-input tabular-num"
                  value={draft.confidence_threshold}
                  onChange={(e) => updateRootField('confidence_threshold', e.target.value)}
                />
              </div>
            </div>
          </section>

          <section className="profile-editor-section" aria-labelledby="editor-layout-heading">
            <h3 id="editor-layout-heading" className="profile-editor-subheading">
              2. Layout da grade e metadados periféricos
            </h3>
            <div className="profile-editor-grid">
              <div className="profile-field">
                <label htmlFor="pe-block-anchor" className="field-label">
                  Cabeçalho âncora de bloco
                </label>
                <input
                  id="pe-block-anchor"
                  type="text"
                  className="text-input tabular-num"
                  placeholder="ex.: ID_LINHA"
                  value={draft.layout.block_anchor_header}
                  onChange={(e) => updateLayoutField('block_anchor_header', e.target.value)}
                />
              </div>

              <div className="profile-field">
                <label htmlFor="pe-footer-anchors" className="field-label">
                  Âncoras de rodapé (separadas por vírgula)
                </label>
                <input
                  id="pe-footer-anchors"
                  type="text"
                  className="text-input"
                  placeholder="ex.: OBS, NOTAS"
                  value={draft.layout.footer_anchors_text}
                  onChange={(e) => updateLayoutField('footer_anchors_text', e.target.value)}
                />
              </div>

              <div className="profile-field">
                <label htmlFor="pe-row-mode" className="field-label">
                  Modo de linhas
                </label>
                <select
                  id="pe-row-mode"
                  className="select-input tabular-num"
                  value={draft.layout.row_mode}
                  onChange={(e) => updateLayoutField('row_mode', e.target.value)}
                >
                  {ROW_MODES.map((mode) => (
                    <option key={mode} value={mode}>
                      {mode}
                    </option>
                  ))}
                </select>
              </div>

              <div className="profile-field">
                <label htmlFor="pe-expected-rows" className="field-label">
                  Linhas esperadas por bloco
                </label>
                <input
                  id="pe-expected-rows"
                  type="number"
                  min="1"
                  className="text-input tabular-num"
                  disabled={draft.layout.row_mode === 'dynamic'}
                  placeholder={draft.layout.row_mode === 'dynamic' ? 'null (dinâmico)' : 'ex.: 10'}
                  value={draft.layout.expected_rows_per_block}
                  onChange={(e) => updateLayoutField('expected_rows_per_block', e.target.value)}
                />
              </div>

              <div className="profile-field profile-field--checkbox">
                <label className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={draft.layout.multi_block}
                    onChange={(e) => updateLayoutField('multi_block', e.target.checked)}
                  />
                  <span>Múltiplos blocos lógicos na mesma folha</span>
                </label>
              </div>
            </div>

            {visionKeysCount > 0 && (
              <p className="profiles-muted-note">
                Parâmetros avançados de visão (<span className="tabular-num">{visionKeysCount}</span>{' '}
                chave(s) em <code className="tabular-num">layout.vision</code>) preservados —
                editáveis na aba JSON avançado.
              </p>
            )}

            <div className="profile-editor-subsection">
              <div className="profile-editor-subsection-header">
                <span className="field-label">
                  Metadados periféricos (<span className="tabular-num">{draft.layout.peripheral_metadata.length}</span>)
                </span>
                <button
                  type="button"
                  className="btn btn-secondary btn-compact"
                  onClick={addPeripheralField}
                >
                  <Plus size={14} aria-hidden="true" />
                  <span>Adicionar metadado</span>
                </button>
              </div>

              {draft.layout.peripheral_metadata.map((meta, idx) => (
                <div key={`meta-${idx}`} className="profile-editor-card">
                  <div className="profile-editor-card-header">
                    <strong className="tabular-num">Metadado #{idx + 1}</strong>
                    <button
                      type="button"
                      className="btn btn-secondary btn-compact"
                      onClick={() => removePeripheralField(idx)}
                      aria-label={`Remover metadado ${idx + 1}`}
                    >
                      <Trash2 size={14} aria-hidden="true" />
                      <span>Remover</span>
                    </button>
                  </div>
                  <div className="profile-editor-grid">
                    <div className="profile-field">
                      <label htmlFor={`pe-meta-field-${idx}`} className="field-label">
                        Nome do campo
                      </label>
                      <input
                        id={`pe-meta-field-${idx}`}
                        type="text"
                        className="text-input tabular-num"
                        placeholder="ex.: data_registro"
                        value={meta.field}
                        onChange={(e) => updatePeripheralField(idx, { field: e.target.value })}
                      />
                    </div>
                    <div className="profile-field">
                      <label htmlFor={`pe-meta-regex-${idx}`} className="field-label">
                        Regex de validação
                      </label>
                      <input
                        id={`pe-meta-regex-${idx}`}
                        type="text"
                        className="text-input tabular-num"
                        placeholder="ex.: ^\d{2}/\d{2}/\d{2,4}$"
                        value={meta.regex}
                        onChange={(e) => updatePeripheralField(idx, { regex: e.target.value })}
                      />
                    </div>
                  </div>
                  <div className="profile-zones-row">
                    <span className="field-label">Zonas de busca (OCR local — INV-05):</span>
                    {SEARCH_ZONES.map((zone) => (
                      <label key={zone} className="checkbox-label">
                        <input
                          type="checkbox"
                          checked={meta.search_zones.includes(zone)}
                          onChange={() => togglePeripheralZone(idx, zone)}
                        />
                        <span className="tabular-num">{zone}</span>
                      </label>
                    ))}
                    <label className="checkbox-label">
                      <input
                        type="checkbox"
                        checked={meta.propagate_to_rows}
                        onChange={(e) =>
                          updatePeripheralField(idx, { propagate_to_rows: e.target.checked })
                        }
                      />
                      <span>Propagar às linhas</span>
                    </label>
                  </div>
                </div>
              ))}
            </div>
          </section>

          <section className="profile-editor-section" aria-labelledby="editor-columns-heading">
            <div className="profile-editor-subsection-header">
              <h3 id="editor-columns-heading" className="profile-editor-subheading">
                3. Colunas da tabela (<span className="tabular-num">{draft.columns.length}</span>)
              </h3>
              <button
                type="button"
                className="btn btn-secondary btn-compact"
                onClick={addColumn}
              >
                <Plus size={14} aria-hidden="true" />
                <span>Adicionar coluna</span>
              </button>
            </div>

            {draft.columns.map((col, idx) => (
              <div key={`col-${idx}`} className="profile-editor-card">
                <div className="profile-editor-card-header">
                  <strong className="tabular-num">
                    Coluna #{idx + 1} {col.canonical_name ? `· ${col.canonical_name}` : ''}
                  </strong>
                  <button
                    type="button"
                    className="btn btn-secondary btn-compact"
                    disabled={draft.columns.length <= 1}
                    onClick={() => removeColumn(idx)}
                    aria-label={`Remover coluna ${idx + 1}`}
                  >
                    <Trash2 size={14} aria-hidden="true" />
                    <span>Remover</span>
                  </button>
                </div>

                <div className="profile-editor-grid">
                  <div className="profile-field">
                    <label htmlFor={`pe-col-name-${idx}`} className="field-label">
                      Nome canônico
                    </label>
                    <input
                      id={`pe-col-name-${idx}`}
                      type="text"
                      className="text-input tabular-num"
                      placeholder="ex.: CODIGO_ITEM"
                      value={col.canonical_name}
                      onChange={(e) => updateColumn(idx, { canonical_name: e.target.value })}
                    />
                  </div>

                  <div className="profile-field">
                    <label htmlFor={`pe-col-aliases-${idx}`} className="field-label">
                      Aliases (separados por vírgula)
                    </label>
                    <input
                      id={`pe-col-aliases-${idx}`}
                      type="text"
                      className="text-input"
                      placeholder="ex.: Código, ID"
                      value={col.aliasesText}
                      onChange={(e) => updateColumn(idx, { aliasesText: e.target.value })}
                    />
                  </div>

                  <div className="profile-field">
                    <label htmlFor={`pe-col-type-${idx}`} className="field-label">
                      Tipo de dado
                    </label>
                    <select
                      id={`pe-col-type-${idx}`}
                      className="select-input tabular-num"
                      value={col.data_type}
                      onChange={(e) => updateColumn(idx, { data_type: e.target.value })}
                    >
                      {DATA_TYPES.map((dt) => (
                        <option key={dt} value={dt}>
                          {dt}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="profile-field">
                    <label htmlFor={`pe-col-extractor-${idx}`} className="field-label">
                      Extrator
                    </label>
                    <select
                      id={`pe-col-extractor-${idx}`}
                      className="select-input tabular-num"
                      value={col.extractor}
                      onChange={(e) => updateColumn(idx, { extractor: e.target.value })}
                    >
                      {EXTRACTORS.map((ext) => (
                        <option key={ext} value={ext}>
                          {ext}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="profile-field">
                    <label htmlFor={`pe-col-empty-${idx}`} className="field-label">
                      Padrão vazio (opcional)
                    </label>
                    <input
                      id={`pe-col-empty-${idx}`}
                      type="text"
                      className="text-input tabular-num"
                      placeholder="ex.: 0"
                      value={col.empty_default}
                      onChange={(e) => updateColumn(idx, { empty_default: e.target.value })}
                    />
                  </div>

                  <div className="profile-field">
                    <label htmlFor={`pe-col-regex-${idx}`} className="field-label">
                      Regex (opcional)
                    </label>
                    <input
                      id={`pe-col-regex-${idx}`}
                      type="text"
                      className="text-input tabular-num"
                      placeholder="ex.: ^\d{1,4}$"
                      value={col.regex}
                      onChange={(e) => updateColumn(idx, { regex: e.target.value })}
                    />
                  </div>

                  <div className="profile-field">
                    <label htmlFor={`pe-col-min-${idx}`} className="field-label">
                      Faixa mínima (opcional)
                    </label>
                    <input
                      id={`pe-col-min-${idx}`}
                      type="number"
                      step="any"
                      className="text-input tabular-num"
                      value={col.range_min}
                      onChange={(e) => updateColumn(idx, { range_min: e.target.value })}
                    />
                  </div>

                  <div className="profile-field">
                    <label htmlFor={`pe-col-max-${idx}`} className="field-label">
                      Faixa máxima (opcional)
                    </label>
                    <input
                      id={`pe-col-max-${idx}`}
                      type="number"
                      step="any"
                      className="text-input tabular-num"
                      value={col.range_max}
                      onChange={(e) => updateColumn(idx, { range_max: e.target.value })}
                    />
                  </div>

                  <div className="profile-field profile-field--checkbox">
                    <label className="checkbox-label">
                      <input
                        type="checkbox"
                        checked={col.required}
                        onChange={(e) => updateColumn(idx, { required: e.target.checked })}
                      />
                      <span>Coluna obrigatória</span>
                    </label>
                  </div>
                </div>

                {col.extractor === 'vlm_tally' && (
                  <div className="profile-editor-grid profile-tally-grid">
                    <div className="profile-field">
                      <label htmlFor={`pe-col-mosaic-${idx}`} className="field-label">
                        Mosaico few-shot (caminho relativo)
                      </label>
                      <input
                        id={`pe-col-mosaic-${idx}`}
                        type="text"
                        className="text-input tabular-num"
                        placeholder="profiles/assets/tally_few_shot_v1.png"
                        value={col.tally_rules?.few_shot_mosaic_path || ''}
                        onChange={(e) =>
                          updateColumnTally(idx, { few_shot_mosaic_path: e.target.value })
                        }
                      />
                    </div>
                    <div className="profile-field">
                      <label htmlFor={`pe-col-subgroups-${idx}`} className="field-label">
                        Sinalizar se subgrupos ≥
                      </label>
                      <input
                        id={`pe-col-subgroups-${idx}`}
                        type="number"
                        min="1"
                        className="text-input tabular-num"
                        value={col.tally_rules?.flag_if_subgroups_gte ?? ''}
                        onChange={(e) =>
                          updateColumnTally(idx, { flag_if_subgroups_gte: e.target.value })
                        }
                      />
                    </div>
                    <div className="profile-field profile-field--checkbox">
                      <label className="checkbox-label">
                        <input
                          type="checkbox"
                          checked={Boolean(col.tally_rules?.sum_horizontal_subgroups)}
                          onChange={(e) =>
                            updateColumnTally(idx, {
                              sum_horizontal_subgroups: e.target.checked,
                            })
                          }
                        />
                        <span>Somar subgrupos horizontais</span>
                      </label>
                    </div>
                  </div>
                )}
              </div>
            ))}
          </section>

          <section className="profile-editor-section" aria-labelledby="editor-rules-heading">
            <div className="profile-editor-subsection-header">
              <h3 id="editor-rules-heading" className="profile-editor-subheading">
                4. Regras de validação (<span className="tabular-num">{draft.validation_rules.length}</span>)
              </h3>
              <button
                type="button"
                className="btn btn-secondary btn-compact"
                onClick={addRule}
              >
                <Plus size={14} aria-hidden="true" />
                <span>Adicionar regra</span>
              </button>
            </div>

            {draft.validation_rules.length === 0 ? (
              <p className="profiles-muted-note">
                Nenhuma regra simbólica adicionada. Toda regra criada aqui bloqueia{' '}
                <code className="tabular-num">auto_correct: false</code> (INV-02).
              </p>
            ) : (
              draft.validation_rules.map((rule, idx) => {
                const invalidAutoCorrect = rule.auto_correct !== false;
                return (
                  <div key={`rule-${idx}`} className="profile-editor-card">
                    <div className="profile-editor-card-header">
                      <span className="profile-rule-badges">
                        <strong className="tabular-num">Regra #{idx + 1}</strong>
                        {invalidAutoCorrect ? (
                          <span className="review-counter review-counter--error">
                            <AlertCircle size={14} aria-hidden="true" />
                            <span>
                              auto_correct: {String(rule.auto_correct)} (inválido — precisa ser
                              false)
                            </span>
                          </span>
                        ) : (
                          <span className="review-counter review-counter--ok">
                            <ShieldCheck size={14} aria-hidden="true" />
                            <span>auto_correct: false (bloqueado — INV-02)</span>
                          </span>
                        )}
                      </span>
                      <button
                        type="button"
                        className="btn btn-secondary btn-compact"
                        onClick={() => removeRule(idx)}
                        aria-label={`Remover regra ${idx + 1}`}
                      >
                        <Trash2 size={14} aria-hidden="true" />
                        <span>Remover</span>
                      </button>
                    </div>

                    <div className="profile-editor-grid">
                      <div className="profile-field">
                        <label htmlFor={`pe-rule-id-${idx}`} className="field-label">
                          ID da regra
                        </label>
                        <input
                          id={`pe-rule-id-${idx}`}
                          type="text"
                          className="text-input tabular-num"
                          placeholder="ex.: limite_superior"
                          value={rule.rule_id}
                          onChange={(e) => updateRule(idx, { rule_id: e.target.value })}
                        />
                      </div>

                      <div className="profile-field">
                        <label htmlFor={`pe-rule-severity-${idx}`} className="field-label">
                          Severidade
                        </label>
                        <select
                          id={`pe-rule-severity-${idx}`}
                          className="select-input tabular-num"
                          value={rule.severity}
                          onChange={(e) => updateRule(idx, { severity: e.target.value })}
                        >
                          {RULE_SEVERITIES.map((sev) => (
                            <option key={sev} value={sev}>
                              {sev}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="profile-field profile-field--full">
                        <label htmlFor={`pe-rule-expr-${idx}`} className="field-label">
                          Expressão simbólica (AST whitelist)
                        </label>
                        <input
                          id={`pe-rule-expr-${idx}`}
                          type="text"
                          className="text-input tabular-num"
                          placeholder="ex.: (COL_A + COL_B) > COL_C"
                          value={rule.expression}
                          onChange={(e) => updateRule(idx, { expression: e.target.value })}
                        />
                      </div>

                      <div className="profile-field profile-field--full">
                        <label htmlFor={`pe-rule-msg-${idx}`} className="field-label">
                          Mensagem do alerta
                        </label>
                        <input
                          id={`pe-rule-msg-${idx}`}
                          type="text"
                          className="text-input"
                          placeholder="Descreva o motivo do alerta para o revisor."
                          value={rule.message}
                          onChange={(e) => updateRule(idx, { message: e.target.value })}
                        />
                      </div>
                    </div>
                  </div>
                );
              })
            )}
          </section>

          <section className="profile-editor-section" aria-labelledby="editor-jev-heading">
            <h3 id="editor-jev-heading" className="profile-editor-subheading">
              5. Calibração Jev 1.14 (opcional)
            </h3>
            <div className="profile-editor-grid">
              <div className="profile-field profile-field--checkbox">
                <label className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={Boolean(draft.jev?.enabled)}
                    onChange={(e) => updateJevField('enabled', e.target.checked)}
                  />
                  <span>Habilitar calibração Jev para linhas com alerta</span>
                </label>
              </div>

              <div className="profile-field">
                <label htmlFor="pe-jev-granularity" className="field-label">
                  Granularidade
                </label>
                <select
                  id="pe-jev-granularity"
                  className="select-input tabular-num"
                  value={draft.jev?.granularity || 'row'}
                  onChange={(e) => updateJevField('granularity', e.target.value)}
                >
                  {JEV_GRANULARITIES.map((gran) => (
                    <option key={gran} value={gran}>
                      {gran}
                    </option>
                  ))}
                </select>
              </div>

              <div className="profile-field">
                <label htmlFor="pe-jev-templates" className="field-label">
                  Templates de pergunta (vírgula)
                </label>
                <input
                  id="pe-jev-templates"
                  type="text"
                  className="text-input tabular-num"
                  placeholder="ex.: value_plausible, column_consistent"
                  value={draft.jev?.question_templates_text || ''}
                  onChange={(e) => updateJevField('question_templates_text', e.target.value)}
                />
              </div>
            </div>
          </section>
        </div>
      )}

      <div className="profile-editor-footer">
        <button
          type="button"
          className="btn btn-secondary"
          disabled={isBusy}
          onClick={handleValidateBackend}
        >
          <ShieldCheck size={16} aria-hidden="true" />
          <span>{isValidating ? 'Validando...' : 'Validar no backend'}</span>
        </button>

        <button type="submit" className="btn btn-primary" disabled={isBusy}>
          <Save size={16} aria-hidden="true" />
          <span>{isSaving ? 'Salvando...' : 'Salvar perfil'}</span>
        </button>
      </div>
    </form>
  );
}
