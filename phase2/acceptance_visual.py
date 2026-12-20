"""Hosted multi-scale visual location and Win-x64 comparison helpers.

No raw UI text, node names, subscription data, or local paths are returned in
metadata. Callers must still run the evidence redaction verifier.
"""
import math
from pathlib import Path


class TemplateMatchError(RuntimeError):
    def __init__(self, message, score=0.0, margin=0.0):
        super().__init__(message)
        self.score = float(score)
        self.margin = float(margin)


def _cv_images(image, template):
    import cv2
    import numpy as np
    source = np.asarray(image.convert("RGB"), dtype=np.uint8)
    needle = np.asarray(template.convert("RGB"), dtype=np.uint8)
    return cv2, source, cv2.cvtColor(needle, cv2.COLOR_RGB2BGR), cv2.cvtColor(source, cv2.COLOR_RGB2BGR)


def match_template(image, template, min_scale=0.5, max_scale=2.0,
                   threshold=0.72, margin_required=0.025, steps=20):
    """Return a unique high-confidence match or fail with numeric diagnostics."""
    cv2, source, needle, source_bgr = _cv_images(image, template)
    if min(source.shape[:2]) <= 0 or min(needle.shape[:2]) <= 0:
        raise TemplateMatchError("empty visual template")
    scales = sorted(set([1.0] + [min_scale + (max_scale - min_scale) * i / steps
                                for i in range(steps + 1)]))
    candidates = []
    for scale in scales:
        width = max(4, int(round(needle.shape[1] * scale)))
        height = max(4, int(round(needle.shape[0] * scale)))
        if width > source_bgr.shape[1] or height > source_bgr.shape[0]:
            continue
        resized = cv2.resize(needle, (width, height), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
        result = cv2.matchTemplate(source_bgr, resized, cv2.TM_CCOEFF_NORMED)
        _, score, _, location = cv2.minMaxLoc(result)
        if not math.isfinite(score):
            continue
        x, y = location
        candidates.append({"score": float(score), "scale": float(scale),
                           "bounds": [x, y, x + width, y + height]})
    if not candidates:
        raise TemplateMatchError("visual template does not fit", 0.0, 0.0)
    candidates.sort(key=lambda row: row["score"], reverse=True)
    best = candidates[0]
    bx = (best["bounds"][0] + best["bounds"][2]) / 2
    by = (best["bounds"][1] + best["bounds"][3]) / 2
    exclusion = max(best["bounds"][2] - best["bounds"][0],
                    best["bounds"][3] - best["bounds"][1]) * 0.45
    second = 0.0
    for row in candidates[1:]:
        cx = (row["bounds"][0] + row["bounds"][2]) / 2
        cy = (row["bounds"][1] + row["bounds"][3]) / 2
        if math.hypot(cx - bx, cy - by) > exclusion:
            second = row["score"]
            break
    margin = best["score"] - second
    if best["score"] < threshold or margin < margin_required:
        raise TemplateMatchError("visual template match is not unique and confident",
                                 best["score"], margin)
    return best


def normalized_power(image, center, scale=1.0):
    """Match Win x64: crop 160px around a 56px logical control, then resize."""
    from PIL import Image
    cx, cy = center
    side = 160.0 * scale
    box = (int(round(cx - side / 2)), int(round(cy - side / 2)),
           int(round(cx + side / 2)), int(round(cy + side / 2)))
    if box[0] < 0 or box[1] < 0 or box[2] > image.width or box[3] > image.height:
        raise RuntimeError("power normalization crop is outside the screenshot")
    return image.crop(box).resize((160, 160), Image.Resampling.LANCZOS)


def power_bounds(match):
    left, top, right, bottom = match["bounds"]
    cx, cy = (left + right) / 2, (top + bottom) / 2
    side = 56.0 * match["scale"]
    return [cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2], (cx, cy)


def similarity(first, second):
    """Return RGB SSIM after normalizing both images to the same dimensions."""
    import numpy as np
    from skimage.metrics import structural_similarity
    if first.size != second.size:
        second = second.resize(first.size, 1)
    a = np.asarray(first.convert("RGB"), dtype=np.uint8)
    b = np.asarray(second.convert("RGB"), dtype=np.uint8)
    return float(structural_similarity(a, b, channel_axis=2, data_range=255))


def reference_power(reference_dir, running, dark, round_number=None):
    from PIL import Image
    # Platform comparisons use the canonical light/dark round by default.
    # The self-test must compare each generated crop with the same source
    # round; different rounds legitimately contain different surrounding UI.
    if round_number is None:
        round_number = (3 if dark else 1)
    stem = "connected" if running else "idle"
    full = Image.open(Path(reference_dir) / f"{stem}-{round_number}.png").convert("RGB")
    return normalized_power(full, (870, 250), 1.0)


def reference_flag(reference_dir, country, dark, round_number=None):
    import json
    from PIL import Image
    root = Path(reference_dir)
    choices = (round_number,) if round_number is not None else ((3, 4) if dark else (1, 2))
    for round_number in choices:
        metadata = json.loads((root / f"flag-country-{round_number}.json").read_text(encoding="utf-8"))
        if metadata.get("expected_exit_country") == country:
            return Image.open(root / f"connected-{round_number}-flag.png").convert("RGB").resize((64, 64), 1)
    raise RuntimeError("no passed Win x64 flag reference for actual exit country")
