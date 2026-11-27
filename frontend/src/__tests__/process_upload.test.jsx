import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import ImageUpload from '../components/ImageUpload.jsx';
import ProfileSelector from '../components/ProfileSelector.jsx';
import ProcessPage from '../pages/ProcessPage.jsx';

const SAMPLE_PROFILES = [
  {
    profile_id: 'zootecnia_controle_semanal_v1',
    domain: 'Zootecnia - Avicultura',
    document_title: 'Ficha de controle semanal',
    columns: ['GAIOLA', 'N_AVES', 'OVOS_INT', 'OVOS_QUEB', 'AVES_MORTAS'],
    export_mode: 'layout_papel',
  },
  {
    profile_id: 'qualidade_ovo_v1',
    domain: 'Zootecnia - Qualidade',
    document_title: 'Qualidade interna do ovo',
    columns: ['GAIOLA', 'PESO_OVO'],
    export_mode: 'tabular_tidy',
  },
];

describe('T7.2 — ProfileSelector, ImageUpload e ProcessPage', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('ProfileSelector: label acessível, exibe colunas e dispara troca de perfil', () => {
    const onChange = vi.fn();
    render(
      <ProfileSelector
        profiles={SAMPLE_PROFILES}
        value="zootecnia_controle_semanal_v1"
        onChange={onChange}
      />
    );

    const select = screen.getByLabelText(/tipo de ficha/i);
    expect(select).toHaveAttribute('id', 'profile-selector');
    expect(select).toHaveValue('zootecnia_controle_semanal_v1');

    const columnsMeta = screen.getByText(/Colunas:/).closest('span');
    expect(columnsMeta).toHaveTextContent(
      'Colunas: GAIOLA · N_AVES · OVOS_INT · OVOS_QUEB · AVES_MORTAS'
    );
    const domainMeta = screen.getByText(/Domínio:/).closest('span');
    expect(domainMeta).toHaveTextContent(
      'Domínio: Zootecnia - Avicultura · Exportação: layout_papel'
    );

    fireEvent.change(select, { target: { value: 'qualidade_ovo_v1' } });
    expect(onChange).toHaveBeenCalledWith('qualidade_ovo_v1');
  });

  it('ImageUpload: seleção via input e via drag-and-drop', () => {
    const onFile = vi.fn();
    const onRotate = vi.fn();

    const { container } = render(
      <ImageUpload file={null} onFile={onFile} rotation={0} onRotate={onRotate} maxMb={15} />
    );

    expect(screen.getByRole('button', { name: /escolher arquivo/i })).toBeInTheDocument();

    const input = container.querySelector('input[type="file"]');
    expect(input).toHaveAttribute('accept', 'image/jpeg,image/png,image/webp');

    const jpegFile = new File([new Uint8Array([0xff, 0xd8, 0xff])], 'ficha1.jpg', {
      type: 'image/jpeg',
    });
    fireEvent.change(input, { target: { files: [jpegFile] } });
    expect(onFile).toHaveBeenCalledWith(jpegFile);

    onFile.mockClear();
    const dropzone = screen.getByTestId('image-dropzone');
    const pngFile = new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], 'ficha2.png', {
      type: 'image/png',
    });
    fireEvent.dragOver(dropzone);
    fireEvent.drop(dropzone, { dataTransfer: { files: [pngFile] } });
    expect(onFile).toHaveBeenCalledWith(pngFile);
  });

  it('ImageUpload: rejeita MIME inválido (PDF) e arquivo acima de maxMb com role="alert"', () => {
    const onFile = vi.fn();
    const { container } = render(
      <ImageUpload file={null} onFile={onFile} rotation={0} onRotate={vi.fn()} maxMb={1} />
    );

    const input = container.querySelector('input[type="file"]');

    const pdfFile = new File([new Uint8Array([0x25, 0x50, 0x44, 0x46])], 'doc.pdf', {
      type: 'application/pdf',
    });
    fireEvent.change(input, { target: { files: [pdfFile] } });
    expect(onFile).toHaveBeenCalledWith(null);
    expect(screen.getByRole('alert')).toHaveTextContent(/JPEG|PNG|WebP/i);

    onFile.mockClear();
    const bigBytes = new Uint8Array(1024 * 1024 + 512);
    const bigFile = new File([bigBytes], 'grande.jpg', { type: 'image/jpeg' });
    fireEvent.change(input, { target: { files: [bigFile] } });
    expect(onFile).toHaveBeenCalledWith(null);
    expect(screen.getByRole('alert')).toHaveTextContent(/1 MB/i);
  });

  it('ImageUpload: rotação horária (0→90→180→270→0), anti-horária (0→270) e remoção', () => {
    const onFile = vi.fn();
    const onRotate = vi.fn();
    const file = new File([new Uint8Array([1, 2, 3, 4])], 'controle.jpg', {
      type: 'image/jpeg',
    });

    const { rerender } = render(
      <ImageUpload file={file} onFile={onFile} rotation={0} onRotate={onRotate} maxMb={15} />
    );

    expect(screen.getByText('controle.jpg')).toBeInTheDocument();
    expect(screen.getByText(/Rotação:\s*0°/)).toBeInTheDocument();

    const rotateLeft = screen.getByRole('button', { name: /girar.*esquerda/i });
    const rotateRight = screen.getByRole('button', { name: /girar.*direita/i });

    fireEvent.click(rotateLeft);
    expect(onRotate).toHaveBeenLastCalledWith(270);

    fireEvent.click(rotateRight);
    expect(onRotate).toHaveBeenLastCalledWith(90);

    rerender(
      <ImageUpload file={file} onFile={onFile} rotation={90} onRotate={onRotate} maxMb={15} />
    );
    fireEvent.click(rotateRight);
    expect(onRotate).toHaveBeenLastCalledWith(180);

    rerender(
      <ImageUpload file={file} onFile={onFile} rotation={180} onRotate={onRotate} maxMb={15} />
    );
    fireEvent.click(rotateRight);
    expect(onRotate).toHaveBeenLastCalledWith(270);

    rerender(
      <ImageUpload file={file} onFile={onFile} rotation={270} onRotate={onRotate} maxMb={15} />
    );
    fireEvent.click(rotateRight);
    expect(onRotate).toHaveBeenLastCalledWith(0);

    fireEvent.click(screen.getByRole('button', { name: /remover/i }));
    expect(onFile).toHaveBeenCalledWith(null);
    expect(onRotate).toHaveBeenLastCalledWith(0);
  });

  it('ProcessPage: carrega perfis, exige foto com dica acessível, envia createJob e navega', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(
        new Response(JSON.stringify(SAMPLE_PROFILES), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ job_id: 'job-xyz-99', status: 'queued' }), {
          status: 202,
          headers: { 'Content-Type': 'application/json' },
        })
      );

    const { container } = render(
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route path="/" element={<ProcessPage />} />
          <Route path="/documentos/:jobId" element={<div>Página de revisão job-xyz-99</div>} />
        </Routes>
      </MemoryRouter>
    );

    const select = await screen.findByLabelText(/tipo de ficha/i);
    await waitFor(() => {
      expect(select).toHaveValue('zootecnia_controle_semanal_v1');
    });

    const submitBtn = screen.getByRole('button', { name: /processar ficha/i });
    expect(submitBtn).toBeDisabled();
    const hintId = submitBtn.getAttribute('aria-describedby');
    expect(hintId).toBeTruthy();
    expect(document.getElementById(hintId)).toHaveTextContent(/selecione.*foto/i);

    const fileInput = container.querySelector('input[type="file"]');
    const validFile = new File([new Uint8Array([0xff, 0xd8, 0xff])], 'ficha.jpg', {
      type: 'image/jpeg',
    });
    fireEvent.change(fileInput, { target: { files: [validFile] } });

    expect(submitBtn).toBeEnabled();
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(screen.getByText('Página de revisão job-xyz-99')).toBeInTheDocument();
    });

    expect(fetchMock).toHaveBeenCalledTimes(2);
    const [postUrl, postInit] = fetchMock.mock.calls[1];
    expect(postUrl).toBe('/api/documents');
    expect(postInit.method).toBe('POST');
    expect(postInit.body.get('profile_id')).toBe('zootecnia_controle_semanal_v1');
  });
});
