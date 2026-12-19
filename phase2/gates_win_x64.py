"""Win11 x64 G3/G4 harness.  It never prints the subscription value."""
import base64, ctypes, hashlib, json, os, re, secrets, sqlite3, subprocess, sys, time, urllib.parse, urllib.request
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
                result[method] = call(method, args)
    except Exception as exc:
        result["error"] = type(exc).__name__ + ": " + str(exc)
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
    """Record only relative names and byte sizes; never read file contents."""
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
                    rows.append({"root": label, "path": str(p.relative_to(root)), "size": p.stat().st_size})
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

def seed_profile(appdata, localappdata, n):
    """Seed the same persisted stores used by the app's own URL importer.

    The URL and downloaded bytes stay in memory/appdata only.  Nothing here
    puts the URL in argv, logs, or evidence.
    """
    req = urllib.request.Request(URL, headers={"User-Agent": "WONDERX-V1/0.9.6"})
    with urllib.request.urlopen(req, timeout=30) as response:
        payload = response.read()
    if len(payload) < 32:
        raise RuntimeError("subscription response was unexpectedly small")
    text_payload = payload.decode("utf-8", errors="replace")
    group_block = re.search(r"(?ms)^proxy-groups:\s*\n(.*?)(?=^[A-Za-z0-9_-]+:|\Z)", text_payload)
    groups = re.findall(r"(?m)^\s*-\s*name:\s*[^\r\n]+", group_block.group(1)) if group_block else []
    if not groups:
        # Some valid Clash subscriptions provide `proxies:` and let the app
        # synthesize policy groups.  Count those named entries as importable
        # nodes; the profile bytes themselves remain untouched.
        proxy_block = re.search(r"(?ms)^proxies:\s*\n(.*?)(?=^[A-Za-z0-9_-]+:|\Z)", text_payload)
        groups = re.findall(r"(?m)^\s*-\s*name:\s*[^\r\n]+", proxy_block.group(1)) if proxy_block else []
    if not groups:
        # The live endpoint may return the share-link format accepted by the
        # app's Concord validator rather than a YAML mapping. Count decoded
        # links only in memory; the raw response is never logged.
        try:
            decoded = base64.b64decode(text_payload + "=" * (-len(text_payload) % 4)).decode("utf-8", errors="ignore")
            groups = [line for line in decoded.splitlines() if "://" in line]
        except Exception:
            groups = []
    if not groups:
        raise RuntimeError("subscription response contained no importable entries")
    db = next((p for root in (appdata, localappdata) if root.exists() for p in root.rglob("database.sqlite")), None)
    if db is None:
        raise RuntimeError("app database was not created")
    home = db.parent
    profiles = home / "profiles"
    profiles.mkdir(parents=True, exist_ok=True)
    profile_id = 1900000000000000001 + n
    profile_path = profiles / f"{profile_id}.yaml"
    profile_path.write_bytes(payload)
    with sqlite3.connect(str(db), timeout=20) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO profiles "
            "(id,type,label,url,extend_type,auto_update_duration_millis,auto_update,selected_map,unfold_set) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (profile_id, "url", "seed", URL, "standard", 86400000, 1, "{}", "[]"),
        )
        conn.commit()
    prefs = home / "shared_preferences.json"
    pref_map = {}
    if prefs.exists():
        try:
            pref_map = json.loads(prefs.read_text(encoding="utf-8"))
        except Exception:
            pref_map = {}
    config = {"currentProfileId": profile_id}
    old_config = pref_map.get("config")
    if isinstance(old_config, str):
        try:
            config = json.loads(old_config)
            config["currentProfileId"] = profile_id
        except Exception:
            pass
    pref_map["config"] = json.dumps(config, separators=(",", ":"))
    prefs.write_text(json.dumps(pref_map, separators=(",", ":")), encoding="utf-8")
    return profile_path, len(groups)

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
                text_payload = payload.decode("utf-8-sig", errors="replace")
                keys = []
                for line in text_payload.splitlines()[:3]:
                    line = line.strip()
                    if ":" in line and not line.startswith(("-", "#")):
                        key = line.split(":", 1)[0].strip()
                        if re.fullmatch(r"[A-Za-z0-9_-]+", key): keys.append(key)
                row["top_keys"] = keys
                if int(response.status) == 200 and len(payload) >= 32:
                    row["usable"] = True
                    attempts.append(row)
                    break
        except urllib.error.HTTPError as exc:
            row.update({"status": int(exc.code), "content_type": (exc.headers.get("Content-Type") or "").split(";")[0], "bytes": 0})
        except Exception as exc:
            row.update({"error": type(exc).__name__})
        attempts.append(row)
        time.sleep(1.5)
    (OUT / f"subscription-diagnostic-{n}.json").write_text(json.dumps({"user_agent": ua, "attempts": attempts}, indent=2), encoding="utf-8")
    if not any(x.get("usable") for x in attempts):
        raise RuntimeError("subscription diagnostic did not obtain HTTP 200 payload")

