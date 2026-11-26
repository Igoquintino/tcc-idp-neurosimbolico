import { useEffect, useState } from 'react';

export default function App() {
  const [health, setHealth] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;

    fetch('/api/health')
      .then((res) => {
        if (!res.ok) {
          throw new Error(`HTTP ${res.status}`);
        }
        return res.json();
      })
      .then((data) => {
        if (active) {
          setHealth(data);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (active) {
          setError(err.message);
          setLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, []);

  return (
    <main className="app-shell">
      <section className="health-card" aria-live="polite">
        <h1>TCC IDP Neuro-Simbólico</h1>
        <p className="subtitle">Digitalização de fichas manuscritas (HITL)</p>

        {loading && <p className="status status-loading">Verificando API (/api/health)...</p>}

        {error && (
          <p className="status status-error" role="alert">
            API indisponível: {error}
          </p>
        )}

        {health && (
          <dl className="status-details">
            <div>
              <dt>Status</dt>
              <dd>{health.status}</dd>
            </div>
            <div>
              <dt>Versão</dt>
              <dd>{health.version}</dd>
            </div>
            <div>
              <dt>Modo Mock</dt>
              <dd>{health.mock_mode ? 'ativo' : 'desativado'}</dd>
            </div>
            <div>
              <dt>OCR carregado</dt>
              <dd>{health.ocr_loaded ? 'sim' : 'não'}</dd>
            </div>
          </dl>
        )}
      </section>
    </main>
  );
}
