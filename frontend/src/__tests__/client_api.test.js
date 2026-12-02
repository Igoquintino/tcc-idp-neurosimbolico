import { describe, expect, it } from 'vitest';
import { resolveApiBase } from '../api/client';

describe('resolveApiBase (T9.2)', () => {
  it('usa "/api" por padrão quando VITE_API_BASE_URL está ausente ou vazia', () => {
    expect(resolveApiBase(undefined)).toBe('/api');
    expect(resolveApiBase('')).toBe('/api');
    expect(resolveApiBase('   ')).toBe('/api');
  });

  it('acrescenta "/api" quando recebe a origem raiz com ou sem barra final', () => {
    expect(resolveApiBase('https://tcc-idp-api.onrender.com')).toBe(
      'https://tcc-idp-api.onrender.com/api'
    );
    expect(resolveApiBase('https://tcc-idp-api.onrender.com/')).toBe(
      'https://tcc-idp-api.onrender.com/api'
    );
  });

  it('preserva "/api" sem duplicar quando o valor já termina com /api', () => {
    expect(resolveApiBase('https://tcc-idp-api.onrender.com/api')).toBe(
      'https://tcc-idp-api.onrender.com/api'
    );
    expect(resolveApiBase('https://tcc-idp-api.onrender.com/api/')).toBe(
      'https://tcc-idp-api.onrender.com/api'
    );
  });
});
