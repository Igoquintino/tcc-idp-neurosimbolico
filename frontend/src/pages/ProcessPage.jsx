import { useEffect, useId, useState } from 'react';
import { AlertCircle, ArrowRight } from 'lucide-react';
import { useNavigate } from 'react-router-dom';

import { createJob, getProfiles } from '../api/client.js';
import ImageUpload from '../components/ImageUpload.jsx';
import ProfileSelector from '../components/ProfileSelector.jsx';

export default function ProcessPage() {
  const navigate = useNavigate();
  const submitHintId = useId();

  const [profiles, setProfiles] = useState([]);
  const [selectedProfileId, setSelectedProfileId] = useState('');
  const [file, setFile] = useState(null);
  const [rotation, setRotation] = useState(0);
  const [loadingProfiles, setLoadingProfiles] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');

  useEffect(() => {
    let active = true;

    getProfiles()
      .then((list) => {
        if (!active) {
          return;
        }
        setProfiles(list);
        if (list.length > 0) {
          setSelectedProfileId((prev) => prev || list[0].profile_id);
        }
        setLoadingProfiles(false);
      })
      .catch((err) => {
        if (!active) {
          return;
        }
        setErrorMessage(
          err?.message ||
            'Não foi possível carregar os perfis disponíveis. Verifique se a API está em execução.'
        );
        setLoadingProfiles(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const canSubmit = Boolean(selectedProfileId && file && !loadingProfiles && !submitting);

  let disabledHint = '';
  if (loadingProfiles) {
    disabledHint = 'Carregando perfis disponíveis...';
  } else if (!selectedProfileId) {
    disabledHint = 'Selecione um perfil de ficha para continuar.';
  } else if (!file) {
    disabledHint = 'Selecione um perfil e uma foto válida para processar.';
  } else if (submitting) {
    disabledHint = 'Enviando ficha para processamento...';
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (!canSubmit) {
      return;
    }

    setSubmitting(true);
    setErrorMessage('');

    try {
      const job = await createJob({
        file,
        profileId: selectedProfileId,
        forceRotation: rotation,
      });
      navigate(`/documentos/${job.job_id}`);
    } catch (err) {
      setErrorMessage(
        err?.message || 'Falha ao enviar a ficha. Tente novamente ou verifique a imagem.'
      );
      setSubmitting(false);
    }
  }

  return (
    <section className="card">
      <div className="page-header">
        <div>
          <h1 className="page-title">Processar ficha</h1>
          <p className="page-subtitle">
            Selecione o perfil e envie a foto da ficha manuscrita para revisão.
          </p>
        </div>
      </div>

      {errorMessage && (
        <p role="alert" className="alert-error" style={{ marginBottom: 'var(--space-4)' }}>
          <AlertCircle size={16} aria-hidden="true" />
          <span>{errorMessage}</span>
        </p>
      )}

      <form className="process-form" onSubmit={handleSubmit}>
        <ProfileSelector
          profiles={profiles}
          value={selectedProfileId}
          onChange={setSelectedProfileId}
          disabled={loadingProfiles || submitting}
        />

        <ImageUpload
          file={file}
          onFile={setFile}
          rotation={rotation}
          onRotate={setRotation}
          maxMb={15}
          disabled={submitting}
        />

        <div className="submit-bar">
          <button
            type="submit"
            className="btn btn-primary"
            disabled={!canSubmit}
            aria-describedby={disabledHint ? submitHintId : undefined}
          >
            <span>{submitting ? 'Enviando...' : 'Processar ficha'}</span>
            <ArrowRight size={16} aria-hidden="true" />
          </button>
          {disabledHint && (
            <p id={submitHintId} className="submit-hint">
              {disabledHint}
            </p>
          )}
        </div>
      </form>
    </section>
  );
}
