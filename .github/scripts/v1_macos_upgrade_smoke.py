"""Run baseline and candidate installers against one synthetic preferences fixture."""
import json
import os
from pathlib import Path
import plistlib
import signal
import shutil
import subprocess
import sys
import tempfile
import time


def run(*args, quiet=False):
    labels = {
        ("hdiutil", "attach"): "SMOKE_DMG_ATTACH",
        ("hdiutil", "detach"): "SMOKE_DMG_DETACH",
        ("defaults", "write"): "SMOKE_PREFS_SEED",
    }
    label = labels.get(args[:2], {
        "ditto": "SMOKE_APP_COPY",
        "screencapture": "SMOKE_CAPTURE",
        "ps": "SMOKE_PROCESS_LIST",
    }.get(args[0], "SMOKE_SUBPROCESS"))
    try:
        return subprocess.run(
            args, check=True, capture_output=quiet, text=True, timeout=180,
        ).stdout
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"{label}={exc.returncode}") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{label}_TIMEOUT") from None


def install(dmg, destination, scratch):
    with tempfile.TemporaryDirectory(dir=scratch) as mount:
        run("hdiutil", "attach", str(dmg), "-nobrowse", "-readonly", "-mountpoint", mount)
        try:
            apps = list(Path(mount).glob("*.app"))
            if len(apps) != 1:
                raise RuntimeError("SMOKE_BAD_DMG_CONTENT")
            with (apps[0] / "Contents/Info.plist").open("rb") as file:
                identity = plistlib.load(file)["CFBundleIdentifier"]
            if destination.exists():
                preserved = scratch / "previous.app"
                destination.rename(preserved)
            run("ditto", str(apps[0]), str(destination))
        finally:
            run("hdiutil", "detach", mount)
    return identity


def capture(app, png):
    binary_root = app / "Contents/MacOS"
    apps = [binary_root / name for name in ("WONDERX-V1", "FlClash") if (binary_root / name).is_file()]
    if len(apps) != 1:
        raise RuntimeError("SMOKE_BAD_APP_ENTRY")
    core = binary_root / "FlClashCore"
    proc = subprocess.Popen(
        [str(apps[0])], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        cwd=binary_root,
    )
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"SMOKE_APP_EXIT={proc.returncode}")
            if core_processes(core):
                break
            time.sleep(1)
        else:
            raise RuntimeError("SMOKE_CORE_NOT_READY")
        time.sleep(5)
        if proc.poll() is not None or not core_processes(core):
            raise RuntimeError("SMOKE_PROCESS_EXIT_AFTER_START")
        run("screencapture", "-x", str(png))
        if not png.is_file() or png.stat().st_size <= 8:
            raise RuntimeError("SMOKE_PNG_MISSING")
    except Exception:
        try:
            stop_app_and_core(proc, core)
        except Exception:
            print("SMOKE_RUNTIME_CLEANUP_FAILED", flush=True)
        raise
    else:
        stop_app_and_core(proc, core)


def stop_app_and_core(proc, core):
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
    finally:
        for pid in core_processes(core):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + 10
        while core_processes(core):
            if time.monotonic() >= deadline:
                raise RuntimeError("SMOKE_CORE_CLEANUP_TIMEOUT")
            time.sleep(0.25)


def core_processes(core):
    locations = {str(core), str(core.resolve())}
    output = run("ps", "-axww", "-o", "pid=,command=", quiet=True)
    result = []
    for row in output.splitlines():
        if not row.strip():
            continue
        fields = row.strip().split(maxsplit=1)
        if len(fields) == 2 and any(
            fields[1] == path or fields[1].startswith(path + " ") for path in locations
        ):
            result.append(int(fields[0]))
    return result


def preference(domain):
    try:
        raw = run("defaults", "export", domain, "-", quiet=True)
        stored = plistlib.loads(raw.encode("utf-8"))
        value = json.loads(stored["flutter.config"])
    except (RuntimeError, ValueError, KeyError, TypeError, plistlib.InvalidFileException) as exc:
        raise RuntimeError("SMOKE_PREFS_READ_OR_PARSE") from exc
    if not isinstance(value, dict):
        raise RuntimeError("SMOKE_PREFS_FORMAT")
    return value


def retained_fixture(value):
    app = value.get("appSettingProps")
    theme = value.get("themeProps")
    return isinstance(app, dict) and isinstance(theme, dict) and (
        app.get("autoCheckUpdate") is False and theme.get("themeMode") == "dark"
    )


def main():
    baseline, candidate, results = map(Path, sys.argv[1:])
    results.mkdir()
    fixture = {
        "appSettingProps": {"acceptedDisclaimerVersion": 1, "autoCheckUpdate": False},
        "themeProps": {"themeMode": "dark"},
    }
    domain = "com.follow.clash"
    app_data = Path.home() / "Library" / "Application Support" / domain
    if app_data.exists() or app_data.is_symlink() or subprocess.run(
        ["defaults", "read", domain], capture_output=True, timeout=15
    ).returncode == 0:
        raise RuntimeError("SMOKE_STATE_ALREADY_EXISTS")
    for number in range(1, 4):
        result = results / f"round-{number}"
        result.mkdir()
        with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as root:
            work = Path(root)
            app = work / "WONDERX-V1.app"
            phase = "BASELINE_INSTALL"
            failed = False
            try:
                if install(baseline, app, work) != domain:
                    raise RuntimeError("SMOKE_BASELINE_BUNDLE_ID")
                phase = "BASELINE_SEED"
                run("defaults", "write", domain, "flutter.config", "-string", json.dumps(fixture))
                phase = "BASELINE_RUNTIME"
                capture(app, result / "baseline.png")
                phase = "BASELINE_PREFS_READ"
                before = preference(domain)
                if not retained_fixture(before):
                    raise RuntimeError("SMOKE_BASELINE_FIXTURE_NOT_RETAINED")
                phase = "CANDIDATE_INSTALL"
                if install(candidate, app, work) != domain:
                    raise RuntimeError("SMOKE_CANDIDATE_BUNDLE_ID")
                phase = "CANDIDATE_PREFS_BEFORE_LAUNCH"
                if preference(domain) != before:
                    raise RuntimeError("SMOKE_PREFS_CHANGED_DURING_INSTALL")
                phase = "CANDIDATE_RUNTIME"
                capture(app, result / "preview.png")
                phase = "CANDIDATE_PREFS_AFTER_LAUNCH"
                if not retained_fixture(preference(domain)):
                    raise RuntimeError("SMOKE_PREFS_NOT_PRESERVED")
                (result / "receipt.json").write_text(
                    json.dumps({"round": number, "appAndCore": True, "fixturePreferencePreserved": True}),
                    encoding="utf-8",
                )
            except Exception:
                failed = True
                print(f"SMOKE_ROUND={number}", flush=True)
                print(f"SMOKE_PHASE_{phase}", flush=True)
                raise
            finally:
                try:
                    subprocess.run(["defaults", "delete", domain], capture_output=True, timeout=15)
                    if subprocess.run(
                        ["defaults", "read", domain], capture_output=True, timeout=15
                    ).returncode == 0:
                        raise RuntimeError("SMOKE_PREFS_CLEANUP_FAILED")
                    if app_data.exists():
                        shutil.rmtree(app_data)
                except (OSError, RuntimeError, subprocess.TimeoutExpired):
                    print("SMOKE_STATE_RESET_FAILED", flush=True)
                    if not failed:
                        raise


if __name__ == "__main__":
    main()
