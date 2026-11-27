export default function ProfileSelector({
  profiles = [],
  value = '',
  onChange,
  disabled = false,
}) {
  const selected = profiles.find((p) => p.profile_id === value) || null;

  return (
    <div className="field-group">
      <label htmlFor="profile-selector" className="field-label">
        1. Tipo de ficha
      </label>
      <select
        id="profile-selector"
        className="select-input"
        value={value}
        onChange={(event) => onChange?.(event.target.value)}
        disabled={disabled || profiles.length === 0}
      >
        {profiles.length === 0 ? (
          <option value="">Nenhum perfil disponível</option>
        ) : (
          profiles.map((profile) => (
            <option key={profile.profile_id} value={profile.profile_id}>
              {profile.document_title} ({profile.domain})
            </option>
          ))
        )}
      </select>

      {selected && (
        <div className="profile-meta">
          <span>
            Colunas:{' '}
            <span className="profile-meta-data">{selected.columns.join(' · ')}</span>
          </span>
          <span>
            Domínio: <strong>{selected.domain}</strong> · Exportação:{' '}
            <span className="profile-meta-data">{selected.export_mode}</span>
          </span>
        </div>
      )}
    </div>
  );
}
