import base64
import json
from pathlib import Path
from typing import Callable, Dict, List, Literal, Optional, Tuple

import cv2
import numpy as np

from app.schemas import (
    Alert,
    BBox,
    DetectedTable,
    GridCellCrop,
    GridRowCrops,
    LogicalBlockCrops,
    PeripheralZoneCrop,
    VisionResult,
)


class VisionGridProcessor:
    def __init__(
        self,
        profile: Dict,
        empty_ink_threshold: float = 0.010,
        cell_padding_px: int = 3,
        min_cell_px: int = 12,
        max_long_edge_px: int = 2500,
    ):
        if cell_padding_px < 0:
            raise ValueError(
                "cell_padding_px deve ser >= 0 para evitar invasão de células vizinhas (INV-05)."
            )
        if max_long_edge_px <= 0:
            raise ValueError("max_long_edge_px deve ser > 0.")

        self.profile = profile
        self.layout_cfg = profile.get("layout", {})
        vision_cfg = self.layout_cfg.get("vision") or {}

        self.min_cell_px: int = int(vision_cfg.get("min_cell_px", min_cell_px))
        if self.min_cell_px < 2:
            raise ValueError("min_cell_px deve ser >= 2.")
        self.empty_ink_threshold: float = float(
            vision_cfg.get("empty_ink_threshold", empty_ink_threshold)
        )
        self.cell_padding_px: int = int(cell_padding_px)
        self.max_long_edge_px: int = int(max_long_edge_px)

    @staticmethod
    def encode_image_b64(img: np.ndarray) -> str:
        success, buffer = cv2.imencode(".png", img)
        if not success:
            raise ValueError("Falha ao codificar recorte de imagem em PNG.")
        return base64.b64encode(buffer.tobytes()).decode("utf-8")

    @staticmethod
    def encode_jpeg_bytes(img: np.ndarray, quality: int = 92) -> bytes:
        success, buffer = cv2.imencode(
            ".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)]
        )
        if not success:
            raise ValueError("Falha ao codificar imagem normalizada em JPEG.")
        return buffer.tobytes()

    def normalize_image(
        self, image_bytes: bytes, force_rotate_deg: int = 0
    ) -> tuple[np.ndarray, Literal[0, 90, 180, 270], float]:
        if force_rotate_deg not in {0, 90, 180, 270}:
            raise ValueError(
                f"force_rotate_deg inválido ({force_rotate_deg}); use 0, 90, 180 ou 270."
            )

        arr = np.frombuffer(image_bytes, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        del arr
        if img is None:
            raise ValueError("Não foi possível decodificar a imagem enviada.")

        rotation_applied: Literal[0, 90, 180, 270] = force_rotate_deg  # type: ignore[assignment]
        if force_rotate_deg == 90:
            rotated = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
            del img
            img = rotated
        elif force_rotate_deg == 180:
            rotated = cv2.rotate(img, cv2.ROTATE_180)
            del img
            img = rotated
        elif force_rotate_deg == 270:
            rotated = cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
            del img
            img = rotated

        h, w = img.shape[:2]
        long_edge = max(h, w)
        if long_edge > self.max_long_edge_px:
            scale_factor = self.max_long_edge_px / float(long_edge)
            new_w = min(self.max_long_edge_px, max(1, int(round(w * scale_factor))))
            new_h = min(self.max_long_edge_px, max(1, int(round(h * scale_factor))))
            resized = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)
            del img
            img = resized
        else:
            scale_factor = 1.0

        return img, rotation_applied, round(scale_factor, 6)

    def load_image(self, image_bytes: bytes, force_rotate_deg: int = 0) -> np.ndarray:
        img, _, _ = self.normalize_image(image_bytes, force_rotate_deg=force_rotate_deg)
        return img

    @staticmethod
    def _build_valid_intervals(
        lines: list[int], min_span_px: int
    ) -> list[tuple[int, int]]:
        """Ordena coordenadas e descarta faixas estreitas (< min_span_px) antes de indexar."""
        ordered = sorted(int(pos) for pos in lines)
        return [
            (p1, p2)
            for p1, p2 in zip(ordered[:-1], ordered[1:])
            if (p2 - p1) >= min_span_px
        ]

    def compute_inward_crop_bbox(self, cell_bbox: BBox) -> BBox:
        """Calcula recorte estritamente interno à célula (INV-05), sem invadir vizinhos."""
        x1, y1, x2, y2 = cell_bbox
        cw = x2 - x1
        ch = y2 - y1
        if cw < 2 or ch < 2:
            raise ValueError(f"Célula muito estreita para recorte seguro: {cell_bbox}")
        inset_x = min(self.cell_padding_px, max(0, (cw - 2) // 2))
        inset_y = min(self.cell_padding_px, max(0, (ch - 2) // 2))
        return (x1 + inset_x, y1 + inset_y, x2 - inset_x, y2 - inset_y)

    def crop_cell(self, img: np.ndarray, cell: GridCellCrop) -> np.ndarray:
        """Retorna cópia da subimagem correspondente ao `crop_bbox` seguro da célula."""
        cx1, cy1, cx2, cy2 = cell.crop_bbox or cell.bbox
        return img[cy1:cy2, cx1:cx2].copy()

    def _cluster_line_positions(self, projection: np.ndarray, min_gap: int, ratio_thresh: float) -> List[int]:
        """Agrupa picos de projeção 1D para obter coordenadas únicas das linhas da grade."""
        max_val = float(np.max(projection))
        if max_val <= 0:
            return []

        active = np.where(projection >= max_val * ratio_thresh)[0]
        if len(active) == 0:
            return []

        lines: List[int] = []
        cluster = [int(active[0])]
        for idx in active[1:]:
            idx_int = int(idx)
            if idx_int - cluster[-1] <= min_gap:
                cluster.append(idx_int)
            else:
                lines.append(int(np.mean(cluster)))
                cluster = [idx_int]
        lines.append(int(np.mean(cluster)))
        return lines

    def detect_grid_coordinates(
        self, img: np.ndarray
    ) -> Tuple[List[int], List[int], Tuple[int, int, int, int]]:
        """
        Detecta as linhas horizontais (Y) e verticais (X) da grade principal.
        Retorna (y_lines, x_lines, table_bbox).
        """
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape

        # Binarização adaptativa apenas na máscara auxiliar para lidar com sombras
        thresh = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 15
        )

        # Extração morfológica de linhas horizontais e verticais
        h_kernel_len = max(30, w // 18)
        v_kernel_len = max(30, h // 25)

        h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (h_kernel_len, 1))
        v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, v_kernel_len))

        h_lines_mask = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, h_kernel, iterations=2)
        v_lines_mask = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, v_kernel, iterations=2)

        grid_mask = cv2.add(h_lines_mask, v_lines_mask)
        contours, _ = cv2.findContours(grid_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            raise RuntimeError("Nenhuma estrutura de grade tabular detectada na imagem.")

        # Maior componente conectado corresponde à grade principal (ou sub-tabelas soldadas)
        main_contour = max(contours, key=cv2.contourArea)
        tx, ty, tw, th = cv2.boundingRect(main_contour)

        # Projeções 1D restritas à área da tabela
        h_proj = np.sum(h_lines_mask[ty : ty + th, tx : tx + tw] > 0, axis=1)
        v_proj = np.sum(v_lines_mask[ty : ty + th, tx : tx + tw] > 0, axis=0)
        del gray, thresh, h_lines_mask, v_lines_mask, grid_mask

        rel_y = self._cluster_line_positions(h_proj, min_gap=max(10, h // 150), ratio_thresh=0.35)
        rel_x = self._cluster_line_positions(v_proj, min_gap=max(15, w // 80), ratio_thresh=0.30)

        y_lines = [ty + y for y in rel_y]
        x_lines = [tx + x for x in rel_x]

        return y_lines, x_lines, (tx, ty, tx + tw, ty + th)

    def compute_ink_density(self, cell_roi: np.ndarray) -> float:
        """
        Calcula a proporção de tinta manuscrita no miolo da célula,
        descontando 12% das margens para ignorar as linhas impressas da grade.
        """
        ch, cw = cell_roi.shape[:2]
        min_dim = min(12, self.min_cell_px)
        if ch < min_dim or cw < min_dim:
            return 0.0

        mx = int(cw * 0.12)
        my = int(ch * 0.12)
        inner = cell_roi[my : ch - my, mx : cw - mx]
        if inner.size == 0:
            return 0.0

        gray = cv2.cvtColor(inner, cv2.COLOR_BGR2GRAY)
        # Otsu local no miolo limpo
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        # Ignora ruídos leves de fundo (contraste mínimo)
        if np.std(gray) < 12.0:
            return 0.0

        ink_pixels = int(np.count_nonzero(binary))
        return round(ink_pixels / float(binary.size), 5)

    def extract_grid_rows(
        self,
        img: np.ndarray,
        y_lines: List[int],
        x_lines: List[int],
        *,
        encode_b64: bool = True,
    ) -> List[GridRowCrops]:
        """Fatia todas as células da matriz global filtrando faixas estreitas antes da indexação."""
        row_intervals = self._build_valid_intervals(y_lines, self.min_cell_px)
        col_intervals = self._build_valid_intervals(x_lines, self.min_cell_px)
        rows: List[GridRowCrops] = []

        for r_idx, (y1, y2) in enumerate(row_intervals):
            row_cells: List[GridCellCrop] = []
            for c_idx, (x1, x2) in enumerate(col_intervals):
                raw_roi = img[y1:y2, x1:x2]
                ink_ratio = self.compute_ink_density(raw_roi)
                is_empty = ink_ratio < self.empty_ink_threshold

                crop_bbox = self.compute_inward_crop_bbox((x1, y1, x2, y2))
                cx1, cy1, cx2, cy2 = crop_bbox
                img_b64 = (
                    None
                    if (is_empty or not encode_b64)
                    else self.encode_image_b64(img[cy1:cy2, cx1:cx2])
                )

                row_cells.append(
                    GridCellCrop(
                        row_idx=r_idx,
                        col_idx=c_idx,
                        bbox=(x1, y1, x2, y2),
                        crop_bbox=crop_bbox,
                        ink_ratio=ink_ratio,
                        is_empty=is_empty,
                        image_b64=img_b64,
                    )
                )

            if row_cells:
                rows.append(GridRowCrops(row_idx=r_idx, y_range=(y1, y2), cells=row_cells))

        return rows

    def extract_peripheral_crops(
        self,
        img: np.ndarray,
        table_bbox: Tuple[int, int, int, int],
        block_y_range: Tuple[int, int],
        prev_block_bottom_y: int,
    ) -> List[PeripheralZoneCrop]:
        """
        Recorta zonas periféricas configuradas no Perfil JSON:
        - top_header: faixa logo acima da âncora GAIOLA do bloco
        - left_margin_vertical: margem esquerda externa rotacionada 90° horário
        """
        h, w = img.shape[:2]
        tx1, _, _, _ = table_bbox
        by1, by2 = block_y_range
        crops: List[PeripheralZoneCrop] = []

        # 1. Cabeçalho superior imediato do bloco (ex.: Data: 14/11/26 ou Ração Fornecida)
        top_y1 = max(0, prev_block_bottom_y)
        top_y2 = max(top_y1 + 10, by1)
        if (top_y2 - top_y1) >= 20:
            top_roi = img[top_y1:top_y2, tx1 : table_bbox[2]]
            crops.append(
                PeripheralZoneCrop(
                    zone_name="top_header",
                    bbox=(tx1, top_y1, table_bbox[2], top_y2),
                    rotated_degrees=0,
                    image_b64=self.encode_image_b64(top_roi),
                )
            )

        # 2. Margem esquerda vertical alinhada ao bloco (ex.: 15/11/26, 16/11/26, 17/11/26)
        if tx1 > 25:
            margin_x1 = max(0, tx1 - int(w * 0.14))
            margin_y1 = max(0, by1 - 15)
            margin_y2 = min(h, by2 + 15)
            left_roi = img[margin_y1:margin_y2, margin_x1:tx1]
            # Rotaciona 90° horário para alinhar escrita vertical de baixo para cima
            left_roi_horizontal = cv2.rotate(left_roi, cv2.ROTATE_90_CLOCKWISE)
            crops.append(
                PeripheralZoneCrop(
                    zone_name="left_margin_vertical",
                    bbox=(margin_x1, margin_y1, tx1, margin_y2),
                    rotated_degrees=90,
                    image_b64=self.encode_image_b64(left_roi_horizontal),
                )
            )

        return crops

    def _build_title_crop(
        self, img: np.ndarray, table_bbox: BBox
    ) -> Optional[PeripheralZoneCrop]:
        h, w = img.shape[:2]
        if h <= 0 or w <= 0:
            return None
        title_y2 = min(h, max(10, table_bbox[1]))
        if title_y2 <= 0:
            return None
        return PeripheralZoneCrop(
            zone_name="document_title_area",
            bbox=(0, 0, w, title_y2),
            rotated_degrees=0,
            image_b64=self.encode_image_b64(img[0:title_y2, 0:w]),
        )

    def segment_logical_blocks(
        self,
        img: np.ndarray,
        rows: List[GridRowCrops],
        table_bbox: Tuple[int, int, int, int],
        col0_text_reader: Callable[[GridCellCrop], str],
        alerts_out: Optional[List[Alert]] = None,
    ) -> Tuple[List[LogicalBlockCrops], Optional[PeripheralZoneCrop], List[GridRowCrops]]:
        """
        Quebra dinamicamente a matriz de linhas em sub-blocos usando a âncora
        `block_anchor_header` e encerra em `footer_anchors` configurados no perfil.
        """
        anchor_header = str(self.layout_cfg.get("block_anchor_header") or "").strip().upper()
        footer_anchors = [
            str(f).strip().upper()
            for f in (self.layout_cfg.get("footer_anchors") or [])
            if str(f).strip()
        ]

        blocks: List[LogicalBlockCrops] = []
        footer_rows: List[GridRowCrops] = []
        current_header_row: Optional[GridRowCrops] = None
        current_data_rows: List[GridRowCrops] = []
        unanchored_row_indices: list[int] = []
        last_y_cursor = max(0, table_bbox[1] - int(img.shape[0] * 0.08))

        def _flush_block() -> None:
            nonlocal current_header_row, current_data_rows, last_y_cursor
            if current_header_row is not None and current_data_rows:
                by1 = current_header_row.y_range[0]
                by2 = current_data_rows[-1].y_range[1]
                p_crops = self.extract_peripheral_crops(img, table_bbox, (by1, by2), last_y_cursor)
                blocks.append(
                    LogicalBlockCrops(
                        block_index=len(blocks) + 1,
                        table_index=1,
                        header_row_idx=current_header_row.row_idx,
                        y_range=(by1, by2),
                        bbox=(table_bbox[0], by1, table_bbox[2], by2),
                        data_rows=current_data_rows,
                        peripheral_crops=p_crops,
                    )
                )
                last_y_cursor = by2
            current_header_row = None
            current_data_rows = []

        for row in rows:
            col0_cell = row.get_cell(0)
            if col0_cell is None:
                if alerts_out is not None:
                    alerts_out.append(
                        Alert(
                            rule_id="missing_anchor_column",
                            severity="warning",
                            source="vision",
                            message=(
                                f"Linha row_idx={row.row_idx} não possui célula com col_idx=0 "
                                "e foi ignorada na segmentação."
                            ),
                        )
                    )
                continue

            col0_text = "" if col0_cell.is_empty else col0_text_reader(col0_cell).strip().upper()

            if anchor_header and anchor_header in col0_text:
                _flush_block()
                current_header_row = row
            elif any(f_anchor in col0_text for f_anchor in footer_anchors):
                _flush_block()
                footer_rows.append(row)
            elif current_header_row is not None:
                current_data_rows.append(row)
            elif any(not cell.is_empty for cell in row.cells):
                unanchored_row_indices.append(row.row_idx)

        _flush_block()

        if alerts_out is not None:
            if unanchored_row_indices:
                alerts_out.append(
                    Alert(
                        rule_id="unanchored_rows_detected",
                        severity="warning",
                        source="vision",
                        message=(
                            "Linhas com conteúdo manuscrito detectadas fora de blocos ancorados: "
                            f"row_idx={unanchored_row_indices}."
                        ),
                    )
                )
            if not blocks and any(not cell.is_empty for r in rows for cell in r.cells):
                alerts_out.append(
                    Alert(
                        rule_id="no_logical_blocks_detected",
                        severity="warning",
                        source="vision",
                        message=(
                            "Células preenchidas detectadas, mas nenhum bloco lógico foi "
                            "segmentado a partir da âncora configurada."
                        ),
                    )
                )

        title_crop = self._build_title_crop(img, table_bbox)
        return blocks, title_crop, footer_rows

    def process(
        self,
        image_bytes: bytes,
        *,
        force_rotate_deg: int = 0,
        col0_text_reader: Optional[Callable[[GridCellCrop], str]] = None,
        encode_crops_b64: bool = True,
    ) -> VisionResult:
        """Executa normalização, detecção da grade, recorte seguro e segmentação em `VisionResult`."""
        img, rotation_applied, scale_factor = self.normalize_image(
            image_bytes, force_rotate_deg=force_rotate_deg
        )
        h, w = img.shape[:2]
        jpeg_bytes = self.encode_jpeg_bytes(img)
        y_lines, x_lines, table_bbox = self.detect_grid_coordinates(img)
        grid_rows = self.extract_grid_rows(img, y_lines, x_lines, encode_b64=encode_crops_b64)
        table = DetectedTable(
            table_index=1,
            bbox=table_bbox,
            y_lines=y_lines,
            x_lines=x_lines,
            rows=grid_rows,
        )

        alerts: list[Alert] = []
        if col0_text_reader is not None:
            blocks, title_crop, footer_rows = self.segment_logical_blocks(
                img,
                grid_rows,
                table_bbox,
                col0_text_reader,
                alerts_out=alerts,
            )
            for block in blocks:
                if block.bbox is None:
                    block.bbox = (
                        table_bbox[0],
                        block.y_range[0],
                        table_bbox[2],
                        block.y_range[1],
                    )
        else:
            blocks = []
            footer_rows = []
            title_crop = self._build_title_crop(img, table_bbox)

        return VisionResult(
            image_width=w,
            image_height=h,
            rotation_applied=rotation_applied,
            scale_factor=scale_factor,
            normalized_image_jpeg=jpeg_bytes,
            tables=[table],
            blocks=blocks,
            title_crop=title_crop,
            footer_rows=footer_rows,
            column_map={},
            alerts=alerts,
        )

    def save_debug_overlay(
        self,
        img: np.ndarray,
        rows: List[GridRowCrops],
        table_bbox: Tuple[int, int, int, int],
        output_path: str,
    ) -> None:
        """Gera imagem visual de auditoria usando `crop_bbox` interno (espessura 1)."""
        canvas = img.copy()
        tx1, ty1, tx2, ty2 = table_bbox
        cv2.rectangle(canvas, (tx1, ty1), (tx2, ty2), (255, 0, 0), 3)

        for row in rows:
            for cell in row.cells:
                cx1, cy1, cx2, cy2 = cell.crop_bbox or cell.bbox
                color = (180, 180, 180) if cell.is_empty else (0, 200, 0)
                cv2.rectangle(
                    canvas,
                    (cx1, cy1),
                    (max(cx1, cx2 - 1), max(cy1, cy2 - 1)),
                    color,
                    1,
                )

        cv2.imwrite(output_path, canvas)


# --- Execução CLI para teste visual imediato na sua máquina ---
if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Uso: python -m app.pipeline.vision_grid <caminho_da_imagem> [rotacao_graus]")
        sys.exit(1)

    img_path = Path(sys.argv[1])
    rotate_deg = int(sys.argv[2]) if len(sys.argv) >= 3 else 0

    profile_path = Path(__file__).resolve().parents[2] / "profiles" / "zootecnia_controle_semanal.json"
    with open(profile_path, "r", encoding="utf-8") as f:
        profile_data = json.load(f)

    processor = VisionGridProcessor(profile=profile_data)
    image = processor.load_image(img_path.read_bytes(), force_rotate_deg=rotate_deg)
    y_lines, x_lines, t_bbox = processor.detect_grid_coordinates(image)
    grid_rows = processor.extract_grid_rows(image, y_lines, x_lines)

    total_cells = sum(len(r.cells) for r in grid_rows)
    empty_cells = sum(1 for r in grid_rows for c in r.cells if c.is_empty)
    num_cols = len({c.col_idx for r in grid_rows for c in r.cells})

    out_file = img_path.parent / f"debug_overlay_{img_path.stem}.jpg"
    processor.save_debug_overlay(image, grid_rows, t_bbox, str(out_file))

    print(f"Grade detectada: {len(grid_rows)} linhas x {num_cols} colunas")
    print(f"Total de células: {total_cells} | Vazias (ignoradas sem gastar IA): {empty_cells} | Preenchidas: {total_cells - empty_cells}")
    print(f"Overlay salvo em: {out_file}")
    