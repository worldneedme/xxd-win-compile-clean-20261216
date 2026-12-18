"""Win11 x64 G3/G4 harness.  It never prints the subscription value."""
import ctypes, hashlib, json, os, re, subprocess, sys, time
from pathlib import Path

import psutil
import pyautogui
import pytesseract
from PIL import ImageGrab, ImageDraw
from pywinauto import Desktop

URL = os.environ.get("SUBSCRIPTION_URL", "").strip()
SETUP = Path(sys.argv[1]).resolve()
OUT = Path(os.environ.get("EVIDENCE_DIR", "evidence")); OUT.mkdir(parents=True, exist_ok=True)
if not URL.startswith("https://"): raise SystemExit("subscription secret missing or not https")
_tesseract = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
if _tesseract.exists(): pytesseract.pytesseract.tesseract_cmd = str(_tesseract)
results = {"setup": str(SETUP.name), "rounds": []}

def snap(name):
    im = ImageGrab.grab(all_screens=False)
    im.save(OUT / name)
    return im

def ocr():
    im = ImageGrab.grab(all_screens=False)
    data = pytesseract.image_to_data(im, config="--psm 11", output_type=pytesseract.Output.DICT)
    return [(s.strip().lower(), int(data["left"][i]), int(data["top"][i]), int(data["width"][i]), int(data["height"][i])) for i,s in enumerate(data["text"]) if s.strip()]

def click_text(*patterns, timeout=20):
    end = time.time() + timeout
    pats = [re.compile(x, re.I) for x in patterns]
    while time.time() < end:
        for s,x,y,w,h in ocr():
            if any(p.fullmatch(s) or p.search(s) for p in pats):
                pyautogui.click(x+w//2, y+h//2); time.sleep(1); return s
        time.sleep(.5)
    raise RuntimeError("ocr target not found: " + ",".join(patterns))

def core_proc():
    return [p for p in psutil.process_iter(["name", "pid"]) if (p.info["name"] or "").lower() == "flclashcore.exe"]

def proxy_check():
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as k:
        enabled = int(winreg.QueryValueEx(k, "ProxyEnable")[0])
        server = str(winreg.QueryValueEx(k, "ProxyServer")[0]) if enabled else ""
    if not enabled or not server: raise RuntimeError("system proxy not enabled")
    host, port = (server.split(":", 1) + [""])[:2]
    if not port.isdigit(): raise RuntimeError("proxy port unavailable")
    p = subprocess.run(["curl.exe", "--silent", "--show-error", "--max-time", "20", "-x", f"http://{host}:{port}", "-o", os.devnull, "-w", "%{http_code}", "https://www.gstatic.com/generate_204"], text=True, capture_output=True)
    if p.stdout.strip() != "204": raise RuntimeError("proxy curl did not return 204")
    return {"server": server, "http": int(p.stdout.strip())}

def one_round(n):
    install_dir = Path(os.environ["RUNNER_TEMP"]) / f"gates-install-{n}"
    subprocess.run([str(SETUP), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/DIR={install_dir}"], check=True, timeout=180)
    exe = install_dir / "WONDERX-V1.exe"
    if not exe.exists():
        exe = next(install_dir.rglob("WONDERX-V1.exe"))
    helper = next(install_dir.rglob("WONDERX-V1-Helper.exe"), None)
    if helper is None: raise RuntimeError("Helper executable missing from setup installation")
    helper_out = open(OUT / f"helper-{n}.stdout.log", "w", encoding="utf-8")
    helper_err = open(OUT / f"helper-{n}.stderr.log", "w", encoding="utf-8")
    hi = subprocess.run([str(helper), "install", "--owner-pid", str(os.getpid())], cwd=helper.parent, stdout=helper_out, stderr=helper_err, timeout=30)
    (OUT / f"helper-{n}.install.txt").write_text(f"exit={hi.returncode}\n", encoding="utf-8")
    if hi.returncode != 0: raise RuntimeError("Helper service install failed")
    app_out = open(OUT / f"app-{n}.stdout.log", "w", encoding="utf-8")
    app_err = open(OUT / f"app-{n}.stderr.log", "w", encoding="utf-8")
    p = subprocess.Popen([str(exe)], cwd=exe.parent, stdout=app_out, stderr=app_err)
    try:
        time.sleep(8)
        click_text(r"add|profile|profiles")
        pyautogui.hotkey("ctrl", "a"); pyautogui.write(URL, interval=0.001); pyautogui.press("tab"); pyautogui.press("enter")
        time.sleep(12)
        click_text(r"start|connect|power|运行|启动")
        time.sleep(5)
        if not core_proc(): raise RuntimeError("FlClashCore.exe not running after subscription start")
        before = {q.pid: q.create_time() for q in core_proc()}
        time.sleep(30)
        if not all(q.is_running() for q in core_proc()): raise RuntimeError("FlClashCore.exe exited before 30 seconds")
        proxy = proxy_check()
        words = [s for s, *_ in ocr()]
        if not any(w in {"auto", "select", "proxy", "direct", "selector", "urltest"} for w in words):
            raise RuntimeError("policy group text not detected")
        # Disable loopback helper if present; do not suppress errors from evidence steps.
        subprocess.run(["taskkill", "/IM", "EnableLoopback.exe", "/F"], capture_output=True, check=False)
        image = snap(f"connected-{n}.png")
        results["rounds"].append({"round": n, "core_pids": sorted(before), "proxy": proxy, "screenshot": f"connected-{n}.png", "status": "passed"})
    except Exception as exc:
        snap(f"failure-{n}.png")
        state = {"round": n, "error": type(exc).__name__ + ": " + str(exc), "processes": []}
        for q in psutil.process_iter(["name", "pid", "cmdline"]):
            name = q.info.get("name") or ""
            if any(x in name.lower() for x in ("wonderx", "flclash", "helper")):
                state["processes"].append({"name": name, "pid": q.info.get("pid"), "cmdline": q.info.get("cmdline")})
        (OUT / f"failure-{n}.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
        appdata = Path(os.environ.get("APPDATA", ""))
        copied = []
        if appdata.exists():
            for f in appdata.rglob("*"):
                if f.is_file() and re.search(r"(log|stderr|stdout|core|helper|manifest)", f.name, re.I):
                    dst = OUT / f"appdata-{n}-{len(copied)}-{f.name}"
                    try: dst.write_bytes(f.read_bytes()); copied.append(str(f))
                    except OSError: pass
        state["appdata_files"] = copied
        (OUT / f"failure-{n}.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
        raise
    finally:
        app_out.close(); app_err.close(); helper_out.close(); helper_err.close()
        p.terminate();
        try: p.wait(timeout=15)
        except subprocess.TimeoutExpired: p.kill()
        subprocess.run(["taskkill", "/IM", "FlClashCore.exe", "/F"], capture_output=True, check=False)
        subprocess.run(["taskkill", "/IM", "WONDERX-V1-Helper.exe", "/F"], capture_output=True, check=False)
        subprocess.run(["cmd", "/c", "rmdir", "/s", "/q", str(install_dir)], capture_output=True, check=False)

for n in (1, 2, 3): one_round(n)
(OUT / "gates.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
print(json.dumps({"rounds": len(results["rounds"]), "status": "passed"}))
