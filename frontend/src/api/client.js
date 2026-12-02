export function resolveApiBase(rawBase) {
  const cleaned =
    typeof rawBase === 'string' ? rawBase.trim().replace(/\/+$/, '') : '';
  if (!cleaned) {
    return '/api';
  }
  return cleaned.endsWith('/api') ? cleaned : `${cleaned}/api`;
}

const API_BASE = resolveApiBase(import.meta.env.VITE_API_BASE_URL);

export class ApiClientError extends Error {
  constructor({ status, code = 'api_error', message = 'Erro na requisição.', details = null }) {
    super(message);
    this.name = 'ApiClientError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function requestJson(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, options);
  const contentType = response.headers.get('content-type') || '';
  const isJson = contentType.includes('application/json');
  const body = isJson ? await response.json() : null;

  if (!response.ok) {
    throw new ApiClientError({
      status: response.status,
      code: body?.code || `http_${response.status}`,
      message: body?.message || `Falha na API (HTTP ${response.status}).`,
      details: body?.details ?? null,
    });
  }

  return body;
}

export function getHealth() {
  return requestJson('/health', { method: 'GET' });
}

export function getProfiles() {
  return requestJson('/profiles', { method: 'GET' });
}

export function getProfile(profileId) {
  return requestJson(`/profiles/${encodeURIComponent(profileId)}`, { method: 'GET' });
}

export function validateProfile(profilePayload) {
  return requestJson('/profiles/validate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(profilePayload),
  });
}

export function createProfile(profilePayload) {
  return requestJson('/profiles', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(profilePayload),
  });
}

export function createJob({ file, profileId, forceRotation = null }) {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('profile_id', profileId);
  if (forceRotation !== null && forceRotation !== undefined && forceRotation !== 0) {
    formData.append('force_rotation', String(forceRotation));
  }
  return requestJson('/documents', {
    method: 'POST',
    body: formData,
  });
}

export function getJob(jobId) {
  return requestJson(`/documents/${encodeURIComponent(jobId)}`, { method: 'GET' });
}

export function patchCell(jobId, cellId, payload) {
  return requestJson(
    `/documents/${encodeURIComponent(jobId)}/cells/${encodeURIComponent(cellId)}`,
    {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }
  );
}

export function approve(jobId, options = null) {
  let payload = {};
  if (typeof options === 'string' && options) {
    payload = { reviewer: options };
  } else if (options && typeof options === 'object') {
    payload = {
      ...(options.reviewer ? { reviewer: options.reviewer } : {}),
      ...(options.reviewMetrics ? { review_metrics: options.reviewMetrics } : {}),
    };
  }
  return requestJson(`/documents/${encodeURIComponent(jobId)}/approve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export function getReviewMetrics(jobId) {
  return requestJson(`/documents/${encodeURIComponent(jobId)}/review-metrics`, {
    method: 'GET',
  });
}

export function getCorrections(jobId) {
  return requestJson(`/documents/${encodeURIComponent(jobId)}/corrections`, { method: 'GET' });
}

export function imageUrl(jobId) {
  return `${API_BASE}/documents/${encodeURIComponent(jobId)}/image`;
}

export function cropUrl(jobId, cellId, pad = 8) {
  return `${API_BASE}/documents/${encodeURIComponent(jobId)}/cells/${encodeURIComponent(cellId)}/crop?pad=${encodeURIComponent(String(pad))}`;
}

export function exportUrl(jobId, mode) {
  const base = `${API_BASE}/documents/${encodeURIComponent(jobId)}/export`;
  if (!mode) {
    return base;
  }
  return `${base}?mode=${encodeURIComponent(mode)}`;
}

export function parseContentDispositionFilename(
  headerValue,
  fallback = 'export.csv'
) {
  if (!headerValue || typeof headerValue !== 'string') {
    return fallback;
  }
  const quotedMatch = headerValue.match(/filename="([^"]+)"/i);
  if (quotedMatch?.[1]) {
    return quotedMatch[1];
  }
  const plainMatch = headerValue.match(/filename=([^;\s]+)/i);
  if (plainMatch?.[1]) {
    return plainMatch[1].replace(/^["']|["']$/g, '');
  }
  return fallback;
}

export async function downloadExportCsv(jobId, mode) {
  const response = await fetch(exportUrl(jobId, mode), { method: 'GET' });
  if (!response.ok) {
    const contentType = response.headers.get('content-type') || '';
    const isJson = contentType.includes('application/json');
    const body = isJson ? await response.json() : null;
    throw new ApiClientError({
      status: response.status,
      code: body?.code || `http_${response.status}`,
      message: body?.message || `Falha ao baixar CSV (HTTP ${response.status}).`,
      details: body?.details ?? null,
    });
  }

  const blob = await response.blob();
  const fallbackName = `documento_${mode || 'layout_papel'}.csv`;
  const filename = parseContentDispositionFilename(
    response.headers.get('content-disposition'),
    fallbackName
  );

  const objectUrl = URL.createObjectURL(blob);
  try {
    const anchor = document.createElement('a');
    anchor.href = objectUrl;
    anchor.setAttribute('download', filename);
    anchor.style.display = 'none';
    document.body.appendChild(anchor);
    anchor.click();
    document.body.removeChild(anchor);
  } finally {
    URL.revokeObjectURL(objectUrl);
  }

  return { filename, blob };
}
