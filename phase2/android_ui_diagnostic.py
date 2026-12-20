"""Redacted Android diagnostic; persists fixed labels and capture metadata only."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
import xml.etree.ElementTree as ET

FIXED = {
    "dashboard", "proxies", "proxy", "settings", "search", "import", "imports",
    "subscription", "subscriptions", "profile", "profiles", "start", "stop",
    "system proxy", "enhance", "more", "add", "add profile", "confirm", "cancel", "ok",
    "retry", "running", "not running", "dashboard", "proxies", "profiles",
    "首页", "代理", "设置", "搜索", "导入", "订阅", "配置", "配置文件", "启动", "停止",
    "系统代理", "增强", "更多", "添加", "添加配置", "确认", "取消", "确定", "重试",
    "运行中", "未运行", "仪表盘",
}
URL_RE = re.compile(r"(?i)(?:https?|ss|ssr|vmess|vless|trojan|hysteria2?|hy2|tuic)://")
RAW_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\|/(?:root|home|Users|tmp|var|private)/)")
# Only these fixed technical words may be reported from installer stderr.
# Paths, URLs, serials, package data, and arbitrary adb text remain withheld.
INSTALL_SAFE_TOKENS = frozenset("""
    adb error failed failure install installed streaming stream package apk
    device devices emulator emulators feature set get protocol fault closed
    connection connect cannot daemon server client host transport state
    eof unexpected eof invalid argument timeout timed out refused reset
    denied unauthorized offline online permission read write status length
    no not found one more than stat file directory system signature corrupt
    abort dead object null success performing push pkg data local tmp
    unknown option usage help version exception security shell java runtime
    abi abis native library libraries extract extracted extraction downgrade downgraded
    older newer current currently installed versioncode versionname code codes reason
    signature signatures certificate certificates match matches mismatch
    incompatible update existing exists same different sdk target minimum required
    invalid parse parser package permission permissions duplicate shared user uid
    null deprecated verify verification ignoring ignored res asset assets load loaded
    parsefailed bad manifest inconsistent unexpected packageparser inflate inflating
    binary xml line during installpackageli resources arsc compressed aligned
    alignment boundary