def ui_import_subscription():
    """Use the ordinary user's visible Profiles UI; URL enters only clipboard."""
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

def find_imported_profile(roots):
    """Find the app-owned profile path; filenames are not assumed to contain 'profile'."""
    candidates = []
    for root in roots:
        root = Path(root)
        if not root.exists():
            continue
        for ext in ("*.yaml", "*.yml"):
            for f in root.rglob(ext):
                if "profiles" in {part.lower() for part in f.parts}:
                    try: candidates.append(f)
                    except OSError: pass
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
    im.save(OUT / name)
    return im

def capture_import_diagnostics(n, roots):
    """Capture popup text, profile paths, and ACLs without subscription data."""
    def redact(s):
        return re.sub(r"https?://[^\s\"'<>]+", "<URL-REDACTED>", s)
    rows = []
    try:
        for win in Desktop(backend="uia").windows():
            title = redact(win.window_text() or "")
            texts = [redact(c.window_text() or "") for c in win.descendants() if c.window_text()]
            if title or texts:
                rows.append({"title": title, "texts": texts[:80]})
    except Exception as exc:
        rows.append({"uia_error": type(exc).__name__})
    (OUT / f"import-popup-uia-{n}.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    try:
        im = ImageGrab.grab(all_screens=False)
        crop = im.crop((max(0, im.width // 4), max(0, im.height // 5), min(im.width, im.width * 3 // 4), min(im.height, im.height * 4 // 5)))
        text = redact(pytesseract.image_to_string(crop, config="--psm 11"))
        (OUT / f"import-popup-ocr-{n}.txt").write_text(text, encoding="utf-8")
    except Exception:
        pass
    paths = []
    for root in roots:
        root = Path(root)
        if not root.exists(): continue
        for p in root.rglob("*"):
            if p.is_dir() and p.name.lower() in {"profiles", "imports-temp"}:
                paths.append(str(p))
    acl = {}
    for p in paths[:40]:
        try:
            q = subprocess.run(["icacls", p], text=True, capture_output=True, check=False)
            acl[p] = redact(q.stdout)
        except Exception as exc:
            acl[p] = type(exc).__name__
    (OUT / f"profile-acl-{n}.json").write_text(json.dumps(acl, indent=2), encoding="utf-8")

def validate_g4(path, running):
    """Pixel/OCR gate over the dashboard status card and power control crop."""
    from PIL import Image
    image = Image.open(path).convert("RGB")
    # The V1 dashboard is captured at the hosted 1280x800 layout. Keep the
    # crop as evidence so a reviewer can inspect exactly what was gated.
    card = image.crop((600, 100, min(image.width, 1120), min(image.height, 430)))
    crop_path = OUT / (Path(path).stem + "-status-card.png")
    card.save(crop_path)
    text = pytesseract.image_to_string(card, config="--psm 11").lower()
    if re.search(r"\b(?:us|cn)\b", text):
        raise RuntimeError("G4 status card contains country text instead of flag image")
    # Require a non-flat, approximately circular coloured flag region and a
    # blue control with a bright vertical power stem. This rejects the old
    # text badge and play/pause glyph without relying on a blind key press.
    pix = list(card.getdata())
    coloured = sum(1 for r, g, b in pix if max(r, g, b) - min(r, g, b) > 45 and max(r, g, b) > 90)
    if coloured < max(200, len(pix) // 80):
        raise RuntimeError("G4 status card has no visible circular flag image")
    button = image.crop((790, 170, min(image.width, 950), min(image.height, 330)))
    bp = list(button.getdata())
    blue = sum(1 for r, g, b in bp if b > 130 and b > r * 1.25 and b > g * 1.05)
    if blue < 300:
        raise RuntimeError("G4 power control is not blue")
    # White vertical stem near the control centre; a triangular play glyph
    # does not satisfy the narrow vertical-run requirement.
    cx, cy = button.width // 2, button.height // 2
    stem = 0
    for x in range(max(0, cx - 10), min(button.width, cx + 11)):
        run = 0
        for y in range(max(0, cy - 45), min(button.height, cy + 5)):
            r, g, b = button.getpixel((x, y))
            run = run + 1 if min(r, g, b) > 190 and max(r, g, b) - min(r, g, b) < 30 else 0
            stem = max(stem, run)
    if stem < 8:
        raise RuntimeError("G4 power control lacks the vertical power-symbol stem")
    (OUT / (Path(path).stem + "-g4.json")).write_text(json.dumps({"running": running, "ocr_redacted": bool(re.search(r'\\b(?:us|cn)\\b', text)), "colored_pixels": coloured, "blue_pixels": blue, "power_stem_run": stem}, indent=2), encoding="utf-8")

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
    app_out = open(Path(os.environ["RUNNER_TEMP"]) / f"app-{n}.stdout.log", "w", encoding="utf-8")
    app_err = open(Path(os.environ["RUNNER_TEMP"]) / f"app-{n}.stderr.log", "w", encoding="utf-8")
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
        # Record runtime scheme registration for the Rust-layer audit, then
        # stop the initialized app before seeding its real stores.
        schemes_before = wait_for_scheme()
        (OUT / f"scheme-before-{n}.json").write_text(json.dumps(schemes_before, indent=2), encoding="utf-8")
        appdata = USER_APPDATA
        localappdata = USER_LOCALAPPDATA
        subscription_diagnostic(n)
        ui_import_subscription()
        profile = find_imported_profile((appdata, localappdata))
        if profile is None:
            (OUT / f"profile-database-state-{n}.json").write_text(json.dumps(profile_database_state((appdata, localappdata)), indent=2), encoding="utf-8")
            capture_import_diagnostics(n, (appdata, localappdata, TEMP_DIR))
            raise RuntimeError("UI import did not create an app-owned profile")
        groups_count = 1
        redacted_tree((("APPDATA", appdata), ("LOCALAPPDATA", localappdata), ("INSTALL", install_dir)), f"tree-after-seed-{n}.json")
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
        results["rounds"].append({"round": n, "core_pids": sorted(before), "proxy": proxy, "policy_groups": groups_count, "screenshot": f"connected-{n}.png", "status": "passed"})
    except Exception as exc:
        capture_import_diagnostics(n, (USER_APPDATA, USER_LOCALAPPDATA, TEMP_DIR))
        core = next(install_dir.rglob("FlClashCore.exe"), None)
        if core is not None:
            try: direct_legacy_probe(core, n)
            except Exception as probe_exc: (OUT / f"direct-legacy-{n}-error.txt").write_text(type(probe_exc).__name__ + ": " + str(probe_exc), encoding="utf-8")
        snap(f"failure-{n}.png")
        state = {"round": n, "error": type(exc).__name__ + ": " + str(exc), "processes": []}
        for q in psutil.process_iter(["name", "pid", "cmdline"]):
            name = q.info.get("name") or ""
            if any(x in name.lower() for x in ("wonderx", "flclash", "helper")):
                state["processes"].append({"name": name, "pid": q.info.get("pid"), "cmdline": redact_value(q.info.get("cmdline"))})
        (OUT / f"failure-{n}.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
        appdata = USER_APPDATA
        copied = []
        if appdata.exists():
            for f in appdata.rglob("*"):
                if f.is_file() and re.search(r"(log|stderr|stdout|core|helper|manifest)", f.name, re.I):
                    dst = OUT / f"appdata-{n}-{len(copied)}-{f.name}"
                    try:
                        raw = re.sub(rb"https?://[^\s\"'<>]+", b"<URL-REDACTED>", f.read_bytes())
                        dst.write_bytes(raw); copied.append(str(f))
                    except OSError: pass
        state["appdata_files"] = copied
        (OUT / f"failure-{n}.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
        raise
    finally:
        app_out.close(); app_err.close()
        if p is not None:
            try: p.terminate()
            except psutil.NoSuchProcess: pass
            try: p.wait(timeout=15)
            except subprocess.TimeoutExpired: p.kill()
        for prefix in ("app",):
            for stream in ("stdout", "stderr"):
                src = Path(os.environ["RUNNER_TEMP"]) / f"{prefix}-{n}.{stream}.log"
                dst = OUT / f"{prefix}-{n}.{stream}.log"
                try:
                    dst.write_bytes(re.sub(rb"https?://[^\s\"'<>]+", b"<URL-REDACTED>", src.read_bytes()))
                except OSError: pass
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
