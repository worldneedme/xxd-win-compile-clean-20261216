"""Headless Windows Concord contract gate.

This deliberately exercises the same framed legacy named-pipe protocol used by
the Dart/Rust bridge.  It records complete non-secret RPC responses so an
apply/start failure cannot be mistaken for a live-but-unconfigured process.
"""
import json, os, re, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

import psutil
import pywintypes
import win32file, win32pipe

URL = os.environ.get("SUBSCRIPTION_URL", "").strip()
OUT = Path(os.environ.get("EVIDENCE_DIR", "evidence")); OUT.mkdir(parents=True, exist_ok=True)
SETUP = Path(sys.argv[1]).resolve()
# The app's actual subscription UA, derived at build time from the bumped
# pubspec (package.dart formula) and shipped beside the setup. Never
# hardcode a version here: a stale UA silently changes which protocol
# nodes the panel serves.
_ua_file = SETUP.parent / "APP-UA.txt"
APP_UA = _ua_file.read_text(encoding="utf-8").strip() if _ua_file.exists() else ""
if not re.fullmatch(r"WONDERX-V1/[0-9]+\.[0-9]+\.[0-9]+ \([0-9]{8}; windows\) flclash-x nowhere/1", APP_UA):
    raise SystemExit("APP-UA.txt missing or not the app UA shape")

def rpc_call(handle, seq, method, arguments):
    body = json.dumps({"id": str(seq), "method": method, "arguments": arguments}, separators=(",", ":")).encode()
    win32file.WriteFile(handle, len(body).to_bytes(4, "little") + body)
    size = int.from_bytes(win32file.ReadFile(handle, 4)[1], "little")
    raw = win32file.ReadFile(handle, size)[1]
    return json.loads(raw)

