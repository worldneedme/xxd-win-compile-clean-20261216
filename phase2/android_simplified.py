"""Hosted Android screenshot handoff: fixed taps only, no UI semantic parsing."""
import argparse, json, os, re, subprocess, time
from pathlib import Path

PKG = "com.follow.clash"
ACT = f"{PKG}/{PKG}.MainActivity"

def adb(*args, timeout=30):
    return subprocess.run(["adb", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout, check=False)

def tap(x, y):
    adb("shell", "input", "tap", str(x), str(y), timeout=15)
    time.sleep(2)

def shot(path):
    result = adb("exec-out", "screencap", "-p", timeout=30)
    if result.returncode != 0 or not result.stdout.startswith(b"\x89PNG"):
        raise RuntimeError("screenshot failed")
    Path(path).write_bytes(result.stdout)

def start():
    adb("shell", "am", "start", "-W", "-n", ACT, timeout=30)
    time.sleep(8)

def import_subscription(url):
    # Pixel 6 Android 35 hosted image coordinates. The handoff is intentionally
    # visual: Hark reviews the resulting screenshots instead of a selector gate.
    tap(540, 1400)       # Confirm launch-recovery sheet when present
    tap(540, 2260)       # Profiles bottom navigation
    tap(540, 520)        # Add profile
    tap(540, 820)        # Link / URL source
    tap(540, 650)        # URL field
    adb("shell", "input", "text", url.replace("%", "%25").replace(" ", "%s"), timeout=20)
    tap(900, 1850)       # submit/import
    time.sleep(20)

def proxy_country():
    result = adb("shell", "curl", "-sS", "--max-time", "25", "-x", "http://127.0.0.1:7890",
                 "https://www.cloudflare.com/cdn-cgi/trace", timeout=35)
    text = result.stdout.decode("utf-8", "replace")
    match = re.search(r"(?m)^loc=([A-Za-z]{2})\s*$", text)
    return match.group(1).upper() if match else "unknown"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apk", required=True); parser.add_argument("--url", required=True)
    parser.add_argument("--out", required=True); args = parser.parse_args()
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    installed = adb("install", "-r", args.apk, timeout=180)
    if installed.returncode != 0:
        raise RuntimeError("APK install failed")
    start(); shot(out / "startup.png")
    import_subscription(args.url)
    for dark, name in ((False, "light"), (True, "dark")):
        adb("shell", "cmd", "uimode", "night", "yes" if dark else "no", timeout=15)
        start(); time.sleep(3); shot(out / f"{name}-idle.png")
        tap(880, 600)       # power control
        time.sleep(12); country = proxy_country(); shot(out / f"{name}-running.png")
        tap(880, 600); time.sleep(4)
        with (out / f"{name}-country.json").open("w") as handle:
            json.dump({"theme": name, "exit_country": country}, handle)

if __name__ == "__main__": main()
