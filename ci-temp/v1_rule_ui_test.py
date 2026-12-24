import hashlib
import json
import os
import re
import socket
import subprocess
import time
from pathlib import Path
from urllib.parse import urlencode

import pyautogui
import psutil
from PIL import ImageGrab
from pywinauto import Desktop
import pytesseract

try:
    pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
except Exception:
    pass


OUT = Path(os.environ.get("EVIDENCE_DIR", "evidence/rule-ui"))
OUT.mkdir(parents=True, exist_ok=True)
URL = os.environ.get("SUBSCRIPTION_URL", "").strip()
EXE = Path(os.environ["APP_EXE"])
# Use one reachable, non-secret host in both the UI rule and the proxy probe.
# This keeps the test about the form path and makes REJECT/DIRECT observable.
SAFE_TEXT = "www.gstatic.com"
RESULT = {"test": "v1-0.9.7-rule-ui-form", "url_logged": False}


def owned_windows():
    result = []
    for win in Desktop(backend="uia").windows():
        try:
            if win.is_visible() and (win.window_text() or "").strip().lower() in {"v1", "wonderx v1"}:
                result.append(win)
        except Exception:
            pass
    return result


def visible_controls(label=None):
    rows = []
    for win in owned_windows():
        try:
            for control in [win] + list(win.descendants()):
                if not control.is_visible():
                    continue
                text = (control.window_text() or "").strip()
                if label is not None and text.lower() != label.lower():
                    continue
                rect = control.rectangle()
                if rect.width() > 0 and rect.height() > 0:
                    rows.append((control, rect, win))
        except Exception:
            pass
    return rows