""".split())

INSTALL_STATUS_NAMES = {
    "-124": "INSTALL_PARSE_FAILED_RESOURCES_ARSC_COMPRESSED",
}


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def signatures(value):
    low = value.strip().lower()
    return sorted(s for s in FIXED if s in low)


def adb(*args, timeout=30):
    return subprocess.run(["adb", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          check=False, timeout=timeout)


def metadata(value):
    if not value:
        return None
    if URL_RE.search(value) or RAW_PATH_RE.search(value):
        raise RuntimeError("URL-like or path-like UI value withheld")
    row = {"length": len(value), "sha256": digest(value), "signatures": signatures(value)}
    if value.strip().lower() in FIXED:
        row["label"] = value.strip()
    return row


def installer_diagnostics(result):
    """Retain fixed error classes/codes and digests, never raw adb text."""
    stdout = result.stdout.decode("utf-8", "replace")
    stderr = result.stderr.decode("utf-8", "replace")
    combined = stdout + "\n" + stderr
    low = combined.lower()
    codes = sorted({code.upper() for code in re.findall(
        r"\bINSTALL_[A-Z0-9_]+", combined, re.IGNORECASE)})
    # Package-parser failures often contain nested brackets, so do not require
    # the outer Failure bracket to close immediately after the technical code.
    failure_codes = sorted({code.upper() for code in re.findall(
        r"\bFailure\s*\[\s*(INSTALL_[A-Z0-9_]+|-?\d+)", combined, re.IGNORECASE)})
    # adb failures before package manager returns an INSTALL_FAILED code need
    # classification too. Record only fixed signatures, never paths or text.
    signatures = {
        "multiple_devices": "more than one device/emulator",
        "no_devices": "no devices/emulators found",
        "device_not_found": "not found",
        "device_unauthorized": "device unauthorized",
        "device_offline": "device offline",
        "cannot_stat_apk": "cannot stat",
        "no_such_file": "no such file or directory",
        "permission_denied": "permission denied",
        "read_only": "read-only file system",
        "address_in_use": "address already in use",
        "feature_set_failure": "failed to get feature set",
        "connection_reset": "connection reset",
        "connection_refused": "connection refused",
        "connection_closed": "closed",
        "cannot_connect": "cannot connect",
        "protocol_error": "protocol error",
        "protocol_fault": "protocol fault",
        "unexpected_eof": "unexpected eof",
        "invalid_argument": "invalid argument",
        "timeout": "timed out",
        "signature_error": "signature",
        "corrupt_apk": "corrupt",
    }
    classes = sorted(name for name, needle in signatures.items() if needle in low)
    # Some adb/package-manager versions print a fixed natural-language reason
    # without an INSTALL_FAILED code. Classify only exact technical phrases;
    # never reconstruct or persist the surrounding output.
    phrase_classes = {
        "version_downgrade": ("version downgrade", "older version", "version code", "older than the currently installed", "currently installed version is newer"),
        "already_installed": ("already installed", "already exists"),
        "signature_mismatch": ("signatures do not match", "signature mismatch", "signatures mismatch", "update incompatible", "certificate mismatch"),
        "insufficient_storage": ("insufficient storage", "not enough space"),
        "incompatible_sdk": ("older sdk", "requires newer sdk", "minimum sdk", "minimum sdk version"),
        "native_library_error": ("native librar", "no matching abis", "failed to extract native"),
        "dexopt_error": ("dexopt",),
        "package_parse_error": ("failed to parse", "failed parse during installpackageli", "package parser", "packageparser", "invalid apk", "bad manifest", "no certificates", "inconsistent certificates", "bad package name"),
        "resources_arsc_alignment": ("resources.arsc", "resources arsc compressed", "resources arsc aligned"),
        "install_canceled": ("canceled by user", "cancelled by user"),
        "package_manager_died": ("package manager has died", "system server has died"),
    }
    classes = sorted(set(classes) | {name for name, phrases in phrase_classes.items()
                                    if any(phrase in low for phrase in phrases)})
    failure_bracket = re.search(r"(?i)\bFailure\s*\[([^\]\r\n]*)", combined)
    bracket_value = failure_bracket.group(1).strip() if failure_bracket else ""
    bracket_class = ("missing" if not failure_bracket else
                     "install_failed_code" if bracket_value.upper().startswith("INSTALL_") else
                     "numeric_code" if re.match(r"-?\d+(?::|\s|$)", bracket_value) else
                     "null" if bracket_value.lower() == "null" else "other")
    exception_classes = sorted(label for needle, label in {
        "java.lang.securityexception": "SecurityException",
        "java.lang.illegalargumentexception": "IllegalArgumentException",
        "java.lang.illegalstateexception": "IllegalStateException",
        "java.io.ioexception": "IOException",
        "android.content.pm.packagemanager": "PackageManagerException",
        "android.content.pm.packageparser": "PackageParserException",
        "packageparserexception": "PackageParserException",
    }.items() if needle in low)
    return {
        "returncode": int(result.returncode),
        "error_codes": codes,
        "failure_codes": failure_codes,
        "failure_status_names": sorted({INSTALL_STATUS_NAMES[code] for code in failure_codes if code in INSTALL_STATUS_NAMES}),
        "failure_bracket_class": bracket_class,
        "failure_bracket_length": len(bracket_value),
        "error_classes": classes,
        "exception_classes": exception_classes,
        "stdout_class": ("performing_streamed_install" if "performing streamed install" in low
                         else "performing_push_install" if "performing push install" in low
                         else "success" if re.search(r"(?im)^success$", stdout) else "other"),
        "stdout_line_count": len(stdout.splitlines()),
        "stdout_line_lengths": [len(line) for line in stdout.splitlines()],
        "stdout_token_classes": sorted(set(re.findall(r"[a-z][a-z0-9_-]+", stdout.lower())) & INSTALL_SAFE_TOKENS),
        "stderr_line_count": len(stderr.splitlines()),
        "stderr_has_adb_prefix": "adb:" in low,
        "stderr_token_classes": sorted(set(re.findall(r"[a-z][a-z0-9_-]+", stderr.lower())) & INSTALL_SAFE_TOKENS),
        "stderr_line_lengths": [len(line) for line in stderr.splitlines()],
        "stdout_length": len(result.stdout),
        "stdout_sha256": hashlib.sha256(result.stdout).hexdigest(),
        "stderr_length": len(result.stderr),
        "stderr_sha256": hashlib.sha256(result.stderr).hexdigest(),
    }


def launch_explicit_activity():
    """Launch the verified MainActivity and return only CompletedProcess objects."""
    cleared = adb("logcat", "-c", timeout=10)
    launched = adb("shell", "am", "start", "-W", "-n",
                   "com.follow.clash/com.follow.clash.MainActivity", timeout=30)
    return cleared, launched


def application_pids():
    """Return numeric app PIDs in memory; never persist identifiers or raw output."""
    result = adb("shell", "pidof", "com.follow.clash", timeout=10)
    values = result.stdout.decode("ascii", "replace").split()
    if result.returncode != 0 or not values or any(not value.isdigit() for value in values):
        return []
    return sorted(values, key=int)


def logcat_diagnostics(pids):
    """Classify only app-PID logcat; empty scope and raw lines fail closed."""
    if not pids:
        raise ValueError("application PID scope required")
    captures = [adb("logcat", "-d", "-v", "brief", "--pid", pid, timeout=25)
                for pid in pids]
    payload = b"\n".join(result.stdout + b"\n" + result.stderr for result in captures)
    text = payload.decode("utf-8", "replace")
    signatures = {
        "fatal_exception": "FATAL EXCEPTION",
        "fatal_main": "FATAL EXCEPTION: main",
        "android_runtime": "AndroidRuntime",
        "native_link_error": "UnsatisfiedLinkError",
        "dlopen_failed": "dlopen failed",
        "concord_native_mentioned": "libclash.so",
        "flutter_native_mentioned": "libflutter.so",
        "app_native_mentioned": "libapp.so",
        "flutter_jni": "FlutterJNI",
        "sigsegv": "SIGSEGV",
        "sigabrt": "SIGABRT",
        "application_not_responding": "ANR in ",
    }
    return {
        "scope": "application_pids",
        "process_count": len(pids),
        "returncode": next((int(result.returncode) for result in captures if result.returncode != 0), 0),
        "line_count": len(text.splitlines()),
        "byte_count": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "signature_counts": {name: text.count(needle) for name, needle in signatures.items()
                             if needle in text},
    }


def parse_uia_hierarchy(payload):
    """Parse only the XML envelope; adb status text is never persisted."""
    text = payload.decode("utf-8")
    start = text.find("<hierarchy")
    closing = "</hierarchy>"
    end = text.rfind(closing)
    if start < 0 or end < start:
        raise ET.ParseError("UI hierarchy XML envelope missing")
    root = ET.fromstring(text[start:end + len(closing)])
    if root.tag != "hierarchy":
        raise ET.ParseError("unexpected UI hierarchy root")
    return root


def device_diagnostics():
    """Return device counts/states only; serials and raw adb text stay withheld."""
    result = adb("devices", timeout=15)
    stdout = result.stdout.decode("utf-8", "replace")
    states = []
    for line in stdout.splitlines()[1:]:
        if not line.strip():
            continue
        fields = line.strip().split("\t")
        state = fields[1] if len(fields) > 1 else "other"
        states.append(state if state in {
            "device", "offline", "unauthorized", "recovery", "sideload",
            "bootloader", "unknown",
        } else "other")
    return {
        "returncode": int(result.returncode),
        "device_count": len(states),
        "state_classes": sorted(set(states)),
        "stdout_length": len(result.stdout),
        "stdout_sha256": hashlib.sha256(result.stdout).hexdigest(),
        "stderr_length": len(result.stderr),
        "stderr_sha256": hashlib.sha256(result.stderr).hexdigest(),
    }


def install_explicit_push(apk):
    """Separate adb transport from pm installation without retaining raw output."""
    remote = "/data/local/tmp/v1-acceptance-" + secrets.token_hex(12) + ".apk"
    pushed = adb("push", os.path.realpath(apk), remote, timeout=180)
    push_row = installer_diagnostics(pushed)
    push_row.update({"mode": "explicit_push_pm", "stage": "push"})
    attempts = [push_row]
    if pushed.returncode != 0:
        cleanup = adb("shell", "rm", "-f", remote, timeout=30)
        push_row["cleanup_returncode"] = int(cleanup.returncode)
        return pushed, attempts

    transported = adb("shell", "pm", "install", "-r", remote, timeout=180)
    stdout = transported.stdout.decode("utf-8", "replace")
    combined = stdout + "\n" + transported.stderr.decode("utf-8", "replace")
    succeeded = bool(re.search(r"(?im)^\s*Success\s*$", stdout))
    failed = bool(re.search(r"(?i)\bFailure\s*\[", combined))
    # adb shell can return zero even when pm prints Failure. Never mistake
    # transport success for package installation success.
    effective_code = 0 if succeeded and not failed and transported.returncode == 0 else (
        int(transported.returncode) if transported.returncode != 0 else 1)
    installed = subprocess.CompletedProcess(
        transported.args, effective_code, transported.stdout, transported.stderr)
    install_row = installer_diagnostics(installed)
    install_row.update({
        "mode": "explicit_push_pm", "stage": "pm_install",
        "transport_returncode": int(transported.returncode),
    })
    cleanup = adb("shell", "rm", "-f", remote, timeout=30)
    install_row["cleanup_returncode"] = int(cleanup.returncode)
    attempts.append(install_row)
    return installed, attempts


def install_with_fallback(apk):
    """Try standard installs, then isolate push transport from pm install."""
    attempts = []
    installed = None
    for mode, options in (("streaming", ("-r",)), ("no_streaming", ("-r", "--no-streaming"))):
        installed = adb("install", *options, os.path.realpath(apk), timeout=180)
        row = installer_diagnostics(installed)
        row["mode"] = mode
        attempts.append(row)
        if installed.returncode == 0:
            break
        time.sleep(2)
    if installed.returncode != 0:
        installed, explicit_attempts = install_explicit_push(apk)
        attempts.extend(explicit_attempts)
    return installed, attempts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--apk")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    result = {"status": "diagnostic", "diagnostic": True, "fresh_install": True,
              "profile_import_attempted": False, "raw_screenshot_persisted": False,
              "rounds": [], "controls": [], "ocr_matches": []}
    try:
        deadline = time.time() + 150
        booted = False
        while time.time() < deadline:
            prop = adb("shell", "getprop", "sys.boot_completed", timeout=10)
            if prop.returncode == 0 and prop.stdout.decode("utf-8", "replace").strip() == "1":
                booted = True
                break
            time.sleep(3)
        if not booted:
            raise RuntimeError("emulator did not boot")
        result["emulator_booted"] = True
        result["preinstall_devices"] = device_diagnostics()
        abi = adb("shell", "getprop", "ro.product.cpu.abilist", timeout=10)
        abi_text = abi.stdout.decode("utf-8", "replace")
        result["abi_capture_stage"] = "preinstall"
        result["abi_returncode"] = int(abi.returncode)
        result["abi_list_sha256"] = hashlib.sha256(abi.stdout).hexdigest()
        result["abi_list_length"] = len(abi_text.strip().split(","))
        result["emulator_abi_classes"] = [name for name in ("arm64-v8a", "armeabi-v7a", "x86_64", "x86") if name in abi_text.split(",")]
        if args.apk:
            installed, attempts = install_with_fallback(args.apk)
            result["install"] = attempts[0]
            result["install_attempts"] = attempts
            result["install_returncode"] = int(installed.returncode)
            if installed.returncode != 0:
                final = attempts[-1]
                raise RuntimeError("APK installation failed: " + ",".join(
                    final["error_codes"] + final["failure_codes"] + final["error_classes"] + final["exception_classes"]
                ))
        talkback = adb("shell", "pm", "path", "com.google.android.marvin.talkback", timeout=15)
        result["talkback_available"] = talkback.returncode == 0 and bool(talkback.stdout.strip())
        if result["talkback_available"]:
            adb("shell", "settings", "put", "secure", "accessibility_enabled", "1", timeout=10)
            adb("shell", "settings", "put", "secure", "enabled_accessibility_services",
                "com.google.android.marvin.talkback/.TalkBackService", timeout=10)
        enabled = adb("shell", "settings", "get", "secure", "enabled_accessibility_services", timeout=10)
        accessibility = adb("shell", "settings", "get", "secure", "accessibility_enabled", timeout=10)
        result["talkback_enabled"] = "com.google.android.marvin.talkback/.TalkBackService" in enabled.stdout.decode("utf-8", "replace")
        result["accessibility_enabled"] = accessibility.stdout.decode("utf-8", "replace").strip() == "1"
        # Use the package's verified launchable activity rather than monkey's
        # broadcast-style launch. Output is reduced to fixed metadata only.
        cleared, launched = launch_explicit_activity()
        result["launch_logcat_clear_returncode"] = int(cleared.returncode)
        result["launch"] = installer_diagnostics(launched)
        deadline = time.time() + 30
        polls = 0
        pids = []
        while time.time() < deadline:
            polls += 1
            pids = application_pids()
            if pids:
                break
            time.sleep(1)
        result["process_poll_count"] = polls
        result["pid_alive"] = bool(pids)
        result["application_process_count"] = len(pids)
        if launched.returncode != 0 or not pids:
            result["launch_logcat"] = (logcat_diagnostics(pids) if pids else {
                "scope": "unavailable", "reason": "application_process_not_visible"})
            raise RuntimeError("application process not visible after explicit activity launch")
        time.sleep(5)
        pre_capture_pids = application_pids()
        result["pre_capture_pid_alive"] = bool(pre_capture_pids)
        result["pre_capture_process_retained"] = pre_capture_pids == pids
        if not pre_capture_pids or pre_capture_pids != pids:
            raise RuntimeError("application process changed before UI capture")
        result["pre_uia_logcat"] = logcat_diagnostics(pids)
        if result["pre_uia_logcat"]["returncode"] != 0:
            raise RuntimeError("application-scoped logcat capture failed")
        dump = adb("exec-out", "uiautomator", "dump", "/dev/tty", timeout=30)
        result["uia_returncode"] = int(dump.returncode)
        result["uia_capture"] = {
            "stdout_length": len(dump.stdout),
            "stdout_sha256": hashlib.sha256(dump.stdout).hexdigest(),
            "stderr_length": len(dump.stderr),
            "stderr_sha256": hashlib.sha256(dump.stderr).hexdigest(),
        }
        if dump.returncode == 0 and dump.stdout.strip():
            root = parse_uia_hierarchy(dump.stdout)
            result["uia_xml_envelope"] = "hierarchy"
            nodes = list(root.iter("node"))
            result["uia_control_count"] = len(nodes)
            for element in nodes[:600]:
                row = {"class": element.attrib.get("class", "unknown"),
                       "bounds": element.attrib.get("bounds", ""),
                       "clickable": element.attrib.get("clickable") == "true",
                       "scrollable": element.attrib.get("scrollable") == "true"}
                for attribute, key in (("text", "value"), ("content-desc", "description")):
                    item = metadata(element.attrib.get(attribute, ""))
                    if item:
                        row[key] = item
                result["controls"].append(row)
            result["uia_truncated_count"] = max(0, len(nodes) - 600)
        capture = adb("exec-out", "screencap", "-p", timeout=30)
        result["screen_capture_returncode"] = int(capture.returncode)
        if capture.returncode == 0 and capture.stdout:
            from PIL import Image
            image = Image.open(io.BytesIO(capture.stdout)).convert("RGB")
            result["screen"] = {"width": image.width, "height": image.height,
                                "sha256": hashlib.sha256(capture.stdout).hexdigest()}
            try:
                import pytesseract
                data = pytesseract.image_to_data(image, config="--psm 11", output_type=pytesseract.Output.DICT)
                words = data.get("text", [])
                for index, raw in enumerate(words):
                    word = raw.strip()
                    if not word:
                        continue
                    if URL_RE.search(word) or RAW_PATH_RE.search(word):
                        raise RuntimeError("URL-like or path-like OCR value withheld")
                    found = signatures(word)
                    if found:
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
        post_capture_pids = application_pids()
        result["post_capture_pid_alive"] = bool(post_capture_pids)
        result["application_process_retained"] = post_capture_pids == pids
        if not result["post_capture_pid_alive"] or not result["application_process_retained"]:
            raise RuntimeError("application process changed during UI capture")
        result["status"] = "passed"
    except Exception as exc:
        result["status"] = "failed"
        result["error_type"] = type(exc).__name__
        result["error"] = "Android GUI diagnostic failed"
    (out / "gates.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
