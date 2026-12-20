"""GitHub-hosted tests for shared visual acceptance; never run on the VPS."""
import json
import os
from pathlib import Path
import tempfile

from PIL import Image, ImageDraw

from acceptance_common import validate_g4
from acceptance_visual import (match_template, normalized_power, power_bounds,
                               reference_flag, reference_power, similarity)


def synthetic_location_test():
    image = Image.new("RGB", (420, 340), (238, 238, 238))
    draw = ImageDraw.Draw(image)
    for x in range(0, 420, 30):
        draw.line((x, 0, x, 340), fill=(225, 225, 225), width=1)
    template = Image.new("RGB", (60, 60), (245, 245, 245))
    draw = ImageDraw.Draw(template)
    draw.ellipse((8, 8, 52, 52), fill=(0, 122, 255))
    draw.line((30, 18, 30, 36), fill=(255, 255, 255), width=4)
    scale = 1.3
    resized = template.resize((78, 78), Image.Resampling.LANCZOS)
    image.paste(resized, (220, 130))
    match = match_template(image, template, 0.5, 2.0, threshold=0.90, steps=12)
    assert abs(match["scale"] - scale) < 0.16, match
    assert abs(match["bounds"][0] - 220) <= 2, match
    assert abs(match["bounds"][1] - 130) <= 2, match


def passed_win_reference_test(root):
    root = Path(root)
    with tempfile.TemporaryDirectory() as temporary:
        out = Path(temporary)
        for round_number in (1, 2, 3, 4):
            dark = round_number >= 3
            flag = json.loads((root / f"flag-country-{round_number}.json").read_text(encoding="utf-8"))
            country = flag["expected_exit_country"]
            for running in (False, True):
                stem = "connected" if running else "idle"
                source = root / f"{stem}-{round_number}.png"
                target = out / source.name
                target.write_bytes(source.read_bytes())
                bounds = [842, 222, 898, 278]
                flag_bounds = flag["attempts"][0][0]["bounds"] if running else None
                try:
                    metrics = validate_g4(target, running, dark, bounds, flag_bounds)
                except RuntimeError as exc:
                    raise RuntimeError(
                        f"Win reference round={round_number}, running={running}, dark={dark}: {exc}"
                    ) from None
                assert metrics["theme_verified"]
                actual_power = Image.open(out / f"{stem}-{round_number}-power-control.png").convert("RGB")
                # Compare against the same accepted Win x64 source round.
                # Rounds 2/4 have different surrounding UI and node content,
                # so comparing their 160px neighbourhood to rounds 1/3 would
                # test unrelated background pixels rather than normalization.
                expected_power = reference_power(root, running, dark, round_number)
                power_similarity = similarity(actual_power, expected_power)
                assert power_similarity > 0.99, (round_number, running, "power", power_similarity)
                if running:
                    actual_flag = Image.open(out / f"{stem}-{round_number}-flag.png").convert("RGB")
                    expected_flag = reference_flag(root, country, dark, round_number)
                    flag_similarity = similarity(actual_flag, expected_flag)
                    assert flag_similarity > 0.99, (round_number, running, "flag", flag_similarity)
        # The locator must recover the known Win power neighbourhood at 1x.
        image = Image.open(root / "idle-1.png").convert("RGB")
        template = Image.open(root / "idle-1-power-control.png").convert("RGB")
        match = match_template(image, template, 0.8, 1.2, threshold=0.90, steps=8)
        bounds, center = power_bounds(match)
        assert abs(center[0] - 870) <= 2 and abs(center[1] - 250) <= 2, match
        assert similarity(normalized_power(image, center, match["scale"]),
                          reference_power(root, False, False)) > 0.95


def main():
    synthetic_location_test()
    reference = os.environ.get("WIN_X64_REFERENCE")
    if reference:
        passed_win_reference_test(reference)
    print(json.dumps({"status": "passed", "synthetic": 1,
                      "win_x64_reference": bool(reference)}))


if __name__ == "__main__":
    main()
