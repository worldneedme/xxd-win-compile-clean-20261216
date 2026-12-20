"""Bounded hosted emulator diagnostics with fixed metadata only.

Raw emulator output, device serials, process command lines, and PIDs are read
only in memory. This module never writes a report file or prints raw output.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

SIGNATURES = {
    "hypervisor_framework": re.compile(r"(?i)\b(?:hvf|hypervisor[ .]framework)\b"),
    "hardware_acceleration": re.compile(r"(?i)\b(?:haxm|kvm|whpx|hvf|acceleration|accel)\b"),
    "native_arm64": re.compile(r"(?i)\b(?:arm64|aarch64)\b"),
    "native_x86_64": re.compile(r"(?i)\bx86_64\b"),
    "crash": re.compile(r"(?i)\b(?:crash(?:ed)?|segmentation fault|sigsegv|sigabrt|abort(?:ed)?)\b"),
    "failure": re.compile(r"(?i)\b(?:error|failed|failure|fatal|invalid|unsupported)\b"),
    "permission": re.compile(r"(?i)\b(?:permission denied|not permitted|unauthorized)\b"),
    "missing_component": re.compile(r"(?i)\b(?:no such file|not found|cannot find)\b"),
    "graphics": re.compile(r"(?i)\b(?:swiftshader|vulkan|gpu|egl)\b"),
    "boot": re.compile(r"(?i)\b(?:boot(?:ed|ing)?|boot-completed)\b"),
}
PROCESS_NAMES = {
    "emulator": "emulator",
    "qemu-system-aarch64": "qemu_arm64",
    "qemu-system-x86_64": "qemu_x86_64",
}
DEVICE_STATES = frozenset({
    "device", "offline", "unauthorized", "recovery", "sideload",
    "bootloader", "connecting", "unknown",
})


def emulator_log_diagnostics(path):
    data = Path(path).read_bytes()
    text = data.decode("utf-8", "replace")
    counts = {
        name: len(pattern.findall(text))
        for name, pattern in SIGNATURES.items()
    }
    return {
        "status": "captured",
        "byte_count": len(data),
        "line_count": len(text.splitlines()),
        "sha256": hashlib.sha256(data).hexdigest(),
        "signature_counts": {name: count for name, count in counts.items() if count},
        "raw_lines_persisted": False,
    }


def parse_device_states(text):
    counts = {state: 0 for state in sorted(DEVICE_STATES)}
    ignored = 0
    for line in text.splitlines()[1:]:
        fields = line.strip().split("\t")
        if len(fields) == 2 and fields[1] in DEVICE_STATES:
            counts[fields[1]] += 1
        elif line.strip():
            ignored += 1
    return {
        "device_count": sum(counts.values()),
        "state_counts": {state: count for state, count in counts.items() if count},
        "ignored_line_count": ignored,
        "serials_persisted": False,
    }


def adb_device_diagnostics():
    try:
        completed = subprocess.run(
            ["adb", "devices"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            check=False, timeout=15,
        )
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "serials_persisted": False}
    except OSError:
        return {"status": "unavailable", "serials_persisted": False}
    report = parse_device_states(completed.stdout.decode("utf-8", "replace"))
    report.update({"status": "captured", "returncode": completed.returncode})
    return report


def classify_processes(text):
    counts = {"emulator": 0, "qemu_arm64": 0, "qemu_x86_64": 0, "other_qemu": 0}
    for line in text.splitlines():
        name = line.strip().rsplit("/", 1)[-1].lower()
        if name in PROCESS_NAMES:
            counts[PROCESS_NAMES[name]] += 1
        elif name.startswith("qemu-system-"):
            counts["other_qemu"] += 1
    return {
        "process_counts": {name: count for name, count in counts.items() if count},
        "pids_persisted": False,
        "command_lines_persisted": False,
    }


def process_diagnostics():
    try:
        completed = subprocess.run(
            ["ps", "-axo", "comm="], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            check=False, timeout=15,
        )
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "pids_persisted": False, "command_lines_persisted": False}
    except OSError:
        return {"status": "unavailable", "pids_persisted": False, "command_lines_persisted": False}
    report = classify_processes(completed.stdout.decode("utf-8", "replace"))
    report.update({"status": "captured", "returncode": completed.returncode})
    return report


def collect(path):
    return {
        "status": "captured",
        "emulator_log": emulator_log_diagnostics(path),
        "adb": adb_device_diagnostics(),
        "processes": process_diagnostics(),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", required=True)
    args = parser.parse_args()
    try:
        report = collect(args.log)
    except Exception:
        # Do not emit exception text: it can contain hosted paths or device data.
        report = {"status": "diagnostic_failed", "error_class": "internal_error"}
    print(json.dumps(report, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
