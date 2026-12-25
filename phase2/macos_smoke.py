"""Hosted macOS build smoke with exact PIDs, timeouts, and no retained images."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import tempfile
import time


class StageFailure(RuntimeError):
    pass


def command(args, timeout):
    """Return only a status code and stdout; never persist process output."""
    try:
        completed = subprocess.run(
            args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout, check=False,
        )
        return int(completed.returncode), completed.stdout
    except subprocess.TimeoutExpired:
        return 124, b""
    except OSError:
        return 127, b""


def exact_pids(executable):
    """Match the full executable path, never a shell command containing its name."""
    target = os.path.realpath(executable)
    rc, output = command(["ps", "-axo", "pid=,comm="], 15)
    if rc != 0:
        return []
    pids = []
    for raw in output.decode("utf-8", "replace").splitlines():
        fields = raw.strip().split(None, 1)
        if len(fields) != 2 or not fields[0].isdigit():
            continue
        if os.path.realpath(fields[1].strip()) == target:
            pids.append(int(fields[0]))
    return sorted(set(pids))


def exact_process_paths(executable):
    """Return only exact bundle executable paths; never retain GUI output."""
    target = os.path.realpath(executable)
    rc, output = command(["ps", "-axo", "pid=,comm="], 15)
    if rc != 0:
        return []
    paths = []
    for raw in output.decode("utf-8", "replace").splitlines():
        fields = raw.strip().split(None, 1)
        if len(fields) == 2 and os.path.realpath(fields[1].strip()) == target:
            paths.append(target)
    return sorted(set(paths))


def diagnostic_report_names(baseline):
    """Return new DiagnosticReports filenames only, never report contents."""
    reports = Path.home() / "Library" / "Logs" / "DiagnosticReports"
    if not reports.is_dir():
        return []
    current = {item.name for item in reports.iterdir() if item.is_file()}
    return sorted(current - set(baseline))


def wait_for_exit(executable, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not exact_pids(executable):
            return True
        time.sleep(1)
    return not exact_pids(executable)


def stop_exact(executable, candidates=None):
    """Signal only verified exact-path PIDs and wait for them to exit."""
    pids = exact_pids(executable) if candidates is None else [
        pid for pid in candidates if pid in exact_pids(executable)
    ]
    for sig, deadline in ((signal.SIGTERM, time.monotonic() + 10),
                          (signal.SIGKILL, time.monotonic() + 5)):
        for pid in pids:
            if pid not in exact_pids(executable):
                continue
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        while time.monotonic() < deadline and any(
                pid in exact_pids(executable) for pid in pids):
            time.sleep(0.2)
        pids = [pid for pid in pids if pid in exact_pids(executable)]
        if not pids:
            break
    return exact_pids(executable)


def png_metadata(path):
    data = Path(path).read_bytes()
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise StageFailure("invalid_png")
    width, height = struct.unpack(">II", data[16:24])
    if width <= 0 or height <= 0:
        raise StageFailure("invalid_png_dimensions")
    return {"width": width, "height": height, "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}


def capture_png():
    """Capture in a temporary directory and automatically delete the image."""
    with tempfile.TemporaryDirectory(prefix="macos-build-smoke-") as temp:
        image = Path(temp) / "screen.png"
        rc, _ = command(["screencapture", "-x", str(image)], 30)
        if rc != 0 or not image.is_file():
            raise StageFailure("screen_capture")
        return png_metadata(image)


def wait_for_exact_pid(executable, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pids = exact_pids(executable)
        if pids:
            return pids
        time.sleep(1)
    return []


def direct_launch(executable):
    """One bounded fallback when LaunchServices returns success without a PID."""
    try:
        return subprocess.Popen(
            [executable], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--arch", required=True)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    app = os.path.realpath(args.app)
    result = {"status": "running", "kind": "build-smoke", "acceptance": False,
              "raw_screenshots_retained": False, "rounds": []}
    executables = []
    try:
        macos_dir = Path(app) / "Contents" / "MacOS"
        executables = [p for p in macos_dir.iterdir()
                       if p.is_file() and os.access(p, os.X_OK)]
        if not executables:
            raise StageFailure("executable_missing")
        executable = str(max(executables, key=lambda p: p.stat().st_size))
        rc, _ = command(["codesign", "--verify", "--deep", "--strict", app], 180)
        result["codesign_returncode"] = rc
        if rc != 0:
            raise StageFailure("codesign")
        reports_dir = Path.home() / "Library" / "Logs" / "DiagnosticReports"
        baseline_reports = ({item.name for item in reports_dir.iterdir()
                             if item.is_file()} if reports_dir.is_dir() else set())
        for round_number in (1, 2, 3):
            stage = "launch"
            if round_number == 2:
                result["round1_exited"] = wait_for_exit(executable, 20)
                if not result["round1_exited"]:
                    raise StageFailure("round1_process_exit")
                result["leftover_before_reopen"] = exact_process_paths(executable)
                stop_exact(executable)
                result["leftover_after_cleanup"] = exact_process_paths(executable)
                if result["leftover_after_cleanup"]:
                    raise StageFailure("leftover_process_cleanup")
            else:
                stop_exact(executable)
            # Fresh LaunchServices state avoids reopening a just-terminated
            # single-instance app into a dead saved session. This is not
            # `open -n`: exact bundle-path PID matching remains the gate.
            rc, _ = command(["open", "-F", app], 30)
            result[f"round{round_number}_open_returncode"] = rc
            if rc != 0:
                raise StageFailure(stage)
            stage = "process"
            pids = wait_for_exact_pid(executable)
            if not pids:
                # On hosted macOS, LaunchServices can return 0 for a second
                # open after the prior exact process was terminated while no
                # executable process is actually created. Allow exactly one
                # direct executable fallback, still requiring the same exact
                # PID gate; this is not a pass-through for a missing process.
                direct = direct_launch(executable)
                pids = wait_for_exact_pid(executable)
                result[f"round{round_number}_direct_fallback"] = bool(direct)
            if not pids:
                raise StageFailure(stage)
            pid = pids[0]
            if round_number == 2:
                snapshots = []
                started = time.monotonic()
                for seconds in (5, 15, 30, 45):
                    remaining = seconds - (time.monotonic() - started)
                    if remaining > 0:
                        time.sleep(remaining)
                    snapshots.append({"seconds": seconds,
                                      "process_paths": exact_process_paths(executable),
                                      "pid_alive": pid in exact_pids(executable)})
                result["reopen_process_snapshots"] = snapshots
                result["new_diagnostic_reports"] = diagnostic_report_names(baseline_reports)
                if not all(row["pid_alive"] for row in snapshots):
                    raise StageFailure("reopen_process_lifetime")
            else:
                time.sleep(8)
            if pid not in exact_pids(executable):
                raise StageFailure("process_lifetime")
            stage = "capture"
            screen = capture_png()
            result["rounds"].append({"round": round_number, "pid_alive": True,
                                     "screen": screen, "proxy_tested": False})
            stage = "stop"
            remaining = stop_exact(executable, pids)
            if remaining:
                raise StageFailure(stage)
        result["status"] = "passed"
    except StageFailure as exc:
        result["status"] = "failed"
        result["stage"] = str(exc)
    except (OSError, ValueError):
        result["status"] = "failed"
        result["stage"] = "hosted_command_error"
    finally:
        if executables:
            try:
                stop_exact(str(max(executables, key=lambda p: p.stat().st_size)))
            except OSError:
                pass
        (out / f"build-metadata-macos-{args.arch}.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8")
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
