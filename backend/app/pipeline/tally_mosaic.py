from pathlib import Path

import cv2
import numpy as np

DEFAULT_TALLY_MOSAIC_PATH = (
    Path(__file__).resolve().parents[2] / "profiles" / "assets" / "tally_few_shot_v1.png"
)


def generate_tally_few_shot_mosaic(width: int = 720, height: int = 160) -> np.ndarray:
    """Gera de forma determinística o mosaico few-shot com as 6 notações de contagem (T3.5)."""
    if width < 360 or height < 100:
        raise ValueError("Dimensões mínimas do mosaico few-shot são 360x100.")

    canvas = np.full((height, width, 3), 255, dtype=np.uint8)
    panel_count = 6
    panel_w = width // panel_count
    ink_color = (20, 20, 20)
    border_color = (190, 190, 190)
    label_color = (30, 30, 30)
    stroke_thickness = 4

    y0 = max(18, int(height * 0.175))
    y1 = max(y0 + 36, int(height * 0.525))
    labels = ["= 1", "= 2", "= 3", "= 4", "= 5", "= 5"]

    for idx, label in enumerate(labels):
        px1 = idx * panel_w
        px2 = (idx + 1) * panel_w if idx < panel_count - 1 else width
        cx = (px1 + px2) // 2

        cv2.rectangle(canvas, (px1, 0), (px2 - 1, height - 1), border_color, 1)

        half_box = max(16, int(panel_w * 0.20))
        x0 = cx - half_box
        x1 = cx + half_box

        if idx == 0:
            # | = 1
            cv2.line(canvas, (cx, y0), (cx, y1), ink_color, stroke_thickness)
        elif idx == 1:
            # L = 2
            cv2.line(canvas, (x0, y0), (x0, y1), ink_color, stroke_thickness)
            cv2.line(canvas, (x0, y1), (x1, y1), ink_color, stroke_thickness)
        elif idx == 2:
            # ⊔ = 3
            cv2.line(canvas, (x0, y0), (x0, y1), ink_color, stroke_thickness)
            cv2.line(canvas, (x0, y1), (x1, y1), ink_color, stroke_thickness)
            cv2.line(canvas, (x1, y0), (x1, y1), ink_color, stroke_thickness)
        elif idx == 3:
            # □ = 4
            cv2.rectangle(canvas, (x0, y0), (x1, y1), ink_color, stroke_thickness)
        elif idx == 4:
            # ⧄ = 5
            cv2.rectangle(canvas, (x0, y0), (x1, y1), ink_color, stroke_thickness)
            cv2.line(canvas, (x0, y1), (x1, y0), ink_color, stroke_thickness)
        else:
            # □ | = 5 (variante Log #15 / M9)
            sx0 = cx - int(panel_w * 0.30)
            sx1 = cx + int(panel_w * 0.07)
            bar_x = cx + int(panel_w * 0.22)
            cv2.rectangle(canvas, (sx0, y0), (sx1, y1), ink_color, stroke_thickness)
            cv2.line(canvas, (bar_x, y0), (bar_x, y1), ink_color, stroke_thickness)

        (text_w, _), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.72, 2)
        text_x = cx - text_w // 2
        text_y = min(height - 14, int(height * 0.85))
        cv2.putText(
            canvas,
            label,
            (text_x, text_y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.72,
            label_color,
            2,
            cv2.LINE_AA,
        )

    return canvas


def save_tally_few_shot_mosaic(output_path: Path | None = None) -> Path:
    """Renderiza e salva o mosaico few-shot em PNG determinístico."""
    target = output_path or DEFAULT_TALLY_MOSAIC_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    mosaic = generate_tally_few_shot_mosaic()
    ok, encoded = cv2.imencode(".png", mosaic)
    if not ok:
        raise RuntimeError("Falha ao codificar mosaico few-shot em PNG.")
    target.write_bytes(encoded.tobytes())
    return target
