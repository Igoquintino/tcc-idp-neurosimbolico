import { ArrowLeft } from 'lucide-react';
import { Link, useParams } from 'react-router-dom';

export default function ReviewPage() {
  const { jobId } = useParams();

  return (
    <section className="card">
      <div className="page-header">
        <div>
          <Link className="btn btn-secondary" to="/">
            <ArrowLeft size={16} aria-hidden="true" />
            Voltar
          </Link>
          <h1 className="page-title" style={{ marginTop: 'var(--space-3)' }}>
            Revisão do documento
          </h1>
          <p className="page-subtitle">
            Job <span className="tabular-num">{jobId}</span>
          </p>
        </div>
      </div>
      <p>Área de revisão Human-in-the-Loop pronta para integração das etapas T7.3–T7.8.</p>
    </section>
  );
}
