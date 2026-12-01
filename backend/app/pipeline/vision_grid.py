import base64
import json
from pathlib import Path
from typing import Callable, Dict, List, Literal, Optional, Tuple

import cv2
import numpy as np

from app.pipeline.header_matcher import (
    DEFAULT_HEADER_MATCH_THRESHOLD,
    build_column_map,
    is_anchor_match,
)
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


_VALID_ROTATIONS = {0, 90, 180, 270}
_CV2_ROTATE_FLAGS = {
    90: cv2.ROTATE_90_CLOCKWISE,
    180: cv2.ROTATE_180,
    270: cv2.ROTATE_90_COUNTERCLOCKWISE,
}


def _coerce_bounded_number(
    raw_value: object,
    *,
    name: str,
    as_int: bool,
    min_val: float,
    max_val: Optional[float] = None,
    min_inclusive: bool = True,
    max_inclusive: bool = True,
) -> int | float:
    if isinstance(raw_value, bool):
        raise ValueError(f"{name} deve ser numérico, não booleano.")
    val: int | float = int(raw_value) if as_int else float(raw_value)  # type: ignore[arg-type]
    low_ok = val >= min_val if min_inclusive else val > min_val
    high_ok = True if max_val is None else (val <= max_val if max_inclusive else val < max_val)
    if not (low_ok and high_ok):
        raise ValueError(f"{name} fora da faixa permitida ({val!r}) (INV-04).")
    return val


