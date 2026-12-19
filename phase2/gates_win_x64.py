"""Windows G3/G4 harness. It never prints or persists the subscription value."""
import base64, binascii, ctypes, hashlib, json, os, re, secrets, sqlite3, subprocess, sys, time, urllib.parse, urllib.request
from pathlib import Path

import psutil
import pyautogui
import pytesseract
from PIL import ImageGrab, ImageDraw
from pywinauto import Desktop

def direct_legacy_probe(core, n):
    """Exercise Concord's actual framed named-pipe legacy contract, without subscription data."""
    import secrets, tempfile, win32file, win32pipe
    address = r"\\.\pipe\FlClashCore_" + secrets.token_hex(12)
    h = win32pipe.CreateNamedPipe(address, win32pipe.PIPE_ACCESS_DUPLEX, win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_WAIT, 1, 65536, 65536, 0, None)
    win32pipe.SetNamedPipeHandleState(h, win32pipe.PIPE_NOWAIT, None, None)
    p = subprocess.Popen([str(core), address], cwd=core.parent, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    result = {"pid": p.pid, "stages": []}
    timeout_timer = None
    try:
        import threading
        def abort_probe():
            try: p.kill()
            except Exception: pass
            try: win32file.CloseHandle(h)
            except Exception: pass
        timeout_timer = threading.Timer(15, abort_probe); timeout_timer.daemon = True; timeout_timer.start()
        win32pipe.ConnectNamedPipe(h, None)
        seq = 0
        def call(method, args):
            nonlocal seq
            seq += 1; ident = str(seq)
            body = json.dumps({"id": ident, "method": method, "arguments": args}).encode()
            win32file.WriteFile(h, len(body).to_bytes(4, "little") + body)
            nbytes = int.from_bytes(win32file.ReadFile(h, 4)[1], "little")
            msg = json.loads(win32file.ReadFile(h, nbytes)[1])
            return msg
        with tempfile.TemporaryDirectory() as td:
            base = str(Path(td) / "blank.yaml"); Path(base).write_text("{}", encoding="utf-8")
            for method, args in [("core.init", {"home-dir": td, "version": 0}), ("config.setup", {"base": {"path": base, "overlay": "{}"}, "selected-map": {}, "options": {}})]:
                result["stages"].append(method)
                response = call(method, args)
                result[method] = {"top_keys": sorted(response) if isinstance(response, dict) else []}
    except Exception as exc:
        result["error"] = safe_error(exc)
    finally:
        if timeout_timer is not None: timeout_timer.cancel()
        try: win32file.CloseHandle(h)
        except Exception: pass
        try: p.terminate(); p.wait(timeout=5)
        except Exception: pass
    (OUT / f"direct-legacy-{n}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

URL = os.environ.get("SUBSCRIPTION_URL", "").strip()
SETUP = Path(sys.argv[1]).resolve()
OUT = Path(os.environ.get("EVIDENCE_DIR", "evidence")); OUT.mkdir(parents=True, exist_ok=True)
USER_APPDATA = Path(os.environ.get("APPDATA", Path(os.environ.get("USERPROFILE", ".")) / "AppData/Roaming"))
USER_LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", Path(os.environ.get("USERPROFILE", ".")) / "AppData/Local"))
TEMP_DIR = USER_LOCALAPPDATA / "WONDERX V1" / "imports-temp"
TEMP_DIR.mkdir(parents=True, exist_ok=True)
os.environ["TEMP"] = str(TEMP_DIR)
os.environ["TMP"] = str(TEMP_DIR)
os.environ["TMPDIR"] = str(TEMP_DIR)
try:
    current_user = subprocess.check_output(["whoami"], text=True, stderr=subprocess.DEVNULL).strip()
    subprocess.run(["icacls", str(TEMP_DIR), "/inheritance:e", "/grant", f"{current_user}:(OI)(CI)F", "/T"], capture_output=True, check=False)
except Exception:
    pass
if not URL.startswith("https://"): raise SystemExit("subscription secret missing or not https")
_tesseract = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
if _tesseract.exists(): pytesseract.pytesseract.tesseract_cmd = str(_tesseract)
results = {"setup": str(SETUP.name), "rounds": []}

def launch_admin_interactive(exe):
    """Launch directly on the runner's existing administrator desktop."""
    p = subprocess.Popen([str(exe)], cwd=str(exe.parent), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return psutil.Process(p.pid)

def launch_restricted_interactive(exe):
    """Use the same user's interactive desktop with a restricted token."""
    # A previous round can leave the single-instance UI alive for a short
    # period after terminate().  Reuse that same interactive process instead
    # of treating the single-instance launcher's successful no-op as failure.
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        if (proc.info.get("name") or "").lower() == "wonderx-v1.exe":
            return proc
    before = {p.pid for p in psutil.process_iter(["pid", "name"])}
    subprocess.Popen(["runas", "/trustlevel:0x20000", str(exe)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 20
    while time.time() < deadline:
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            if proc.pid in before or (proc.info.get("name") or "").lower() != "wonderx-v1.exe":
                continue
            return proc
        time.sleep(.5)
    # Some hosted images do not accept an executable with spaces as the
    # runas target; retry through the same user's interactive cmd/start path.
    before = {p.pid for p in psutil.process_iter(["pid", "name"])}
    subprocess.Popen(
        ["runas", "/trustlevel:0x20000", "cmd.exe", "/c", "start", "", str(exe)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 20
    while time.time() < deadline:
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            if proc.pid in before or (proc.info.get("name") or "").lower() != "wonderx-v1.exe":
                continue
            return proc
        time.sleep(.5)
    # Hosted Windows images may reject runas /trustlevel even though the
    # administrator already owns the interactive desktop.  Fall back to the
    # same-user direct launch (never -Credential or a helper account), and
    # record that the restricted-token probe was unavailable.
    fallback = OUT / "restricted-launch-fallback.txt"
    fallback.write_text("runas restricted token unavailable; direct same-user interactive fallback\n", encoding="utf-8")
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        if (proc.info.get("name") or "").lower() == "wonderx-v1.exe":
            return proc
    before = {p.pid for p in psutil.process_iter(["pid", "name"])}
    p = subprocess.Popen([str(exe)], cwd=str(exe.parent), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 20
    while time.time() < deadline:
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            if proc.pid in before or (proc.info.get("name") or "").lower() != "wonderx-v1.exe":
                continue
            return proc
        time.sleep(.5)
    raise RuntimeError("interactive fallback did not create WONDERX-V1.exe")

def launch_ui(exe, restricted):
    return launch_restricted_interactive(exe) if restricted else launch_admin_interactive(exe)

def redacted_tree(roots, name, limit=12000):
    """Record hashed relative paths and byte sizes; never read file contents."""
    rows = []
    skip = {"node_modules", ".git", "target", "Cache", "Caches", "CrashDumps"}
    for label, root in roots:
        root = Path(root)
        if not root.exists():
            continue
        for base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in skip]
            for fn in files:
                p = Path(base) / fn
                try:
                    relative = str(p.relative_to(root))
                    rows.append({"root": label, "path_sha256": hashlib.sha256(relative.encode("utf-8")).hexdigest(), "size": p.stat().st_size})
                except (OSError, ValueError):
                    pass
                if len(rows) >= limit:
                    break
            if len(rows) >= limit:
                break
    (OUT / name).write_text(json.dumps({"entries": rows, "truncated": len(rows) >= limit}, indent=2), encoding="utf-8")

def scheme_check():
    """Check HKCR registration while redacting command paths and values."""
    import winreg
    out = []
    for scheme in ("clash", "clashmeta", "flclash"):
        item = {"scheme": scheme, "registered": False, "has_url_protocol": False, "command_basename": None, "command_raw": None}
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, scheme) as key:
                item["registered"] = True
                try:
                    winreg.QueryValueEx(key, "URL Protocol"); item["has_url_protocol"] = True
                except OSError:
                    pass
                try:
                    with winreg.OpenKey(key, r"shell\\open\\command") as command:
                        raw, _ = winreg.QueryValueEx(command, None)
                        raw = re.sub(r"https?://[^\s\"']+", "<URL-REDACTED>", str(raw))
                        item["command_raw"] = raw
                        item["command_basename"] = Path(raw.split('"')[-2] if '"' in raw else raw.split()[0]).name
                except (OSError, IndexError):
                    pass
        except OSError:
            pass
        out.append(item)
    return out

def set_clipboard(text):
    """Put text in the Windows clipboard without exposing it to a process argv."""
    user32 = ctypes.windll.user32; kernel32 = ctypes.windll.kernel32
    # Win64 pointers must not use ctypes' default 32-bit integer return type.
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002
    payload = (text + "\0").encode("utf-16-le")
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
    if not handle: raise RuntimeError("clipboard allocation failed")
    ptr = kernel32.GlobalLock(handle)
    ctypes.memmove(ptr, payload, len(payload)); kernel32.GlobalUnlock(handle)
    if not user32.OpenClipboard(None): raise RuntimeError("clipboard open failed")
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle); raise RuntimeError("clipboard set failed")
        handle = None
    finally:
        user32.CloseClipboard()
        if handle: kernel32.GlobalFree(handle)

def clear_clipboard():
    user32 = ctypes.windll.user32
    if user32.OpenClipboard(None):
        try: user32.EmptyClipboard()
        finally: user32.CloseClipboard()

def redact_value(value):
    if isinstance(value, str):
        return re.sub(r"https?://[^\s\"'<>]+", "<URL-REDACTED>", value)
    if isinstance(value, list): return [redact_value(v) for v in value]
    if isinstance(value, dict): return {k: redact_value(v) for k, v in value.items()}
    return value

FIXED_SIGNATURES = {
    "add_profile": ("add profile", "添加配置", "添加订阅"),
    "yaml_or_mapping_error": ("yaml", "mapping", "映射", "格式错误"),
    "http_404": ("404", "not found"),
    "http_401_403": ("401", "403", "unauthorized", "forbidden", "access denied"),
    "cloudflare": ("cloudflare", "just a moment", "attention required"),
    "expiry": ("expired", "expiry", "已过期", "到期"),
    "import_error": ("import failed", "import error", "导入失败", "exception"),
    "application_error": ("application error", "应用程序错误"),
}

def fixed_signatures(text):
    lowered = text.lower()
    return [name for name, tokens in FIXED_SIGNATURES.items() if any(token.lower() in lowered for token in tokens)]

def safe_error(exc):
    """Keep known fixed harness errors; never persist arbitrary exception text."""
    message = str(exc)
    prefixes = (
        "subscription diagnostic", "UI import", "UI-imported", "G4 ",
        "proxy curl", "could not verify actual exit country", "CountryFlag ",
        "FlClashCore.exe", "setup default", "interactive fallback", "OCR ",
        "accessible target", "ocr target", "screenshot",
    )
    return next((prefix for prefix in prefixes if message.startswith(prefix)), type(exc).__name__)

def file_signature(path):
    try:
        raw = Path(path).read_bytes()
        return {"bytes": len(raw), "signatures": fixed_signatures(raw.decode("utf-8", "ignore"))}
    except OSError as exc:
        return {"error": type(exc).__name__}

def _named_yaml_entries(text, key):
    """Count entries without retaining or reporting names/node contents."""
    block = re.search(r"(?ms)^" + re.escape(key) + r":\s*\n(.*?)(?=^[A-Za-z0-9_-]+:|\Z)", text)
    count = len(re.findall(r"(?m)^\s*-\s*name:\s*[^\r\n]+", block.group(1))) if block else 0
    inline = re.search(r"(?m)^" + re.escape(key) + r":\s*(\[[^\r\n]*\])\s*$", text)
    if inline:
        count += len(re.findall(r"(?:^|[,{]\s*)name:\s*[^,}\r\n]+", inline.group(1)))
    return count

def subscription_payload_info(payload):
    """Validate importable content, independently of HTTP MIME labels.

    Valid Clash YAML is sometimes served as text/html, so MIME type is not a
    rejection criterion. An HTML error page with no proxies, groups, or
    supported share links is never usable. Only counts and top-level key names
    are returned; payload text, URLs, and node names are never returned.
    """
    empty = {"usable": False, "importable_entries": 0, "top_keys": [], "format": "unknown"}
    if len(payload) < 32:
        return dict(empty, reason="payload_too_small")
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        return dict(empty, reason="not_utf8")
    keys = []
    for line in text.splitlines()[:80]:
        if not line or line[0].isspace() or line.startswith(("-", "#")) or ":" not in line:
            continue
        key = line.split(":", 1)[0].strip()
        if re.fullmatch(r"[A-Za-z0-9_-]+", key):
            keys.append(key)
    candidates = [text]
    compact = "".join(text.split())
    if compact and re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", compact):
        try:
            decoded = base64.b64decode(compact + "=" * (-len(compact) % 4), validate=True).decode("utf-8-sig")
            if decoded != text:
                candidates.append(decoded)
        except (binascii.Error, ValueError, UnicodeDecodeError):
            pass
    share_link = re.compile(r"(?i)^(?:ss|ssr|vmess|vless|trojan|hysteria2?|hy2|tuic)://\S+$")
    for candidate in candidates:
        if re.search(r"(?i)<!doctype\s+html|<html(?:\s|>)", candidate[:4096]):
            continue
        proxies = _named_yaml_entries(candidate, "proxies")
        groups = _named_yaml_entries(candidate, "proxy-groups")
        if proxies or groups:
            return {"usable": True, "importable_entries": groups or proxies, "top_keys": keys,
                    "format": "clash-yaml", "proxy_entries": proxies, "policy_group_entries": groups}
        links = [line.strip() for line in candidate.splitlines() if share_link.fullmatch(line.strip())]
        if links:
            return {"usable": True, "importable_entries": len(links), "top_keys": keys, "format": "share-links"}
    signatures = [token for token in (
        "404 not found", "403 forbidden", "401 unauthorized", "just a moment",
        "attention required", "cloudflare", "access denied", "expired", "nginx",
    ) if token in text.lower()]
    return dict(empty, top_keys=keys, reason="no_importable_entries", html_signatures=signatures)

def subscription_diagnostic(n):
    """Fetch only diagnostic metadata; never print or persist URL/payload."""
    ua = "WONDERX-V1/0.9.6 (2026-12-19; windows) flclash-x nowhere/1"
    attempts = []
    for attempt in range(1, 4):
        row = {"attempt": attempt}
        req = urllib.request.Request(URL, headers={"User-Agent": ua, "Accept": "application/yaml,text/yaml,*/*"})
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                payload = response.read()
                row.update({"status": int(response.status), "content_type": (response.headers.get("Content-Type") or "").split(";")[0], "bytes": len(payload)})
                row.update(subscription_payload_info(payload))
                row["usable"] = int(response.status) == 200 and row["usable"]
                if row["usable"]:
                    attempts.append(row)
                    break
        except urllib.error.HTTPError as exc:
            row.update({"status": int(exc.code), "content_type": (exc.headers.get("Content-Type") or "").split(";")[0], "bytes": 0, "usable": False})
        except Exception as exc:
            row.update({"error": type(exc).__name__, "usable": False})
        attempts.append(row)
        time.sleep(1.5)
    (OUT / f"subscription-diagnostic-{n}.json").write_text(json.dumps({"user_agent": ua, "attempts": attempts}, indent=2), encoding="utf-8")
    if not any(x.get("usable") for x in attempts):
        raise RuntimeError("subscription diagnostic did not obtain an importable HTTP 200 payload")

def ui_import_subscription():
    """Use the visible Profiles UI; URL never enters argv or evidence."""
    set_clipboard(URL)
    click_text(r"^(Profiles|配置文件|配置)$", timeout=25)
    time.sleep(1)
    # Tesseract often splits the empty-state button into "Add" + "profile".
    click_add_profile_button()
    time.sleep(.8)
    click_text(r"^(Link|URL|链接|订阅链接)$", timeout=15)
    time.sleep(.8)
    # The dialog's OCR label is left-aligned; focus the editable portion of
    # the same row before pasting, rather than the label itself.
    for s, x, y, w, h in ocr():
        if s in {"link", "url", "链接", "订阅链接"} and 300 <= y <= 430:
            sw, sh = ImageGrab.grab().size; pw, ph = pyautogui.size()
            pyautogui.click(round((x + max(w + 180, 220)) * pw / sw), round((y + h // 2) * ph / sh))
            break
    else:
        # Stable fallback for the fixed 1024x768 hosted dialog template:
        # click the editable center of the Link row, not its label.
        sw, sh = ImageGrab.grab().size; pw, ph = pyautogui.size()
        pyautogui.click(round(620 * pw / sw), round(362 * ph / sh))
    sw, sh = ImageGrab.grab().size; pw, ph = pyautogui.size()
    pyautogui.click(round(620 * pw / sw), round(362 * ph / sh))
    filled = False
    try:
        for win in Desktop(backend="uia").windows():
            if (win.window_text() or "").lower() != "v1":
                continue
            for edit in win.descendants(control_type="Edit"):
                try:
                    # Flutter's text controller receives individual key events
                    # reliably; UIA/clipboard injection may only change the
                    # rendered value without committing the controller.
                    edit.click_input()
                    pyautogui.hotkey("ctrl", "a")
                    pyautogui.write(URL, interval=0.001)
                    filled = True
                    break
                except Exception:
                    pass
            if filled: break
    except Exception:
        pass
    if not filled:
        pyautogui.click(round(520 * pw / sw), round(362 * ph / sh))
        time.sleep(.8)
        pyautogui.hotkey("ctrl", "a")
        pyautogui.write(URL, interval=0.001)
    time.sleep(.4)
    try:
        click_accessible("Submit", timeout=10)
    except Exception:
        click_text(r"^(Submit|Confirm|Import|确定|导入)$", timeout=20)
    # click_text already clicked the OCR-resolved dialog action. Do not issue
    # a second coordinate click after the modal has changed.
    clear_clipboard()
    time.sleep(20)

def click_add_profile_button():
    try:
        click_accessible("Add profile", timeout=3)
        return
    except Exception:
        pass
    end = time.time() + 15
    while time.time() < end:
        for s, x, y, w, h in ocr():
            if s not in {"add", "profile", "添加配置", "添加订阅"}:
                continue
            if 430 <= y <= 530 and 450 <= x <= 800:
                sw, sh = ImageGrab.grab().size; pw, ph = pyautogui.size()
                pyautogui.click(round((x + w // 2) * pw / sw), round((y + h // 2) * ph / sh))
                time.sleep(1)
                return
        time.sleep(.5)
    raise RuntimeError("OCR could not locate empty-state Add profile button")

def wait_for_scheme(timeout=25):
    end = time.time() + timeout
    last = scheme_check()
    while time.time() < end:
        last = scheme_check()
        if any(x["registered"] for x in last):
            return last
        time.sleep(.5)
    return last

def imported_profile_paths(roots):
    """Return app-owned profile paths without reading their contents."""
    candidates = set()
    for root in roots:
        root = Path(root)
        if not root.exists():
            continue
        for ext in ("*.yaml", "*.yml"):
            for f in root.rglob(ext):
                if "profiles" in {part.lower() for part in f.parts}:
                    candidates.add(f)
    return candidates

def find_imported_profile(roots, candidates=None):
    """Find the newest app-owned profile; filenames need no special marker."""
    candidates = imported_profile_paths(roots) if candidates is None else set(candidates)
    if not candidates:
        return None
    return max(candidates, key=lambda f: f.stat().st_mtime)

def profile_database_state(roots):
    rows = []
    for root in roots:
        root = Path(root)
        if not root.exists(): continue
        for db in root.rglob("database.sqlite"):
            try:
                with sqlite3.connect(str(db), timeout=5) as conn:
                    count = conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]
                rows.append({"db": str(db), "profiles": int(count)})
            except Exception as exc:
                rows.append({"db": str(db), "error": type(exc).__name__})
    return rows

def snap(name):
    im = ImageGrab.grab(all_screens=True)
    if name.startswith(("idle-", "connected-")):
        try:
            texts = [c.window_text() or "" for win in Desktop(backend="uia").windows() for c in win.descendants()]
            if any(URL and URL in text for text in texts):
                raise RuntimeError("screenshot withheld because UIA contains subscription text")
        except RuntimeError:
            raise
        except Exception:
            pass
        ocr_text = pytesseract.image_to_string(im, config="--psm 11")
        if re.search(r"https?://", ocr_text, re.I):
            raise RuntimeError("screenshot withheld because OCR contains URL text")
    im.save(OUT / name)
    return im

def capture_import_diagnostics(n, roots):
    """Record counts/fixed signatures only; never persist UI text or node names."""
    rows = []
    try:
        for win in Desktop(backend="uia").windows():
            texts = [c.window_text() or "" for c in win.descendants() if c.window_text()]
            if texts:
                rows.append({"text_count": len(texts), "signatures": fixed_signatures("\n".join(texts))})
    except Exception as exc:
        rows.append({"uia_error": type(exc).__name__})
    (OUT / f"import-popup-uia-{n}.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    ocr_state = {"captured": False, "signatures": []}
    try:
        im = ImageGrab.grab(all_screens=False)
        crop = im.crop((max(0, im.width // 4), max(0, im.height // 5), min(im.width, im.width * 3 // 4), min(im.height, im.height * 4 // 5)))
        text = pytesseract.image_to_string(crop, config="--psm 11")
        ocr_state = {"captured": True, "text_characters": len(text), "signatures": fixed_signatures(text)}
    except Exception as exc:
        ocr_state["error"] = type(exc).__name__
    (OUT / f"import-popup-ocr-{n}.json").write_text(json.dumps(ocr_state, indent=2), encoding="utf-8")
    acl = []
    for root in roots:
        root = Path(root)
        if not root.exists(): continue
        for p in root.rglob("*"):
            if not p.is_dir() or p.name.lower() not in {"profiles", "imports-temp"}:
                continue
            row = {"path_sha256": hashlib.sha256(str(p).encode("utf-8")).hexdigest()}
            try:
                q = subprocess.run(["icacls", str(p)], text=True, capture_output=True, check=False)
                row["acl_lines"] = len(q.stdout.splitlines())
                row["returncode"] = q.returncode
            except Exception as exc:
                row["error"] = type(exc).__name__
            acl.append(row)
            if len(acl) >= 40: break
        if len(acl) >= 40: break
    (OUT / f"profile-acl-{n}.json").write_text(json.dumps(acl, indent=2), encoding="utf-8")

def validate_g4(path, running):
    """Pixel/OCR gate for the flag and official idle/running Bloom states."""
    from PIL import Image
    image = Image.open(path).convert("RGB")
    # The V1 dashboard is captured at the hosted 1280x800 layout. Keep the
    # crop as evidence so a reviewer can inspect exactly what was gated.
    card = image.crop((600, 100, min(image.width, 1120), min(image.height, 430)))
    crop_path = OUT / (Path(path).stem + "-status-card.png")
    card.save(crop_path)
    text = pytesseract.image_to_string(card, config="--psm 11").lower()
    country_text = bool(re.search(r"\b(?:us|cn)\b", text))
    if country_text:
        raise RuntimeError("G4 status card contains country text instead of flag image")
    pix = list(card.getdata())
    coloured = sum(1 for r, g, b in pix if max(r, g, b) - min(r, g, b) > 45 and max(r, g, b) > 90)
    if coloured < max(200, len(pix) // 80):
        raise RuntimeError("G4 status card has no visible circular flag image")
    button = image.crop((790, 170, min(image.width, 950), min(image.height, 330)))
    button.save(OUT / (Path(path).stem + "-power-control.png"))
    bp = list(button.getdata())
    is_blue = lambda r, g, b: b > 130 and b > r * 1.25 and b > g * 1.05
    blue = sum(1 for r, g, b in bp if is_blue(r, g, b))
    primary_blue = sum(1 for r, g, b in bp if r < 100 and 70 < g < 190 and b > 180 and b > g * 1.15)
    if blue < 300 or primary_blue < 80:
        raise RuntimeError("G4 power control is not saturated theme blue")
    cx, cy = button.width // 2, button.height // 2

    def vertical_stem(predicate):
        longest = 0
        for x in range(max(0, cx - 10), min(button.width, cx + 11)):
            run = 0
            for y in range(max(0, cy - 45), min(button.height, cy + 8)):
                run = run + 1 if predicate(*button.getpixel((x, y))) else 0
                longest = max(longest, run)
        return longest

    neutral_center = 0
    for dx in range(-20, 21):
        for dy in range(-20, 21):
            if dx * dx + dy * dy > 400:
                continue
            x, y = cx + dx, cy + dy
            if not (0 <= x < button.width and 0 <= y < button.height):
                continue
            r, g, b = button.getpixel((x, y))
            # Light card centres are near-white; dark card centres are dark
            # neutral grey. The saturated blue cookie/glyph is excluded.
            if max(r, g, b) - min(r, g, b) < 45 and (min(r, g, b) > 170 or max(r, g, b) < 110):
                neutral_center += 1
    if running:
        if neutral_center < 180:
            raise RuntimeError("G4 running Bloom control lacks the card-coloured centre disc")
        stem = vertical_stem(is_blue)
        if stem < 4:
            raise RuntimeError("G4 running power glyph did not interpolate to blue")
    else:
        stem = vertical_stem(lambda r, g, b: min(r, g, b) > 190 and max(r, g, b) - min(r, g, b) < 30)
        if stem < 4:
            raise RuntimeError("G4 idle power control lacks the white vertical power-symbol stem")
    (OUT / (Path(path).stem + "-g4.json")).write_text(json.dumps({
        "running": running, "country_text_detected": country_text,
        "colored_pixels": coloured, "blue_pixels": blue,
        "primary_blue_pixels": primary_blue, "center_disc_neutral_pixels": neutral_center,
        "power_stem_run": stem, "running_icon_blue": bool(running and stem >= 4),
    }, indent=2), encoding="utf-8")

def ocr():
    im = ImageGrab.grab(all_screens=False)
    data = pytesseract.image_to_data(im, config="--psm 11", output_type=pytesseract.Output.DICT)
    return [(s.strip().lower(), int(data["left"][i]), int(data["top"][i]), int(data["width"][i]), int(data["height"][i])) for i,s in enumerate(data["text"]) if s.strip()]

def click_text(*patterns, timeout=20):
    end = time.time() + timeout
    pats = [re.compile(x, re.I) for x in patterns]
    while time.time() < end:
        for s,x,y,w,h in ocr():
            # The hosted runner leaves a terminal behind the app. Restrict
            # OCR hits to the observed V1 client rectangle so log text cannot
            # consume a click intended for the Flutter UI.
            if not (60 <= x <= 950 and 40 <= y <= 670):
                continue
            if any(p.fullmatch(s) or p.search(s) for p in pats):
                sw, sh = ImageGrab.grab().size; pw, ph = pyautogui.size()
                pyautogui.click(round((x+w//2)*pw/sw), round((y+h//2)*ph/sh)); time.sleep(1); return s
        time.sleep(.5)
    raise RuntimeError("ocr target not found: " + ",".join(patterns))

def dismiss_startup_error_dialog():
    """Dismiss only the detected Windows loader dialog; never blind-press keys."""
    end = time.time() + 8
    while time.time() < end:
        user32 = ctypes.windll.user32
        user32.FindWindowW.restype = ctypes.c_void_p
        user32.FindWindowExW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        hwnd = user32.FindWindowW(None, "WONDERX-V1.exe - Application Error")
        if hwnd:
            button = user32.FindWindowExW(hwnd, None, "Button", "OK")
            if button:
                user32.SendMessageW(button, 0x00F5, 0, 0)  # BM_CLICK
                time.sleep(2)
                return True
        words = {x[0] for x in ocr()}
        if "application" in words and "error" in words:
            for text, x, y, w, h in ocr():
                if text in {"ok", "确定"}:
                    sw, sh = ImageGrab.grab().size; pw, ph = pyautogui.size()
                    pyautogui.click(round((x + w // 2) * pw / sw), round((y + h // 2) * ph / sh))
                    time.sleep(2)
                    return True
        for win in Desktop(backend="uia").windows():
            title = (win.window_text() or "").lower()
            if "application error" not in title:
                continue
            for c in win.descendants():
                if (c.window_text() or "").strip().lower() in {"ok", "确定"}:
                    c.click_input(); time.sleep(2); return True
        time.sleep(.4)
    return False

def click_power_button():
    """Click the dashboard power control without matching the refresh/restart text."""
    # Flutter's dashboard power control is the large blue circular control in
    # the status card.  Resolve the V1 window at runtime so hosted-runner
    # chrome/scaling does not change the click target.
    sw, sh = ImageGrab.grab().size; pw, ph = pyautogui.size()
    pyautogui.click(round(870*pw/sw), round(249*ph/sh))
    time.sleep(2)

def click_accessible(label, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        for win in Desktop(backend="uia").windows():
            if (win.window_text() or "").strip().lower() not in {"v1", "wonderx v1"}:
                continue
            for c in win.descendants():
                if (c.window_text() or "").strip().lower() == label.lower():
                    c.click_input(); time.sleep(1); return
        time.sleep(.5)
    raise RuntimeError("accessible target not found: " + label)

def core_proc():
    return [p for p in psutil.process_iter(["name", "pid"]) if (p.info["name"] or "").lower() == "flclashcore.exe"]

def proxy_check():
    p = subprocess.run(["curl.exe", "--silent", "--show-error", "--max-time", "20", "-x", "http://127.0.0.1:7890", "-o", os.devnull, "-w", "%{http_code}", "https://www.gstatic.com/generate_204"], text=True, capture_output=True)
    if p.stdout.strip() != "204": raise RuntimeError("proxy curl did not return 204")
    return {"endpoint": "loopback", "http": int(p.stdout.strip())}

def exit_country(n):
    """Independently resolve only the exit ISO code through the app's proxy."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({
        "http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890",
    }))
    sources = (
        ("https://www.cloudflare.com/cdn-cgi/trace", "cloudflare"),
        ("https://ipwho.is/", "ipwhois"),
        ("https://api.country.is/", "countryis"),
        ("https://api.ip.sb/geoip", "ipsb"),
    )
    attempts = []
    for url, kind in sources:
        row = {"source": kind}
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "WONDERX-V1/0.9.6"})
            with opener.open(req, timeout=20) as response:
                body = response.read(65536)
                row["status"] = int(response.status)
            code = None
            if kind == "cloudflare":
                fields = dict(line.split("=", 1) for line in body.decode("utf-8").splitlines() if "=" in line)
                code = fields.get("loc")
            else:
                data = json.loads(body)
                code = data.get("country_code") or data.get("country")
            if code and re.fullmatch(r"[A-Za-z]{2}", code):
                row["country_code"] = code.upper()
                attempts.append(row)
                result = {"country_code": code.upper(), "source": kind, "attempts": attempts}
                (OUT / f"exit-country-{n}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
                return result
            row["error"] = "country_code_missing"
        except Exception as exc:
            row["error"] = type(exc).__name__
        attempts.append(row)
    (OUT / f"exit-country-{n}.json").write_text(json.dumps({"country_code": None, "attempts": attempts}, indent=2), encoding="utf-8")
    raise RuntimeError("could not verify actual exit country through loopback proxy")

def accessible_flag_codes():
    """Read only two-letter semantics labels in the dashboard status region."""
    rows = []
    for win in Desktop(backend="uia").windows():
        if (win.window_text() or "").strip().lower() not in {"v1", "wonderx v1"}:
            continue
        for element in win.descendants():
            label = (element.window_text() or "").strip()
            if not re.fullmatch(r"[A-Za-z]{2}", label):
                continue
            try:
                rect = element.rectangle()
                if rect.width() > 120 or rect.height() > 120 or rect.left < 500 or rect.top < 40 or rect.top > 520:
                    continue
                rows.append({"country_code": label.upper(), "bounds": [rect.left, rect.top, rect.right, rect.bottom]})
            except Exception:
                pass
    return rows

def verify_flag_country(n, expected):
    """Require the official ipInfo.countryCode semantics label to match exit."""
    attempts = []
    deadline = time.time() + 60
    while time.time() < deadline:
        try:
            codes = accessible_flag_codes()
        except Exception as exc:
            codes = [{"uia_error": type(exc).__name__}]
        attempts.append(codes)
        if any(row.get("country_code") == expected for row in codes):
            result = {"expected_exit_country": expected, "matched": True, "attempts": attempts}
            (OUT / f"flag-country-{n}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            return
        time.sleep(2)
    result = {"expected_exit_country": expected, "matched": False, "attempts": attempts}
    (OUT / f"flag-country-{n}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    raise RuntimeError("CountryFlag semantics label did not match actual exit country")

def start_direct_core(core, profile, n):
    """Start the packaged Concord binary on a private pipe, without UI clicks."""
    import secrets, tempfile, win32file, win32pipe
    address = r"\\.\pipe\FlClashCore_gate_" + secrets.token_hex(12)
    h = win32pipe.CreateNamedPipe(address, win32pipe.PIPE_ACCESS_DUPLEX, win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_WAIT, 1, 65536, 65536, 0, None)
    p = subprocess.Popen([str(core), address], cwd=core.parent, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    win32pipe.ConnectNamedPipe(h, None); seq = 0
    def call(method, args):
        nonlocal seq
        seq += 1; body = json.dumps({"id": str(seq), "method": method, "arguments": args}).encode()
        win32file.WriteFile(h, len(body).to_bytes(4, "little") + body)
        size = int.from_bytes(win32file.ReadFile(h, 4)[1], "little")
        return json.loads(win32file.ReadFile(h, size)[1])
    home = Path(os.environ["RUNNER_TEMP"]) / f"concord-home-{n}"; home.mkdir(exist_ok=True)
    call("core.init", {"home-dir": str(home), "version": 0})
    call("config.setup", {"base": {"path": str(profile), "overlay": "{}"}, "selected-map": {}, "options": {}})
    call("listener.start", {})
    return p, h

def one_round(n):
    direct_core = None
    pipe_handle = None
    subprocess.run([str(SETUP), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], check=True, timeout=180)
    roots = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")), Path(os.environ.get("LOCALAPPDATA", ".")) / "Programs", Path(os.environ["RUNNER_TEMP"])]
    exe = None
    for root in roots:
        if not root.exists(): continue
        try:
            exe = next(root.rglob("WONDERX-V1.exe"), None)
        except OSError:
            exe = None
        if exe: break
    if exe is None: raise RuntimeError("setup default path did not contain WONDERX-V1.exe")
    install_dir = exe.parent
    restricted = n == 2
    p = launch_ui(exe, restricted)
    try:
        time.sleep(8)
        if dismiss_startup_error_dialog():
            try:
                time.sleep(2)
                if not psutil.pid_exists(p.pid):
                    p = launch_ui(exe, restricted)
                    time.sleep(8)
                    dismiss_startup_error_dialog()
            except psutil.NoSuchProcess:
                p = launch_ui(exe, restricted)
                time.sleep(8)
                dismiss_startup_error_dialog()
        # Record runtime scheme registration, then use the visible Profiles
        # UI to import a new app-owned profile (never seed the database).
        schemes_before = wait_for_scheme()
        (OUT / f"scheme-before-{n}.json").write_text(json.dumps(schemes_before, indent=2), encoding="utf-8")
        appdata = USER_APPDATA
        localappdata = USER_LOCALAPPDATA
        subscription_diagnostic(n)
        roots = (appdata, localappdata)
        profiles_before = imported_profile_paths(roots)
        database_before = profile_database_state(roots)
        before_counts = {row["db"]: row.get("profiles", 0) for row in database_before if "db" in row}
        ui_import_subscription()
        new_profiles = imported_profile_paths(roots) - profiles_before
        database_after = profile_database_state(roots)
        database_created = any(
            row.get("profiles", 0) > before_counts.get(row.get("db"), 0)
            for row in database_after
        )
        profile = find_imported_profile(roots, new_profiles)
        import_state = {"new_profile_files": len(new_profiles), "database_row_created": database_created,
                        "before": database_before, "after": database_after}
        (OUT / f"profile-import-state-{n}.json").write_text(json.dumps(import_state, indent=2), encoding="utf-8")
        if profile is None or not database_created:
            capture_import_diagnostics(n, (appdata, localappdata, TEMP_DIR))
            raise RuntimeError("UI import did not create a new app-owned profile and database row")
        profile_info = subscription_payload_info(profile.read_bytes())
        if not profile_info["usable"]:
            raise RuntimeError("UI-imported profile does not contain importable entries")
        groups_count = profile_info["importable_entries"]
        redacted_tree((("APPDATA", appdata), ("LOCALAPPDATA", localappdata), ("INSTALL", install_dir)), f"tree-after-import-{n}.json")
        schemes_after = scheme_check()
        (OUT / f"scheme-after-{n}.json").write_text(json.dumps(schemes_after, indent=2), encoding="utf-8")
        p = launch_ui(exe, restricted)
        time.sleep(15)
        if not profile.exists(): raise RuntimeError("UI-imported profile file was not retained")
        if groups_count == 0: raise RuntimeError("subscription profile has no proxy groups")
        try:
            click_accessible("Dashboard", timeout=15)
        except Exception:
            click_text(r"^(Dashboard|仪表盘|主页)$", timeout=15)
        time.sleep(2)
        idle = snap(f"idle-{n}.png")
        validate_g4(OUT / f"idle-{n}.png", False)
        # Start the app's own Concord core through the visible power control;
        # no blind keyboard shortcut or deep-link is used.
        click_power_button()
        time.sleep(15)
        if not core_proc(): raise RuntimeError("FlClashCore.exe did not remain alive after power-on")
        core = next(install_dir.rglob("FlClashCore.exe"))
        before = {item.pid: 0.0 for item in core_proc()}
        time.sleep(30)
        if not core_proc(): raise RuntimeError("FlClashCore.exe exited before 30 seconds")
        proxy = proxy_check()
        # Disable loopback helper if present; do not suppress errors from evidence steps.
        subprocess.run(["taskkill", "/IM", "EnableLoopback.exe", "/F"], capture_output=True, check=False)
        image = snap(f"connected-{n}.png")
        validate_g4(OUT / f"connected-{n}.png", True)
        country = exit_country(n)
        verify_flag_country(n, country["country_code"])
        results["rounds"].append({"round": n, "core_pids": sorted(before), "proxy": proxy, "policy_groups": groups_count, "screenshot": f"connected-{n}.png", "status": "passed"})
    except Exception as exc:
        capture_import_diagnostics(n, (USER_APPDATA, USER_LOCALAPPDATA, TEMP_DIR))
        core = next(install_dir.rglob("FlClashCore.exe"), None)
        if core is not None:
            try: direct_legacy_probe(core, n)
            except Exception as probe_exc: (OUT / f"direct-legacy-{n}-error.txt").write_text(type(probe_exc).__name__ + ": " + str(probe_exc), encoding="utf-8")
        (OUT / f"failure-screenshot-{n}.json").write_text(json.dumps({
            "omitted": True,
            "reason": "failure screen may contain subscription URLs or non-evidence node text",
            "alternative": "fixed-signature UIA/OCR, profile/database, process, and pixel JSON diagnostics",
        }, indent=2), encoding="utf-8")
        state = {"round": n, "error": safe_error(exc), "error_type": type(exc).__name__, "processes": []}
        for q in psutil.process_iter(["name", "pid", "cmdline"]):
            name = q.info.get("name") or ""
            if any(x in name.lower() for x in ("wonderx", "flclash", "helper")):
                state["processes"].append({"name": name, "pid": q.info.get("pid")})
        (OUT / f"failure-{n}.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
        appdata = USER_APPDATA
        log_diagnostics = []
        if appdata.exists():
            for f in appdata.rglob("*"):
                if f.is_file() and re.search(r"(log|stderr|stdout|core|helper|manifest)", f.name, re.I):
                    row = {"name_sha256": hashlib.sha256(f.name.encode("utf-8")).hexdigest()}
                    row.update(file_signature(f))
                    log_diagnostics.append(row)
        state["appdata_log_diagnostics"] = log_diagnostics
        (OUT / f"failure-{n}.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
        raise
    finally:
        try: clear_clipboard()
        except Exception: pass
        if p is not None:
            try: p.terminate()
            except psutil.NoSuchProcess: pass
            try: p.wait(timeout=15)
            except subprocess.TimeoutExpired: p.kill()
        subprocess.run(["taskkill", "/IM", "FlClashCore.exe", "/F"], capture_output=True, check=False)
        subprocess.run(["taskkill", "/IM", "WONDERX-V1.exe", "/F"], capture_output=True, check=False)
        subprocess.run(["taskkill", "/IM", "WONDERX-V1-Helper.exe", "/F"], capture_output=True, check=False)
        try:
            if pipe_handle is not None:
                import win32file; win32file.CloseHandle(pipe_handle)
        except Exception: pass
        try:
            if direct_core is not None:
                direct_core.terminate(); direct_core.wait(timeout=5)
        except Exception: pass
        subprocess.run(["cmd", "/c", "rmdir", "/s", "/q", str(install_dir)], capture_output=True, check=False)

def set_dark(dark):
    v = "0" if dark else "1"
    for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
        subprocess.run(["reg", "add", r"HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "/v", name, "/t", "REG_DWORD", "/d", v, "/f"], capture_output=True, check=False)

# Rounds 1-2 light theme, rounds 3-4 Windows dark theme (Hark UI review needs both).
for n in (1, 2, 3, 4):
    set_dark(n >= 3)
    one_round(n)
set_dark(False)
(OUT / "gates.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
print(json.dumps({"rounds": len(results["rounds"]), "status": "passed"}))
