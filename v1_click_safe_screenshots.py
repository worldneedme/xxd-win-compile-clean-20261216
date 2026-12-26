from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import json
import re
import shutil
import subprocess

WINDOW_CAPTURE = __import__("os").environ.get("WONDERX_SCREENSHOT_IS_WINDOW") == "1"
DASHBOARD_ONLY = __import__("os").environ.get("WONDERX_SCREENSHOT_DASHBOARD_ONLY") == "1"

TESSERACT_PATH = (
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if __import__("os").name == "nt"
    else Path(shutil.which("tesseract") or "/usr/bin/tesseract")
)

ROOT = Path("evidence")
OUT = ROOT / "click-safe"
OUT.mkdir(parents=True, exist_ok=True)
FONT = ImageFont.load_default()


def load(name, root=ROOT):
    path = root / name
    if not path.exists():
        raise SystemExit(f"missing fresh screenshot: {name}")
    return Image.open(path).convert("RGB")


def app_crop(image):
    return image.crop((51, 37, 965, 679))


def redact_dashboard(image):
    draw = ImageDraw.Draw(image)
    draw.rectangle((350, 190, 760, 275), fill=(246, 243, 246))
    draw.text((385, 225), "NODE NAME REDACTED", fill=(70, 70, 78), font=FONT)
    return image if WINDOW_CAPTURE else app_crop(image)


def redact_proxies(image):
    draw = ImageDraw.Draw(image)
    for box in ((300, 150, 900, 214), (300, 228, 900, 291), (300, 305, 900, 368)):
        draw.rectangle(box, fill=(246, 243, 246))
        draw.text((360, box[1] + 22), "NODE LABELS REDACTED", fill=(70, 70, 78), font=FONT)
    return image if WINDOW_CAPTURE else app_crop(image)


def remove_raw_pngs():
    for pattern in ("idle-*.png", "connected-*.png", "l3-*.png", "failure-screenshot-*.png",
                    "rule-ui-raw/*.png"):
        for path in ROOT.glob(pattern):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
    raw_dir = ROOT / "rule-ui-raw"
    if raw_dir.exists() and not any(raw_dir.iterdir()):
        raw_dir.rmdir()


