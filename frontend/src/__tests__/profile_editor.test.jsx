import { MemoryRouter } from 'react-router-dom';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import ProfilesPage from '../pages/ProfilesPage.jsx';
import {
  createEmptyProfileDraft,
  createEmptyRule,
  draftToProfileJson,
  parseImportedProfileText,
  profileJsonToDraft,
  suggestNextProfileVersion,
} from '../utils/profileDraft.js';

const EXISTING_SUMMARY = [
  {
    profile_id: 'ensaio_agronomia_v1',
    domain: 'Agronomia',
    document_title: 'Planilha de parcelas',
    columns: ['PARCELA', 'PESO'],
    export_mode: 'tabular_tidy',
  },
];

const EXISTING_DETAIL = {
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
    peripheral_metadata: [
      {
        field: 'data_registro',
        search_zones: ['top_header'],
        regex: '^\\d{2}/\\d{2}/\\d{4}$',
        propagate_to_rows: true,
      },
    ],
    vision: {
      empty_ink_threshold: 0.02,
      min_cell_px: 14,
    },
  },
  columns: [
    {
      canonical_name: 'PARCELA',
      aliases: ['PARCELA', 'Parc'],
      data_type: 'integer',
      extractor: 'ppocr_onnx',
      required: true,
      regex: '^\\d{1,3}$',
    },
    {
      canonical_name: 'PESO',
      aliases: ['PESO'],
      data_type: 'decimal',
      extractor: 'ppocr_onnx',
      required: false,
      range: { min: 0, max: 500 },
    },
  ],
  validation_rules: [
    {
      rule_id: 'peso_acima_limite',
      expression: 'PESO > 400',
      severity: 'warning',
      auto_correct: false,
      message: 'Peso acima do limite esperado.',
    },
  ],
  jev: {
    enabled: true,
    granularity: 'row',
    question_templates: ['value_plausible'],
  },
  confidence_threshold: 0.85,
  export_mode: 'tabular_tidy',
};

