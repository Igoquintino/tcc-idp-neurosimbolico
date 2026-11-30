import { MemoryRouter } from 'react-router-dom';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import ProfilesPage from '../pages/ProfilesPage.jsx';

const PROFILES_SUMMARY = [
  {
    profile_id: 'zootecnia_controle_semanal_v1',
    domain: 'Zootecnia - Avicultura',
    document_title: 'Ficha de controle semanal',
    columns: ['GAIOLA', 'N_AVES', 'OVOS_INT', 'OVOS_QUEB', 'AVES_MORTAS'],
    export_mode: 'layout_papel',
  },
  {
    profile_id: 'ensaio_agronomia_v1',
    domain: 'Agronomia',
    document_title: 'Planilha de parcelas',
    columns: ['PARCELA', 'PESO'],
    export_mode: 'tabular_tidy',
  },
];

const ZOOTECNIA_DETAIL = {
  profile_id: 'zootecnia_controle_semanal_v1',
  schema_version: '1.0',
  domain: 'Zootecnia - Avicultura',
  document_title: 'Ficha de controle semanal',
  layout: {
    multi_block: true,
    row_mode: 'dynamic',
    expected_rows_per_block: null,
    block_anchor_header: 'GAIOLA',
    footer_anchors: ['OBS'],
  },
  columns: [
    {
      canonical_name: 'GAIOLA',
      aliases: ['GAIOLA', 'Gaiola'],
      data_type: 'integer',
      extractor: 'ppocr_onnx',
      required: true,
    },
    {
      canonical_name: 'OVOS_INT',
      aliases: ['OV INT'],
      data_type: 'tally_square_sum',
      extractor: 'vlm_tally',
      required: false,
      empty_default: 0,
    },
  ],
  validation_rules: [
    {
      rule_id: 'acumulo_coleta_ovos',
      expression: '(OVOS_INT + OVOS_QUEB) > N_AVES',
      severity: 'warning',
      auto_correct: false,
      message: 'Total de ovos excede o nº de aves.',
    },
  ],
  confidence_threshold: 0.85,
  export_mode: 'layout_papel',
};

const AGRONOMIA_DETAIL = {
  profile_id: 'ensaio_agronomia_v1',
  schema_version: '1.0',
  domain: 'Agronomia',
  document_title: 'Planilha de parcelas',
  layout: {
    multi_block: false,
    row_mode: 'fixed',
    expected_rows_per_block: 10,
    block_anchor_header: 'PARCELA',
    footer_anchors: ['NOTA'],
  },
  columns: [
    {
      canonical_name: 'PARCELA',
      aliases: ['PARCELA'],
      data_type: 'integer',
      extractor: 'ppocr_onnx',
      required: true,
    },
    {
      canonical_name: 'PESO',
      aliases: ['PESO'],
      data_type: 'decimal',
      extractor: 'ppocr_onnx',
      required: false,
    },
  ],
  validation_rules: [],
  confidence_threshold: 0.85,
  export_mode: 'tabular_tidy',
};