def main():
    try:
        required = (ROOT / "idle-1.png", ROOT / "connected-1.png", ROOT / "l3-proxies-1.png")
        dashboard_missing = [path.name for path in required if not path.exists()]
        if not dashboard_missing:
            idle = redact_dashboard(load("idle-1.png"))
            running = redact_dashboard(load("connected-1.png"))
            proxies = redact_proxies(load("l3-proxies-1.png"))
            idle.save(OUT / "WONDERX-V1-0.9.7-click-dashboard-open.png")
            running.save(OUT / "WONDERX-V1-0.9.7-click-dashboard-running.png")
            proxies.save(OUT / "WONDERX-V1-0.9.7-click-proxies-policy-safe.png")
            running.crop((240, 105, 900, 310)).save(
                OUT / "WONDERX-V1-0.9.7-click-proxy-204-flag-safe.png")

        rule_dir = ROOT / "rule-ui-raw"
        rule_expected = (
            "WONDERX-V1-0.9.7-rule-form-filled.png",
            "WONDERX-V1-0.9.7-rule-save-success.png",
            "WONDERX-V1-0.9.7-rule-blocked.png",
            "WONDERX-V1-0.9.7-rule-restored-204.png",
        )
        rule_missing = list(rule_expected)
        if rule_dir.exists():
            for path in sorted(rule_dir.glob("*.png")):
                # Rule screenshots are already 922x648 app-window crops from
                # the formal gate; do not apply the screen-coordinate crop a
                # second time. Failure screenshots are safe because they are
                # captured only after Extend has opened.
                Image.open(path).convert("RGB").save(OUT / path.name)
                if path.name in rule_missing:
                    rule_missing.remove(path.name)
        if DASHBOARD_ONLY:
            rule_missing = []

        images = sorted(OUT.glob("*.png"))
        rule_failure_images = sorted(path.name for path in images
                                    if path.name.startswith("WONDERX-V1-0.9.7-rule-failure-"))
        gate_status = None
        gates_path = ROOT / "gates.json"
        if gates_path.exists():
            try:
                gate_status = json.loads(gates_path.read_text(encoding="utf-8")).get("status")
            except Exception:
                gate_status = None
        diagnostic_failure_evidence = gate_status == "failed" and bool(rule_failure_images)
        tesseract = TESSERACT_PATH
        engine_valid = False
        try:
            engine_valid = tesseract.exists() and subprocess.run(
                [str(tesseract), "--version"], stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, check=True, timeout=15,
            ).returncode == 0
        except Exception:
            engine_valid = False
        if not engine_valid:
            scan = {
                "status": "failed",
                "ocr_engine": "missing",
                "ocr_engine_path": str(TESSERACT_PATH),
                "screenshot_count": len(images),
                "ocr_text_lengths": {path.name: 0 for path in images},
                "ocr_sensitive_matches": [],
                "source": "fresh windows-latest formal smoke run",
            }
            (OUT / "screenshot-privacy-scan.json").write_text(json.dumps(scan, indent=2), encoding="utf-8")
            raise SystemExit("tesseract engine missing")

        findings = []
        sensitive_categories = []
        empty_ocr = []
        ocr_lengths = {}
        sensitive_rules = (
            ("url", r"https?://"),
            ("bearer", r"bearer"),
            ("secret", r"secret"),
            ("token", r"token"),
            ("uuid", r"uuid"),
            ("credential", r"credential"),
            ("password", r"password"),
            ("subscription", r"subscription(?!\s*info)"),
            ("private_ip", r"\b(?:10|127|172|192|198|203|100)\.(?:\d{1,3}\.){2}\d{1,3}\b"),
        )
        for path in images:
            try:
                text = subprocess.check_output(
                    [str(tesseract), str(path), "stdout", "--psm", "11"],
                    stderr=subprocess.DEVNULL, text=True, timeout=30,
                )
            except Exception:
                text = ""
            ocr_lengths[path.name] = len(text)
            if not text.strip():
                empty_ocr.append(path.name)
            scan_text = re.sub(r"(?i)\b(?:www\.)?gstatic\.com\b", "", text)
            matched_categories = [name for name, pattern in sensitive_rules
                                  if re.search(pattern, scan_text, re.I)]
            if matched_categories:
                findings.append(path.name)
                sensitive_categories.extend({"image": path.name, "category": name}
                                            for name in matched_categories)
        scan = {
            "status": "passed" if not findings and not empty_ocr and (
                not rule_missing or diagnostic_failure_evidence) else "failed",
            "ocr_engine": "valid",
            "ocr_engine_path": str(TESSERACT_PATH),
            "screenshot_count": len(images),
            "ocr_text_lengths": ocr_lengths,
            "ocr_empty_images": empty_ocr,
            "ocr_sensitive_matches": findings,
            "ocr_sensitive_categories": sensitive_categories,
            "dashboard_status": "passed" if not dashboard_missing else "not-run",
            "dashboard_missing": dashboard_missing,
            "rule_ui_status": "not-run" if DASHBOARD_ONLY else ("passed" if not rule_missing else "incomplete"),
            "rule_ui_missing": rule_missing,
            "rule_failure_images": rule_failure_images,
            "gate_status": gate_status,
            "diagnostic_failure_evidence": diagnostic_failure_evidence,
            "node_label_policy": "dynamic node/group labels covered before upload",
            "source": "fresh windows-latest formal smoke run",
        }
        (OUT / "screenshot-privacy-scan.json").write_text(json.dumps(scan, indent=2), encoding="utf-8")
        if findings or empty_ocr or (rule_missing and not diagnostic_failure_evidence):
            raise SystemExit("privacy scan failed")
    finally:
        remove_raw_pngs()


if __name__ == "__main__":
    main()