function jsonResponse(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('T7.11 — Utilitário profileDraft (INV-02, INV-04, INV-09)', () => {
  it('cria rascunho neutro sem literais de domínio e trava auto_correct=false em novas regras', () => {
    const draft = createEmptyProfileDraft();
    const serialized = JSON.stringify(draft);
    expect(serialized).not.toMatch(/GAIOLA|N_AVES|OVOS_|AVES_MORTAS|zootecnia|avicultura/i);
    expect(createEmptyRule().auto_correct).toBe(false);
  });

  it('sugere próxima versão de profile_id para preservar imutabilidade (INV-09)', () => {
    expect(suggestNextProfileVersion('ensaio_agronomia_v1')).toBe('ensaio_agronomia_v2');
    expect(suggestNextProfileVersion('ensaio_agronomia_v9')).toBe('ensaio_agronomia_v10');
    expect(suggestNextProfileVersion('planilha_custom')).toBe('planilha_custom_v1');
  });

  it('preserva layout.vision, tally_rules e não mascara auto_correct=true vindo de JSON importado (INV-02)', () => {
    const source = {
      ...structuredClone(EXISTING_DETAIL),
      columns: [
        ...structuredClone(EXISTING_DETAIL.columns),
        {
          canonical_name: 'CONTAGEM',
          aliases: ['CONT'],
          data_type: 'tally_square_sum',
          extractor: 'vlm_tally',
          empty_default: 0,
          tally_rules: {
            stroke_values: { '1_side': 1, closed_square: 4 },
            sum_horizontal_subgroups: true,
            flag_if_subgroups_gte: 3,
            few_shot_mosaic_path: 'profiles/assets/tally_few_shot_v1.png',
          },
        },
      ],
      validation_rules: [
        {
          rule_id: 'regra_adulterada',
          expression: 'PESO > 10',
          severity: 'warning',
          auto_correct: true,
          message: 'Tentativa de auto-correção.',
        },
      ],
    };

    const draft = profileJsonToDraft(source);
    const roundTripped = draftToProfileJson(draft);

    expect(roundTripped.layout.vision).toEqual(source.layout.vision);
    expect(roundTripped.columns[2].tally_rules).toEqual(source.columns[2].tally_rules);
    expect(roundTripped.validation_rules[0].auto_correct).toBe(true);
  });

  it('rejeita JSON malformado ou raiz não-objeto em parseImportedProfileText', () => {
    expect(parseImportedProfileText('{invalido')).toMatchObject({ ok: false });
    expect(parseImportedProfileText('[]')).toMatchObject({ ok: false });
    expect(parseImportedProfileText('"texto"')).toMatchObject({ ok: false });
    expect(parseImportedProfileText('{"profile_id": "abc_v1"}')).toEqual({
      ok: true,
      data: { profile_id: 'abc_v1' },
      error: null,
    });
  });
});

describe('T7.11 — Editor visual de perfis em ProfilesPage (INV-02, INV-04, INV-05, INV-06, INV-09)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('permite criar, validar no backend e salvar um novo perfil pelo formulário guiado', async () => {
    const createdSummary = {
      profile_id: 'lab_ensaios_v1',
      domain: 'Laboratório',
      document_title: 'Planilha de ensaio',
      columns: ['AMOSTRA_ID'],
      export_mode: 'tabular_tidy',
    };
    const createdDetail = {
      profile_id: 'lab_ensaios_v1',
      schema_version: '1.0',
      domain: 'Laboratório',
      document_title: 'Planilha de ensaio',
      layout: {
        multi_block: false,
        row_mode: 'dynamic',
        expected_rows_per_block: null,
        block_anchor_header: 'AMOSTRA_ID',
        footer_anchors: ['OBS'],
      },
      columns: [
        {
          canonical_name: 'AMOSTRA_ID',
          aliases: ['AMOSTRA', 'ID'],
          data_type: 'integer',
          extractor: 'ppocr_onnx',
          required: true,
        },
      ],
      validation_rules: [
        {
          rule_id: 'amostra_limite',
          expression: 'AMOSTRA_ID > 999',
          severity: 'warning',
          auto_correct: false,
          message: 'Identificador acima do esperado.',
        },
      ],
      jev: {
        enabled: true,
        granularity: 'row',
        question_templates: ['value_plausible'],
      },
      confidence_threshold: 0.85,
      export_mode: 'tabular_tidy',
    };

    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse(EXISTING_SUMMARY))
      .mockResolvedValueOnce(jsonResponse(EXISTING_DETAIL))
      .mockResolvedValueOnce(jsonResponse({ valid: true, errors: [] }))
      .mockResolvedValueOnce(jsonResponse(createdSummary, 201))
      .mockResolvedValueOnce(jsonResponse([...EXISTING_SUMMARY, createdSummary]))
      .mockResolvedValueOnce(jsonResponse(createdDetail));

    render(
      <MemoryRouter>
        <ProfilesPage />
      </MemoryRouter>
    );

    await screen.findByTestId('profile-json-viewer');
    fireEvent.click(screen.getByRole('button', { name: /novo perfil/i }));

    fireEvent.change(screen.getByLabelText(/identificador do perfil/i), {
      target: { value: 'lab_ensaios_v1' },
    });
    fireEvent.change(screen.getByLabelText(/^domínio$/i), {
      target: { value: 'Laboratório' },
    });
    fireEvent.change(screen.getByLabelText(/título do documento/i), {
      target: { value: 'Planilha de ensaio' },
    });
    fireEvent.change(screen.getByLabelText(/modo de exportação/i), {
      target: { value: 'tabular_tidy' },
    });
    fireEvent.change(screen.getByLabelText(/cabeçalho âncora de bloco/i), {
      target: { value: 'AMOSTRA_ID' },
    });

    fireEvent.change(screen.getByLabelText(/nome canônico/i), {
      target: { value: 'AMOSTRA_ID' },
    });
    fireEvent.change(screen.getByLabelText(/aliases/i), {
      target: { value: 'AMOSTRA, ID' },
    });

    fireEvent.click(screen.getByRole('button', { name: /adicionar regra/i }));
    expect(screen.getByText(/auto_correct:\s*false/i)).toBeInTheDocument();
    expect(screen.queryByLabelText(/auto_correct/i)).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/id da regra/i), {
      target: { value: 'amostra_limite' },
    });
    fireEvent.change(screen.getByLabelText(/expressão simbólica/i), {
      target: { value: 'AMOSTRA_ID > 999' },
    });
    fireEvent.change(screen.getByLabelText(/mensagem do alerta/i), {
      target: { value: 'Identificador acima do esperado.' },
    });

    fireEvent.click(screen.getByRole('button', { name: /validar no backend/i }));

    const statusBanner = await screen.findByRole('status');
    expect(statusBanner).toHaveTextContent(/perfil válido conforme profile\.schema\.json/i);

    const [validateUrl, validateInit] = fetchMock.mock.calls[2];
    expect(validateUrl).toBe('/api/profiles/validate');
    expect(validateInit.method).toBe('POST');
    const validatedBody = JSON.parse(validateInit.body);
    expect(validatedBody.profile_id).toBe('lab_ensaios_v1');
    expect(validatedBody.validation_rules[0].auto_correct).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: /salvar perfil/i }));

    await waitFor(() => {
      expect(screen.getByTestId('profile-json-viewer')).toHaveTextContent(
        '"profile_id": "lab_ensaios_v1"'
      );
    });
    expect(screen.getByRole('status')).toHaveTextContent(/lab_ensaios_v1/i);
    expect(fetchMock.mock.calls[3][0]).toBe('/api/profiles');
    expect(fetchMock.mock.calls[3][1].method).toBe('POST');
  });

  it('rejeita auto_correct=true na aba JSON avançado sem mascarar e exibe erros do backend', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse(EXISTING_SUMMARY))
      .mockResolvedValueOnce(jsonResponse(EXISTING_DETAIL))
      .mockResolvedValueOnce(
        jsonResponse({
          valid: false,
          errors: [
            'validation_rules[0].auto_correct: expected const False, got True',
          ],
        })
      );

    render(
      <MemoryRouter>
        <ProfilesPage />
      </MemoryRouter>
    );

    await screen.findByTestId('profile-json-viewer');
    fireEvent.click(screen.getByRole('button', { name: /duplicar para editar/i }));

    expect(screen.getByLabelText(/identificador do perfil/i)).toHaveValue(
      'ensaio_agronomia_v2'
    );

    fireEvent.click(screen.getByRole('tab', { name: /json avançado/i }));
    const textarea = screen.getByLabelText(/json do perfil/i);

    const tampered = {
      ...structuredClone(EXISTING_DETAIL),
      profile_id: 'ensaio_agronomia_v2',
      validation_rules: [
        {
          ...EXISTING_DETAIL.validation_rules[0],
          auto_correct: true,
        },
      ],
    };
    fireEvent.change(textarea, { target: { value: JSON.stringify(tampered, null, 2) } });

    fireEvent.click(screen.getByRole('button', { name: /validar no backend/i }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/auto_correct/i);

    const sentPayload = JSON.parse(fetchMock.mock.calls[2][1].body);
    expect(sentPayload.validation_rules[0].auto_correct).toBe(true);

    // Sintaxe inválida bloqueia volta para formulário sem perder texto
    fireEvent.change(textarea, { target: { value: '{json quebrado' } });
    fireEvent.click(screen.getByRole('tab', { name: /formulário guiado/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(/json inválido/i);
    expect(screen.getByLabelText(/json do perfil/i)).toHaveValue('{json quebrado');
  });

  it('preserva o rascunho no editor quando POST /api/profiles retorna 409 profile_already_exists', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse(EXISTING_SUMMARY))
      .mockResolvedValueOnce(jsonResponse(EXISTING_DETAIL))
      .mockResolvedValueOnce(
        jsonResponse(
          {
            code: 'profile_already_exists',
            message: "Perfil 'ensaio_agronomia_v1' já existe.",
          },
          409
        )
      );

    render(
      <MemoryRouter>
        <ProfilesPage />
      </MemoryRouter>
    );

    await screen.findByTestId('profile-json-viewer');
    fireEvent.click(screen.getByRole('button', { name: /duplicar para editar/i }));

    const idInput = screen.getByLabelText(/identificador do perfil/i);
    fireEvent.change(idInput, { target: { value: 'ensaio_agronomia_v1' } });
    fireEvent.click(screen.getByRole('button', { name: /salvar perfil/i }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/já existe/i);
    expect(screen.getByLabelText(/identificador do perfil/i)).toHaveValue('ensaio_agronomia_v1');
  });

  it('importa arquivo JSON local válido para o editor e alerta em arquivo malformado', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse(EXISTING_SUMMARY))
      .mockResolvedValueOnce(jsonResponse(EXISTING_DETAIL));

    render(
      <MemoryRouter>
        <ProfilesPage />
      </MemoryRouter>
    );

    await screen.findByTestId('profile-json-viewer');

    const fileInput = screen.getByTestId('profiles-import-input');

    // Arquivo malformado -> role="alert"
    const brokenFile = new File(['{invalido'], 'quebrado.json', { type: 'application/json' });
    fireEvent.change(fileInput, { target: { files: [brokenFile] } });
    expect(await screen.findByRole('alert')).toHaveTextContent(/json inválido/i);

    // Arquivo válido -> abre editor preenchido
    const validImport = {
      ...structuredClone(EXISTING_DETAIL),
      profile_id: 'importado_local_v1',
      document_title: 'Ficha importada local',
    };
    const goodFile = new File([JSON.stringify(validImport)], 'importado.json', {
      type: 'application/json',
    });
    fireEvent.change(fileInput, { target: { files: [goodFile] } });

    expect(await screen.findByLabelText(/identificador do perfil/i)).toHaveValue(
      'importado_local_v1'
    );
    expect(screen.getByLabelText(/título do documento/i)).toHaveValue('Ficha importada local');
    const rulesSection = screen.getByRole('region', { name: /regras de validação/i });
    expect(within(rulesSection).getByText(/auto_correct:\s*false/i)).toBeInTheDocument();
  });
});
