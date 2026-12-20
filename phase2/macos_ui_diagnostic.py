"""Redacted macOS GUI diagnostic. Never persists raw AX/OCR text or images."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

FIXED = {
    "dashboard", "proxies", "proxy", "settings", "search", "import", "imports",
    "subscription", "subscriptions", "profile", "profiles", "start", "stop",
    "system proxy", "enhance", "more", "add", "confirm", "cancel", "ok",
    "首页", "代理", "设置", "搜索", "导入", "订阅", "配置", "启动", "停止",
    "系统代理", "增强", "更多", "添加", "确认", "取消", "确定",
}
URL_RE = re.compile(r"(?i)https?://")


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def signatures(value):
    low = value.strip().lower()
    return sorted(s for s in FIXED if s in low)


def copy_attr(element, attribute):
    from ApplicationServices import AXUIElementCopyAttributeValue
    error, value = AXUIElementCopyAttributeValue(element, attribute, None)
    return value if error == 0 else None


def point_value(value, kind):
    if value is None:
        return None
    for method in (kind + "Value", "CG" + kind + "Value"):
        fn = getattr(value, method, None)
        if fn:
            try:
                point = fn()
                return [round(float(point.x), 2), round(float(point.y), 2)] if kind == "point" else [round(float(point.width), 2), round(float(point.height), 2)]
            except Exception:
                pass
    try:
        return [round(float(v), 2) for v in value]
    except Exception:
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    app_path = os.path.realpath(args.app)
    result = {"status": "diagnostic", "diagnostic": True, "rounds": [], "controls": [], "windows": [], "ocr_matches": []}
    image_path = None
    try:
        from AppKit import NSWorkspace
        from ApplicationServices import AXUIElementCreateApplication
        from Quartz import CGWindowListCopyWindowInfo, kCGWindowListOptionOnScreenOnly, kCGNullWindowID
        deadline = time.time() + 45
        app = None
        while time.time() < deadline:
            candidates = [a for a in NSWorkspace.sharedWorkspace().runningApplications()
                          if a.bundleURL() and os.path.realpath(a.bundleURL().path()) == app_path]
            if candidates:
                app = candidates[0]
                break
            time.sleep(1)
        if app is None:
            raise RuntimeError("application process not visible")
        pid = int(app.processIdentifier())
        result["pid_alive"] = True
        root = AXUIElementCreateApplication(pid)
        seen = set()
        truncated = 0

        def text_metadata(value):
            if not isinstance(value, str):
                return {}
            return {"length": len(value), "sha256": digest(value), "signatures": signatures(value)}

        def walk(element, depth=0):
            nonlocal truncated
            if depth > 18 or len(seen) > 1200:
                truncated += 1
                return
            try:
                identity = int(element)
            except Exception:
                identity = id(element)
            if identity in seen:
                return
            seen.add(identity)
            role = copy_attr(element, "AXRole")
            subrole = copy_attr(element, "AXSubrole")
            title = copy_attr(element, "AXTitle")
            value = copy_attr(element, "AXValue")
            description = copy_attr(element, "AXDescription")
            position = point_value(copy_attr(element, "AXPosition"), "point")
            size = point_value(copy_attr(element, "AXSize"), "size")
            bounds = None
            if position and size and len(position) == 2 and len(size) == 2:
                bounds = [position[0], position[1], position[0] + size[0], position[1] + size[1]]
            if len(result["controls"]) < 600:
                row = {"depth": depth, "role": str(role or "unknown"), "bounds": bounds}
                if subrole:
                    row["subrole"] = str(subrole)
                for key, item in (("title", title), ("value", value), ("description", description)):
                    metadata = text_metadata(item)
                    if metadata:
                        row[key] = metadata
                result["controls"].append(row)
            else:
                truncated += 1
            children = copy_attr(element, "AXChildren") or []
            try:
                iterator = list(children)
            except Exception:
                iterator = []
            for child in iterator:
                walk(child, depth + 1)

        walk(root)
        result["ax_control_count"] = len(seen)
        result["ax_truncated_count"] = truncated
        windows = CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID) or []
        for window in windows:
            if int(window.get("kCGWindowOwnerPID", -1)) != pid:
                continue
            rect = window.get("kCGWindowBounds", {})
            result["windows"].append({
                "layer": int(window.get("kCGWindowLayer", -1)),
                "bounds": [float(rect.get("X", 0)), float(rect.get("Y", 0)),
                           float(rect.get("X", 0)) + float(rect.get("Width", 0)),
                           float(rect.get("Y", 0)) + float(rect.get("Height", 0))],
                "window_id_hash": digest(str(window.get("kCGWindowNumber", ""))),
            })
        with tempfile.TemporaryDirectory(prefix="macos-gui-") as temp:
            image_path = Path(temp) / "capture.png"
            capture = subprocess.run(["screencapture", "-x", str(image_path)], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, check=False, timeout=30)
            result["screen_capture_returncode"] = int(capture.returncode)
            if capture.returncode == 0 and image_path.is_file():
                from PIL import Image
                with Image.open(image_path) as image:
                    rgb = image.convert("RGB")
                    result["screen"] = {"width": rgb.width, "height": rgb.height,
                                        "sha256": hashlib.sha256(image_path.read_bytes()).hexdigest()}
                    try:
                        import pytesseract
                        data = pytesseract.image_to_data(rgb, config="--psm 11", output_type=pytesseract.Output.DICT)
                        for index, raw in enumerate(data.get("text", [])):
                            word = raw.strip()
                            if not word or URL_RE.search(word):
                                continue
                            found = signatures(word)
                            if found and int(data.get("conf", ["-1"] * len(data["text"]))[index]) >= 0:
                                result["ocr_matches"].append({
                                    "signatures": found, "length": len(word), "sha256": digest(word),
                                    "bounds": [int(data["left"][index]), int(data["top"][index]),
                                               int(data["left"][index]) + int(data["width"][index]),
                                               int(data["top"][index]) + int(data["height"][index])],
                                })
                    except Exception as exc:
                        result["ocr_error"] = type(exc).__name__
        result["status"] = "passed"
    except Exception as exc:
        result["status"] = "failed"
        result["error_type"] = type(exc).__name__
        result["error"] = "macOS GUI diagnostic failed"
    finally:
        if image_path:
            image_path.unlink(missing_ok=True)
        (out / "gates.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
