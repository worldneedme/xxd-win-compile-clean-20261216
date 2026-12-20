"""Hosted-only Android x86_64 0.9.6 acceptance; raw screenshots are evidence."""
import argparse, hashlib, json, os, re, subprocess, time
from pathlib import Path
from PIL import Image

PKG = "com.follow.clash"
ACT = f"{PKG}/{PKG}.MainActivity"
CHINESE = re.compile(r"[\u3400-\u9fff]")
ISO = re.compile(r"^[A-Z]{2}$")

def adb(*args, timeout=30):
    return subprocess.run(["adb", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout, check=False)

def ui():
    r = adb("exec-out", "uiautomator", "dump", "/dev/tty", timeout=30)
    raw = r.stdout.decode("utf-8", "replace")
    a, b = raw.find("<hierarchy"), raw.rfind("</hierarchy>")
    if a < 0 or b < a: raise RuntimeError("UI hierarchy unavailable")
    import xml.etree.ElementTree as ET
    root = ET.fromstring(raw[a:b+12]); rows = []
    for n in root.iter():
        text, desc = n.attrib.get("text", ""), n.attrib.get("content-desc", "")
        bounds = n.attrib.get("bounds", "")
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
        if m:
            rows.append({"text": text, "desc": desc, "class": n.attrib.get("class", ""),
                         "clickable": n.attrib.get("clickable") == "true",
                         "enabled": n.attrib.get("enabled", "true") == "true",
                         "b": tuple(map(int, m.groups()))})
    return rows

def tap(row):
    l,t,r,b = row["b"]
    adb("shell", "input", "tap", str((l+r)//2), str((t+b)//2), timeout=15)

def application_pids():
    r = adb("shell", "pidof", PKG, timeout=10)
    values = r.stdout.decode("ascii", "replace").split()
    return [x for x in values if x.isdigit()] if r.returncode == 0 else []

def find_label(labels, timeout=20):
    end = time.time()+timeout
    while time.time() < end:
        rows = ui()
        for row in rows:
            if row["enabled"] and (row["text"] in labels or row["desc"] in labels):
                return row
        time.sleep(.5)
    raise RuntimeError("required fixed UI label unavailable")

def tap_label(labels, timeout=20):
    row = find_label(set(labels), timeout); tap(row); return row

def launch():
    if adb("shell", "pm", "path", "com.google.android.marvin.talkback", timeout=15).returncode == 0:
        adb("shell", "settings", "put", "secure", "accessibility_enabled", "1", timeout=10)
        adb("shell", "settings", "put", "secure", "enabled_accessibility_services",
            "com.google.android.marvin.talkback/.TalkBackService", timeout=10)
    adb("shell", "am", "start", "-W", "-n", ACT, timeout=30)

def wait_process():
    end = time.time()+30
    while time.time() < end:
        if application_pids(): return
        time.sleep(1)
    raise RuntimeError("application process did not remain alive")

def dismiss_startup():
    for _ in range(8):
        rows = ui()
        clicked = False
        for row in rows:
            if row["enabled"] and row["text"] in {"同意", "允许", "继续", "确定", "开始使用", "跳过"}:
                tap(row); clicked = True; time.sleep(1); break
        if not clicked: break
    # The first-run consent sheet in some hosted images has localized text not
    # in the fixed label allowlist. Its final action is the lowest enabled
    # button; tap only that bounded control and re-read the hierarchy.
    rows = ui()
    buttons = [x for x in rows if x["enabled"] and x["clickable"] and
               ("Button" in x["class"] or "button" in x["desc"].lower())]
    if buttons:
        tap(sorted(buttons, key=lambda x: (x["b"][3], x["b"][2]))[-1]); time.sleep(2)

def input_url(url):
    rows = ui(); fields = [x for x in rows if x["class"].endswith("EditText")]
    if not fields: raise RuntimeError("subscription URL field unavailable")
    tap(fields[0]); time.sleep(.2)
    adb("shell", "input", "text", url.replace("%", "%25").replace(" ", "%s"), timeout=20)
    for labels in (("导入", "提交", "确定"), ("Import", "Submit", "Confirm")):
        try: tap_label(labels, 8); return
        except RuntimeError: pass
    raise RuntimeError("subscription submit control unavailable")

def import_profile(url):
    dismiss_startup()
    tap_label(("配置文件", "配置", "Profiles"))
    tap_label(("添加配置", "Add profile"))
    tap_label(("链接", "Link", "订阅"))
    input_url(url)
    end = time.time()+45
    while time.time() < end:
        rows = ui()
        if any(CHINESE.search(x["text"]) and x["text"] not in {"配置文件", "添加配置"} for x in rows):
            return
        time.sleep(1)
    raise RuntimeError("imported profile did not appear")

def dashboard():
    try: tap_label(("仪表盘", "首页", "Dashboard"), 10)
    except RuntimeError: pass
    time.sleep(2)

def select_chinese(which):
    tap_label(("代理", "Proxies"), 15)
    end = time.time()+20
    while time.time() < end:
        rows = ui()
        candidates = [x for x in rows if x["clickable"] and x["enabled"] and CHINESE.search(x["text"])
                      and x["text"] not in {"代理", "配置", "配置文件", "添加配置"}]
        if len(candidates) > which:
            tap(candidates[which]); time.sleep(2); return {"candidate_count": len(candidates), "selected_index": which}
        time.sleep(.5)
    raise RuntimeError("fewer than two clickable Chinese nodes visible")

def proxy_country():
    for target in ("http://www.gstatic.com/generate_204", "https://www.cloudflare.com/cdn-cgi/trace"):
        r = adb("shell", "curl", "-sS", "--max-time", "25", "-x", "http://127.0.0.1:7890", target, timeout=35)
        text = r.stdout.decode("utf-8", "replace")
        if "cdn-cgi/trace" in target:
            m = re.search(r"(?m)^loc=([A-Za-z]{2})\s*$", text)
            if m: return m.group(1).upper()
        elif r.returncode == 0:
            pass
    raise RuntimeError("proxy country probe failed")

def flag_codes():
    return {v.upper() for x in ui() for v in (x["text"], x["desc"]) if ISO.fullmatch(v.upper())}

def screenshot(path):
    r = adb("exec-out", "screencap", "-p", timeout=30)
    if r.returncode != 0 or not r.stdout.startswith(b"\x89PNG"): raise RuntimeError("screenshot failed")
    Path(path).write_bytes(r.stdout)

def theme(dark):
    adb("shell", "cmd", "uimode", "night", "yes" if dark else "no", timeout=15)
    adb("shell", "am", "force-stop", PKG, timeout=15); launch(); time.sleep(2); dismiss_startup()

def power_row():
    rows = ui()
    for x in rows:
        if x["text"] in {"启动", "停止", "Start", "Stop", "运行中", "未运行"} or x["desc"] in {"启动", "停止", "Start", "Stop"}:
            return x
    raise RuntimeError("official power semantics unavailable")

def power(on):
    row = power_row()
    if on and row["text"] in {"停止", "Stop", "运行中"}: return row
    if not on and row["text"] in {"启动", "Start", "未运行"}: return row
    tap(row); time.sleep(8 if on else 5); return power_row()

def dark_check(path, dark):
    im = Image.open(path).convert("RGB"); pix = list(im.crop((0,0,min(160,im.width),min(160,im.height))).getdata())
    lum = sum((r*299+g*587+b*114)//1000 for r,g,b in pix)//len(pix)
    if dark and lum > 145: raise RuntimeError("dark theme gate failed")
    if not dark and lum < 100: raise RuntimeError("light theme gate failed")

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--apk",required=True); ap.add_argument("--url",required=True); ap.add_argument("--out",required=True); args=ap.parse_args()
    out=Path(args.out); out.mkdir(parents=True,exist_ok=True)
    installed=adb("install", "-r", args.apk, timeout=180)
    if installed.returncode: raise RuntimeError("APK installation failed")
    launch()
    # TalkBack's first-run notification prompt is a system sheet on Android 15;
    # dismiss its fixed lower action before reading the app hierarchy.
    adb("shell", "input", "tap", "540", "1470", timeout=15); time.sleep(2)
    wait_process()
    screenshot(out/"startup.png"); dismiss_startup(); import_profile(args.url)
    results=[]
    for dark, prefix, node_index in ((False,"light",0),(True,"dark",1)):
        theme(dark); dashboard(); selected=select_chinese(node_index); dashboard()
        idle=out/f"{prefix}-idle.png"; screenshot(idle); dark_check(idle,dark)
        running=power(True); time.sleep(2); country=proxy_country(); codes=flag_codes()
        if country not in codes: raise RuntimeError("official CountryFlag ISO label did not match exit country")
        runshot=out/f"{prefix}-running.png"; screenshot(runshot); dark_check(runshot,dark)
        power(False)
        results.append({"theme":"dark" if dark else "light","node":selected,"country":country,"flag_iso":country,"screenshots":[idle.name,runshot.name],"running_semantics":running["text"] or running["desc"]})
    (out/"acceptance.json").write_text(json.dumps({"status":"passed","platform":"android/x86_64","source_run":os.environ.get("SOURCE_RUN"),"rounds":results},ensure_ascii=False,indent=2))

if __name__ == "__main__": main()
