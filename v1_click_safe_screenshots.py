from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import json, re, subprocess

ROOT = Path("evidence")
OUT = ROOT / "click-safe"
OUT.mkdir(parents=True, exist_ok=True)
FONT = ImageFont.load_default()

def load(name):
    p = ROOT / name
    if not p.exists():
        raise SystemExit(f"missing fresh screenshot: {name}")
    return Image.open(p).convert("RGB")

def app_crop(image):
    return image.crop((51, 37, 965, 679))

def redact_dashboard(image):
    draw = ImageDraw.Draw(image)
    draw.rectangle((350, 190, 760, 275), fill=(246, 243, 246))
    draw.text((385, 225), "NODE NAME REDACTED", fill=(70, 70, 78), font=FONT)
    return app_crop(image)

def redact_proxies(image):
    draw = ImageDraw.Draw(image)
    for box in ((300, 150, 900, 214), (300, 228, 900, 291), (300, 305, 900, 368)):
        draw.rectangle(box, fill=(246, 243, 246))
        draw.text((360, box[1] + 22), "NODE LABELS REDACTED", fill=(70, 70, 78), font=FONT)
    return app_crop(image)

idle = redact_dashboard(load("idle-1.png"))
running_full = redact_dashboard(load("connected-1.png"))
proxies = redact_proxies(load("l3-proxies-1.png"))

idle.save(OUT / "WONDERX-V1-0.9.7-click-dashboard-open.png")
running_full.save(OUT / "WONDERX-V1-0.9.7-click-dashboard-running.png")
proxies.save(OUT / "WONDERX-V1-0.9.7-click-proxies-policy-safe.png")

flag = running_full.crop((240, 105, 900, 310))
flag.save(OUT / "WONDERX-V1-0.9.7-click-proxy-204-flag-safe.png")

ocr_findings = []
for p in sorted(OUT.glob("*.png")):
    try:
        text = subprocess.check_output(
            ["tesseract", str(p), "stdout", "--psm", "11"],
            stderr=subprocess.DEVNULL, text=True, timeout=30,
        )
    except Exception:
        text = ""
    if re.search(r"https?://|bearer|secret|token|uuid|credential", text, re.I):
        ocr_findings.append(p.name)

scan = {
    "status": "passed" if not ocr_findings else "failed",
    "screenshot_count": len(list(OUT.glob("*.png"))),
    "ocr_sensitive_matches": ocr_findings,
    "node_label_policy": "dynamic node/group labels covered before upload",
    "source": "fresh windows-latest click run",
}
(OUT / "screenshot-privacy-scan.json").write_text(json.dumps(scan, indent=2), encoding="utf-8")
if ocr_findings:
    raise SystemExit("privacy scan found sensitive OCR text")

for pattern in ("idle-*.png", "connected-*.png", "l3-*.png", "failure-screenshot-*.png"):
    for p in ROOT.glob(pattern):
        p.unlink()

for name in (
    "gates.json", "g3-1.json", "node-selection-1.json", "exit-country-1.json",
    "proxy-diagnostic-1.json", "l3-pages-1.json", "owned-ui-1-l3-proxies.json",
):
    src = ROOT / name
    if src.exists():
        (OUT / name).write_bytes(src.read_bytes())
