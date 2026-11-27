import { useEffect, useId, useRef, useState } from 'react';
import {
  AlertCircle,
  FileImage,
  RotateCcw,
  RotateCw,
  Trash2,
  Upload,
} from 'lucide-react';

const ALLOWED_MIMES = new Set([
  'image/jpeg',
  'image/jpg',
  'image/png',
  'image/webp',
]);

function normalizeRotation(deg) {
  return ((deg % 360) + 360) % 360;
}

function formatSizeMb(bytes) {
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function ImageUpload({
  file = null,
  onFile,
  rotation = 0,
  onRotate,
  maxMb = 15,
  disabled = false,
}) {
  const inputId = useId();
  const inputRef = useRef(null);
  const [dragActive, setDragActive] = useState(false);
  const [validationError, setValidationError] = useState('');
  const [previewUrl, setPreviewUrl] = useState('');

  useEffect(() => {
    if (!file || typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') {
      setPreviewUrl('');
      return undefined;
    }
    const objectUrl = URL.createObjectURL(file);
    setPreviewUrl(objectUrl);
    return () => {
      if (typeof URL.revokeObjectURL === 'function') {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [file]);

  function handleIncomingFile(candidate) {
    if (!candidate) {
      return;
    }
    const mime = (candidate.type || '').toLowerCase();
    if (!ALLOWED_MIMES.has(mime)) {
      setValidationError(
        `Formato não suportado ("${candidate.type || 'desconhecido'}"). Escolha uma imagem JPEG, PNG ou WebP.`
      );
      onFile?.(null);
      return;
    }
    const maxBytes = maxMb * 1024 * 1024;
    if (candidate.size > maxBytes) {
      setValidationError(
        `Arquivo excede o limite de ${maxMb} MB (${formatSizeMb(candidate.size)}). Reduza ou comprima a foto antes de enviar.`
      );
      onFile?.(null);
      return;
    }

    setValidationError('');
    onFile?.(candidate);
  }

  function handleInputChange(event) {
    const selected = event.target.files?.[0] ?? null;
    handleIncomingFile(selected);
    event.target.value = '';
  }

  function handleDragOver(event) {
    event.preventDefault();
    if (!disabled) {
      setDragActive(true);
    }
  }

  function handleDragLeave(event) {
    event.preventDefault();
    setDragActive(false);
  }

  function handleDrop(event) {
    event.preventDefault();
    setDragActive(false);
    if (disabled) {
      return;
    }
    const dropped = event.dataTransfer?.files?.[0] ?? null;
    handleIncomingFile(dropped);
  }

  function handleRotate(delta) {
    const next = normalizeRotation(rotation + delta);
    onRotate?.(next);
  }

  function handleRemove() {
    setValidationError('');
    onFile?.(null);
    onRotate?.(0);
  }

  return (
    <div className="field-group">
      <label htmlFor={inputId} className="field-label">
        2. Foto da ficha
      </label>

      <div
        data-testid="image-dropzone"
        className={`dropzone${dragActive ? ' dropzone--active' : ''}`}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
      >
        <Upload size={24} aria-hidden="true" />
        <p className="dropzone-title">Arraste a foto aqui ou selecione do dispositivo</p>
        <p className="dropzone-hint">
          JPEG, PNG ou WebP até {maxMb} MB · pode ajustar a orientação antes do envio
        </p>

        <input
          ref={inputRef}
          id={inputId}
          type="file"
          accept="image/jpeg,image/png,image/webp"
          className="sr-only-input"
          disabled={disabled}
          onChange={handleInputChange}
        />

        <button
          type="button"
          className="btn btn-secondary"
          disabled={disabled}
          onClick={() => inputRef.current?.click()}
        >
          Escolher arquivo
        </button>
      </div>

      {validationError && (
        <p role="alert" className="alert-error">
          <AlertCircle size={16} aria-hidden="true" />
          <span>{validationError}</span>
        </p>
      )}

      {file && (
        <div className="upload-preview">
          <div className="upload-preview-info">
            <div className="upload-thumb-box">
              {previewUrl ? (
                <img
                  src={previewUrl}
                  alt={`Prévia de ${file.name}`}
                  className="upload-thumb"
                  style={{ transform: `rotate(${rotation}deg)` }}
                />
              ) : (
                <FileImage size={24} aria-hidden="true" />
              )}
            </div>
            <div className="upload-meta">
              <span className="upload-filename">{file.name}</span>
              <span className="upload-stats">
                {formatSizeMb(file.size)} · Rotação: {rotation}°
              </span>
            </div>
          </div>

          <div className="upload-actions">
            <button
              type="button"
              className="btn btn-secondary"
              disabled={disabled}
              aria-label="Girar 90 graus à esquerda"
              onClick={() => handleRotate(-90)}
            >
              <RotateCcw size={16} aria-hidden="true" />
              <span>-90°</span>
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={disabled}
              aria-label="Girar 90 graus à direita"
              onClick={() => handleRotate(90)}
            >
              <RotateCw size={16} aria-hidden="true" />
              <span>+90°</span>
            </button>
            <button
              type="button"
              className="btn btn-danger"
              disabled={disabled}
              onClick={handleRemove}
            >
              <Trash2 size={16} aria-hidden="true" />
              <span>Remover</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
