"""Hosted synthetic pixel tests for G4; no app, network, secrets, or real UI text."""
import ast
import json
import re
import tempfile
from pathlib import Path
from PIL import Image, ImageDraw

source_path = Path(__file__).with_name("gates_win_x64.py")
tree = ast.parse(source_path.read_text(encoding="utf-8"), filename="gates_win_x64.py")
function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "validate_g4")

class FixedOcr:
    @staticmethod
    def image_to_string(*args, **kwargs):
        return ""

with tempfile.TemporaryDirectory() as temporary:
    out = Path(temporary)
    namespace = {"Image": Image, "OUT": out, "Path": Path, "json": json, "re": re, "pytesseract": FixedOcr}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "gates_win_x64.py", "exec"), namespace)
    validate = namespace["validate_g4"]
    primary = (0, 122, 255)

    def synthetic(name, dark=False, running=False, disc=None, glyph=None, flag="circle", fill=primary):
        background = (35, 35, 35) if dark else (245, 245, 245)
        image = Image.new("RGB", (1024, 768), background)
        draw = ImageDraw.Draw(image)
        if running:
            left, top, right, bottom = 600, 150, 640, 190
            if flag == "rectangle":
                draw.rectangle((left, top, right - 1, bottom - 1), fill=(220, 40, 45))
            else:
                draw.ellipse((left, top, right - 1, bottom - 1), fill=(220, 40, 45))
                if flag == "white-center":
                    draw.ellipse((612, 162, 627, 177), fill=(255, 255, 255))
        # Official-sized synthetic cookie, optional centre disc, and the exact
        # 22-pixel vertical glyph segment used by the hosted 1024x768 gate.
        draw.ellipse((828, 208, 912, 292), fill=fill)
        if running and (disc is None or disc):
            draw.ellipse((841, 221, 899, 279), fill=background)
        ink = glyph or (fill if running else (255, 255, 255))
        draw.rectangle((870, 238, 871, 248), fill=ink)
        path = out / (name + ".png")
        image.save(path)
        return path, [600, 150, 640, 190]

    def passes(name, **kwargs):
        expected_dark = kwargs.pop("expected_dark")
        with_flag = kwargs.pop("with_flag", False)
        path, bounds = synthetic(name, **kwargs)
        try:
            validate(path, kwargs.get("running", False), expected_dark, bounds if with_flag else None)
        except Exception:
            raise AssertionError("synthetic positive case rejected: " + name) from None

    def rejects(name, **kwargs):
        expected_dark = kwargs.pop("expected_dark")
        with_flag = kwargs.pop("with_flag", True)
        path, bounds = synthetic(name, **kwargs)
        try:
            validate(path, kwargs.get("running", False), expected_dark, bounds if with_flag else None)
        except RuntimeError:
            return
        raise AssertionError("synthetic negative case accepted: " + name)

    passes("light-idle", expected_dark=False)
    passes("dark-idle", dark=True, expected_dark=True)
    passes("light-running", running=True, expected_dark=False, with_flag=True)
    passes("dark-running", dark=True, running=True, expected_dark=True, with_flag=True)
    passes("white-centred-flag", running=True, expected_dark=False, with_flag=True, flag="white-center")
    rejects("wrong-theme", expected_dark=True)
    rejects("old-running", running=True, expected_dark=False, disc=False, glyph=(255, 255, 255))
    rejects("white-glyph-on-disc", running=True, expected_dark=False, glyph=(255, 255, 255))
    rejects("rectangular-flag", running=True, expected_dark=False, flag="rectangle")
    rejects("wrong-primary", running=True, expected_dark=False, fill=(0, 100, 255))
    rejects("missing-flag-bounds", running=True, expected_dark=False, with_flag=False)
    print("G4 synthetic pixel gates: 11 hosted cases passed")