def port_open(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0

if not URL.startswith("https://"):
    raise SystemExit("subscription secret missing or not https")
with tempfile.TemporaryDirectory(prefix="wonderx-l1-") as td:
    td = Path(td)
    home = td / "home"; home.mkdir()
    profile = home / "profile.yaml"
    req = urllib.request.Request(URL, headers={"User-Agent": APP_UA})
    with urllib.request.urlopen(req, timeout=30) as response:
        payload = response.read()
    profile.write_bytes(payload)
    import yaml
    sub = yaml.safe_load(payload.decode("utf-8-sig")) or {}
    sub_proxies = [p for p in (sub.get("proxies") or []) if isinstance(p, dict)]
    sub_groups = [g for g in (sub.get("proxy-groups") or []) if isinstance(g, dict)]
    sub_rules = sub.get("rules") or []
    sub_types = {}
    for p in sub_proxies:
        kind = str(p.get("type") or "").lower()
        sub_types[kind] = sub_types.get(kind, 0) + 1
    # Juicity UDP adjudication (DIFF section 4): field presence counts
    # only, never node names/values beyond the udp boolean shape.
    juicity_udp = {"absent": 0, "true": 0, "false": 0, "other": 0}
    for p in sub_proxies:
        if str(p.get("type") or "").lower() == "juicity":
            value = p.get("udp", None)
            key = "absent" if "udp" not in p else (
                "true" if value is True else "false" if value is False else "other")
            juicity_udp[key] += 1
    (OUT / "l1-subscription-meta.json").write_text(json.dumps({
        "bytes": len(payload), "path": str(profile), "app_ua": APP_UA,
        "proxy_count": len(sub_proxies), "group_count": len(sub_groups),
        "rule_count": len(sub_rules), "proxy_types": sub_types,
        "juicity_udp_field": juicity_udp,
    }), encoding="utf-8")

    install = subprocess.run([str(SETUP), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], capture_output=True, text=True, timeout=180)
    (OUT / "l1-installer.json").write_text(json.dumps({"returncode": install.returncode, "stdout": install.stdout[-4000:], "stderr": install.stderr[-4000:]}), encoding="utf-8")
    roots = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")), Path(os.environ.get("LOCALAPPDATA", ".")) / "Programs", Path(os.environ.get("RUNNER_TEMP", "."))]
    core = next((p for root in roots if root.exists() for p in root.rglob("FlClashCore.exe")), None)
    if not core: raise RuntimeError("FlClashCore.exe not found after installation")
    address = r"\\.\pipe\FlClashCore_l1_" + os.urandom(8).hex()
    pipe = win32pipe.CreateNamedPipe(address, win32pipe.PIPE_ACCESS_DUPLEX, win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_WAIT, 1, 65536, 65536, 0, None)
    proc = subprocess.Popen([str(core), address], cwd=core.parent, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    controller_secret = "l1-" + os.urandom(16).hex()
    # GUI shape, not the old harness-only shape: Dart SetupParams carries
    # no top-level external-controller/secret; they live in the overlay,
    # which is built from profile_base's light config and therefore
    # carries explicit nulls for the bulk sections it omits plus an
    # added-rules list. Smoke 51513194841 proved those nulls deleted the
    # subscription groups through the merge patch (catalog 7/1); this
    # gate must reproduce the GUI overlay exactly or it proves nothing.
    overlay = (
        "mixed-port: 7890\n"
        "external-controller: 127.0.0.1:9090\n"
        f"secret: {controller_secret}\n"
        "proxies: null\n"
        "proxy-groups: null\n"
        "rule: null\n"
        "sub-rules: null\n"
        "proxy-providers: null\n"
        "rule-providers: null\n"
        "rules:\n"
        "  - DOMAIN-SUFFIX,gate.invalid,DIRECT\n"
    )
    legacy_args = {
        "base": {"path": str(profile), "overlay": overlay},
        "selected-map": {},
        "options": {"test-url": "http://www.gstatic.com/generate_204",
                    "skip-cert-verify": False, "delay-test-timeout": 5000,
                    "mitm-capture": False},
    }
    result = {"core": str(core), "pid": proc.pid, "rpc": [],
              "requested_external_controller": "127.0.0.1:9090",
              "app_ua": APP_UA}
    try:
        # ARM64 had previously blocked here for hours without telling us
        # whether the core exited or never attempted the legacy pipe. Use a
        # bounded non-blocking connect probe and retain only process state.
        win32pipe.SetNamedPipeHandleState(pipe, win32pipe.PIPE_NOWAIT, None, None)
        connect_deadline = time.monotonic() + 60
        connected = False
        while time.monotonic() < connect_deadline:
            try:
                win32pipe.ConnectNamedPipe(pipe, None)
                connected = True
                break
            except pywintypes.error as exc:
                if getattr(exc, "winerror", None) == 535:  # ERROR_PIPE_CONNECTED
                    connected = True
                    break
                if getattr(exc, "winerror", None) not in (536, 231):
                    raise
            if proc.poll() is not None:
                break
            time.sleep(0.5)
        result["pipe_connect"] = {
            "connected": connected,
            "wait_seconds": 60,
            "core_alive": proc.poll() is None,
            "core_returncode": proc.poll(),
        }
        if not connected:
            raise RuntimeError("core did not connect to legacy pipe within 60 seconds")
        win32pipe.SetNamedPipeHandleState(pipe, win32pipe.PIPE_WAIT, None, None)
        seq = [0]
        def call(method, args):
            seq[0] += 1
            response = rpc_call(pipe, seq[0], method, args)
            safe = {k: ("<redacted>" if k == "secret" else v) for k, v in args.items()}
            if isinstance(safe.get("base"), dict):
                # The overlay embeds the controller secret; record only
                # its shape, never its text.
                import hashlib
                base = dict(safe["base"])
                text = str(base.pop("overlay", ""))
                base["overlay_sha256"] = hashlib.sha256(text.encode()).hexdigest()
                base["overlay_keys"] = sorted(
                    line.split(":", 1)[0] for line in text.splitlines()
                    if line and not line[0].isspace() and ":" in line)
                safe["base"] = base
            result["rpc"].append({"method": method, "request": safe, "response": response})
            if isinstance(response, dict) and (response.get("error") or response.get("err")):
                raise RuntimeError(f"{method} returned error: {json.dumps(response, ensure_ascii=False)}")
            return response
        call("core.init", {"home-dir": str(home), "version": 0})
        # This is the exact legacy request shape translated by tools/concord-v1/legacy/mod.rs.
        call("config.setup", legacy_args)
        # Exercise the explicit 0.9.7-compatible alias as well.  It must use
        # the same legacy bridge path, not a separate test-only shortcut.
        call("config.apply", legacy_args)
        validation = call("config.validate", {"path": str(profile)})
        result["config_validate_is_null"] = validation.get("result") is None
        if not result["config_validate_is_null"]:
            raise RuntimeError(f"valid profile config.validate was not null: {validation}")
        result["apply_succeeded"] = True
        call("listener.start", {})
        result["listener_start_succeeded"] = True
        deadline = time.time() + 30
        while time.time() < deadline and not port_open(7890): time.sleep(1)
        result["listener_7890"] = port_open(7890)
        if not result["listener_7890"]: raise RuntimeError("config.apply succeeded but 7890 did not listen")
        controller_request = urllib.request.Request(
            "http://127.0.0.1:9090/version",
            headers={"Authorization": f"Bearer {controller_secret}"},
        )
        try:
            with urllib.request.urlopen(controller_request, timeout=5) as response:
                result["controller_http_status"] = response.status
                result["controller_http_body"] = response.read().decode("utf-8", "replace")
        except Exception as exc:
            result["controller_http_error"] = repr(exc)
            raise RuntimeError(f"controller bearer API did not connect: {exc!r}")
        if result["controller_http_status"] != 200:
            raise RuntimeError(f"controller bearer API returned {result['controller_http_status']}")
        # Catalog must contain the subscription, not the built-in
        # fallback (7 proxies / 1 group in smoke 51513194841).
        def controller_get(path):
            req = urllib.request.Request(
                "http://127.0.0.1:9090" + path,
                headers={"Authorization": f"Bearer {controller_secret}"})
            with urllib.request.urlopen(req, timeout=10) as response:
                return json.loads(response.read().decode("utf-8", "replace"))
        catalog = controller_get("/proxies").get("proxies") or {}
        if isinstance(catalog, list):
            catalog = {str(e.get("name")): e for e in catalog if isinstance(e, dict)}
        catalog_groups = {k: v for k, v in catalog.items()
                          if isinstance(v, dict) and isinstance(v.get("all"), list)}
        catalog_types = {}
        for entry in catalog.values():
            if isinstance(entry, dict):
                kind = str(entry.get("type") or "").lower()
                catalog_types[kind] = catalog_types.get(kind, 0) + 1
        result["catalog_proxy_count"] = len(catalog)
        result["catalog_group_count"] = len(catalog_groups)
        result["catalog_types"] = catalog_types
        result["subscription_proxy_count"] = len(sub_proxies)
        result["subscription_group_count"] = len(sub_groups)
        result["protocol_matrix"] = {
            kind: {"subscription_count": sub_types.get(kind, 0),
                   "catalog_count": catalog_types.get(kind, 0),
                   "present": sub_types.get(kind, 0) > 0}
            for kind in ("nowhere", "juicity", "trusttunnel")}
        if len(catalog_groups) < len(sub_groups) or len(catalog) < len(sub_proxies):
            raise RuntimeError(
                f"catalog smaller than subscription: catalog "
                f"{len(catalog)} proxies/{len(catalog_groups)} groups vs "
                f"subscription {len(sub_proxies)}/{len(sub_groups)}")
        for kind, row in result["protocol_matrix"].items():
            if row["present"] and row["catalog_count"] == 0:
                raise RuntimeError(f"protocol {kind} in subscription but absent from catalog")
        # Overlay added rule prepends; subscription rules must survive.
        rules_payload = controller_get("/rules")
        live_rules = rules_payload.get("rules") or []
        result["live_rule_count"] = len(live_rules)
        result["subscription_rule_count"] = len(sub_rules)
        first = live_rules[0] if live_rules else {}
        result["first_rule_payload"] = str(first.get("payload") or "")
        if len(live_rules) < len(sub_rules) + 1:
            raise RuntimeError(
                f"live rules {len(live_rules)} < subscription {len(sub_rules)} + 1 added")
        if result["first_rule_payload"] != "gate.invalid":
            raise RuntimeError("added overlay rule is not first in live rules")
        # Allow the freshly started core to settle before the first external
        # request. Every response remains recorded; a real non-204 still
        # fails the gate and no failure is converted to a pass.
        time.sleep(3)
        codes = []; attempts = []
        proxy = urllib.request.ProxyHandler({"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"})
        opener = urllib.request.build_opener(proxy)
        deadline = time.time() + 90
        while len(codes) < 3 and time.time() < deadline:
            request = urllib.request.Request("http://www.gstatic.com/generate_204", headers={"User-Agent": APP_UA})
            try:
                with opener.open(request, timeout=20) as response:
                    attempts.append({"status": response.status})
                    if response.status == 204: codes.append(204)
            except Exception as exc:
                status = getattr(exc, "code", None)
                attempts.append({"status": status, "error": repr(exc)})
            if len(codes) < 3: time.sleep(2)
        # Manual delay (0.9.6 overlay): controller delay test on a real
        # TCP-protocol node must return a handshake-scale value, not a
        # full-path URL probe failure. Node name never recorded.
        import urllib.parse
        manual = {"status": "missing", "attempts": []}
        for entry in sub_proxies:
            kind = str(entry.get("type") or "").lower()
            if kind not in ("trojan", "vless", "vmess", "ss", "anytls"):
                continue
            if len(manual["attempts"]) >= 5:
                break
            name = str(entry.get("name") or "")
            path = "/proxies/" + urllib.parse.quote(name, safe="") + \
                "/delay?url=http%3A%2F%2Fwww.gstatic.com%2Fgenerate_204&timeout=5000"
            try:
                payload_delay = controller_get(path)
                delay = payload_delay.get("delay")
                manual["attempts"].append({"type": kind, "delay": delay})
                if isinstance(delay, (int, float)) and delay > 0:
                    manual["status"] = "passed"
                    manual["type"] = kind
                    manual["delay"] = delay
                    break
            except Exception as exc:
                manual["attempts"].append(
                    {"type": kind, "error_status": getattr(exc, "code", None)})
        result["manual_delay"] = manual
        if manual["status"] != "passed":
            raise RuntimeError(f"manual delay test failed: {manual}")
        result["generate_204_attempts"] = attempts
        result["generate_204"] = codes
        if codes != [204, 204, 204]: raise RuntimeError(f"generate_204 expected three 204 responses, got {codes}; attempts={attempts}")
    except Exception as exc:
        result["error"] = repr(exc)
        raise
    finally:
        try:
            netstat = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, check=False)
            result["netstat_listeners"] = [line for line in netstat.stdout.splitlines()
                                            if re.search(r"(?:9090|7890)", line)]
            result["netstat_returncode"] = netstat.returncode
        except Exception as exc:
            result["netstat_error"] = repr(exc)
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try: proc.kill()
            except Exception: pass
        try:
            stdout, stderr = proc.communicate(timeout=5)
        except Exception:
            stdout, stderr = "", ""
        (OUT / "l1-core-stdout.txt").write_text(stdout, encoding="utf-8", errors="replace")
        (OUT / "l1-core-stderr.txt").write_text(stderr, encoding="utf-8", errors="replace")
        config_files = list(home.rglob("config.yaml"))
        effective = []
        for path in config_files:
            text = path.read_text(encoding="utf-8", errors="replace")
            match = re.search(r"(?m)^\s*external-controller\s*:\s*(.*?)\s*$", text)
            effective.append({"path": str(path), "external_controller": match.group(1) if match else None})
        result["effective_config_files"] = effective
        try: (OUT / "l1-core-contract.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception: pass
        try: win32file.CloseHandle(pipe)
        except Exception: pass
