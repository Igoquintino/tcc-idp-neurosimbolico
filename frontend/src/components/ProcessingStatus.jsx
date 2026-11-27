import {
  AlertCircle,
  CheckCircle2,
  Circle,
  CircleX,
  Loader2,
  RotateCcw,
} from 'lucide-react';
import { Link, useInRouterContext } from 'react-router-dom';

const PIPELINE_STAGES = [
  { key: 'vision', label: 'Visão' },
  { key: 'extraction', label: 'Extração' },
  { key: 'symbolic', label: 'Validação' },
  { key: 'decision', label: 'Decisão' },
];

function ActionHomeLink({ className, children }) {
  const inRouter = useInRouterContext();
  if (inRouter) {
    return (
      <Link to="/" className={className}>
        {children}
      </Link>
    );
  }
  return (
    <a href="/" className={className}>
      {children}
    </a>
  );
}

function resolveStageStates(status) {
  const jobState = status?.status ?? 'queued';
  const currentStage = status?.stage ?? null;

  if (jobState === 'review_pending' || jobState === 'approved' || currentStage === 'done') {
    return PIPELINE_STAGES.map((stage) => ({ ...stage, state: 'completed' }));
  }

  const activeIdx = PIPELINE_STAGES.findIndex((stage) => stage.key === currentStage);

  if (jobState === 'failed') {
    return PIPELINE_STAGES.map((stage, idx) => {
      if (activeIdx >= 0 && idx < activeIdx) {
        return { ...stage, state: 'completed' };
      }
      if (activeIdx >= 0 && idx === activeIdx) {
        return { ...stage, state: 'failed' };
      }
      return { ...stage, state: 'pending' };
    });
  }

  if (jobState === 'processing' && activeIdx >= 0) {
    return PIPELINE_STAGES.map((stage, idx) => {
      if (idx < activeIdx) {
        return { ...stage, state: 'completed' };
      }
      if (idx === activeIdx) {
        return { ...stage, state: 'active' };
      }
      return { ...stage, state: 'pending' };
    });
  }

  return PIPELINE_STAGES.map((stage) => ({ ...stage, state: 'pending' }));
}

function getStageStatusText(state) {
  switch (state) {
    case 'completed':
      return 'concluída';
    case 'active':
      return 'em andamento';
    case 'failed':
      return 'falhou';
    default:
      return 'aguardando';
  }
}

function getProgressPercent(status) {
  if (
    status?.status === 'review_pending' ||
    status?.status === 'approved' ||
    status?.stage === 'done'
  ) {
    return 100;
  }
  if (typeof status?.progress === 'number' && Number.isFinite(status.progress)) {
    return Math.round(Math.max(0, Math.min(1, status.progress)) * 100);
  }
  return 0;
}

function getStatusMessage(status, stageStates) {
  const jobState = status?.status;
  if (!status || jobState === 'queued') {
    return 'Aguardando início do processamento na fila...';
  }
  if (jobState === 'review_pending' || jobState === 'approved') {
    return 'Processamento concluído.';
  }
  if (jobState === 'failed') {
    return 'Processamento interrompido por falha.';
  }
  const activeStage = stageStates.find((stage) => stage.state === 'active');
  if (activeStage) {
    return `Etapa atual: ${activeStage.label}`;
  }
  return 'Processando documento...';
}

export default function ProcessingStatus({ status = null, error = null, onRetry = null }) {
  const stageStates = resolveStageStates(status);
  const percent = getProgressPercent(status);
  const statusMessage = getStatusMessage(status, stageStates);

  const rawErrorText = typeof status?.error === 'string' ? status.error : '';
  const isGridNotDetected =
    error?.code === 'grid_not_detected' ||
    error?.status === 422 ||
    /grid_not_detected|grade não detectada|nenhuma grade/i.test(rawErrorText);
  const isJobNotFound = error?.code === 'job_not_found' || error?.status === 404;
  const hasFailure = Boolean(error || status?.status === 'failed');

  return (
    <div className="processing-status">
      <div className="processing-live" aria-live="polite">
        <div className="processing-header-row">
          <p className="processing-message">{statusMessage}</p>
          <span className="progress-percent tabular-num">{percent}%</span>
        </div>

        <div
          role="progressbar"
          aria-label="Progresso do processamento"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          className="progress-track"
        >
          <div className="progress-fill" style={{ width: `${percent}%` }} />
        </div>

        <ol className="stage-list">
          {stageStates.map((stage) => {
            let Icon = Circle;
            let iconClass = 'stage-icon stage-icon--pending';
            if (stage.state === 'completed') {
              Icon = CheckCircle2;
              iconClass = 'stage-icon stage-icon--completed';
            } else if (stage.state === 'active') {
              Icon = Loader2;
              iconClass = 'stage-icon stage-icon--active spin';
            } else if (stage.state === 'failed') {
              Icon = CircleX;
              iconClass = 'stage-icon stage-icon--failed';
            }

            return (
              <li
                key={stage.key}
                className={`stage-item stage-item--${stage.state}`}
                aria-current={stage.state === 'active' ? 'step' : undefined}
              >
                <Icon size={18} className={iconClass} aria-hidden="true" />
                <span className="stage-label">{stage.label}</span>
                <span className="sr-only-text"> — {getStageStatusText(stage.state)}</span>
              </li>
            );
          })}
        </ol>
      </div>

      {isGridNotDetected && (
        <div role="alert" className="alert-error processing-alert">
          <AlertCircle size={18} aria-hidden="true" />
          <div className="processing-alert-body">
            <p className="processing-alert-title">
              Não encontramos a tabela. Fotografe a folha inteira, com boa luz e sem cortar as
              bordas.
            </p>
            <div className="processing-alert-actions">
              <ActionHomeLink className="btn btn-primary">Enviar nova foto</ActionHomeLink>
            </div>
          </div>
        </div>
      )}

      {!isGridNotDetected && isJobNotFound && (
        <div role="alert" className="alert-error processing-alert">
          <AlertCircle size={18} aria-hidden="true" />
          <div className="processing-alert-body">
            <p className="processing-alert-title">
              Documento não encontrado. O job pode ter expirado ou o endereço está incorreto.
            </p>
            <div className="processing-alert-actions">
              <ActionHomeLink className="btn btn-primary">Enviar nova foto</ActionHomeLink>
            </div>
          </div>
        </div>
      )}

      {!isGridNotDetected && !isJobNotFound && hasFailure && (
        <div role="alert" className="alert-error processing-alert">
          <AlertCircle size={18} aria-hidden="true" />
          <div className="processing-alert-body">
            <p className="processing-alert-title">
              {rawErrorText ||
                error?.message ||
                'Não foi possível concluir o processamento desta ficha.'}
            </p>
            <div className="processing-alert-actions">
              {typeof onRetry === 'function' && (
                <button type="button" className="btn btn-primary" onClick={onRetry}>
                  <RotateCcw size={16} aria-hidden="true" />
                  <span>Tentar novamente</span>
                </button>
              )}
              <ActionHomeLink className="btn btn-secondary">Enviar nova foto</ActionHomeLink>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
