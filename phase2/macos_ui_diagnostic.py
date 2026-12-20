"""Redacted macOS diagnostic; persists fixed labels and capture metadata only."""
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
    "system proxy", "enhance", "more", "add", "add profile", "confirm", "cancel", "ok",
    "retry", "running", "not running", "dashboard", "proxies", "profiles", "link", "url", "submit",
    "首页", "代理", "设置", "搜索", "导入", "订阅", "配置", "配置文件", "启动", "停止",
    "系统代理", "增强", "更多", "添加", "添加配置", "确认", "取消", "确定", "重试",
    "运行中", "未运行", "仪表盘",
}
URL_RE = re.compile(r"(?i)(?:https?|ss|ssr|vmess|vless|trojan|hysteria2?|hy2|tuic)://")
RAW_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\|/(?:root|home|Users|tmp|var|private)/)")


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def signatures(value):
    low = value.strip().lower()
    return sorted(s for s in FIXED if s in low)


def metadata(value):
    if not isinstance(value, str) or not value:
        return {}
    if URL_RE.search(value) or RAW_PATH_RE.search(value):
        raise RuntimeError("URL-like or path-like AX value withheld")
    row = {"length": len(value), "sha256": digest(value), "signatures": signatures(value)}
    if value.strip().lower() in FIXED:
        row["label"] = value.strip()
    return row


def copy_attr_status(element, attribute):
    from ApplicationServices import AXUIElementCopyAttributeValue
    error, value = AXUIElementCopyAttributeValue(element, attribute, None)
    return int(error), value if error == 0 else None


def copy_attr(element, attribute):
    return copy_attr_status(element, attribute)[1]


def set_attr(element, attribute, value):
    from ApplicationServices import AXUIElementSetAttributeValue
    return int(AXUIElementSetAttributeValue(element, attribute, value))


def point_value(value, kind):
    if value is None:
        return None
    core_graphics_kind = kind[:1].upper() + kind[1:]
    for method in (kind + "Value", "CG" + core_graphics_kind + "Value"):
        fn = getattr(value, method, None)
        if fn:
            try:
                point = fn()
                if kind == "point":
                    coordinates = (point.x, point.y) if hasattr(point, "x") else (point[0], point[1])
                else:
                    coordinates = ((point.width, point.height) if hasattr(point, "width")
                                   else (point[0], point[1]))
                return [round(float(item), 2) for item in coordinates]
            except (AttributeError, IndexError, TypeError, ValueError):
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
    result = {"status": "diagnostic", "diagnostic": True, "fresh_launch": True,
              "profile_import_attempted": False, "raw_screenshot_persisted": False,
              "rounds": [], "controls": [], "windows": [], "ocr_matches": []}
    voiceover = subprocess.run(["defaults", "read", "com.apple.universalaccess", "VoiceOverEnabled"],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               check=False, timeout=10)
    voiceover_value = voiceover.stdout.decode("ascii", "replace").strip()
    result["voiceover_enabled"] = voiceover_value == "1"
    result["voiceover_readback_class"] = voiceover_value if voiceover_value in ("0", "1") else "unavailable"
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
        # Flutter can expose semantics to a manually enabled accessibility
        # client even when VoiceOver is unavailable on a hosted runner.
        # Persist only numeric API status, never attribute values or app text.
        result["manual_accessibility_error_code"] = set_attr(root, "AXManualAccessibility", True)
        result["enhanced_user_interface_error_code"] = set_attr(root, "AXEnhancedUserInterface", True)
        time.sleep(3)
        seen = set()
        truncated = 0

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
            position_error, position_value = copy_attr_status(element, "AXPosition")
            size_error, size_value = copy_attr_status(element, "AXSize")
            position = point_value(position_value, "point")
            size = point_value(size_value, "size")
            bounds = None
            if position and size and len(position) == 2 and len(size) == 2:
                bounds = [position[0], position[1], position[0] + size[0], position[1] + size[1]]
            if len(result["controls"]) < 600:
                row = {"depth": depth, "role": str(role or "unknown"), "bounds": bounds,
                       "bounds_class": "available" if bounds else "unavailable"}
                if bounds is None:
                    row["position_error_code"] = position_error
                    row["size_error_code"] = size_error
                if subrole:
                    row["subrole"] = str(subrole)
                for key, item in (("title", title), ("value", value), ("description", description)):
                    item_metadata = metadata(item)
                    if item_metadata:
                        row[key] = item_metadata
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
        capture_window_id = None
        capture_area = -1.0
        for window in windows:
            if int(window.get("kCGWindowOwnerPID", -1)) != pid:
                continue
            rect = window.get("kCGWindowBounds", {})
            area = float(rect.get("Width", 0)) * float(rect.get("Height", 0))
            if int(window.get("kCGWindowLayer", -1)) == 0 and area > capture_area:
                capture_window_id = int(window.get("kCGWindowNumber", 0))
                capture_area = area
            result["windows"].append({
                "layer": int(window.get("kCGWindowLayer", -1)),
                "bounds": [float(rect.get("X", 0)), float(rect.get("Y", 0)),
                           float(rect.get("X", 0)) + float(rect.get("Width", 0)),
                           float(rect.get("Y", 0)) + float(rect.get("Height", 0))],
                "window_id_hash": digest(str(window.get("kCGWindowNumber", ""))),
            })
        if not capture_window_id:
            raise RuntimeError("application window not visible")
        with tempfile.TemporaryDirectory(prefix="macos-gui-") as temp:
            image_path = Path(temp) / "capture.png"
            capture = subprocess.run(["screencapture", "-x", "-l", str(capture_window_id), str(image_path)],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=30)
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
                            if not word:
                                continue
                            if URL_RE.search(word) or RAW_PATH_RE.search(word):
                                raise RuntimeError("URL-like or path-like OCR value withheld")
                            found = signatures(word)
                            if found and int(data.get("conf", ["-1"] * len(data["text"]))[index]) >= 0:
                                match = {"signatures": found, "length": len(word), "sha256": digest(word),
                                         "bounds": [int(data["left"][index]), int(data["top"][index]),
                                                    int(data["left"][index]) + int(data["width"][index]),
                                                    int(data["top"][index]) + int(data["height"][index])]}
                                if word.lower() in FIXED:
                                    match["label"] = word
                                result["ocr_matches"].append(match)
                    except RuntimeError:
                        raise
                    except Exception as exc:
                        result["ocr_error"] = type(exc).__name__
        result["status"] = "passed"
    except Exception as exc:
        result["status"] = "failed"
        result["error_type"] = type(exc).__name__
        if isinstance(exc, ModuleNotFoundError) and exc.name:
            # Only the fixed Python module identifier is retained; never log
            # exception text, which can contain local paths or UI values.
            result["error_module"] = exc.name
        result["error"] = "macOS GUI diagnostic failed"
    finally:
        if image_path:
            image_path.unlink(missing_ok=True)
        (out / "gates.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