function jsonResponse(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('T7.9 — ProfilesPage somente leitura (INV-05)', () => {
  const originalCreateObjectURL = URL.createObjectURL;
  const originalRevokeObjectURL = URL.revokeObjectURL;

  afterEach(() => {
    vi.restoreAllMocks();
    if (originalCreateObjectURL) {
      URL.createObjectURL = originalCreateObjectURL;
    } else {
      delete URL.createObjectURL;
    }
    if (originalRevokeObjectURL) {
      URL.revokeObjectURL = originalRevokeObjectURL;
    } else {
      delete URL.revokeObjectURL;
    }
  });

  it('carrega lista de perfis e exibe detalhe, colunas, regras (auto_correct: false) e JSON formatado', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse(PROFILES_SUMMARY))
      .mockResolvedValueOnce(jsonResponse(ZOOTECNIA_DETAIL));

    render(
      <MemoryRouter>
        <ProfilesPage />
      </MemoryRouter>
    );

    expect(screen.getByText(/somente leitura/i)).toBeInTheDocument();

    const firstProfileBtn = await screen.findByRole('button', {
      name: /Ficha de controle semanal/i,
    });
    expect(firstProfileBtn).toHaveAttribute('aria-pressed', 'true');
    expect(firstProfileBtn).toHaveTextContent('zootecnia_controle_semanal_v1');
    expect(firstProfileBtn).toHaveTextContent('layout_papel');

    const jsonPre = await screen.findByTestId('profile-json-viewer');
    expect(jsonPre).toHaveTextContent('"profile_id": "zootecnia_controle_semanal_v1"');
    expect(jsonPre).toHaveTextContent('"auto_correct": false');

    const columnsTable = screen.getByRole('table', { name: /colunas do perfil/i });
    expect(within(columnsTable).getByText('GAIOLA')).toBeInTheDocument();
    expect(within(columnsTable).getByText('ppocr_onnx')).toBeInTheDocument();
    expect(within(columnsTable).getByText('OVOS_INT')).toBeInTheDocument();
    expect(within(columnsTable).getByText('vlm_tally')).toBeInTheDocument();

    const rulesSection = screen.getByRole('region', { name: /regras de validação/i });
    expect(within(rulesSection).getByText('acumulo_coleta_ovos')).toBeInTheDocument();
    expect(within(rulesSection).getByText('(OVOS_INT + OVOS_QUEB) > N_AVES')).toBeInTheDocument();
    expect(within(rulesSection).getByText(/auto_correct:\s*false/i)).toBeInTheDocument();

    expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/profiles', expect.any(Object));
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      '/api/profiles/zootecnia_controle_semanal_v1',
      expect.any(Object)
    );
  });

  it('permite trocar de perfil selecionado e atualiza o JSON exibido', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse(PROFILES_SUMMARY))
      .mockResolvedValueOnce(jsonResponse(ZOOTECNIA_DETAIL))
      .mockResolvedValueOnce(jsonResponse(AGRONOMIA_DETAIL));

    render(
      <MemoryRouter>
        <ProfilesPage />
      </MemoryRouter>
    );

    await screen.findByTestId('profile-json-viewer');

    const secondBtn = screen.getByRole('button', { name: /Planilha de parcelas/i });
    expect(secondBtn).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(secondBtn);

    await waitFor(() => {
      expect(secondBtn).toHaveAttribute('aria-pressed', 'true');
      expect(screen.getByTestId('profile-json-viewer')).toHaveTextContent(
        '"profile_id": "ensaio_agronomia_v1"'
      );
    });

    expect(screen.getByText('PARCELA')).toBeInTheDocument();
    expect(screen.getAllByText('tabular_tidy').length).toBeGreaterThanOrEqual(2);
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      '/api/profiles/ensaio_agronomia_v1',
      expect.any(Object)
    );
  });

  it('exibe estado vazio quando não há perfis cadastrados e desabilita Exportar JSON', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(jsonResponse([]));

    render(
      <MemoryRouter>
        <ProfilesPage />
      </MemoryRouter>
    );

    expect(
      await screen.findByText(/nenhum perfil de documento cadastrado/i)
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /exportar json/i })).toBeDisabled();
  });

  it('recupera quando falha o carregamento do detalhe de um perfil selecionado', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse(PROFILES_SUMMARY))
      .mockResolvedValueOnce(
        jsonResponse({ code: 'profile_not_found', message: 'Perfil indisponível.' }, 404)
      )
      .mockResolvedValueOnce(jsonResponse(ZOOTECNIA_DETAIL));

    render(
      <MemoryRouter>
        <ProfilesPage />
      </MemoryRouter>
    );

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/Perfil indisponível/i);

    fireEvent.click(screen.getByRole('button', { name: /tentar novamente/i }));

    const jsonPre = await screen.findByTestId('profile-json-viewer');
    expect(jsonPre).toHaveTextContent('"profile_id": "zootecnia_controle_semanal_v1"');
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it('exporta o JSON do perfil selecionado via Blob local sem chamadas externas', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse(PROFILES_SUMMARY))
      .mockResolvedValueOnce(jsonResponse(ZOOTECNIA_DETAIL));

    const createObjectUrlMock = vi.fn().mockReturnValue('blob:http://localhost/perfil-1');
    const revokeObjectUrlMock = vi.fn();
    URL.createObjectURL = createObjectUrlMock;
    URL.revokeObjectURL = revokeObjectUrlMock;
    const anchorClickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {});

    let capturedDownload = null;
    let capturedHref = null;
    const origCreateElement = document.createElement.bind(document);
    vi.spyOn(document, 'createElement').mockImplementation((tagName, options) => {
      const el = origCreateElement(tagName, options);
      if (String(tagName).toLowerCase() === 'a') {
        const origClick = el.click.bind(el);
        el.click = () => {
          capturedDownload = el.getAttribute('download');
          capturedHref = el.getAttribute('href');
          origClick();
        };
      }
      return el;
    });

    render(
      <MemoryRouter>
        <ProfilesPage />
      </MemoryRouter>
    );

    await screen.findByTestId('profile-json-viewer');
    const exportBtn = screen.getByRole('button', { name: /exportar json/i });
    expect(exportBtn).toBeEnabled();

    fireEvent.click(exportBtn);

    expect(createObjectUrlMock).toHaveBeenCalledTimes(1);
    const passedBlob = createObjectUrlMock.mock.calls[0][0];
    expect(passedBlob).toBeInstanceOf(Blob);
    expect(passedBlob.type).toBe('application/json');
    expect(capturedDownload).toBe('zootecnia_controle_semanal_v1.json');
    expect(capturedHref).toBe('blob:http://localhost/perfil-1');
    expect(anchorClickSpy).toHaveBeenCalledTimes(1);
    expect(revokeObjectUrlMock).toHaveBeenCalledWith('blob:http://localhost/perfil-1');
  });

  it('exibe erro com role="alert" quando a API falha e recupera ao clicar em "Tentar novamente"', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(
        jsonResponse({ code: 'internal_error', message: 'Backend indisponível no momento.' }, 500)
      )
      .mockResolvedValueOnce(jsonResponse(PROFILES_SUMMARY))
      .mockResolvedValueOnce(jsonResponse(ZOOTECNIA_DETAIL));

    render(
      <MemoryRouter>
        <ProfilesPage />
      </MemoryRouter>
    );

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/Backend indisponível/i);

    const retryBtn = screen.getByRole('button', { name: /tentar novamente/i });
    fireEvent.click(retryBtn);

    const jsonPre = await screen.findByTestId('profile-json-viewer');
    expect(jsonPre).toHaveTextContent('"profile_id": "zootecnia_controle_semanal_v1"');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });
});
