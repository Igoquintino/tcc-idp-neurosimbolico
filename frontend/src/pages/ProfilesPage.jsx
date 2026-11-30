import { useCallback, useEffect, useState } from 'react';
import { AlertCircle, Download, Lock, RotateCcw, ShieldCheck } from 'lucide-react';

import { getProfile, getProfiles } from '../api/client.js';

export default function ProfilesPage() {
  const [profiles, setProfiles] = useState([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState(null);
  const [listRetryCount, setListRetryCount] = useState(0);

  const [selectedId, setSelectedId] = useState('');
  const [profileDetail, setProfileDetail] = useState(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState(null);
  const [detailRetryCount, setDetailRetryCount] = useState(0);

  const retryList = useCallback(() => {
    setListRetryCount((count) => count + 1);
  }, []);

  const retryDetail = useCallback(() => {
    setDetailRetryCount((count) => count + 1);
  }, []);

  useEffect(() => {
    let cancelled = false;
    setLoadingList(true);
    setListError(null);

    getProfiles()
      .then((list) => {
        if (cancelled) {
          return;
        }
        const safeList = Array.isArray(list) ? list : [];
        setProfiles(safeList);
        setSelectedId((prev) => {
          if (prev && safeList.some((item) => item.profile_id === prev)) {
            return prev;
          }
          return safeList[0]?.profile_id ?? '';
        });
        setLoadingList(false);
      })
      .catch((err) => {
        if (cancelled) {
          return;
        }
        setProfiles([]);
        setSelectedId('');
        setListError(err);
        setLoadingList(false);
      });

    return () => {
      cancelled = true;
    };
  }, [listRetryCount]);

  useEffect(() => {
    if (!selectedId) {
      setProfileDetail(null);
      setDetailError(null);
      setLoadingDetail(false);
      return undefined;
    }

    let cancelled = false;
    setLoadingDetail(true);
    setDetailError(null);

    getProfile(selectedId)
      .then((detail) => {
        if (cancelled) {
          return;
        }
        setProfileDetail(detail);
        setLoadingDetail(false);
      })
      .catch((err) => {
        if (cancelled) {
          return;
        }
        setProfileDetail(null);
        setDetailError(err);
        setLoadingDetail(false);
      });

    return () => {
      cancelled = true;
    };
  }, [selectedId, detailRetryCount]);

  function handleExportJson() {
    if (!profileDetail || typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') {
      return;
    }
    const serialized = JSON.stringify(profileDetail, null, 2);
    const blob = new Blob([serialized], { type: 'application/json' });
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = `${profileDetail.profile_id}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    if (typeof URL.revokeObjectURL === 'function') {
      URL.revokeObjectURL(objectUrl);
    }
  }

  const columns = Array.isArray(profileDetail?.columns) ? profileDetail.columns : [];
  const validationRules = Array.isArray(profileDetail?.validation_rules)
    ? profileDetail.validation_rules
    : [];

  return (
    <section className="card profiles-page">
      <div className="page-header">
        <div>
          <h1 className="page-title">Perfis de documento</h1>
          <p className="page-subtitle">
            Visualização declarativa dos esquemas JSON configurados no backend.
          </p>
        </div>

        <button
          type="button"
          className="btn btn-primary"
          disabled={!profileDetail || loadingDetail}
          onClick={handleExportJson}
        >
          <Download size={16} aria-hidden="true" />
          <span>Exportar JSON</span>
        </button>
      </div>

      <div role="note" className="profiles-readonly-banner">
        <Lock size={16} aria-hidden="true" />
        <span>
          Modo somente leitura (MVP 1): os perfis são validados no backend por{' '}
          <code className="tabular-num">profile.schema.json</code>.
        </span>
      </div>

      {loadingList && (
        <p role="status" className="profiles-status-note">
          Carregando perfis...
        </p>
      )}

      {listError && (
        <div role="alert" className="alert-error processing-alert">
          <AlertCircle size={18} aria-hidden="true" />
          <div className="processing-alert-body">
            <p className="processing-alert-title">
              {listError?.message || 'Não foi possível carregar a lista de perfis.'}
            </p>
            <div className="processing-alert-actions">
              <button type="button" className="btn btn-secondary btn-compact" onClick={retryList}>
                <RotateCcw size={16} aria-hidden="true" />
                <span>Tentar novamente</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {!loadingList && !listError && profiles.length === 0 && (
        <div className="audit-empty-state">Nenhum perfil de documento cadastrado no backend.</div>
      )}

      {!loadingList && !listError && profiles.length > 0 && (
        <div className="profiles-workspace">
          <aside className="profiles-sidebar" aria-label="Lista de perfis disponíveis">
            <h2 className="profiles-section-heading">
              Perfis disponíveis (<span className="tabular-num">{profiles.length}</span>)
            </h2>
            <ul className="profiles-list">
              {profiles.map((profile) => {
                const isSelected = profile.profile_id === selectedId;
                return (
                  <li key={profile.profile_id}>
                    <button
                      type="button"
                      className={`profile-list-item${isSelected ? ' is-selected' : ''}`}
                      aria-pressed={isSelected}
                      onClick={() => setSelectedId(profile.profile_id)}
                    >
                      <span className="profile-list-title">{profile.document_title}</span>
                      <span className="profile-list-id tabular-num">{profile.profile_id}</span>
                      <span className="profile-list-meta">
                        {profile.domain} ·{' '}
                        <span className="tabular-num">{profile.columns.length}</span> colunas ·{' '}
                        <span className="tabular-num">{profile.export_mode}</span>
                      </span>
                      <span className="profile-list-columns tabular-num">
                        {profile.columns.join(' · ')}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </aside>

          <div className="profiles-detail">
            {loadingDetail && (
              <p role="status" className="profiles-status-note">
                Carregando detalhes do perfil...
              </p>
            )}

            {detailError && (
              <div role="alert" className="alert-error processing-alert">
                <AlertCircle size={18} aria-hidden="true" />
                <div className="processing-alert-body">
                  <p className="processing-alert-title">
                    {detailError?.message || 'Não foi possível carregar os detalhes do perfil.'}
                  </p>
                  <div className="processing-alert-actions">
                    <button
                      type="button"
                      className="btn btn-secondary btn-compact"
                      onClick={retryDetail}
                    >
                      <RotateCcw size={16} aria-hidden="true" />
                      <span>Tentar novamente</span>
                    </button>
                  </div>
                </div>
              </div>
            )}

            {!loadingDetail && !detailError && profileDetail && (
              <>
                <div className="profile-summary-grid">
                  <div className="profile-summary-card">
                    <span className="profile-summary-label">Identificador</span>
                    <strong className="profile-summary-value tabular-num">
                      {profileDetail.profile_id}
                    </strong>
                  </div>
                  <div className="profile-summary-card">
                    <span className="profile-summary-label">Domínio</span>
                    <strong className="profile-summary-value">{profileDetail.domain}</strong>
                  </div>
                  <div className="profile-summary-card">
                    <span className="profile-summary-label">Exportação padrão</span>
                    <strong className="profile-summary-value tabular-num">
                      {profileDetail.export_mode}
                    </strong>
                  </div>
                  <div className="profile-summary-card">
                    <span className="profile-summary-label">Limiar de confiança</span>
                    <strong className="profile-summary-value tabular-num">
                      {profileDetail.confidence_threshold}
                    </strong>
                  </div>
                </div>

                <section className="profile-detail-section" aria-labelledby="profile-columns-heading">
                  <h2 id="profile-columns-heading" className="profiles-section-heading">
                    Colunas configuradas (<span className="tabular-num">{columns.length}</span>)
                  </h2>
                  <div className="audit-table-scroll">
                    <table className="audit-table" aria-label="Colunas do perfil">
                      <thead>
                        <tr>
                          <th scope="col">Coluna</th>
                          <th scope="col">Tipo</th>
                          <th scope="col">Extrator</th>
                          <th scope="col">Obrigatória</th>
                          <th scope="col">Padrão vazio</th>
                        </tr>
                      </thead>
                      <tbody>
                        {columns.map((col) => (
                          <tr key={col.canonical_name}>
                            <td className="tabular-num">
                              <strong>{col.canonical_name}</strong>
                            </td>
                            <td className="tabular-num">{col.data_type}</td>
                            <td className="tabular-num">{col.extractor}</td>
                            <td>{col.required ? 'Sim' : 'Não'}</td>
                            <td className="tabular-num">
                              {col.empty_default !== undefined && col.empty_default !== null
                                ? String(col.empty_default)
                                : '—'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>

                <section className="profile-detail-section" aria-labelledby="profile-rules-heading">
                  <h2 id="profile-rules-heading" className="profiles-section-heading">
                    Regras de validação (
                    <span className="tabular-num">{validationRules.length}</span>)
                  </h2>
                  {validationRules.length === 0 ? (
                    <p className="profiles-muted-note">
                      Nenhuma regra simbólica declarada neste perfil.
                    </p>
                  ) : (
                    <ul className="profile-rules-list">
                      {validationRules.map((rule) => (
                        <li key={rule.rule_id} className="profile-rule-item">
                          <div className="profile-rule-header">
                            <strong className="tabular-num">{rule.rule_id}</strong>
                            <span className="profile-rule-badges">
                              <span className="review-counter review-counter--pending">
                                {rule.severity}
                              </span>
                              <span className="review-counter review-counter--ok">
                                <ShieldCheck size={14} aria-hidden="true" />
                                <span>auto_correct: {String(rule.auto_correct)}</span>
                              </span>
                            </span>
                          </div>
                          <code className="profile-rule-expr">{rule.expression}</code>
                          <p className="profile-rule-message">{rule.message}</p>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                <section className="profile-detail-section" aria-labelledby="profile-json-heading">
                  <h2 id="profile-json-heading" className="profiles-section-heading">
                    JSON completo
                  </h2>
                  <pre className="profile-json-pre" data-testid="profile-json-viewer">
                    <code>{JSON.stringify(profileDetail, null, 2)}</code>
                  </pre>
                </section>
              </>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
