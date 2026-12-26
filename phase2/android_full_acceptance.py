"""Hosted-only Android x86_64 0.9.6 acceptance; raw screenshots are evidence."""
import argparse, hashlib, json, os, re, subprocess, time, urllib.parse
from pathlib import Path
from PIL import Image

PKG = "com.follow.clash"
ACT = f"{PKG}/{PKG}.MainActivity"
LINK_ACT = f"{PKG}/{PKG}.QuickActionActivity"
CHINESE = re.compile(r"[\u3400-\u9fff]")
ISO = re.compile(r"^[A-Z]{2}$")
OUT = Path(".")

def adb(*args, timeout=30):
    return subprocess.run(["adb", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout, check=False)

def ui():
    raw = ""
    a = b = -1
    # Flutter can briefly invalidate the hierarchy while the VIEW deep link
    # is being delivered. Retry the existing fixed-label read; no new
    # selector or pixel inference is introduced.
    for _ in range(6):
        r = adb("exec-out", "uiautomator", "dump", "/dev/tty", timeout=30)
        raw = r.stdout.decode("utf-8", "replace")
        a, b = raw.find("<hierarchy"), raw.rfind("</hierarchy>")
        if a >= 0 and b >= a: break
        adb("shell", "uiautomator", "dump", "/sdcard/window.xml", timeout=30)
        saved = adb("exec-out", "cat", "/sdcard/window.xml", timeout=30)
        raw = saved.stdout.decode("utf-8", "replace")
        a, b = raw.find("<hierarchy"), raw.rfind("</hierarchy>")
        if a >= 0 and b >= a: break
        time.sleep(.5)
    if a < 0 or b < a: raise RuntimeError("UI hierarchy unavailable")
    import xml.etree.ElementTree as ET
    root = ET.fromstring(raw[a:b+12]); rows = []
    for n in root.iter():
        text, desc = n.attrib.get("text", ""), n.attrib.get("content-desc", "")
        bounds = n.attrib.get("bounds", "")
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
        if m:
            rows.append({"text": text, "desc": desc, "package": n.attrib.get("package", ""),
                         "class": n.attrib.get("class", ""),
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

def verify_android_layout():
    size = adb("shell", "wm", "size", timeout=15).stdout.decode("utf-8", "replace").strip()
    density = adb("shell", "wm", "density", timeout=15).stdout.decode("utf-8", "replace").strip()
    api = adb("shell", "getprop", "ro.build.version.sdk", timeout=15).stdout.decode("ascii", "replace").strip()
    model = adb("shell", "getprop", "ro.product.model", timeout=15).stdout.decode("utf-8", "replace").strip()
    device = adb("shell", "getprop", "ro.product.device", timeout=15).stdout.decode("utf-8", "replace").strip()
    avd = os.environ.get("AVD_DEVICE", "")
    expected_api = os.environ.get("AVD_API", "")
    state = {"wm_size": size, "wm_density": density, "api": api,
             "model": model, "device": device, "avd_device": avd,
             "expected_api": expected_api,
             "layout_match": "1080x2400" in size and api == "35" and
                             avd in {"pixel_6", "native_arm_container"} and expected_api == "35"}
    (OUT / "android-layout.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
    if not state["layout_match"]:
        raise RuntimeError("Android hosted layout mismatch; fixed coordinates disabled")

def profile_gate_state(rows):
    excluded = {"Profile", "Profiles", "Add profile", "Proxy group", "Dashboard", "Home"}
    add_visible = any(x["enabled"] and (x["text"] in {"Add profile", "添加配置", "添加订阅"} or
                                        x["desc"] in {"Add profile", "添加配置", "添加订阅"}) for x in rows)
    candidates = [x for x in rows if x["enabled"] and x["clickable"] and
                  1600 <= x["b"][1] <= 2110 and x["text"].strip() and
                  x["text"].strip() not in excluded]
    marker_text = "|".join(sorted(x["text"].strip() for x in candidates))
    return {"add_profile_visible": add_visible, "card_candidate_count": len(candidates),
            "marker_hash": hashlib.sha256(marker_text.encode()).hexdigest(),
            "marker": bool(candidates) and not add_visible}

def control_storage_meta():
    result = adb("shell", "find", f"/data/user/0/{PKG}", "-type", "f", "-size", "+0c", timeout=15)
    names = result.stdout.decode("utf-8", "replace").splitlines()
    return {"scan_returncode": result.returncode,
            "profile_file_count": sum(bool(re.search(r"/profiles/[^/]+[.]ya?ml$", x)) for x in names),
            "database_file_count": sum(x.endswith("/database.sqlite") for x in names)}

def first_intent_import(before, elapsed_ms):
    deadline = time.monotonic() + 120
    confirmed = False
    labels = {"ok", "yes", "confirm", "create", "确定", "确认", "创建"}
    while time.monotonic() < deadline:
        if not confirmed:
            rows = ui()
            actions = [x for x in rows if x["clickable"] and x["enabled"] and
                       (x["text"] or x["desc"]).strip().lower() in labels]
            if len(actions) == 1 and foreground_app() and control_ui_meta()["add_profile_dialog_visible"]:
                tap(actions[0])
                confirmed = True
                print("first_intent_confirmation=clicked", flush=True)
        storage = control_storage_meta()
        saved = (confirmed and storage["scan_returncode"] == 0 and
                 storage["profile_file_count"] > before["profile_file_count"] and
                 storage["database_file_count"] > 0)
        if saved:
            break
        time.sleep(1)
    report = {"status": "passed-first-attempt" if saved else "failed-first-attempt",
              "first_attempt_import": saved, "confirmation_attempts": int(confirmed),
              "launch_to_intent_ms": elapsed_ms, "storage": storage, "before": before,
              "ui": control_ui_meta()}
    (OUT / "profile-import-gate.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report), flush=True)
    if not saved:
        raise RuntimeError("Android first deep-link did not persist a new profile and database")

def control_logcat_meta():
    """Classify first-intent logcat without retaining text, URLs, or config."""
    result = adb("logcat", "-d", "-v", "brief", timeout=30)
    lines = result.stdout.decode("utf-8", "replace").splitlines()
    def count(pattern):
        rx = re.compile(pattern, re.I)
        return sum(bool(rx.search(line)) for line in lines)
    failure_categories = []
    for name, pattern in (
        ("parse", r"parse|yaml|json|decode|deserialize|validate|validation"),
        ("save", r"save|persist|database|sqlite|write.*profile|profile.*write"),
        ("timeout", r"timeout|timed out"),
    ):
        if count(pattern):
            failure_categories.append(name)
    if count(r"\bexception\b|\berror\b|\bfailed\b|\bfailure\b"):
        failure_categories.append("generic_error")
    failure_classes = []
    for line in lines:
        if re.search(r"(?i)(?:subscription\s+)?import\s+(?:failed|failure)", line):
            for token in re.findall(r"\b[A-Za-z][A-Za-z0-9_.-]*(?:Exception|Error|Failure)?\b", line):
                if token.lower() not in {"subscription", "import", "failed", "failure"}:
                    failure_classes.append(token)
                    break
    kernel_codes = sorted(set(re.findall(
        r"(?i)(?:concord|kernel|core)[^\n]{0,80}?(?:error|code|status)[=: ]+([A-Z][A-Z0-9_.-]+|\d+)",
        "\n".join(lines),
    )))
    return {
        "returncode": int(result.returncode),
        "line_count": len(lines),
        "activity_view_received": bool(count(r"android\.intent\.action\.VIEW|ACTION_VIEW")),
        "scheme_clash_seen": bool(count(r"clash(?::|[^a-z].*scheme)")),
        "dart_link_processing_count": count(r"app[_ -]?links|linkstream|initiallink|linkplugin|deep.?link|uri[_ -]?link"),
        "import_call_started_count": count(r"install-config|import.*profile|profile.*(import|create|save|add)"),
        "install_link_received_count": count(r"(?:link|uri|intent).{0,30}received|received.{0,30}(?:link|uri|intent)"),
        "queue_consumed_count": count(r"(?:queue|pending).{0,40}(?:consum|replay|process)|(?:consum|replay).{0,40}(?:queue|pending)"),
        "import_failure_classes": sorted(set(failure_classes))[:8],
        "kernel_error_codes": kernel_codes[:8],
        "failure_categories": failure_categories,
    }

def control_ui_meta():
    """Report only whether the Add profile label is in a dialog-like UI."""
    rows = ui()
    add = [x for x in rows if x["enabled"] and
           (x["text"].strip() == "Add profile" or x["desc"].strip() == "Add profile")]
    actions = [x for x in rows if x["enabled"] and
               (x["text"].strip() in {"OK", "Cancel", "Retry", "Confirm", "确定", "取消", "重试"} or
                x["desc"].strip() in {"OK", "Cancel", "Retry", "Confirm", "确定", "取消", "重试"})]
    return {
        "add_profile_label_visible": bool(add),
        "add_profile_dialog_visible": bool(add and actions),
        "action_control_count": len(actions),
    }

def wait_profile_import(timeout=45):
    end = time.time() + timeout
    last = profile_gate_state(ui())
    while time.time() < end:
        last = profile_gate_state(ui())
        if last["marker"]:
            last["status"] = "passed"
            (OUT / "profile-import-gate.json").write_text(json.dumps(last, indent=2), encoding="utf-8")
            return last
        time.sleep(1)
    last["status"] = "failed"
    (OUT / "profile-import-gate.json").write_text(json.dumps(last, indent=2), encoding="utf-8")
    raise RuntimeError("Android positive profile import gate failed")

def installer_ok(result):
    stdout = result.stdout.decode("utf-8", "replace")
    return result.returncode == 0 and bool(re.search(r"(?im)^\s*Success\s*$", stdout))

def install_with_fallback(apk):
    attempts = []
    installed = None
    for mode, options in (("streaming", ("-r",)), ("no_streaming", ("-r", "--no-streaming"))):
        installed = adb("install", *options, os.path.realpath(apk), timeout=180)
        attempts.append({"mode": mode, "returncode": int(installed.returncode),
                         "success_token": installer_ok(installed),
                         "stdout_length": len(installed.stdout),
                         "stdout_sha256": hashlib.sha256(installed.stdout).hexdigest(),
                         "stderr_length": len(installed.stderr),
                         "stderr_sha256": hashlib.sha256(installed.stderr).hexdigest()})
        if installer_ok(installed): break
        time.sleep(2)
    return installed, attempts

def launch_explicit_activity():
    cleared = adb("logcat", "-c", timeout=10)
    launched = adb("shell", "am", "start", "-W", "-n", ACT, timeout=30)
    return cleared, launched

def logcat_meta(pids):
    payload = b""
    for pid in pids:
        row = adb("logcat", "-d", "-v", "brief", "--pid", pid, timeout=25)
        payload += row.stdout + b"\n" + row.stderr
    text = payload.decode("utf-8", "replace")
    needles = {"fatal_exception":"FATAL EXCEPTION", "fatal_main":"FATAL EXCEPTION: main",
               "android_runtime":"AndroidRuntime", "sigsegv":"SIGSEGV", "sigabrt":"SIGABRT",
               "native_link_error":"UnsatisfiedLinkError", "flutter_error":"FlutterError",
               "concord_native":"libclash.so", "anr":"ANR in "}
    return {"scope":"application_pids", "process_count":len(pids),
            "line_count":len(text.splitlines()), "byte_count":len(payload),
            "sha256":hashlib.sha256(payload).hexdigest(),
            "signature_counts":{k:text.count(v) for k,v in needles.items() if v in text}}

def capture_full_crash_diagnostics(tag):
    rows = {}
    for name, args in {
        "logcat-all.txt": ("logcat", "-d", "-b", "all", "-v", "threadtime"),
        "activity-exit-info.txt": ("shell", "dumpsys", "activity", "exit-info"),
        "activity-state.txt": ("shell", "dumpsys", "activity", "activities"),
    }.items():
        result = adb(*args, timeout=60)
        path = OUT / f"{tag}-{name}"
        path.write_bytes(result.stdout + b"\n" + result.stderr)
        rows[name] = {"returncode": int(result.returncode), "bytes": path.stat().st_size,
                      "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    (OUT / f"{tag}-crash-diagnostics.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")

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

def tap_measured_android(x, y, name):
    # The hosted Pixel 6 / Android 35 layout is already recorded by the
    # repository's android_simplified.py handoff.  Use only those four
    # measured app-owned controls; this is not a locator sweep or a screen
    # search.  The caller still requires a real clickable profile row after
    # submission.
    adb("shell", "input", "tap", str(x), str(y), timeout=15)
    time.sleep(2)
    rows = ui()
    known = ("Dashboard", "Profiles", "Add profile", "Link", "Import", "Submit",
             "仪表盘", "配置文件", "添加配置", "链接", "导入", "提交")
    (OUT / f"import-stage-{name}.json").write_text(json.dumps({
        "stage": name,
        "known_label_visible": {label: any(x["enabled"] and
                                             (x["text"] == label or x["desc"] == label)
                                             for x in rows) for label in known},
        "edit_text_count": sum(x["class"].endswith("EditText") for x in rows),
        "clickable_rects": [{"bounds": list(x["b"]), "enabled": x["enabled"]}
                            for x in rows if x["clickable"] and x["enabled"]],
    }, ensure_ascii=False, indent=2), encoding="utf-8")

def launch():
    # Do not inject TalkBack/Android Accessibility Suite into the acceptance
    # device.  It is an unrelated process and on hosted Android 35 images it
    # can itself hang, producing an "Android Accessibility Suite isn't
    # responding" modal over the real V1 Dashboard and masking the client
    # crash/import result.  The harness uses adb UI hierarchy and fixed app
    # coordinates directly, so no external accessibility service is needed.
    return launch_explicit_activity()

def wait_process():
    end = time.time()+30
    while time.time() < end:
        if application_pids(): return
        time.sleep(1)
    raise RuntimeError("application process did not remain alive")

def foreground_app():
    r = adb("shell", "dumpsys", "activity", "activities", timeout=20)
    text = r.stdout.decode("utf-8", "replace")
    # Do not match stale task/history lines: only the current resumed activity
    # proves that V1 is actually the foreground app for a screenshot.
    current = [line for line in text.splitlines()
               if "mResumedActivity" in line or "topResumedActivity" in line]
    return any(PKG in line for line in current)

def ensure_foreground():
    # Keep the proven TalkBack/UIA path enabled.  A running PID can coexist
    # with the launcher, so explicitly reassert the activity before UIA.
    for _ in range(3):
        launch_explicit_activity()
        end = time.time() + 8
        while time.time() < end:
            if foreground_app(): return
            time.sleep(.5)
    raise RuntimeError("application activity did not reach foreground")

def recover_v1_foreground():
    # Fixed hosted-image taps can hand focus to Google Lens/assistant on some
    # Android 35 images. Close only those known external surfaces, then use
    # the app's explicit activity path before taking any evidence screenshot.
    for package in ("com.google.ar.lens", "com.google.android.googlequicksearchbox"):
        adb("shell", "am", "force-stop", package, timeout=15)
    # MainActivity can preserve the deep-link route inside the same task;
    # force-stop clears only that stale task/process, not app data or the
    # imported-profile database, then the explicit launch recreates Dashboard.
    adb("shell", "am", "force-stop", PKG, timeout=15)
    time.sleep(1)
    ensure_foreground()

def dismiss_startup():
    # The recovery sheet is posted after the first Flutter frame on hosted
    # Android; give it time to appear before inspecting/tapping it.
    time.sleep(3)
    for _ in range(8):
        rows = ui()
        clicked = False
        for row in rows:
            if row["enabled"] and row["text"] in {"同意", "允许", "继续", "确定", "开始使用", "跳过", "Confirm", "OK", "Dismiss", "Continue", "Allow", "Don't allow"}:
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
    # The release build's crash-recovery sheet is sometimes not exposed as a
    # clickable UIA node.  Its fixed Pixel hosted-image confirm action is
    # harmless on the Dashboard and must be dismissed before deep-link/UI work.
    if any("Launch did not finish" in (x["text"] or "") for x in rows):
        adb("shell", "input", "tap", "540", "1400", timeout=15); time.sleep(2)
    # Flutter's recovery modal is visible in screenshots but may expose no
    # text/clickable node at all. Its hosted Pixel Confirm action is stable;
    # tapping it once is harmless when the modal is absent (it lands on the
    # non-control Dashboard body) and clears the real blocking modal.
    for _ in range(3):
        adb("shell", "input", "tap", "540", "1405", timeout=15)
        adb("shell", "input", "keyevent", "66", timeout=15)
        time.sleep(1.5)

def input_url(url):
    rows = ui(); fields = [x for x in rows if x["class"].endswith("EditText")]
    fields = sorted(fields, key=lambda x: (x["b"][1], x["b"][0]))
    if len(fields) < 2: raise RuntimeError("subscription URL field unavailable")
    def field_meta(items):
        safe_hints = {"url", "name", "profile", "user agent", "subscription",
                      "链接", "名称", "配置", "订阅链接", "代理"}
        return [{"bounds": list(x["b"]), "nonempty": bool(x["text"].strip()),
                 "text_length": len(x["text"]),
                 "safe_hint": x["desc"].strip().lower() if x["desc"].strip().lower() in safe_hints else ""}
                for x in items
                if x["class"].endswith("EditText")]
    before = field_meta(rows)
    url_field = fields[1]
    tap(url_field); time.sleep(.2)
    typed = url.replace("%", "%25").replace(" ", "%s")
    for char in "&;|<>`$'\"\\#()!":
        typed = typed.replace(char, "\\" + char)
    adb("shell", "input", "text", typed, timeout=20)
    after_input = ui()
    input_meta = field_meta(after_input)
    actual = next((x["text"] for x in after_input if x["b"] == url_field["b"]), "")
    expected_len = len(url); field_len = len(actual)
    hash_match = hashlib.sha256(url.encode()).hexdigest() == hashlib.sha256(actual.encode()).hexdigest()
    if not hash_match:
        (OUT / "input-stage.json").write_text(json.dumps({
            "field_count": len(before), "field_tops": [x["b"][1] for x in fields],
            "url_field_top": url_field["b"][1], "expected_len": expected_len,
            "field_len": field_len, "sha256_match": False,
        }, indent=2), encoding="utf-8")
        raise RuntimeError("Android URL input hash mismatch")
    for labels in (("导入", "提交", "确定"), ("Import", "Submit", "Confirm")):
        try:
            label_set = set(labels)
            clickable = next((x for x in after_input
                              if x["enabled"] and x["clickable"] and
                              (x["text"] in label_set or x["desc"] in label_set)), None)
            if clickable is not None:
                tap(clickable)
            else:
                tap_label(labels, 8)
            time.sleep(2)
            post = ui()
            submit_attempts = ["clickable" if clickable is not None else "semantic"]
            if any(x["enabled"] and (x["text"] == "Submit" or x["desc"] == "Submit")
                   for x in post):
                adb("shell", "input", "keyevent", "66", timeout=15)
                time.sleep(2)
                post = ui()
                submit_attempts.append("enter")
            post_labels = ("Dashboard", "Profiles", "Add profile", "Submit", "Error", "Invalid",
                           "Required", "Failed", "Retry", "Cancel", "OK", "错误", "无效",
                           "必填", "失败", "重试", "取消", "确定")
            (OUT / "input-stage.json").write_text(json.dumps({
                "field_count": len(before), "before": before, "field_tops": [x["b"][1] for x in fields],
                "url_field_top": url_field["b"][1], "expected_len": expected_len,
                "field_len": field_len, "sha256_match": hash_match,
                "after_input": input_meta, "submit_attempts": submit_attempts,
                "post_submit": {"known_label_visible": {
                    label: any(x["enabled"] and (x["text"] == label or x["desc"] == label)
                               for x in post) for label in post_labels},
                    "edit_text_count": sum(x["class"].endswith("EditText") for x in post)},
            }, indent=2), encoding="utf-8")
            return
        except RuntimeError: pass
    # The same documented hosted Android form exposes its submit icon without
    # text; use the existing measured handoff coordinate as the final bounded
    # action and let the profile-row gate verify that it actually worked.
    tap_measured_android(900, 1850, "submit")
    (OUT / "input-stage.json").write_text(json.dumps({
        "field_count": len(before), "before": before, "field_tops": [x["b"][1] for x in fields],
        "url_field_top": url_field["b"][1], "expected_len": expected_len,
        "field_len": field_len, "sha256_match": hash_match,
        "after_input": input_meta, "submit": "fixed-coordinate",
    }, indent=2), encoding="utf-8")

def import_profile(url):
    """Use the app's Android LinkManager through ACTION_VIEW deep link."""
    dismiss_startup()
    deep_link = "clash://install-config?" + urllib.parse.urlencode({"url": url})
    # Deliver the cold-start VIEW intent to MainActivity. Reusing an already
    # running Flutter activity can drop the Android LinkPlugin message before
    # its MethodChannel is listening, which incorrectly falls into input_url.
    adb("shell", "am", "force-stop", PKG, timeout=15)
    time.sleep(2)
    single = os.environ.get("COLD_LINK_FIRST_ONLY") == "1" or os.environ.get("COLD_LINK_FULL") == "1"
    if single:
        before = control_storage_meta()
        if before["scan_returncode"]:
            raise RuntimeError("emulator app file metadata unavailable")
    intent_started = time.monotonic()
    launched = adb("shell", "am", "start", "-W", "-a",
                   "android.intent.action.VIEW", "-d", deep_link, "-n", ACT, timeout=30)
    launch_to_intent_ms = round((time.monotonic() - intent_started) * 1000)
    if launched.returncode != 0:
        raise RuntimeError("deep-link am start failed")
    if single:
        return first_intent_import(before, launch_to_intent_ms)
    # Re-deliver once after the cold-start Flutter listener has had time to
    # attach. This is still the same user deep link; it avoids losing the
    # initial Android intent during plugin/bootstrap startup.
    time.sleep(5)
    adb("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW",
        "-d", deep_link, "-n", ACT, timeout=30)
    end = time.time() + 12
    excluded = {"仪表盘", "首页", "代理", "配置", "配置文件", "设置",
                "Dashboard", "Home", "Proxies", "Profiles", "Settings",
                "Status", "Profile", "Add profile", "Proxy group", "Network speed",
                "Rule", "Global", "Direct", "Update", "Run time"}
    while time.time() < end:
        rows = ui()
        # Deep-link success is accepted only by the positive Profiles-card
        # gate; arbitrary enabled navigation text is never sufficient.
        if profile_gate_state(rows)["marker"]:
            state = profile_gate_state(rows); state["status"] = "passed-scheme"
            (OUT / "profile-import-gate.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
            return
        # Some Android 35 images resolve clash:// to MainActivity but omit the
        # initial intent from the Flutter plugin until the explicit component
        # is started. Re-send the same client-owned scheme with MainActivity.
        if time.time() + 40 > end:
            adb("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW",
                "-d", deep_link, "-n", LINK_ACT, timeout=30)
        time.sleep(1)
    # 0.9.6's proven hosted x86_64 path uses the app's own
    # Profiles -> Add profile -> Link flow. Keep the scheme attempt above as
    # regression evidence, but never treat arbitrary Dashboard text as an
    # imported profile and never use guessed coordinates for this fallback.
    # This hosted Flutter layout exposes the bottom navigation and the empty
    # profile flow as icon-only native buttons.  Reuse the repository's
    # measured Android handoff coordinates rather than guessing or sweeping:
    # Profiles (540,2260), Add profile (540,1378), Link (498,1378).
    # The scheme attempt can leave QuickActionActivity/deep-link handling in
    # front even when it did not create a profile. Reassert MainActivity before
    # using the app-owned measured flow; otherwise every tap lands on the wrong
    # full-screen activity and the empty Dashboard remains unchanged.
    adb("shell", "am", "force-stop", PKG, timeout=15)
    time.sleep(1)
    ensure_foreground()
    time.sleep(2)
    tap_measured_android(540, 2260, "profiles")
    tap_measured_android(540, 1378, "add-profile")
    tap_measured_android(498, 1378, "link")
    input_url(url)
    wait_profile_import()


def progress(stage):
    labels = {"dashboard", "proxies", "profiles", "add profile", "settings", "proxy group",
              "start", "stop", "confirm", "ok", "cancel", "allow", "yes", "no", "update",
              "run time", "running", "not running", "direct", "rule", "global", "filters",
              "connection request", "always allow", "error", "retry", "no proxy groups"}
    rows = []
    for x in ui():
        label = (x["text"] or x["desc"]).strip().lower()
        if not (label or x["clickable"]):
            continue
        rows.append([label if label in labels else ("CJK" if CHINESE.search(label) else "other"),
                     len(label), x["b"], x["clickable"]])
    data = {"stage": stage, "foreground": foreground_app(), "rows": rows[:90]}
    print("Android stage=" + stage, flush=True)
    (OUT / ("progress-" + stage + ".json")).write_text(json.dumps(data))

def verify_http_204():
    for _ in range(3):
        result = subprocess.run(["curl", "-fsS", "--max-time", "20", "--proxy",
            "http://127.0.0.1:17890", "--noproxy", "", "-o", "/dev/null",
            "-w", "%{http_code}", "https://www.gstatic.com/generate_204"],
            capture_output=True, timeout=25)
        if result.returncode or result.stdout.strip() != b"204":
            raise RuntimeError("three consecutive proxy 204 responses required")
    print("proxied_204=3", flush=True)

def dashboard():
    labels = ("仪表盘", "首页", "Dashboard", "Home")
    for _ in range(4):
        rows = ui()
        # A sidebar can expose Dashboard semantics while the visible page is
        # still the Filters editor. The visible page title wins: unwind it
        # before accepting any navigation label.
        if any(x["text"].strip().lower() in {"filters", "filter", "过滤器", "筛选"} for x in rows):
            adb("shell", "input", "keyevent", "4", timeout=15)
            time.sleep(1)
            continue
        if any(x["enabled"] and (x["text"] in labels or x["desc"] in labels) for x in rows):
            try:
                tap_label(labels, 5)
            except RuntimeError:
                pass
            time.sleep(2)
            return
        # Close a filter/rule editor or selector before retrying the fixed
        # Dashboard navigation. Never accept a non-dashboard page silently.
        adb("shell", "input", "keyevent", "4", timeout=15)
        time.sleep(1)
    raise RuntimeError("Dashboard page was not reachable after bounded back navigation")

def region(label):
    for code, words in (("SG","新加坡|狮城|🇸🇬"), ("JP","日本|东京|大阪|🇯🇵"), ("AU","澳大利亚|澳洲|悉尼|🇦🇺"),
            ("US","美国|洛杉矶|纽约|西雅图|🇺🇸"), ("HK","香港|🇭🇰"), ("TW","台湾|台北|🇹🇼"),
            ("DE","德国|法兰克福|🇩🇪"), ("CA","加拿大|🇨🇦"), ("GB","英国|伦敦|🇬🇧"),
            ("KR","韩国|首尔|🇰🇷"), ("NL","荷兰|🇳🇱")):
        if re.search(words, label):
            return code
    return None


def select_chinese(previous):
    tap_label(("代理组", "Proxy group", "代理", "Proxies"), 10)
    end = time.time() + 38
    candidates = {}
    page = 0
    opened = False
    while time.time() < end:
        rows = ui()
        if not opened and not candidates:
            headers = [x for x in rows if x["package"] == PKG and x["clickable"] and x["enabled"]
                       and 850 < x["b"][2] - x["b"][0] < 1030 and 90 < x["b"][3] - x["b"][1] < 170
                       and 255 <= x["b"][1] < 450 and CHINESE.search(x["text"] or x["desc"])]
            tiles = [x for x in rows if 350 <= x["b"][2]-x["b"][0] <= 500
                     and CHINESE.search(x["text"] or x["desc"])]
            if len(headers) == 1 and not tiles:
                tap(headers[0])
                opened = True
                time.sleep(2)
                progress("proxy-group-expanded")
                continue
        visible = {}
        for x in rows:
            l, t, r, b = x["b"]
            label = (x["text"] or x["desc"]).strip()
            if (x["package"] == PKG and x["clickable"] and x["enabled"]
                    and 350 <= r-l <= 500 and 165 <= b-t <= 280
                    and t >= 420 and b <= 2180 and CHINESE.search(label)):
                candidates[label] = x
                code = region(label)
                if code:
                    visible.setdefault(code, x)
        if candidates and previous is None:
            return {"candidate_count": len(candidates), "selection_method": "imported_default",
                    "page": page}
        if visible:
            print("Visible region codes", sorted(visible), flush=True)
            for code in ("SG","AU","JP","TW","DE","HK","US","CA","GB","KR","NL"):
                if code == previous or code not in visible:
                    continue
                tap(visible[code])
                time.sleep(2)
                return {"candidate_count": len(candidates), "target_region":code,
                        "selection_method":"visible_proxy_tile", "page":page}
        if len(candidates) and page < 4:
            adb("shell", "input", "swipe", "510", "1940", "510", "960", "600")
            page += 1
        time.sleep(1)
    progress("selector-missing-nodes")
    raise RuntimeError("no matching proxy tile in group")


def wait_for_proxy_listener(timeout=65):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        tables = adb("shell", "cat", "/proc/net/tcp", "/proc/net/tcp6")
        if tables.returncode:
            raise RuntimeError("could not inspect device listener state")
        listening = set()
        for line in tables.stdout.splitlines():
            parts = line.split()
            if len(parts) > 4 and parts[3] == b"0A":
                listening.add(int(parts[1].split(b":")[-1],16))
        ports = [p for p in (7890,7891,7892,7893,1080) if p in listening]
        print("active device proxy ports", ports, flush=True)
        for device_port in ports:
            adb("forward", "--remove", "tcp:17890", timeout=15)
            if adb("forward", "tcp:17890", f"tcp:{device_port}",timeout=15).returncode:
                raise RuntimeError("adb proxy forwarding failed")
            probe = subprocess.run(["curl", "-4", "-sS", "--connect-timeout", "10",
                "--max-time", "20", "--proxy", "http://127.0.0.1:17890", "--noproxy", "",
                "-o", "/dev/null", "-w", "%{http_connect}/%{http_code}",
                "https://www.gstatic.com/generate_204"], capture_output=True, timeout=25)
            code = probe.stdout.decode("ascii", "replace").strip()
            print("listener status",device_port,probe.returncode,code,flush=True)
            if probe.returncode == 0 and code == "200/204":
                return device_port
        time.sleep(2)
    screenshot(OUT / "power-failed.png")
    if ports:
        raise RuntimeError("proxy listening, no successful HTTPS 204 response")
    raise RuntimeError("device listener missing")


def proxy_country(preferred_port=None):
    # Keep the probe on the app's local mixed-port, but tolerate Android
    # toybox/curl differences and IPv6-first failures.  Record only redacted
    # transport metadata; the country still must come from the proxied body.
    probes = (
        ("http://www.gstatic.com/generate_204", False),
        ("https://www.cloudflare.com/cdn-cgi/trace", True),
        ("https://ipinfo.io/country", True),
        ("https://ifconfig.co/country-code", True),
    )
    evidence = []
    # Hosted Android API-35 images do not ship curl (adb shell returned 127).
    # Forward the app's actual device-local mixed port and use the runner's
    # curl; traffic still traverses the running V1 proxy, never a direct probe.
    ports = [preferred_port] if preferred_port else []
    ports += [p for p in (7890, 7891, 7892, 7893, 1080) if p not in ports]
    for device_port in ports:
        adb("forward", "--remove", "tcp:17890", timeout=15)
        adb("forward", "tcp:17890", f"tcp:{device_port}", timeout=15)
        for target, country_probe in probes:
            r = subprocess.run(["curl", "-4", "-sS", "--connect-timeout", "8",
                                "--max-time", "25", "--proxy", "http://127.0.0.1:17890",
                                "--noproxy", "", target], capture_output=True, timeout=35)
            text = r.stdout.decode("utf-8", "replace")
            row = {"target": target, "returncode": r.returncode,
                   "bytes": len(text), "sha256": hashlib.sha256(text.encode()).hexdigest()}
            evidence.append(row)
            if country_probe:
                m = re.search(r"(?m)^(?:loc|country|country_code|country-code)\s*[:=]?\s*([A-Za-z]{2})\s*$", text)
                if not m:
                    m = re.search(r"(?im)^\s*([A-Za-z]{2})\s*$", text)
                if r.returncode == 0 and m:
                    row["country_found"] = True
                    row["device_port"] = device_port
                    (OUT / "proxy-country-probe.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
                    return m.group(1).upper()
    (OUT / "proxy-country-probe.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    capture_full_crash_diagnostics("android-proxy-country-failure")
    raise RuntimeError("proxy country probe failed")

def require_exit_flag(country, prefix):
    attempts = []
    for step in range(14):
        rows = [x for x in ui() if x["package"] == PKG and
                45 <= x["b"][0] < 185 and 310 < x["b"][1] < 740 and
                x["b"][2] < 235 and x["b"][3] < 810]
        codes = sorted({v for x in rows for v in (x["text"], x["desc"])
                        if ISO.fullmatch(v)})
        buttons = [x for x in rows if x["clickable"] and x["enabled"] and
                   (x["text"] or x["desc"]).strip() in ("Retry","重试")]
        refresh = codes != [country] and step in (0, 4, 9) and len(buttons) == 1
        attempts.append(dict(codes=codes, refresh=refresh))
        (OUT / ("progress-" + prefix + "-badge.json")).write_text(json.dumps(
            dict(country=country, attempts=attempts)))
        if codes == [country]:
            print("Matched CountryFlag after", step, "polls", flush=True)
            return
        if refresh:
            tap(buttons[0])
        time.sleep(3)
    progress(prefix + "-flag-mismatch")
    raise RuntimeError("official CountryFlag ISO label did not match exit country")


def screenshot(path):
    r = adb("exec-out", "screencap", "-p", timeout=30)
    if r.returncode != 0 or not r.stdout.startswith(b"\x89PNG"): raise RuntimeError("screenshot failed")
    Path(path).write_bytes(r.stdout)

def theme(dark):
    adb("shell", "cmd", "uimode", "night", "yes" if dark else "no", timeout=15)
    adb("shell", "am", "force-stop", PKG, timeout=15); launch(); time.sleep(2); dismiss_startup()

def power_row():
    rows = ui()
    labels = {"启动", "停止", "Start", "Stop", "运行中", "未运行"}
    matches = [x for x in rows if x["text"] in labels or x["desc"] in {"启动", "停止", "Start", "Stop"}]
    clickable = [x for x in matches if x["enabled"] and x["clickable"]]
    if clickable:
        return clickable[0]
    # The r2 power control is fixed on the Dashboard in the hosted Pixel
    # layout. A matching non-clickable Flutter Text child is not safe to tap;
    # use the measured parent rectangle instead.
    return {"text": "Start", "desc": "", "b": (765, 480, 1000, 720), "fixed": True}

def power(on):
    row = power_row()
    if on and (row["text"] or row["desc"]) in {"停止", "Stop", "运行中"}: return row
    if not on and (row["text"] or row["desc"]) in {"启动", "Start", "未运行"}: return row
    tap(row); time.sleep(8 if on else 5); return power_row()


def wait_power_running(timeout=30):
    """Require the fixed Dashboard power control to confirm the click."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        row = power_row()
        if row["text"] in {"停止", "Stop", "运行中"} or row["desc"] in {"停止", "Stop"}:
            return {"text": row["text"], "desc": row["desc"]}
        time.sleep(1)
    progress("power-failed")
    screenshot(OUT / "power-failed.png")
    signatures = ("VpnService", "Cannot create interface", "Permission denied",
                  "Operation not permitted", "Cannot set address", "Cannot set mtu",
                  "No such file or directory", "Failed to establish", "Start failed",
                  "Legacy request failed", "startup failed", "app crashed", "native crash",
                  "FATAL EXCEPTION", "SecurityException", "UnsatisfiedLinkError", "TimeoutException")
    buf = adb("logcat","-d","-v","brief").stdout.lower()
    print("Power diagnostics", {k:buf.count(k.lower().encode()) for k in signatures},flush=True)
    (OUT / "power-state-failure.json").write_text(
        json.dumps({"stage": "power_state", "expected": ["Stop", "停止", "运行中"],
                    "observed": "start_or_unknown",
                    "application_pid_count": len(application_pids()),
                    "app_logcat": logcat_meta(application_pids())}, indent=2), encoding="utf-8")
    raise RuntimeError("Dashboard power state did not become running")


def write_dashboard_state(tag):
    rows = ui()
    power_labels = {"启动", "停止", "Start", "Stop", "运行中", "未运行"}
    visible_power = [
        {"text": x["text"], "desc": x["desc"], "clickable": x["clickable"], "enabled": x["enabled"]}
        for x in rows if x["text"] in power_labels or x["desc"] in power_labels
    ]
    (OUT / f"dashboard-state-{tag}.json").write_text(json.dumps({
        "dashboard_label_visible": any(x["text"] in {"仪表盘", "首页", "Dashboard", "Home"} or x["desc"] in {"仪表盘", "首页", "Dashboard", "Home"} for x in rows),
        "filters_title_visible": any(x["text"].strip().lower() in {"filters", "filter", "过滤器", "筛选"} for x in rows),
        "visible_power_labels": visible_power,
        "clickable_rects": [
            {"bounds": x["b"], "class": x["class"], "enabled": x["enabled"]}
            for x in rows if x["clickable"] and x["enabled"]
        ][:80],
        "application_pid_count": len(application_pids()),
    }, indent=2), encoding="utf-8")

def dark_check(path, dark):
    im = Image.open(path).convert("RGB"); pix = list(im.crop((0,0,min(160,im.width),min(160,im.height))).getdata())
    lum = sum((r*299+g*587+b*114)//1000 for r,g,b in pix)//len(pix)
    if dark and lum > 145: raise RuntimeError("dark theme gate failed")
    if not dark and lum < 100: raise RuntimeError("light theme gate failed")

def main(*, visual_control=False):
    ap=argparse.ArgumentParser(); ap.add_argument("--apk",required=True); ap.add_argument("--url",required=True); ap.add_argument("--out",required=True); args=ap.parse_args()
    global OUT
    out=Path(args.out); out.mkdir(parents=True,exist_ok=True); OUT = out
    if os.environ.get("COLD_LINK_FIRST_ONLY") == "1" or os.environ.get("COLD_LINK_FULL") == "1":
        native_arm = os.environ.get("AVD_DEVICE") == "native_arm_container"
        if native_arm:
            if (os.environ.get("GITHUB_ACTIONS") != "true" or
                    os.environ.get("ANDROID_SERIAL") != "127.0.0.1:15555" or
                    adb("shell", "getprop", "ro.product.cpu.abi").stdout.strip() != b"arm64-v8a"):
                raise RuntimeError("expected the runner-local ARM64 Android container")
        elif adb("shell", "getprop", "ro.kernel.qemu").stdout.strip() != b"1":
            raise RuntimeError("app metadata gate requires a hosted emulator")
        adb("root")
        if native_arm:
            time.sleep(3)
            adb("connect", os.environ["ANDROID_SERIAL"])
        adb("wait-for-device")
        if adb("shell", "id", "-u").stdout.strip() != b"0":
            raise RuntimeError("AVD does not support read-only app metadata inspection")
    installed, install_attempts = install_with_fallback(args.apk)
    if not installer_ok(installed):
        (out/"launch-failure.json").write_text(json.dumps({"stage":"install", "attempts":install_attempts}, indent=2))
        raise RuntimeError("APK installation failed")
    # Cold-start the just-installed app after clearing any crash-recovery or
    # stale profile state left by a previous hosted attempt.
    if os.environ.get("COLD_LINK_FULL") == "1":
        expected = b"versionName=0.9.6" if visual_control else b"versionName=0.9.7"
        if expected not in adb("shell", "dumpsys", "package", PKG).stdout:
            raise RuntimeError("overwrite install did not update the version")
        if PKG.encode() not in adb("shell", "cmd", "package", "resolve-activity", "--brief",
                "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER", PKG).stdout:
            raise RuntimeError("launcher entry missing")
    else:
        adb("shell", "pm", "clear", PKG, timeout=30)
    cleared, launched = launch()
    pids=[]; end=time.time()+30
    while time.time() < end:
        pids=application_pids()
        if pids: break
        time.sleep(1)
    launch_rows=[{"method":"explicit_activity", "returncode":int(launched.returncode),
                  "stdout_length":len(launched.stdout), "stdout_sha256":hashlib.sha256(launched.stdout).hexdigest(),
                  "stderr_length":len(launched.stderr), "stderr_sha256":hashlib.sha256(launched.stderr).hexdigest(),
                  "pid_visible":bool(pids)}]
    if not pids:
        monkey=adb("shell", "monkey", "-p", PKG, "1", timeout=30)
        time.sleep(3)
        pids=application_pids()
        launch_rows.append({"method":"monkey_package", "returncode":int(monkey.returncode),
                            "stdout_length":len(monkey.stdout), "stdout_sha256":hashlib.sha256(monkey.stdout).hexdigest(),
                            "stderr_length":len(monkey.stderr), "stderr_sha256":hashlib.sha256(monkey.stderr).hexdigest(),
                            "pid_visible":bool(pids)})
    if not pids:
        (out/"launch-failure.json").write_text(json.dumps({"stage":"process_visibility", "attempts":launch_rows,
            "logcat":logcat_meta([])}, indent=2))
        raise RuntimeError("application process did not remain alive after explicit and monkey launch")
    time.sleep(5)
    if not application_pids():
        # A first Flutter/native start can exit while Android is still
        # finishing the hosted image's accessibility setup. Reuse the proven
        # explicit-start path once, then the diagnostic's monkey fallback,
        # before classifying the launch as a real retention failure.
        recovered = False
        for method in ("explicit_activity_retry", "monkey_package_retry"):
            started = (launch_explicit_activity()[1] if method.startswith("explicit")
                       else adb("shell", "monkey", "-p", PKG, "1", timeout=30))
            time.sleep(3)
            retry_pids = application_pids()
            launch_rows.append({"method":method, "returncode":int(started.returncode),
                                "stdout_length":len(started.stdout), "stdout_sha256":hashlib.sha256(started.stdout).hexdigest(),
                                "stderr_length":len(started.stderr), "stderr_sha256":hashlib.sha256(started.stderr).hexdigest(),
                                "pid_visible":bool(retry_pids)})
            if retry_pids:
                time.sleep(5)
                if application_pids(): recovered = True; break
        if not recovered:
            (out/"launch-failure.json").write_text(json.dumps({"stage":"process_retention", "attempts":launch_rows,
                "logcat":logcat_meta(pids)}, indent=2))
            raise RuntimeError("application process was not retained after launch")
    ensure_foreground()
    time.sleep(2)
    verify_android_layout()
    screenshot(out/"startup.png"); dismiss_startup(); import_profile(args.url)
    if os.environ.get("COLD_LINK_FIRST_ONLY") == "1":
        # The control must stop at the first deep-link result; it must not
        # fall back to the in-app URL form or run downstream proxy gates.
        return
    results=[]
    for dark, prefix in ((False,"light"),(True,"dark")):
        progress(prefix + "-imported")
        theme(dark)
        progress(prefix + "-theme")
        dashboard()
        progress(prefix + "-select")
        if dark and not visual_control:
            tap_label(("Global", "全局"), 8)
            time.sleep(2)
        selected = select_chinese(results[0]["country"] if dark and not visual_control else None)
        print("Selection method", selected,flush=True)
        progress(prefix + "-selected")
        dashboard()
        if dark and not visual_control:
            current = []
            dashboard_deadline = time.time() + 20
            while time.time() < dashboard_deadline:
                current = sorted({code for x in ui() if x["package"] == PKG
                                  for code in (region(x["text"] or x["desc"]),) if code})
                if selected["target_region"] in current:
                    break
                time.sleep(1)
            print("Dashboard region codes",current,flush=True)
            if selected["target_region"] not in current:
                raise RuntimeError("chosen proxy not reflected on the dashboard")
        idle=out/f"{prefix}-idle.png"; screenshot(idle); dark_check(idle,dark)
        write_dashboard_state(prefix)
        running = power(True)
        progress(prefix + "-start")
        for step in range(4):
            rows = ui()
            prompts = [r for r in rows if r["package"] in {
                "com.google.android.permissioncontroller", "com.android.permissioncontroller",
                "com.android.vpndialogs", "com.android.systemui"} and
                (r["text"] or r["desc"]).strip().lower() in
                {"ok","确定","allow","允许","连接","connect"} and r["clickable"] and r["enabled"]]
            if len(prompts) != 1:
                break
            print("Android permission dialog=" + prompts[0]["package"], flush=True)
            tap(prompts[0])
            time.sleep(4)
            progress(prefix + "-permission-" + str(step))
        power_state = wait_power_running()
        screenshot(out / "power-active.png")
        progress(prefix + "-listener")
        ready_port = wait_for_proxy_listener()
        verify_http_204()
        country = proxy_country(ready_port)
        require_exit_flag(country, prefix)
        if proxy_country(ready_port) != country:
            raise RuntimeError("proxy exit changed during badge verification")
        runshot=out/f"{prefix}-running.png"; screenshot(runshot); dark_check(runshot,dark)
        power(False)
        stopped = power_row()
        if stopped.get("fixed") or (stopped["text"] or stopped["desc"]) not in {"Start", "启动", "未运行"}:
            raise RuntimeError("power still on after stopping")
        logs = adb("logcat", "-d", "-v", "brief", "--pid", application_pids()[0])
        if logs.returncode or re.search(rb"Legacy request failed|startup failed|FATAL EXCEPTION|Unhandled Exception", logs.stdout, re.I):
            raise RuntimeError("client log gate failed")
        results.append({"theme":"dark" if dark else "light","node":selected,"country":country,"flag_iso":country,"proxy_ready_port":ready_port,"power_state":power_state,"screenshots":[idle.name,runshot.name],"running_semantics":running["text"] or running["desc"]})
    if visual_control:
        (out/"visual-control.json").write_text(json.dumps(dict(
            version="0.9.6", visual_control=True, rounds=results)))
        return
    if len({r["country"] for r in results}) < 2:
        raise RuntimeError("two distinct exit regions required")
    (out/"acceptance.json").write_text(json.dumps({"status":"passed","platform":"android/" + os.environ.get("APK_ABI","x86_64"),"device":os.environ.get("AVD_DEVICE"),"source_run":os.environ.get("SOURCE_RUN"),"rounds":results},ensure_ascii=False,indent=2))

if __name__ == "__main__": main()
