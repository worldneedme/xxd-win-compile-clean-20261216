"""Headless Windows Concord contract gate.

This deliberately exercises the same framed legacy named-pipe protocol used by
the Dart/Rust bridge.  It records complete non-secret RPC responses so an
apply/start failure cannot be mistaken for a live-but-unconfigured process.
"""
import json, os, re, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

import psutil
import win32file, win32pipe

URL = os.environ.get("SUBSCRIPTION_URL", "").strip()
OUT = Path(os.environ.get("EVIDENCE_DIR", "evidence")); OUT.mkdir(parents=True, exist_ok=True)
SETUP = Path(sys.argv[1]).resolve()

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
    req = urllib.request.Request(URL, headers={"User-Agent": "WONDERX-V1"})
    with urllib.request.urlopen(req, timeout=30) as response:
        payload = response.read()
    profile.write_bytes(payload)
    (OUT / "l1-subscription-meta.json").write_text(json.dumps({"bytes": len(payload), "path": str(profile)}), encoding="utf-8")

    install = subprocess.run([str(SETUP), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], capture_output=True, text=True, timeout=180)
    (OUT / "l1-installer.json").write_text(json.dumps({"returncode": install.returncode, "stdout": install.stdout[-4000:], "stderr": install.stderr[-4000:]}), encoding="utf-8")
    roots = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")), Path(os.environ.get("LOCALAPPDATA", ".")) / "Programs", Path(os.environ.get("RUNNER_TEMP", "."))]
    core = next((p for root in roots if root.exists() for p in root.rglob("FlClashCore.exe")), None)
    if not core: raise RuntimeError("FlClashCore.exe not found after installation")
    address = r"\\.\pipe\FlClashCore_l1_" + os.urandom(8).hex()
    pipe = win32pipe.CreateNamedPipe(address, win32pipe.PIPE_ACCESS_DUPLEX, win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_WAIT, 1, 65536, 65536, 0, None)
    proc = subprocess.Popen([str(core), address], cwd=core.parent, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    controller_secret = "l1-" + os.urandom(16).hex()
    legacy_args = {
        "base": {"path": str(profile), "overlay": "{}"},
        "selected-map": {},
        "options": {},
        "external-controller": "127.0.0.1:9090",
        "secret": controller_secret,
    }
    result = {"core": str(core), "pid": proc.pid, "rpc": [],
              "requested_external_controller": legacy_args["external-controller"]}
    try:
        win32pipe.ConnectNamedPipe(pipe, None)
        seq = [0]
        def call(method, args):
            seq[0] += 1
            response = rpc_call(pipe, seq[0], method, args)
            safe = {k: ("<redacted>" if k == "secret" else v) for k, v in args.items()}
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
        codes = []; attempts = []
        proxy = urllib.request.ProxyHandler({"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"})
        opener = urllib.request.build_opener(proxy)
        deadline = time.time() + 90
        while len(codes) < 3 and time.time() < deadline:
            request = urllib.request.Request("http://www.gstatic.com/generate_204", headers={"User-Agent": "WONDERX-V1"})
            try:
                with opener.open(request, timeout=20) as response:
                    attempts.append({"status": response.status})
                    if response.status == 204: codes.append(204)
            except Exception as exc:
                status = getattr(exc, "code", None)
                attempts.append({"status": status, "error": repr(exc)})
            if len(codes) < 3: time.sleep(2)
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