class VisionGridProcessor:
    def __init__(
        self,
        profile: Dict,
        empty_ink_threshold: float = 0.010,
        cell_padding_px: int = 3,
        min_cell_px: int = 12,
        max_long_edge_px: int = 2500,
        multi_table_min_area_ratio: float = 0.05,
        row_projection_ratio_threshold: float = 0.35,
        col_projection_ratio_threshold: float = 0.30,
        ink_inner_margin_ratio: float = 0.12,
        ink_min_std_dev: float = 12.0,
        header_match_threshold: float = DEFAULT_HEADER_MATCH_THRESHOLD,
        deskew_enabled: bool = True,
        deskew_min_angle_deg: float = 0.25,
        deskew_max_angle_deg: float = 15.0,
        outside_grid_ink_threshold: float = 0.015,
        auto_orientation_enabled: bool = True,
        orientation_confidence_threshold: float = 0.70,
        margin_rotation_candidates: Optional[List[int] | Tuple[int, ...]] = None,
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

        self.min_cell_px: int = int(
            _coerce_bounded_number(
                vision_cfg.get("min_cell_px", min_cell_px),
                name="min_cell_px",
                as_int=True,
                min_val=2,
            )
        )
        self.empty_ink_threshold: float = float(
            _coerce_bounded_number(
                vision_cfg.get("empty_ink_threshold", empty_ink_threshold),
                name="empty_ink_threshold",
                as_int=False,
                min_val=0.0,
                max_val=1.0,
            )
        )
        self.multi_table_min_area_ratio: float = float(
            _coerce_bounded_number(
                vision_cfg.get("multi_table_min_area_ratio", multi_table_min_area_ratio),
                name="multi_table_min_area_ratio",
                as_int=False,
                min_val=0.0,
                max_val=1.0,
                min_inclusive=False,
            )
        )
        self.cell_padding_px: int = int(
            _coerce_bounded_number(
                vision_cfg.get("cell_padding_px", cell_padding_px),
                name="cell_padding_px",
                as_int=True,
                min_val=0,
            )
        )
        self.max_long_edge_px: int = int(
            _coerce_bounded_number(
                vision_cfg.get("max_long_edge_px", max_long_edge_px),
                name="max_long_edge_px",
                as_int=True,
                min_val=0,
                min_inclusive=False,
            )
        )
        self.row_projection_ratio_threshold: float = float(
            _coerce_bounded_number(
                vision_cfg.get("row_projection_ratio_threshold", row_projection_ratio_threshold),
                name="row_projection_ratio_threshold",
                as_int=False,
                min_val=0.0,
                max_val=1.0,
                min_inclusive=False,
            )
        )
        self.col_projection_ratio_threshold: float = float(
            _coerce_bounded_number(
                vision_cfg.get("col_projection_ratio_threshold", col_projection_ratio_threshold),
                name="col_projection_ratio_threshold",
                as_int=False,
                min_val=0.0,
                max_val=1.0,
                min_inclusive=False,
            )
        )
        self.ink_inner_margin_ratio: float = float(
            _coerce_bounded_number(
                vision_cfg.get("ink_inner_margin_ratio", ink_inner_margin_ratio),
                name="ink_inner_margin_ratio",
                as_int=False,
                min_val=0.0,
                max_val=0.5,
                max_inclusive=False,
            )
        )
        self.ink_min_std_dev: float = float(
            _coerce_bounded_number(
                vision_cfg.get("ink_min_std_dev", ink_min_std_dev),
                name="ink_min_std_dev",
                as_int=False,
                min_val=0.0,
            )
        )
        self.header_match_threshold: float = float(
            _coerce_bounded_number(
                vision_cfg.get("header_match_threshold", header_match_threshold),
                name="header_match_threshold",
                as_int=False,
                min_val=0.0,
                max_val=1.0,
                min_inclusive=False,
            )
        )
        raw_deskew_enabled = vision_cfg.get("deskew_enabled", deskew_enabled)
        if not isinstance(raw_deskew_enabled, bool):
            raise ValueError("deskew_enabled deve ser booleano (INV-04).")
        self.deskew_enabled: bool = raw_deskew_enabled
        self.deskew_min_angle_deg: float = float(
            _coerce_bounded_number(
                vision_cfg.get("deskew_min_angle_deg", deskew_min_angle_deg),
                name="deskew_min_angle_deg",
                as_int=False,
                min_val=0.0,
                max_val=5.0,
            )
        )
        self.deskew_max_angle_deg: float = float(
            _coerce_bounded_number(
                vision_cfg.get("deskew_max_angle_deg", deskew_max_angle_deg),
                name="deskew_max_angle_deg",
                as_int=False,
                min_val=1.0,
                max_val=30.0,
            )
        )
        if self.deskew_min_angle_deg >= self.deskew_max_angle_deg:
            raise ValueError(
                "deskew_min_angle_deg deve ser estritamente menor que deskew_max_angle_deg (INV-04)."
            )
        self.outside_grid_ink_threshold: float = float(
            _coerce_bounded_number(
                vision_cfg.get("outside_grid_ink_threshold", outside_grid_ink_threshold),
                name="outside_grid_ink_threshold",
                as_int=False,
                min_val=0.0,
                max_val=1.0,
                min_inclusive=False,
            )
        )
        raw_auto_ori = vision_cfg.get("auto_orientation_enabled", auto_orientation_enabled)
        if not isinstance(raw_auto_ori, bool):
            raise ValueError("auto_orientation_enabled deve ser booleano (INV-04).")
        self.auto_orientation_enabled: bool = raw_auto_ori
        self.orientation_confidence_threshold: float = float(
            _coerce_bounded_number(
                vision_cfg.get(
                    "orientation_confidence_threshold", orientation_confidence_threshold
                ),
                name="orientation_confidence_threshold",
                as_int=False,
                min_val=0.0,
                max_val=1.0,
            )
        )

        default_candidates = (
            [90, 270] if margin_rotation_candidates is None else list(margin_rotation_candidates)
        )
        raw_candidates = (
            vision_cfg["margin_rotation_candidates"]
            if "margin_rotation_candidates" in vision_cfg
            else default_candidates
        )
        if not isinstance(raw_candidates, (list, tuple)) or not raw_candidates:
            raise ValueError(
                "margin_rotation_candidates deve ser uma lista não vazia de ângulos em {0, 90, 180, 270}."
            )
        parsed_candidates: list[int] = []
        for deg in raw_candidates:
            if isinstance(deg, bool) or int(deg) not in _VALID_ROTATIONS:
                raise ValueError(
                    f"Ângulo inválido em margin_rotation_candidates: {deg!r}; use 0, 90, 180 ou 270."
                )
            parsed_candidates.append(int(deg))
        self.margin_rotation_candidates: list[int] = parsed_candidates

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
        if force_rotate_deg not in _VALID_ROTATIONS:
            raise ValueError(
                f"force_rotate_deg inválido ({force_rotate_deg}); use 0, 90, 180 ou 270."
            )

        arr = np.frombuffer(image_bytes, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        del arr
        if img is None:
            raise ValueError("Não foi possível decodificar a imagem enviada.")

        rotation_applied: Literal[0, 90, 180, 270] = force_rotate_deg  # type: ignore[assignment]
        rot_flag = _CV2_ROTATE_FLAGS.get(force_rotate_deg)
        if rot_flag is not None:
            rotated = cv2.rotate(img, rot_flag)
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
    def _rotate_image(img: np.ndarray, rotate_deg_cw: int) -> np.ndarray:
        rot_flag = _CV2_ROTATE_FLAGS.get(int(rotate_deg_cw))
        if rot_flag is None:
            return img
        return cv2.rotate(img, rot_flag)

    def _score_orientation_candidate(
        self,
        cand_img: np.ndarray,
        orientation_text_reader: Callable[[np.ndarray], List[Tuple[str, float]]],
    ) -> float:
        """Pontua uma rotação candidata lendo o topo/cabeçalho da 1ª tabela com o OCR local contra o perfil (INV-04)."""
        h, w = cand_img.shape[:2]
        if h <= 0 or w <= 0:
            return 0.0

        upper_h = max(1, int(round(h * 0.35)))
        has_valid_table = False
        try:
            structures = self._detect_table_structures(cand_img)
            if structures:
                has_valid_table = True
                first_y_lines = structures[0][0]
                if len(first_y_lines) >= 2:
                    header_idx = min(2, len(first_y_lines) - 1)
                    upper_h = min(h, max(1, int(first_y_lines[header_idx]) + 10))
        except (ValueError, RuntimeError):
            pass

        upper_band = cand_img[0:upper_h, 0:w]
        lines = orientation_text_reader(upper_band) or []
        if not lines:
            return 0.0

        anchor_header = str(self.layout_cfg.get("block_anchor_header") or "").strip().upper()
        doc_title = str(self.profile.get("document_title") or "").strip().upper()
        columns = self.profile.get("columns") or []
        threshold = self.header_match_threshold

        score = 0.0
        matched_columns: set[str] = set()
        anchor_matched = False
        title_matched = False
        valid_confs: list[float] = []

        for raw_text, raw_conf in lines:
            text = str(raw_text or "").strip().upper()
            if not text:
                continue
            try:
                conf = float(raw_conf)
            except (TypeError, ValueError):
                conf = 0.0
            conf = max(0.0, min(1.0, conf)) if np.isfinite(conf) else 0.0
            if conf <= 0.0:
                continue
            valid_confs.append(conf)

            if (
                not title_matched
                and doc_title
                and (
                    doc_title in text
                    or is_anchor_match(text, doc_title, threshold=max(0.70, threshold - 0.10))
                )
            ):
                score += 3.0 * conf
                title_matched = True

            if (
                not anchor_matched
                and anchor_header
                and is_anchor_match(text, anchor_header, threshold=threshold)
            ):
                score += 2.0 * conf
                anchor_matched = True

            for col in columns:
                canonical = str(col.get("canonical_name") or "").strip()
                if not canonical or canonical in matched_columns:
                    continue
                aliases = [canonical, *(str(a) for a in (col.get("aliases") or []))]
                if any(
                    is_anchor_match(text, alias, threshold=threshold)
                    for alias in aliases
                    if str(alias).strip()
                ):
                    score += 1.0 * conf
                    matched_columns.add(canonical)
                    break

        if score <= 0.0 or not valid_confs:
            return 0.0
        mean_conf = float(sum(valid_confs)) / float(len(valid_confs))
        table_bonus = 1.5 if has_valid_table else 1.0
        return score * mean_conf * table_bonus

    def detect_and_correct_orientation(
        self,
        img: np.ndarray,
        *,
        orientation_classifier: Optional[Callable[[np.ndarray], Tuple[int, float]]] = None,
        orientation_text_reader: Optional[Callable[[np.ndarray], List[Tuple[str, float]]]] = None,
        alerts_out: Optional[List[Alert]] = None,
    ) -> Tuple[np.ndarray, Literal[0, 90, 180, 270]]:
        """
        Detecta e corrige orientação 0°/90°/180°/270° (T2.4 / D2 / INV-03 / INV-04 / INV-08):
        1) Classificador ONNX local (`orientation_classifier`); se confiança >= limiar do perfil, aplica direto.
        2) Caso contrário (baixa confiança, falha ou ausente), executa fallback de varredura 0/90/180/270
           via `orientation_text_reader` pontuando a âncora e aliases configurados no perfil.
        """
        if not self.auto_orientation_enabled:
            return img, 0
        if orientation_classifier is None and orientation_text_reader is None:
            return img, 0

        pred_rot: Optional[Literal[0, 90, 180, 270]] = None
        pred_conf: float = 0.0
        classifier_failed = False
        classifier_error = ""

        if orientation_classifier is not None:
            try:
                raw_rot, raw_conf = orientation_classifier(img)
                if isinstance(raw_rot, bool) or isinstance(raw_conf, bool):
                    raise ValueError(
                        f"Predição booleana inválida do classificador de orientação: rot={raw_rot!r}, conf={raw_conf!r}"
                    )
                rot_int = int(raw_rot)
                conf_float = float(raw_conf)
                if rot_int not in _VALID_ROTATIONS or not np.isfinite(conf_float):
                    raise ValueError(
                        f"Predição inválida do classificador de orientação: rot={raw_rot!r}, conf={raw_conf!r}"
                    )
                pred_rot = rot_int  # type: ignore[assignment]
                pred_conf = max(0.0, min(1.0, conf_float))
            except Exception as exc:
                classifier_failed = True
                classifier_error = str(exc)

            if not classifier_failed and pred_rot is not None and pred_conf >= self.orientation_confidence_threshold:
                return self._rotate_image(img, pred_rot), pred_rot

        if orientation_text_reader is not None:
            best_rot: Literal[0, 90, 180, 270] = 0
            best_score = 0.0
            tie_priority: dict[int, int] = {0: 0}
            if pred_rot is not None and pred_rot != 0:
                tie_priority[pred_rot] = 1
            for rot in (0, 90, 180, 270):
                tie_priority.setdefault(rot, 2 + rot)

            for rot in (0, 90, 180, 270):
                cand = self._rotate_image(img, rot)
                cand_score = self._score_orientation_candidate(cand, orientation_text_reader)
                if rot != 0:
                    del cand
                if cand_score > best_score + 1e-6 or (
                    cand_score > 0.0
                    and abs(cand_score - best_score) <= 1e-6
                    and tie_priority[rot] < tie_priority[best_rot]
                ):
                    best_score = cand_score
                    best_rot = rot  # type: ignore[assignment]

            if best_score > 0.0:
                if classifier_failed and alerts_out is not None:
                    alerts_out.append(
                        Alert(
                            rule_id="orientation_classifier_fallback",
                            severity="warning",
                            source="vision",
                            message=(
                                "Classificador ONNX de orientação falhou; orientação "
                                f"{best_rot}° resolvida por fallback OCR local ({classifier_error})."
                            ),
                        )
                    )
                return self._rotate_image(img, best_rot), best_rot

        fallback_rot: Literal[0, 90, 180, 270] = (
            pred_rot if (not classifier_failed and pred_rot is not None) else 0
        )
        if alerts_out is not None:
            reason = (
                f"erro no classificador ONNX ({classifier_error})"
                if classifier_failed
                else (
                    f"confiança {pred_conf:.2f} < limiar "
                    f"{self.orientation_confidence_threshold:.2f} sem confirmação pela âncora"
                )
            )
            alerts_out.append(
                Alert(
                    rule_id="orientation_low_confidence",
                    severity="warning",
                    source="vision",
                    message=(
                        f"Auto-orientação com baixa confiança ({reason}); "
                        f"aplicada rotação {fallback_rot}°."
                    ),
                )
            )
        return self._rotate_image(img, fallback_rot), fallback_rot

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

    @staticmethod
    def _containment_ratio(inner_bbox: BBox, outer_bbox: BBox) -> float:
        """Calcula a fração da área de `inner_bbox` contida em `outer_bbox`."""
        ix1 = max(inner_bbox[0], outer_bbox[0])
        iy1 = max(inner_bbox[1], outer_bbox[1])
        ix2 = min(inner_bbox[2], outer_bbox[2])
        iy2 = min(inner_bbox[3], outer_bbox[3])
        if ix2 <= ix1 or iy2 <= iy1:
            return 0.0
        inter_area = float((ix2 - ix1) * (iy2 - iy1))
        inner_area = float(max(1, (inner_bbox[2] - inner_bbox[0]) * (inner_bbox[3] - inner_bbox[1])))
        return inter_area / inner_area

    @staticmethod
    def _estimate_deskew_angle(
        h_mask_crop: np.ndarray, v_mask_crop: np.ndarray
    ) -> float:
        """
        Estima o ângulo médio de inclinação (em graus, no intervalo [-8°, +8°])
        a partir dos segmentos horizontais/verticais da máscara local da tabela.
        """
        lines = cv2.HoughLinesP(
            h_mask_crop,
            rho=1,
            theta=np.pi / 180.0,
            threshold=30,
            minLineLength=max(30, h_mask_crop.shape[1] // 6),
            maxLineGap=10,
        )
        angles: list[float] = []
        if lines is not None:
            for line in lines.reshape(-1, 4):
                x1, y1, x2, y2 = int(line[0]), int(line[1]), int(line[2]), int(line[3])
                dx = x2 - x1
                dy = y2 - y1
                if abs(dx) >= 20:
                    ang = float(np.degrees(np.arctan2(dy, dx)))
                    if abs(ang) <= 8.0:
                        angles.append(ang)
        if not angles:
            return 0.0
        return float(np.median(angles))

    def _project_table_lines(
        self,
        h_crop: np.ndarray,
        v_crop: np.ndarray,
        min_gap_y: int,
        min_gap_x: int,
    ) -> tuple[list[int], list[int]]:
        """
        Calcula `rel_y` e `rel_x` por projeção 1D. Se a tabela tiver leve inclinação
        que achate os picos horizontais (ex.: apenas 1 cluster largo), rotaciona
        apenas as máscaras binárias pelo ângulo estimado para alinhar os picos.
        """
        h_proj = np.sum(h_crop > 0, axis=1)
        v_proj = np.sum(v_crop > 0, axis=0)
        rel_y = self._cluster_line_positions(
            h_proj, min_gap=min_gap_y, ratio_thresh=self.row_projection_ratio_threshold
        )
        rel_x = self._cluster_line_positions(
            v_proj, min_gap=min_gap_x, ratio_thresh=self.col_projection_ratio_threshold
        )

        y_int = self._build_valid_intervals(rel_y, self.min_cell_px)
        x_int = self._build_valid_intervals(rel_x, self.min_cell_px)

        angle = self._estimate_deskew_angle(h_crop, v_crop)
        if abs(angle) >= 0.25:
            ch, cw = h_crop.shape[:2]
            center = (cw / 2.0, ch / 2.0)
            rot_mat = cv2.getRotationMatrix2D(center, angle, 1.0)
            h_rot = cv2.warpAffine(h_crop, rot_mat, (cw, ch), flags=cv2.INTER_NEAREST)
            v_rot = cv2.warpAffine(v_crop, rot_mat, (cw, ch), flags=cv2.INTER_NEAREST)
            rel_y_rot = self._cluster_line_positions(
                np.sum(h_rot > 0, axis=1),
                min_gap=min_gap_y,
                ratio_thresh=self.row_projection_ratio_threshold,
            )
            rel_x_rot = self._cluster_line_positions(
                np.sum(v_rot > 0, axis=0),
                min_gap=min_gap_x,
                ratio_thresh=self.col_projection_ratio_threshold,
            )
            if len(self._build_valid_intervals(rel_y_rot, self.min_cell_px)) > len(y_int):
                rel_y = rel_y_rot
            if len(self._build_valid_intervals(rel_x_rot, self.min_cell_px)) > len(x_int):
                rel_x = rel_x_rot

        return rel_y, rel_x

    @staticmethod
    def _extract_grid_masks(
        img: np.ndarray,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Extrai máscaras binárias auxiliares das linhas horizontais e verticais da grade.
        A pré-dilatação anisotrópica atua EXCLUSIVAMENTE na máscara auxiliar —
        a imagem original (`img`) nunca sofre dilatação (INV-03, Carvalho et al., 2026).
        """
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape

        thresh = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 15
        )

        h_kernel_len = max(30, w // 18)
        v_kernel_len = max(30, h // 25)
        h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (h_kernel_len, 1))
        v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, v_kernel_len))
        # getStructuringElement(shape, (width, height)):
        # - pre_h = (1, 3): tolera ~1-2° de inclinação nas linhas horizontais da máscara
        # - pre_v = (3, 1): tolera ~1-2° de inclinação nas linhas verticais da máscara
        pre_h = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 3))
        pre_v = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 1))

        hm_raw = cv2.morphologyEx(
            cv2.dilate(thresh, pre_h, iterations=1),
            cv2.MORPH_OPEN,
            h_kernel,
            iterations=1,
        )
        vm_raw = cv2.morphologyEx(
            cv2.dilate(thresh, pre_v, iterations=1),
            cv2.MORPH_OPEN,
            v_kernel,
            iterations=1,
        )
        h_lines_mask = cv2.bitwise_and(hm_raw, thresh)
        v_lines_mask = cv2.bitwise_and(vm_raw, thresh)
        del gray, thresh, hm_raw
        return h_lines_mask, v_lines_mask, vm_raw

    @staticmethod
    def _measure_grid_segments(
        h_mask: np.ndarray,
        v_mask: np.ndarray,
        w: int,
        h: int,
        max_deg: float,
    ) -> Tuple[
        List[Tuple[int, int, int, int, float, float]],
        List[Tuple[int, int, int, int, float, float]],
    ]:
        """
        Estima segmentos lineares horizontais e verticais ajustando regressão OLS em cada
        componente conectado da máscara auxiliar (sem viés angular em linhas retas).
        """
        h_segs: list[tuple[int, int, int, int, float, float]] = []
        min_h_len = max(40, w // 7)
        num_h, labels_h, stats_h, _ = cv2.connectedComponentsWithStats(h_mask, connectivity=8)
        for lbl in range(1, num_h):
            x, y, bw, bh, area = (int(v) for v in stats_h[lbl])
            if bw < min_h_len or area < min_h_len:
                continue
            ys_local, xs_local = np.nonzero(labels_h[y : y + bh, x : x + bw] == lbl)
            if len(xs_local) < 20:
                continue
            xs = xs_local.astype(np.float64) + x
            ys = ys_local.astype(np.float64) + y
            xm = float(np.mean(xs))
            ym = float(np.mean(ys))
            dx = xs - xm
            var_x = float(np.dot(dx, dx))
            if var_x < 1.0:
                continue
            slope = float(np.dot(dx, ys - ym) / var_x)
            ang = float(np.degrees(np.arctan(slope)))
            if abs(ang) <= max_deg:
                resid = np.abs((ys - ym) - slope * dx)
                if float(np.mean(resid)) <= 4.0:
                    x1, x2 = x, x + bw - 1
                    y1 = round(ym + slope * (x1 - xm))
                    y2 = round(ym + slope * (x2 - xm))
                    h_segs.append((x1, y1, x2, y2, ang, float(np.hypot(x2 - x1, y2 - y1))))

        v_segs: list[tuple[int, int, int, int, float, float]] = []
        min_v_len = max(40, h // 12)
        num_v, labels_v, stats_v, _ = cv2.connectedComponentsWithStats(v_mask, connectivity=8)
        for lbl in range(1, num_v):
            x, y, bw, bh, area = (int(v) for v in stats_v[lbl])
            if bh < min_v_len or area < min_v_len:
                continue
            ys_local, xs_local = np.nonzero(labels_v[y : y + bh, x : x + bw] == lbl)
            if len(ys_local) < 20:
                continue
            xs = xs_local.astype(np.float64) + x
            ys = ys_local.astype(np.float64) + y
            xm = float(np.mean(xs))
            ym = float(np.mean(ys))
            dy = ys - ym
            var_y = float(np.dot(dy, dy))
            if var_y < 1.0:
                continue
            slope = float(np.dot(dy, xs - xm) / var_y)
            ang = float(np.degrees(np.arctan(slope)))
            if abs(ang) <= max_deg:
                resid = np.abs((xs - xm) - slope * dy)
                if float(np.mean(resid)) <= 4.0:
                    y1, y2 = y, y + bh - 1
                    x1 = round(xm + slope * (y1 - ym))
                    x2 = round(xm + slope * (y2 - ym))
                    v_segs.append((x1, y1, x2, y2, ang, float(np.hypot(x2 - x1, y2 - y1))))

        return h_segs, v_segs

    @classmethod
    def _robust_linear_slope(
        cls,
        pos: np.ndarray,
        slopes: np.ndarray,
        weights: np.ndarray,
        center: float,
        span: float,
        min_val: float,
        max_val: float,
    ) -> Tuple[float, float]:
        """
        Ajusta `slope(pos) = a * (pos - center) + b` em 2 passagens ponderadas pelo
        comprimento dos segmentos, capturando convergência trapezoidal real (`R² >= 0.35`
        e variação de borda `>= 0.8°`) sem ser disparado por ruído de espessura em grades retas.
        """
        med = float(np.median(slopes))
        if len(pos) < 4 or float(np.max(pos) - np.min(pos)) < span * 0.25:
            return med, med

        design = np.vstack([pos - center, np.ones(len(pos), dtype=np.float64)]).T
        sqrt_w = np.sqrt(weights)
        coef, _, _, _ = np.linalg.lstsq(design * sqrt_w[:, None], slopes * sqrt_w, rcond=None)
        pred = design @ coef
        resid_deg = np.abs(np.degrees(np.arctan(slopes) - np.arctan(pred)))
        inliers = resid_deg <= 2.0
        if (
            int(np.sum(inliers)) >= 4
            and float(np.max(pos[inliers]) - np.min(pos[inliers])) >= span * 0.25
        ):
            in_design = design[inliers]
            in_slopes = slopes[inliers]
            in_w = weights[inliers]
            in_sw = sqrt_w[inliers]
            coef, _, _, _ = np.linalg.lstsq(
                in_design * in_sw[:, None],
                in_slopes * in_sw,
                rcond=None,
            )
            in_pred = in_design @ coef
            w_mean = float(np.sum(in_w * in_slopes) / max(1e-12, float(np.sum(in_w))))
            ss_tot = float(np.sum(in_w * (in_slopes - w_mean) ** 2))
            ss_res = float(np.sum(in_w * (in_slopes - in_pred) ** 2))
            r2 = (1.0 - ss_res / ss_tot) if ss_tot > 1e-12 else 0.0

            slope_min = float(coef[0] * (min_val - center) + coef[1])
            slope_max = float(coef[0] * (max_val - center) + coef[1])
            edge_diff_deg = abs(
                float(np.degrees(np.arctan(slope_max) - np.arctan(slope_min)))
            )
            if r2 >= 0.35 and edge_diff_deg >= 0.8:
                return slope_min, slope_max
        return med, med

    @classmethod
    def _fit_perspective_quad(
        cls,
        h_segs: List[Tuple[int, int, int, int, float, float]],
        v_segs: List[Tuple[int, int, int, int, float, float]],
    ) -> Optional[Tuple[np.ndarray, np.ndarray, float, float]]:
        """
        Constrói os 4 cantos [TL, TR, BR, BL] da grade pela interseção das 4 retas de
        borda (campo linear de inclinações horizontal e vertical) e o retângulo destino
        alinhado aos eixos no mesmo canvas.
        """
        if len(h_segs) < 2 and len(v_segs) < 2:
            return None

        all_segs = h_segs + v_segs
        xs = [s[0] for s in all_segs] + [s[2] for s in all_segs]
        ys = [s[1] for s in all_segs] + [s[3] for s in all_segs]
        x_min, x_max = float(min(xs)), float(max(xs))
        y_min, y_max = float(min(ys)), float(max(ys))
        cx, cy = (x_min + x_max) / 2.0, (y_min + y_max) / 2.0
        bw = max(100.0, x_max - x_min)
        bh = max(100.0, y_max - y_min)

        h_slope_top: Optional[float] = None
        h_slope_bot: Optional[float] = None
        v_slope_left: Optional[float] = None
        v_slope_right: Optional[float] = None
        h_med_deg: Optional[float] = None
        v_med_deg: Optional[float] = None

        if len(h_segs) >= 2:
            h_pos = np.array([(s[1] + s[3]) / 2.0 for s in h_segs], dtype=np.float64)
            h_slopes = np.array(
                [(s[3] - s[1]) / float(s[2] - s[0]) for s in h_segs], dtype=np.float64
            )
            h_weights = np.array([s[5] for s in h_segs], dtype=np.float64)
            h_med_deg = float(np.degrees(np.arctan(float(np.median(h_slopes)))))
            h_slope_top, h_slope_bot = cls._robust_linear_slope(
                h_pos, h_slopes, h_weights, cy, bh, y_min, y_max
            )

        if len(v_segs) >= 2:
            v_pos = np.array([(s[0] + s[2]) / 2.0 for s in v_segs], dtype=np.float64)
            v_slopes = np.array(
                [(s[2] - s[0]) / float(s[3] - s[1]) for s in v_segs], dtype=np.float64
            )
            v_weights = np.array([s[5] for s in v_segs], dtype=np.float64)
            v_med_deg = float(np.degrees(np.arctan(float(np.median(v_slopes)))))
            v_slope_left, v_slope_right = cls._robust_linear_slope(
                v_pos, v_slopes, v_weights, cx, bw, x_min, x_max
            )

        if h_slope_top is None and v_slope_left is not None and v_slope_right is not None:
            rigid = -(v_slope_left + v_slope_right) / 2.0
            h_slope_top = h_slope_bot = rigid
        if v_slope_left is None and h_slope_top is not None and h_slope_bot is not None:
            rigid = -(h_slope_top + h_slope_bot) / 2.0
            v_slope_left = v_slope_right = rigid

        if (
            h_slope_top is None
            or h_slope_bot is None
            or v_slope_left is None
            or v_slope_right is None
        ):
            return None

        def _intersect(y0: float, mh: float, x0: float, mv: float) -> Optional[list[float]]:
            det = 1.0 - mh * mv
            if abs(det) < 1e-6:
                return None
            b1 = y0 - mh * cx
            b2 = x0 - mv * cy
            return [(b2 + mv * b1) / det, (b1 + mh * b2) / det]

        tl = _intersect(y_min, h_slope_top, x_min, v_slope_left)
        tr = _intersect(y_min, h_slope_top, x_max, v_slope_right)
        br = _intersect(y_max, h_slope_bot, x_max, v_slope_right)
        bl = _intersect(y_max, h_slope_bot, x_min, v_slope_left)
        if any(pt is None for pt in (tl, tr, br, bl)):
            return None

        src_quad = np.array([tl, tr, br, bl], dtype=np.float32)
        dst_rect = np.array(
            [[x_min, y_min], [x_max, y_min], [x_max, y_max], [x_min, y_max]],
            dtype=np.float32,
        )

        ang_h_top = float(np.degrees(np.arctan(h_slope_top)))
        ang_h_bot = float(np.degrees(np.arctan(h_slope_bot)))
        ang_v_left = float(np.degrees(np.arctan(v_slope_left)))
        ang_v_right = float(np.degrees(np.arctan(v_slope_right)))

        signed_angle_deg = (
            h_med_deg
            if h_med_deg is not None
            else (-(v_med_deg or 0.0))
        )
        max_distortion_deg = max(
            abs(ang_h_top),
            abs(ang_h_bot),
            abs(ang_v_left),
            abs(ang_v_right),
            abs(ang_h_top - ang_h_bot) / 2.0,
            abs(ang_v_left - ang_v_right) / 2.0,
        )
        return src_quad, dst_rect, float(signed_angle_deg), float(max_distortion_deg)

    @staticmethod
    def _validate_perspective_quad(
        src_quad: np.ndarray,
        dst_rect: np.ndarray,
        w: int,
        h: int,
    ) -> bool:
        """Valida sanidade geométrica do quadrilátero antes de `getPerspectiveTransform` (INV-03)."""
        if src_quad.shape != (4, 2) or dst_rect.shape != (4, 2):
            return False
        if not (np.all(np.isfinite(src_quad)) and np.all(np.isfinite(dst_rect))):
            return False

        # Limites razoáveis de coordenadas em relação ao canvas
        xs = src_quad[:, 0]
        ys = src_quad[:, 1]
        if float(np.min(xs)) < -0.25 * w or float(np.max(xs)) > 1.25 * w:
            return False
        if float(np.min(ys)) < -0.25 * h or float(np.max(ys)) > 1.25 * h:
            return False

        # Convexidade do quadrilátero
        if not cv2.isContourConvex(src_quad.astype(np.float32)):
            return False

        tl, tr, br, bl = src_quad.astype(np.float64)
        top_len = float(np.linalg.norm(tr - tl))
        bot_len = float(np.linalg.norm(br - bl))
        left_len = float(np.linalg.norm(bl - tl))
        right_len = float(np.linalg.norm(br - tr))
        if min(top_len, bot_len, left_len, right_len) < 20.0:
            return False

        width_ratio = top_len / bot_len
        height_ratio = left_len / right_len
        if not (0.65 <= width_ratio <= 1.55 and 0.65 <= height_ratio <= 1.55):
            return False

        # Ângulos internos próximos de 90° (faixa segura [70°, 110°])
        pts = [tl, tr, br, bl]
        for idx in range(4):
            prev_pt = pts[(idx - 1) % 4]
            curr_pt = pts[idx]
            next_pt = pts[(idx + 1) % 4]
            v1 = prev_pt - curr_pt
            v2 = next_pt - curr_pt
            denom = float(np.linalg.norm(v1) * np.linalg.norm(v2))
            if denom < 1e-6:
                return False
            cos_theta = float(np.clip(np.dot(v1, v2) / denom, -1.0, 1.0))
            corner_deg = float(np.degrees(np.arccos(cos_theta)))
            if not (70.0 <= corner_deg <= 110.0):
                return False

        return True

    def measure_grid_skew(
        self, img: np.ndarray
    ) -> Tuple[Optional[float], Optional[float]]:
        """
        Mede o ângulo mediano (graus) das linhas horizontais e verticais da grade
        usando exclusivamente a máscara auxiliar, sem alterar `img`.
        """
        h, w = img.shape[:2]
        h_mask, v_mask, vm_raw = self._extract_grid_masks(img)
        scan_max_deg = min(35.0, self.deskew_max_angle_deg + 10.0)
        h_segs, v_segs = self._measure_grid_segments(h_mask, vm_raw, w, h, scan_max_deg)
        del h_mask, v_mask, vm_raw

        h_deg = (
            float(np.median([s[4] for s in h_segs])) if h_segs else None
        )
        v_deg = (
            float(np.median([s[4] for s in v_segs])) if v_segs else None
        )
        return h_deg, v_deg

    def deskew_image(
        self,
        img: np.ndarray,
        alerts_out: Optional[List[Alert]] = None,
    ) -> Tuple[np.ndarray, float, bool]:
        """
        Retifica inclinação e distorção de perspectiva pelos 4 cantos da grade usando
        `cv2.getPerspectiveTransform` + `cv2.warpPerspective`, preservando o canvas inteiro
        (múltiplas tabelas e zonas periféricas) e sem aplicar dilatação sobre traços (INV-03).
        """
        if not self.deskew_enabled:
            return img, 0.0, False

        h, w = img.shape[:2]
        h_mask, v_mask, vm_raw = self._extract_grid_masks(img)
        scan_max_deg = min(35.0, self.deskew_max_angle_deg + 10.0)
        h_segs, v_segs = self._measure_grid_segments(h_mask, vm_raw, w, h, scan_max_deg)
        del h_mask, v_mask, vm_raw

        if len(h_segs) < 2 and len(v_segs) < 2:
            return img, 0.0, False

        h_before = float(np.median([s[4] for s in h_segs])) if h_segs else None
        v_before = float(np.median([s[4] for s in v_segs])) if v_segs else None

        fitted = self._fit_perspective_quad(h_segs, v_segs)
        if fitted is None:
            return img, 0.0, False

        src_quad, dst_rect, signed_angle_deg, max_distortion_deg = fitted

        if max_distortion_deg < self.deskew_min_angle_deg:
            return img, 0.0, False

        if max_distortion_deg > self.deskew_max_angle_deg or not self._validate_perspective_quad(
            src_quad, dst_rect, w, h
        ):
            if alerts_out is not None:
                alerts_out.append(
                    Alert(
                        rule_id="deskew_skipped_unstable",
                        severity="warning",
                        source="vision",
                        message=(
                            f"Deskew/perspectiva ignorado por instabilidade geométrica "
                            f"(distorção estimada={max_distortion_deg:.2f}°, "
                            f"limite={self.deskew_max_angle_deg:.2f}°)."
                        ),
                    )
                )
            return img, 0.0, False

        homography = cv2.getPerspectiveTransform(src_quad, dst_rect)
        warped = cv2.warpPerspective(
            img,
            homography,
            (w, h),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_REPLICATE,
        )

        # Refinamento opcional composto em um único warp sobre `img` (evita dupla interpolação)
        # quando linhas antes truncadas pela abertura vertical revelam residual >= deskew_min_angle_deg
        h_mask2, v_mask2, vm_raw2 = self._extract_grid_masks(warped)
        h_segs2, v_segs2 = self._measure_grid_segments(h_mask2, vm_raw2, w, h, scan_max_deg)
        del h_mask2, v_mask2, vm_raw2
        h_after = float(np.median([s[4] for s in h_segs2])) if h_segs2 else None
        v_after = float(np.median([s[4] for s in v_segs2])) if v_segs2 else None
        after_errs = [abs(v) for v in (h_after, v_after) if v is not None]

        if after_errs and max(after_errs) >= self.deskew_min_angle_deg:
            fitted2 = self._fit_perspective_quad(h_segs2, v_segs2)
            if fitted2 is not None:
                src2, dst2, _, dist2 = fitted2
                if (
                    self.deskew_min_angle_deg <= dist2 <= self.deskew_max_angle_deg
                    and self._validate_perspective_quad(src2, dst2, w, h)
                ):
                    h_refine = cv2.getPerspectiveTransform(src2, dst2)
                    h_composed = h_refine @ homography
                    candidate = cv2.warpPerspective(
                        img,
                        h_composed,
                        (w, h),
                        flags=cv2.INTER_CUBIC,
                        borderMode=cv2.BORDER_REPLICATE,
                    )
                    h_cand, v_cand = self.measure_grid_skew(candidate)
                    cand_errs = [abs(v) for v in (h_cand, v_cand) if v is not None]
                    if cand_errs and max(cand_errs) < max(after_errs):
                        del warped
                        warped = candidate
                        h_after, v_after = h_cand, v_cand
                        after_errs = cand_errs
                    else:
                        del candidate

        # Guarda pós-warp (INV-03): confirma que a retificação reduziu a inclinação residual
        before_errs = [abs(v) for v in (h_before, v_before) if v is not None]
        if not after_errs or (
            before_errs and max(after_errs) >= max(max(before_errs), 0.5)
        ):
            del warped
            if alerts_out is not None:
                alerts_out.append(
                    Alert(
                        rule_id="deskew_skipped_unstable",
                        severity="warning",
                        source="vision",
                        message=(
                            "Deskew/perspectiva descartado pela guarda pós-warp por não "
                            "reduzir a inclinação residual da grade."
                        ),
                    )
                )
            return img, 0.0, False

        return warped, round(signed_angle_deg, 3), True

    def _detect_table_structures(
        self, img: np.ndarray
    ) -> List[Tuple[List[int], List[int], BBox]]:
        """
        Detecta todas as grades tabulares acima de `multi_table_min_area_ratio`,
        ordenadas por coordenada Y crescente e com `x_lines` independentes por tabela (T2.1).
        Opera apenas na máscara binária auxiliar sem dilatar traços da imagem original.
        """
        h, w = img.shape[:2]
        total_area = float(max(1, h * w))
        h_lines_mask, v_lines_mask, vm_raw = self._extract_grid_masks(img)

        grid_mask = cv2.add(h_lines_mask, v_lines_mask)
        contours, _ = cv2.findContours(grid_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            del vm_raw, h_lines_mask, v_lines_mask, grid_mask
            raise RuntimeError("Nenhuma estrutura de grade tabular detectada na imagem.")

        # Seleciona contornos candidatos com razão de área do bbox >= multi_table_min_area_ratio
        candidate_rects: list[tuple[int, int, int, int, float]] = []
        for cnt in contours:
            tx, ty, tw, th = cv2.boundingRect(cnt)
            bbox_ratio = (tw * th) / total_area
            if bbox_ratio >= self.multi_table_min_area_ratio:
                candidate_rects.append((tx, ty, tw, th, bbox_ratio))

        if not candidate_rects:
            # Fallback para os maiores contornos se nenhum atingir o limiar configurado
            for cnt in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
                tx, ty, tw, th = cv2.boundingRect(cnt)
                candidate_rects.append((tx, ty, tw, th, (tw * th) / total_area))

        # Avalia se cada candidato forma grade 2D válida (>= 1 intervalo Y e >= 1 intervalo X)
        min_gap_y = max(10, h // 150)
        min_gap_x = max(15, w // 80)
        valid_candidates: list[tuple[int, int, int, int, float, list[int], list[int]]] = []

        for tx, ty, tw, th, bbox_ratio in candidate_rects:
            h_crop = h_lines_mask[ty : ty + th, tx : tx + tw]
            v_crop = vm_raw[ty : ty + th, tx : tx + tw]
            rel_y, rel_x = self._project_table_lines(h_crop, v_crop, min_gap_y, min_gap_x)

            y_lines = [ty + y for y in rel_y]
            x_lines = [tx + x for x in rel_x]

            y_intervals = self._build_valid_intervals(y_lines, self.min_cell_px)
            x_intervals = self._build_valid_intervals(x_lines, self.min_cell_px)
            if len(y_intervals) >= 1 and len(x_intervals) >= 1:
                valid_candidates.append((tx, ty, tw, th, bbox_ratio, y_lines, x_lines))

        # Filtra contornos aninhados/duplicados apenas entre grades 2D válidas (do maior para o menor)
        valid_candidates.sort(key=lambda r: r[4], reverse=True)
        filtered_candidates: list[tuple[int, int, int, int, list[int], list[int]]] = []
        for tx, ty, tw, th, _, y_lines, x_lines in valid_candidates:
            cand_bbox: BBox = (tx, ty, tx + tw, ty + th)
            if any(
                self._containment_ratio(cand_bbox, (ox, oy, ox + ow, oy + oh)) >= 0.80
                for ox, oy, ow, oh, _, _ in filtered_candidates
            ):
                continue
            filtered_candidates.append((tx, ty, tw, th, y_lines, x_lines))

        # Ordena por coordenada Y crescente (desempate por X crescente)
        filtered_candidates.sort(key=lambda r: (r[1], r[0]))

        # Mescla estruturas de grade verticalmente contíguas quando pertencem
        # a uma mesma tabela contínua fragmentada na máscara (ex.: sub-tabelas fundidas
        # cuja linha vertical de fronteira sofreu falha de contraste, mas com mesma faixa X
        # e distância vertical < 1.5x altura média de linha).
        merged_candidates: list[tuple[int, int, int, int, list[int], list[int]]] = []
        for cand in filtered_candidates:
            if not merged_candidates:
                merged_candidates.append(cand)
                continue
            px, py, pw, ph, py_lines, px_lines = merged_candidates[-1]
            cx, cy, cw, ch, cy_lines, cx_lines = cand
            prev_bottom = py + ph
            v_gap = cy - prev_bottom
            # Sobreposição horizontal entre os dois bounding boxes
            inter_x = max(0, min(px + pw, cx + cw) - max(px, cx))
            x_overlap = inter_x / float(max(1, min(pw, cw)))
            # Altura típica de linha para distinguir grade fundida (gap ~ 1 linha)
            # de sub-tabelas separadas por espaço em branco + cabeçalho externo (gap > 40 px)
            prev_intervals = self._build_valid_intervals(py_lines, self.min_cell_px)
            avg_row_h = (
                float(np.median([y2 - y1 for y1, y2 in prev_intervals]))
                if prev_intervals
                else 25.0
            )
            if x_overlap >= 0.85 and v_gap <= max(38.0, avg_row_h * 1.8):
                nx1 = min(px, cx)
                ny1 = min(py, cy)
                nx2 = max(px + pw, cx + cw)
                ny2 = max(py + ph, cy + ch)
                ntw, nth = nx2 - nx1, ny2 - ny1
                h_crop = h_lines_mask[ny1:ny2, nx1:nx2]
                v_crop = vm_raw[ny1:ny2, nx1:nx2]
                rel_y, rel_x = self._project_table_lines(h_crop, v_crop, min_gap_y, min_gap_x)
                ny_lines = [ny1 + y for y in rel_y]
                nx_lines = [nx1 + x for x in rel_x]
                merged_candidates[-1] = (nx1, ny1, ntw, nth, ny_lines, nx_lines)
            else:
                merged_candidates.append(cand)

        detected_structures: List[Tuple[List[int], List[int], BBox]] = [
            (y_lines, x_lines, (tx, ty, tx + tw, ty + th))
            for tx, ty, tw, th, y_lines, x_lines in merged_candidates
        ]

        del vm_raw, h_lines_mask, v_lines_mask, grid_mask

        if not detected_structures:
            raise RuntimeError("Nenhuma estrutura de grade tabular válida (linhas x colunas) detectada.")

        return detected_structures

    def detect_tables(
        self, img: np.ndarray, *, encode_b64: bool = True
    ) -> List[DetectedTable]:
        """
        Detecta e extrai todas as tabelas da imagem ordenadas por Y crescente (`table_index=1..N`).
        """
        structures = self._detect_table_structures(img)
        tables: List[DetectedTable] = []
        for idx, (y_lines, x_lines, table_bbox) in enumerate(structures, start=1):
            rows = self.extract_grid_rows(img, y_lines, x_lines, encode_b64=encode_b64)
            tables.append(
                DetectedTable(
                    table_index=idx,
                    bbox=table_bbox,
                    y_lines=y_lines,
                    x_lines=x_lines,
                    rows=rows,
                )
            )
        return tables

    def detect_grid_coordinates(
        self, img: np.ndarray
    ) -> Tuple[List[int], List[int], Tuple[int, int, int, int]]:
        """
        Detecta as linhas horizontais (Y) e verticais (X) da primeira grade tabular.
        Mantido por compatibilidade retroativa; para múltiplas tabelas, use `detect_tables()`.
        """
        structures = self._detect_table_structures(img)
        return structures[0]

    def compute_vertical_projection_histogram(self, cell_roi: np.ndarray) -> np.ndarray:
        """
        Calcula o Histograma de Projeção Vertical normalizado no miolo da célula
        (Santana, 2025): P_i = (1 / H) * sum_{j=1}^{H} I_{i,j} para cada coluna i,
        após descontar `ink_inner_margin_ratio` e aplicar binarização de Otsu (T2.10).
        """
        ch, cw = cell_roi.shape[:2]
        min_dim = min(12, self.min_cell_px)
        if ch < min_dim or cw < min_dim:
            return np.array([], dtype=np.float32)

        mx = int(cw * self.ink_inner_margin_ratio)
        my = int(ch * self.ink_inner_margin_ratio)
        inner = cell_roi[my : ch - my, mx : cw - mx]
        if inner.size == 0:
            return np.array([], dtype=np.float32)

        gray = cv2.cvtColor(inner, cv2.COLOR_BGR2GRAY)
        if np.std(gray) < self.ink_min_std_dev:
            return np.zeros(inner.shape[1], dtype=np.float32)

        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        return np.mean(binary > 0, axis=0, dtype=np.float32)

    def compute_ink_density(self, cell_roi: np.ndarray) -> float:
        """
        Calcula a proporção de tinta manuscrita no miolo da célula a partir da média
        do Histograma de Projeção Vertical P_i (Santana, 2025).
        """
        hist = self.compute_vertical_projection_histogram(cell_roi)
        if hist.size == 0:
            return 0.0
        return round(float(np.mean(hist)), 5)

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

    def select_best_margin_rotation(
        self,
        left_roi: np.ndarray,
        text_reader: Optional[Callable[[np.ndarray], Tuple[str, float]]] = None,
    ) -> Tuple[np.ndarray, Literal[0, 90, 180, 270], Optional[str], Optional[float]]:
        """
        Testa os ângulos de `margin_rotation_candidates` (ex.: [90, 270]) na margem
        vertical usando leitor local injetado e escolhe o candidato de maior confiança (T2.8 / INV-05).
        """
        primary_deg: Literal[0, 90, 180, 270] = self.margin_rotation_candidates[0]  # type: ignore[assignment]
        primary_flag = _CV2_ROTATE_FLAGS.get(primary_deg)
        primary_img = (
            cv2.rotate(left_roi, primary_flag) if primary_flag is not None else left_roi.copy()
        )
        if text_reader is None:
            return primary_img, primary_deg, None, None

        best_img: np.ndarray = primary_img
        best_deg: Literal[0, 90, 180, 270] = primary_deg
        best_text: str = ""
        best_conf: float = 0.0
        best_key: tuple[int, float] = (-1, -1.0)

        for idx, cand_deg in enumerate(self.margin_rotation_candidates):
            deg_lit: Literal[0, 90, 180, 270] = cand_deg  # type: ignore[assignment]
            if idx == 0:
                cand_img = primary_img
            else:
                rot_flag = _CV2_ROTATE_FLAGS.get(deg_lit)
                cand_img = (
                    cv2.rotate(left_roi, rot_flag) if rot_flag is not None else left_roi.copy()
                )
            raw_text, raw_score = text_reader(cand_img)
            text = str(raw_text or "").strip()
            score_f = float(raw_score) if raw_score is not None else 0.0
            if not np.isfinite(score_f):
                score_f = 0.0
            conf = float(np.clip(score_f, 0.0, 1.0))
            key = (1 if text else 0, conf)
            if key > best_key:
                best_key = key
                best_img = cand_img
                best_deg = deg_lit
                best_text = text
                best_conf = conf if text else 0.0

        return best_img, best_deg, best_text, round(best_conf, 6)

    def extract_peripheral_crops(
        self,
        img: np.ndarray,
        table_bbox: Tuple[int, int, int, int],
        block_y_range: Tuple[int, int],
        prev_block_bottom_y: int,
        *,
        peripheral_text_reader: Optional[Callable[[np.ndarray], Tuple[str, float]]] = None,
    ) -> List[PeripheralZoneCrop]:
        """
        Recorta zonas periféricas configuradas no Perfil JSON:
        - top_header: faixa logo acima da âncora do bloco
        - left_margin_vertical: margem esquerda externa escolhendo a rotação de maior confiança (T2.8)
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
            left_roi_horizontal, chosen_rot, ocr_text, ocr_conf = (
                self.select_best_margin_rotation(left_roi, peripheral_text_reader)
            )
            crops.append(
                PeripheralZoneCrop(
                    zone_name="left_margin_vertical",
                    bbox=(margin_x1, margin_y1, tx1, margin_y2),
                    rotated_degrees=chosen_rot,
                    image_b64=self.encode_image_b64(left_roi_horizontal),
                    ocr_text=ocr_text,
                    ocr_confidence=ocr_conf,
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

    def detect_ink_outside_grid(
        self,
        img: np.ndarray,
        tables: List[DetectedTable],
        peripheral_crops: Optional[List[PeripheralZoneCrop]] = None,
        *,
        title_crop: Optional[PeripheralZoneCrop] = None,
        alerts_out: Optional[List[Alert]] = None,
    ) -> float:
        """
        Mede tinta manuscrita relevante fora de todas as grades detectadas e fora das
        zonas periféricas (`title_crop`, `top_header`, `left_margin_vertical`), emitindo
        `Alert(rule_id="ink_outside_grid", source="vision")` quando >= `outside_grid_ink_threshold`
        (T2.2 / INV-03 / INV-10). Opera apenas em máscara auxiliar sem alterar `img`.
        """
        h, w = img.shape[:2]
        if h <= 0 or w <= 0:
            return 0.0

        valid_area = np.ones((h, w), dtype=bool)
        bx = int(w * 0.03)
        by = int(h * 0.03)
        if by > 0:
            valid_area[:by, :] = False
            valid_area[h - by :, :] = False
        if bx > 0:
            valid_area[:, :bx] = False
            valid_area[:, w - bx :] = False

        if title_crop is not None:
            tx1, ty1, tx2, ty2 = title_crop.bbox
            valid_area[max(0, ty1) : min(h, ty2), max(0, tx1) : min(w, tx2)] = False
        elif tables:
            valid_area[: max(0, min(h, tables[0].bbox[1])), :] = False

        pad = self.min_cell_px
        for table in tables:
            x1, y1, x2, y2 = table.bbox
            valid_area[
                max(0, y1 - pad) : min(h, y2 + pad),
                max(0, x1 - pad) : min(w, x2 + pad),
            ] = False
            # Exclui zonas periféricas padrão associadas à tabela
            margin_x1 = max(0, x1 - int(w * 0.14))
            valid_area[
                max(0, y1 - 15) : min(h, y2 + 15),
                margin_x1 : max(0, min(w, x1)),
            ] = False
            top_y1 = max(0, y1 - int(h * 0.08))
            valid_area[
                top_y1 : max(0, min(h, y1)),
                max(0, x1) : min(w, x2),
            ] = False

        for pc in peripheral_crops or []:
            px1, py1, px2, py2 = pc.bbox
            valid_area[max(0, py1) : min(h, py2), max(0, px1) : min(w, px2)] = False

        remaining_area = int(np.count_nonzero(valid_area))
        if remaining_area <= 0:
            del valid_area
            return 0.0

        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        ink_mask = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 18
        )
        open_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
        ink_mask = cv2.morphologyEx(ink_mask, cv2.MORPH_OPEN, open_kernel, iterations=1)
        ink_mask[~valid_area] = 0

        ink_pixels = int(np.count_nonzero(ink_mask))
        ink_ratio = ink_pixels / float(remaining_area)

        if ink_ratio >= self.outside_grid_ink_threshold:
            cluster_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
            clustered = cv2.dilate(ink_mask, cluster_kernel, iterations=1)
            num_labels, _, stats, _ = cv2.connectedComponentsWithStats(clustered, connectivity=8)
            min_cluster_area = max(36, self.min_cell_px * 3)
            relevant_clusters = sum(
                1
                for lbl in range(1, num_labels)
                if int(stats[lbl, cv2.CC_STAT_AREA]) >= min_cluster_area
            )
            del clustered
            if relevant_clusters > 0 and alerts_out is not None:
                alerts_out.append(
                    Alert(
                        rule_id="ink_outside_grid",
                        severity="warning",
                        source="vision",
                        message=(
                            f"Tinta relevante detectada fora das grades tabulares e zonas "
                            f"periféricas (densidade={ink_ratio:.4f} >= "
                            f"limiar={self.outside_grid_ink_threshold:.4f}, "
                            f"regiões={relevant_clusters})."
                        ),
                    )
                )

        del gray, ink_mask, valid_area
        return round(ink_ratio, 5)

    def segment_logical_blocks(
        self,
        img: np.ndarray,
        rows: List[GridRowCrops],
        table_bbox: Tuple[int, int, int, int],
        col0_text_reader: Callable[[GridCellCrop], str],
        alerts_out: Optional[List[Alert]] = None,
        *,
        table_index: int = 1,
        starting_block_index: int = 1,
        min_prev_block_bottom_y: int = 0,
        peripheral_text_reader: Optional[Callable[[np.ndarray], Tuple[str, float]]] = None,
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
        last_y_cursor = max(
            0,
            min_prev_block_bottom_y,
            table_bbox[1] - int(img.shape[0] * 0.08),
        )

        def _flush_block() -> None:
            nonlocal current_header_row, current_data_rows, last_y_cursor
            if current_header_row is not None and current_data_rows:
                by1 = current_header_row.y_range[0]
                by2 = current_data_rows[-1].y_range[1]
                p_crops = self.extract_peripheral_crops(
                    img,
                    table_bbox,
                    (by1, by2),
                    last_y_cursor,
                    peripheral_text_reader=peripheral_text_reader,
                )
                blocks.append(
                    LogicalBlockCrops(
                        block_index=starting_block_index + len(blocks),
                        table_index=table_index,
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
                                f"Tabela table_index={table_index}, linha row_idx={row.row_idx} "
                                "não possui célula com col_idx=0 e foi ignorada na segmentação."
                            ),
                        )
                    )
                continue

            col0_text = "" if col0_cell.is_empty else col0_text_reader(col0_cell).strip().upper()

            if anchor_header and is_anchor_match(
                col0_text, anchor_header, threshold=self.header_match_threshold
            ):
                _flush_block()
                current_header_row = row
            elif any(
                is_anchor_match(col0_text, f_anchor, threshold=self.header_match_threshold)
                for f_anchor in footer_anchors
            ):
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
                            f"Tabela table_index={table_index}: linhas com conteúdo manuscrito "
                            f"detectadas fora de blocos ancorados: row_idx={unanchored_row_indices}."
                        ),
                    )
                )
            if not blocks and not footer_rows and any(not cell.is_empty for r in rows for cell in r.cells):
                alerts_out.append(
                    Alert(
                        rule_id="no_logical_blocks_detected",
                        severity="warning",
                        source="vision",
                        message=(
                            f"Tabela table_index={table_index}: células preenchidas detectadas, "
                            "mas nenhum bloco lógico foi segmentado a partir da âncora configurada."
                        ),
                    )
                )

        title_crop = self._build_title_crop(img, table_bbox) if table_index == 1 else None
        return blocks, title_crop, footer_rows

    def map_columns(
        self,
        tables: List[DetectedTable],
        blocks: List[LogicalBlockCrops],
        cell_text_reader: Callable[[GridCellCrop], str],
        alerts_out: Optional[List[Alert]] = None,
    ) -> Dict[int, str]:
        """Lê linhas de cabeçalho com o leitor injetado e constrói `column_map` via Jaro-Winkler."""
        columns = self.profile.get("columns") or []
        if not columns:
            return {}

        tables_by_idx = {table.table_index: table for table in tables}
        read_cache: dict[tuple[int, int, int], str] = {}

        def _read_row_texts(table_index: int, row: GridRowCrops) -> dict[int, str]:
            texts: dict[int, str] = {}
            for cell in row.cells:
                if cell.is_empty:
                    continue
                cache_key = (table_index, row.row_idx, cell.col_idx)
                if cache_key not in read_cache:
                    read_cache[cache_key] = str(cell_text_reader(cell) or "").strip()
                if read_cache[cache_key]:
                    texts[cell.col_idx] = read_cache[cache_key]
            return texts

        header_rows_texts: list[dict[int, str]] = []
        seen_row_keys: set[tuple[int, int]] = set()
        block_header_keys = {(b.table_index, b.header_row_idx) for b in blocks}
        min_direct_matches = min(2, len(columns))

        if blocks:
            for block in blocks:
                table = tables_by_idx.get(block.table_index)
                if table is None:
                    continue
                rows_by_idx = {r.row_idx: r for r in table.rows}
                header_row = rows_by_idx.get(block.header_row_idx)
                if header_row is None:
                    continue

                key = (table.table_index, header_row.row_idx)
                if key not in seen_row_keys:
                    seen_row_keys.add(key)
                    row_texts = _read_row_texts(table.table_index, header_row)
                    if row_texts:
                        header_rows_texts.append(row_texts)

                    probe = build_column_map(
                        [row_texts] if row_texts else [],
                        columns,
                        threshold=self.header_match_threshold,
                    )
                    prev_idx = header_row.row_idx - 1
                    prev_key = (table.table_index, prev_idx)
                    if (
                        len(probe.column_map) < min_direct_matches
                        and prev_idx >= 0
                        and prev_key not in seen_row_keys
                        and prev_key not in block_header_keys
                        and prev_idx in rows_by_idx
                    ):
                        seen_row_keys.add(prev_key)
                        prev_texts = _read_row_texts(table.table_index, rows_by_idx[prev_idx])
                        if prev_texts:
                            header_rows_texts.append(prev_texts)
        else:
            for table in tables:
                first_non_empty = next(
                    (r for r in table.rows if any(not c.is_empty for c in r.cells)),
                    None,
                )
                if first_non_empty is not None:
                    row_texts = _read_row_texts(table.table_index, first_non_empty)
                    if row_texts:
                        header_rows_texts.append(row_texts)

        result = build_column_map(
            header_rows_texts,
            columns,
            threshold=self.header_match_threshold,
        )
        if alerts_out is not None:
            alerts_out.extend(result.alerts)
        return result.column_map

    def process(
        self,
        image_bytes: bytes,
        *,
        force_rotate_deg: int = 0,
        col0_text_reader: Optional[Callable[[GridCellCrop], str]] = None,
        cell_text_reader: Optional[Callable[[GridCellCrop], str]] = None,
        peripheral_text_reader: Optional[Callable[[np.ndarray], Tuple[str, float]]] = None,
        orientation_classifier: Optional[Callable[[np.ndarray], Tuple[int, float]]] = None,
        orientation_text_reader: Optional[Callable[[np.ndarray], List[Tuple[str, float]]]] = None,
        encode_crops_b64: bool = True,
    ) -> VisionResult:
        """Executa normalização, auto-orientação, deskew/perspectiva, detecção de múltiplas tabelas, recorte seguro, segmentação e `column_map`."""
        img, rotation_applied, scale_factor = self.normalize_image(
            image_bytes, force_rotate_deg=force_rotate_deg
        )
        alerts: list[Alert] = []
        if force_rotate_deg == 0 and (
            orientation_classifier is not None or orientation_text_reader is not None
        ):
            img, rotation_applied = self.detect_and_correct_orientation(
                img,
                orientation_classifier=orientation_classifier,
                orientation_text_reader=orientation_text_reader,
                alerts_out=alerts,
            )
        img, deskew_angle_deg, perspective_applied = self.deskew_image(img, alerts_out=alerts)
        h, w = img.shape[:2]
        jpeg_bytes = self.encode_jpeg_bytes(img)
        tables = self.detect_tables(img, encode_b64=encode_crops_b64)
        first_table_bbox = tables[0].bbox
        title_crop = self._build_title_crop(img, first_table_bbox)

        blocks: list[LogicalBlockCrops] = []
        footer_rows: list[GridRowCrops] = []
        column_map: dict[int, str] = {}

        active_reader = cell_text_reader or col0_text_reader
        if active_reader is not None:
            cell_cache: dict[tuple[int, int, BBox], str] = {}

            def _cached_reader(cell: GridCellCrop) -> str:
                key = (cell.row_idx, cell.col_idx, cell.bbox)
                if key not in cell_cache:
                    cell_cache[key] = str(active_reader(cell) or "")
                return cell_cache[key]

            prev_table_bottom_y = 0
            for table in tables:
                table_blocks, _, table_footers = self.segment_logical_blocks(
                    img,
                    table.rows,
                    table.bbox,
                    _cached_reader,
                    alerts_out=alerts,
                    table_index=table.table_index,
                    starting_block_index=len(blocks) + 1,
                    min_prev_block_bottom_y=prev_table_bottom_y,
                    peripheral_text_reader=peripheral_text_reader,
                )
                for block in table_blocks:
                    if block.bbox is None:
                        block.bbox = (
                            table.bbox[0],
                            block.y_range[0],
                            table.bbox[2],
                            block.y_range[1],
                        )
                blocks.extend(table_blocks)
                footer_rows.extend(table_footers)
                prev_table_bottom_y = max(prev_table_bottom_y, table.bbox[3])

            column_map = self.map_columns(
                tables,
                blocks,
                _cached_reader,
                alerts_out=alerts,
            )

        all_peripheral_crops = [pc for block in blocks for pc in block.peripheral_crops]
        self.detect_ink_outside_grid(
            img,
            tables,
            all_peripheral_crops,
            title_crop=title_crop,
            alerts_out=alerts,
        )

        return VisionResult(
            image_width=w,
            image_height=h,
            rotation_applied=rotation_applied,
            scale_factor=scale_factor,
            deskew_angle_deg=deskew_angle_deg,
            perspective_applied=perspective_applied,
            normalized_image_jpeg=jpeg_bytes,
            tables=tables,
            blocks=blocks,
            title_crop=title_crop,
            footer_rows=footer_rows,
            column_map=column_map,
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
    