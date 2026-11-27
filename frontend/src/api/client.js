const API_BASE = '/api';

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

export function approve(jobId, reviewer = null) {
  return requestJson(`/documents/${encodeURIComponent(jobId)}/approve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(reviewer ? { reviewer } : {}),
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