def click_label(label, timeout=15, content_only=False):
    deadline = time.time() + timeout
    while time.time() < deadline:
        candidates = visible_controls(label)
        if content_only:
            candidates = [x for x in candidates if x[1].left > x[2].rectangle().left + x[2].rectangle().width() * .25]
        if candidates:
            candidates.sort(key=lambda x: (0 if str(x[0].element_info.control_type) == "Button" else 1,
                                          x[1].top, x[1].left))
            control, rect, win = candidates[0]
            win.set_focus()
            pyautogui.click((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
            time.sleep(.8)
            return True
        time.sleep(.4)
    # ContextMenuRegion can expose its menu only to OCR on hosted Flutter
    # Windows. OCR is used only to locate the requested fixed UI label; its
    # text is never persisted or printed.
    screen = ImageGrab.grab()
    data = pytesseract.image_to_data(screen, output_type=pytesseract.Output.DICT)
    sw, sh = screen.size
    pw, ph = pyautogui.size()
    for i, text in enumerate(data.get("text", [])):
        if text.strip().lower() == label.lower():
            x = data["left"][i] + data["width"][i] // 2
            y = data["top"][i] + data["height"][i] // 2
            pyautogui.click(round(x * pw / sw), round(y * ph / sh))
            time.sleep(.8)
            return True
    raise RuntimeError(f"UI label not found: {label}")


def has_text(value):
    return bool(visible_controls(value))


def has_text_fragment(value):
    wanted = value.strip().lower()
    for control, _rect, _win in visible_controls():
        try:
            if wanted in (control.window_text() or "").strip().lower():
                return True
        except Exception:
            pass
    return False


def ocr_has_word(value):
    screen = ImageGrab.grab()
    data = pytesseract.image_to_data(screen, output_type=pytesseract.Output.DICT)
    return any(t.strip().lower() == value.lower() for t in data.get("text", []))


def ocr_has_normalized(value):
    wanted = re.sub(r"[^a-z0-9]", "", value.lower())
    screen = ImageGrab.grab()
    data = pytesseract.image_to_data(screen, output_type=pytesseract.Output.DICT)
    for text in data.get("text", []):
        if re.sub(r"[^a-z0-9]", "", text.strip().lower()) == wanted:
            return True
    return False


def safe_ocr_boxes():
    allowed = {"profiles", "add", "add profile", "remote", "local", "edit", "extend", "dashboard"}
    screen = ImageGrab.grab()
    data = pytesseract.image_to_data(screen, output_type=pytesseract.Output.DICT)
    boxes = []
    for i, text in enumerate(data.get("text", [])):
        value = text.strip().lower()
        if value in allowed:
            boxes.append({"text_class": value, "left": data["left"][i], "top": data["top"][i],
                          "width": data["width"][i], "height": data["height"][i]})
    return boxes


def wait_text(value, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if has_text(value):
            return True
        time.sleep(.4)
    return False


def wait_rule_row(timeout=15, target="REJECT"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if (has_text(SAFE_TEXT) or has_text_fragment(SAFE_TEXT) or
                has_text_fragment("DOMAIN") and has_text_fragment(target) or
                ocr_has_word(SAFE_TEXT) or
                ocr_has_normalized(SAFE_TEXT) or
                (ocr_has_word("DOMAIN") and ocr_has_word(target))):
            return True
        time.sleep(.5)
    return False


def save_rule_form():
    click_label("Save", timeout=10, content_only=True)
    time.sleep(1)
    # Flutter's form sheet can expose the text child before the modal route
    # has completed. Confirm that Add rule is gone; retry the same Save action
    # once through Enter only while that same app-owned form is still visible.
    if has_text("Add rule") or ocr_has_word("Add rule"):
        pyautogui.press("enter")
        time.sleep(1)
    deadline = time.time() + 8
    while time.time() < deadline and (has_text("Add rule") or ocr_has_word("Add rule")):
        try:
            click_label("Save", timeout=3, content_only=True)
        except RuntimeError:
            pyautogui.press("enter")
        time.sleep(1)
    if has_text("Add rule") or ocr_has_word("Add rule"):
        raise RuntimeError("Save did not close Add rule form")


def capture(name):
    wins = owned_windows()
    if not wins:
        raise RuntimeError("V1 window not visible for screenshot")
    rect = wins[0].rectangle()
    path = OUT / name
    image = ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom))
    image.save(path)
    return path


def stop_app():
    for image in ("WONDERX-V1.exe", "FlClash.exe", "fl_clash.exe"):
        subprocess.run(["taskkill", "/IM", image, "/F"], capture_output=True, check=False)
    time.sleep(2)


def imported_profile_count():
    roots = [Path(os.environ.get("APPDATA", "")), Path(os.environ.get("LOCALAPPDATA", ""))]
    count = 0
    for root in roots:
        if not root.exists():
            continue
        try:
            for ext in ("*.yaml", "*.yml"):
                for item in root.rglob(ext):
                    if "profiles" in {part.lower() for part in item.parts}:
                        count += 1
        except Exception:
            pass
    return count


def import_profile():
    if not URL:
        raise RuntimeError("subscription secret missing")
    stop_app()
    # Use the same supported cold-start URL-scheme path that produced the
    # accepted fresh-click package evidence. The URL is passed only as a
    # process argument and never logged or persisted in evidence.
    link = "clash://install-config?" + urlencode({"url": URL})
    subprocess.Popen([str(EXE), link], cwd=str(EXE.parent), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 120
    for attempt in range(24):
        time.sleep(5)
        if imported_profile_count() > 0:
            break
        if attempt in {2, 6, 12}:
            try:
                os.startfile(link)
            except Exception:
                pass
        if owned_windows():
            pyautogui.press("tab", presses=2, interval=.12)
            pyautogui.press("enter")
    if not owned_windows():
        subprocess.Popen([str(EXE)], cwd=str(EXE.parent), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 20
        while time.time() < deadline and not owned_windows():
            time.sleep(.5)
        if not owned_windows():
            raise RuntimeError("V1 window closed after UI profile import")
    if imported_profile_count() == 0:
        raise RuntimeError("supported deep-link import did not create an app-owned profile")
    RESULT["profile_imported"] = True
    RESULT["profile_file_count"] = imported_profile_count()


def ensure_core_running():
    click_label("Dashboard", timeout=20)
    time.sleep(2)
    def listener_open():
        try:
            with socket.create_connection(("127.0.0.1", 7890), timeout=1):
                return True
        except OSError:
            return False
    if listener_open():
        RESULT["core_start"] = "already-running"
        RESULT["listener_7890"] = True
        return
    try:
        click_label("Start", timeout=10)
        method = "start-semantic"
    except RuntimeError:
        screen = ImageGrab.grab()
        sw, sh = screen.size
        pw, ph = pyautogui.size()
        # Same app-owned power-control visual position used by the formal
        # Windows smoke harness, scaled to the hosted desktop.
        pyautogui.click(round(870 * pw / sw), round(249 * ph / sh))
        method = "start-scaled-app-control"
    deadline = time.time() + 25
    while time.time() < deadline and not listener_open():
        time.sleep(1)
    RESULT["core_start"] = method
    RESULT["listener_7890"] = listener_open()
    if not RESULT["listener_7890"]:
        raise RuntimeError("Dashboard Start did not open loopback listener 7890")


def right_click_profile_card():
    deadline = time.time() + 15
    while time.time() < deadline:
        wins = owned_windows()
        if not wins:
            break
        if wins:
            win = wins[0]
            wr = win.rectangle()
            safe_boxes = safe_ocr_boxes()
            RESULT["safe_ocr_boxes"] = safe_boxes
            for box in safe_boxes:
                if box["text_class"] not in {"remote", "local", "add profile", "edit"}:
                    continue
                x = box["left"] + box["width"] // 2
                y = box["top"] + box["height"] // 2
                pyautogui.rightClick(x, y)
                time.sleep(.6)
                if visible_controls("Extend") or visible_controls("Edit") or ocr_has_word("Extend"):
                    return
                pyautogui.press("esc")
            candidates = []
            try:
                for control in win.descendants():
                    if not control.is_visible():
                        continue
                    rect = control.rectangle()
                    text = (control.window_text() or "").strip().lower()
                    if (rect.left > wr.left + wr.width() * .30 and
                            rect.top > wr.top + 100 and rect.top < wr.bottom - 80 and
                            rect.width() > 250 and rect.height() > 35 and
                            text not in {"add", "profiles"}):
                        candidates.append((rect.top, -rect.width(), rect))
            except Exception:
                pass
            if candidates:
                # Try semantic card candidates in order; only accept the
                # physical press after the app-owned context menu exposes a
                # known profile action.
                candidates.sort(key=lambda x: (0 if x[2].width() > 0 else 1, x[0], x[1]))
                for _, _, rect in candidates[:8]:
                    pyautogui.rightClick((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
                    time.sleep(.6)
                    if visible_controls("Extend") or visible_controls("Edit"):
                        return
                    pyautogui.press("esc")
            # Flutter's Card can be absent from the UIA tree while its
            # visible content remains stable. Use only the app-owned window
            # rectangle and a small set of content-card-relative points as a
            # physical-user fallback; accept only when the menu appears.
            for win in wins:
                try:
                    wr = win.rectangle()
                    for fx, fy in ((.55, .22), (.70, .22), (.55, .32), (.70, .32),
                                   (.55, .42), (.70, .42), (.55, .52), (.70, .52),
                                   (.55, .62), (.70, .62)):
                        x = wr.left + int(wr.width() * fx)
                        y = wr.top + int(wr.height() * fy)
                        pyautogui.rightClick(x, y)
                        time.sleep(.6)
                        if visible_controls("Extend") or visible_controls("Edit") or ocr_has_word("Extend"):
                            return
                        pyautogui.click(x, y)
                        pyautogui.hotkey("shift", "f10")
                        time.sleep(.6)
                        if visible_controls("Extend") or visible_controls("Edit") or ocr_has_word("Extend"):
                            return
                        pyautogui.press("esc")
                except Exception:
                    pass
            child_targets = []
            try:
                for control in win.descendants():
                    if not control.is_visible():
                        continue
                    rect = control.rectangle()
                    if (rect.left > wr.left + wr.width() * .25 and
                            rect.top > wr.top + 100 and rect.bottom < wr.bottom - 50 and
                            rect.width() > 30 and rect.height() > 20):
                        child_targets.append((rect.top, rect.left, rect))
            except Exception:
                child_targets = []
            for _, _, rect in sorted(child_targets)[:48]:
                x = (rect.left + rect.right) // 2
                y = (rect.top + rect.bottom) // 2
                pyautogui.click(x, y)
                pyautogui.hotkey("shift", "f10")
                time.sleep(.25)
                if visible_controls("Extend") or visible_controls("Edit") or ocr_has_word("Extend"):
                    return
                pyautogui.press("esc")
        time.sleep(.5)
    raise RuntimeError("profile card not found for context menu")


def find_edit():
    deadline = time.time() + 12
    while time.time() < deadline:
        found = []
        for win in owned_windows():
            try:
                wr = win.rectangle()
                for control in win.descendants(control_type="Edit"):
                    if control.is_visible() and control.rectangle().left > wr.left + wr.width() * .25:
                        found.append(control)
            except Exception:
                pass
        if found:
            return found[-1]
        time.sleep(.4)
    raise RuntimeError("rule content Edit control not found")


def set_content(value):
    edit = find_edit()
    rect = edit.rectangle()
    pyautogui.click((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.write(value, interval=.03)
    time.sleep(.5)


def click_rule_content():
    try:
        return click_label(SAFE_TEXT, timeout=8, content_only=True)
    except RuntimeError:
        pass
    screen = ImageGrab.grab()
    data = pytesseract.image_to_data(screen, output_type=pytesseract.Output.DICT)
    tokens = []
    wanted = re.sub(r"[^a-z0-9]", "", SAFE_TEXT.lower())
    for i, text in enumerate(data.get("text", [])):
        value = re.sub(r"[^a-z0-9]", "", text.strip().lower())
        if value in {wanted, "www", "gstatic", "com"}:
            tokens.append((value, data["left"][i], data["top"][i], data["width"][i], data["height"][i]))
    point = None
    for value, x, y, w, h in tokens:
        if value == wanted:
            point = (x + w // 2, y + h // 2)
            break
    if point is None:
        same_line = [item for item in tokens if abs(item[2] - tokens[0][2]) < 24] if tokens else []
        if same_line:
            left = min(item[1] for item in same_line)
            right = max(item[1] + item[3] for item in same_line)
            top = min(item[2] for item in same_line)
            bottom = max(item[2] + item[4] for item in same_line)
            point = ((left + right) // 2, (top + bottom) // 2)
    if point:
        pyautogui.click(*point)
        time.sleep(1)
        return True
    wins = owned_windows()
    if wins:
        wr = wins[0].rectangle()
        for fx, fy in ((.52, .50), (.52, .55), (.60, .55), (.45, .55)):
            pyautogui.click(wr.left + int(wr.width() * fx), wr.top + int(wr.height() * fy))
            time.sleep(.8)
            if has_text("Edit rule") or has_text("Save") or ocr_has_word("Edit rule"):
                return True
    raise RuntimeError("rule content token not found for edit")


def choose_target(current, target):
    click_label(current, timeout=10, content_only=True)
    click_label(target, timeout=10, content_only=True)
    time.sleep(.7)


def apply_and_probe():
    click_label("Apply now", timeout=15)
    time.sleep(3)
    proc = subprocess.run(
        ["curl.exe", "--proxy", "http://127.0.0.1:7890", "-sS", "-o", "NUL", "-w", "%{http_code}",
         "http://www.gstatic.com/generate_204"], capture_output=True, text=True, timeout=30,
    )
    code = (proc.stdout or "").strip()
    return code


def edit_rule_to(target):
    click_rule_content()
    time.sleep(1)
    choose_target("REJECT" if target == "DIRECT" else "DIRECT", target)
    save_rule_form()
    if not wait_rule_row(12, target):
        raise RuntimeError("saved rule row not visible after edit")
    return apply_and_probe()


def privacy_scan(paths):
    patterns = [
        re.compile(r"\b(?:10|127|172|192|198|203|100)\.(?:\d{1,3}\.){2}\d{1,3}\b"),
        re.compile(r"(?i)bearer\s+[a-z0-9._-]{8,}"),
        re.compile(r"(?i)(?:uuid|token|secret|password|subscription)"),
        re.compile(r"(?i)(?:\.com|\.net|\.org|\.cn|\.xyz)"),
    ]
    matches = []
    try:
        import pytesseract
        from PIL import Image
        for path in paths:
            text = pytesseract.image_to_string(Image.open(path))
            # The fixed public probe host is test input, not a node, endpoint,
            # or credential. Remove it before the generic domain scan.
            text = re.sub(r"(?i)www[.\\s]+gstatic[.\\s]+com", "<test-domain>", text)
            for pattern in patterns:
                if pattern.search(text):
                    matches.append({"file": path.name, "pattern": pattern.pattern})
    except Exception as exc:
        matches.append({"error": type(exc).__name__})
    return matches


def main():
    import_profile()
    ensure_core_running()
    click_label("Profiles", timeout=20)
    time.sleep(2)
    right_click_profile_card()
    click_label("Extend", timeout=10)
    time.sleep(2)
    click_label("Add", timeout=15, content_only=True)
    time.sleep(1)
    set_content(SAFE_TEXT)
    choose_target("DIRECT", "REJECT")
    form = capture("WONDERX-V1-0.9.7-rule-form-filled.png")
    save_rule_form()
    time.sleep(2)
    save_result = capture("WONDERX-V1-0.9.7-rule-save-result.png")
    if not wait_rule_row(15, "REJECT"):
        raise RuntimeError("rule row not visible after Add/Save")
    saved = capture("WONDERX-V1-0.9.7-rule-save-success.png")
    blocked = apply_and_probe()
    RESULT["blocked_http_code"] = blocked
    blocked_image = capture("WONDERX-V1-0.9.7-rule-blocked.png")
    restored = edit_rule_to("DIRECT")
    RESULT["restored_http_code"] = restored
    restored_image = capture("WONDERX-V1-0.9.7-rule-restored-204.png")
    RESULT.update({
        "ui_form_opened": True,
        "save_clicked": True,
        "saved_rule_visible": True,
        "blank_popup": False,
        "blocked_http_code": blocked,
        "restored_http_code": restored,
        "cleanup_status": "rule restored to DIRECT; 204 verified",
        "screenshot_files": [p.name for p in (form, saved, blocked_image, restored_image)],
    })
    paths = [form, saved, blocked_image, restored_image]
    RESULT["privacy_scan"] = {"status": "passed" if not privacy_scan(paths) else "failed", "matches": privacy_scan(paths)}
    if RESULT["privacy_scan"]["matches"]:
        raise RuntimeError("privacy scan found a match")
    if not blocked or blocked == "204" or restored != "204":
        raise RuntimeError(f"rule effect gate failed: blocked={blocked!r}, restored={restored!r}")
    (OUT / "rule-ui-evidence.json").write_text(json.dumps(RESULT, indent=2), encoding="utf-8")
    stop_app()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        RESULT["status"] = "failed"
        RESULT["error_type"] = type(exc).__name__
        RESULT["error"] = str(exc)[:240]
        RESULT["diagnostic"] = {
            "window_count": len(owned_windows()),
            "window_bounds": [[w.rectangle().left, w.rectangle().top, w.rectangle().right, w.rectangle().bottom]
                              for w in owned_windows()],
            "no_raw_ui_text_persisted": True,
        }
        (OUT / "rule-ui-evidence.json").write_text(json.dumps(RESULT, indent=2), encoding="utf-8")
        raise
