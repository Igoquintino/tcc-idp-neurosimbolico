import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { MemoryRouter } from 'react-router-dom';
import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AppRoutes } from '../App.jsx';
import {
  ApiClientError,
  createJob,
  cropUrl,
  exportUrl,
  getProfiles,
} from '../api/client.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_DIR = path.resolve(__dirname, '../..');
const SRC_DIR = path.join(FRONTEND_DIR, 'src');

function collectFilesRecursive(dir) {
  const results = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...collectFilesRecursive(full));
    } else if (/\.(js|jsx|css|html)$/i.test(entry.name)) {
      results.push(full);
    }
  }
  return results;
}

describe('T7.1 — Roteamento, API client e LGPD (INV-05)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renderiza a rota raiz / com cabeçalho e links de navegação', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify([]), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );

    render(
      <MemoryRouter initialEntries={['/']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(screen.getByText('IDP Neuro-Simbólico · UFOPA')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Processar' })).toHaveAttribute('href', '/');
    expect(screen.getByRole('link', { name: 'Perfis' })).toHaveAttribute('href', '/perfis');
    expect(await screen.findByLabelText(/tipo de ficha/i)).toBeInTheDocument();
  });

  it('renderiza a rota /documentos/:jobId exibindo o jobId e link voltar', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          job_id: 'job-teste-1',
          status: 'failed',
          stage: 'vision',
          progress: 0.25,
          error: 'Falha simulada em teste de roteamento',
          result: null,
        }),
        {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }
      )
    );

    render(
      <MemoryRouter initialEntries={['/documentos/job-teste-1']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(screen.getByText(/job-teste-1/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /voltar/i })).toHaveAttribute('href', '/');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Falha simulada em teste de roteamento'
    );
  });

  it('renderiza a rota /perfis exibindo cabeçalho de perfis', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify([]), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );

    render(
      <MemoryRouter initialEntries={['/perfis']}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(screen.getByRole('heading', { name: /perfis/i })).toBeInTheDocument();
    expect(
      await screen.findByText(/nenhum perfil de documento cadastrado/i)
    ).toBeInTheDocument();
  });

  it('api/client.js: getProfiles, createJob, ApiClientError e builders de URL', async () => {
    const profilesPayload = [
      {
        profile_id: 'zootecnia_controle_semanal_v1',
        domain: 'Zootecnia',
        document_title: 'Ficha de controle semanal',
        columns: ['GAIOLA', 'N_AVES'],
        export_mode: 'layout_papel',
      },
    ];

    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(
        new Response(JSON.stringify(profilesPayload), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ job_id: 'job-123', status: 'queued' }), {
          status: 202,
          headers: { 'Content-Type': 'application/json' },
        })
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            code: 'invalid_image',
            message: 'Arquivo não é uma imagem válida.',
            details: null,
          }),
          {
            status: 400,
            headers: { 'Content-Type': 'application/json' },
          }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            code: 'profile_not_found',
            message: 'Perfil não encontrado.',
          }),
          {
            status: 404,
            headers: { 'Content-Type': 'application/json' },
          }
        )
      );

    const profiles = await getProfiles();
    expect(profiles).toEqual(profilesPayload);
    expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/profiles', expect.any(Object));

    const fakeFile = new File([new Uint8Array([1, 2, 3])], 'ficha.jpg', {
      type: 'image/jpeg',
    });
    const created = await createJob({
      file: fakeFile,
      profileId: 'zootecnia_controle_semanal_v1',
      forceRotation: 90,
    });
    expect(created).toEqual({ job_id: 'job-123', status: 'queued' });
    const [createUrl, createInit] = fetchMock.mock.calls[1];
    expect(createUrl).toBe('/api/documents');
    expect(createInit.method).toBe('POST');
    expect(createInit.body).toBeInstanceOf(FormData);
    expect(createInit.body.get('profile_id')).toBe('zootecnia_controle_semanal_v1');
    expect(createInit.body.get('force_rotation')).toBe('90');

    await expect(
      createJob({ file: fakeFile, profileId: 'zootecnia_controle_semanal_v1' })
    ).rejects.toMatchObject({
      name: 'ApiClientError',
      status: 400,
      code: 'invalid_image',
    });

    try {
      await getProfiles();
      expect.unreachable('Deveria ter lançado ApiClientError');
    } catch (err) {
      expect(err).toBeInstanceOf(ApiClientError);
      expect(err.status).toBe(404);
      expect(err.code).toBe('profile_not_found');
    }

    expect(cropUrl('job-1', 'b2-r5-OVOS_INT')).toBe(
      '/api/documents/job-1/cells/b2-r5-OVOS_INT/crop?pad=8'
    );
    expect(cropUrl('job-1', 'b2-r5-OVOS_INT', 12)).toBe(
      '/api/documents/job-1/cells/b2-r5-OVOS_INT/crop?pad=12'
    );
    expect(exportUrl('job-1', 'tabular_tidy')).toBe(
      '/api/documents/job-1/export?mode=tabular_tidy'
    );
    expect(exportUrl('job-1')).toBe('/api/documents/job-1/export');
  });

  it('INV-05: index.html e frontend/src não referenciam CDNs externos e importam @fontsource/*', () => {
    const indexHtml = fs.readFileSync(path.join(FRONTEND_DIR, 'index.html'), 'utf-8');
    const srcFiles = collectFilesRecursive(SRC_DIR);
    const allTexts = [
      { file: 'index.html', content: indexHtml },
      ...srcFiles
        .filter((f) => !f.includes(`${path.sep}__tests__${path.sep}`))
        .map((f) => ({ file: path.relative(FRONTEND_DIR, f), content: fs.readFileSync(f, 'utf-8') })),
    ];

    for (const { file, content } of allTexts) {
      expect(content, `${file} não deve conter Google Fonts`).not.toMatch(
        /fonts\.(googleapis|gstatic)\.com/i
      );
      expect(content, `${file} não deve conter URLs http(s):// externas`).not.toMatch(
        /https?:\/\//i
      );
    }

    const mainCss = fs.readFileSync(path.join(SRC_DIR, 'styles/main.css'), 'utf-8');
    expect(mainCss).toContain('@fontsource/fira-sans');
    expect(mainCss).toContain('@fontsource/fira-code');
  });
});
