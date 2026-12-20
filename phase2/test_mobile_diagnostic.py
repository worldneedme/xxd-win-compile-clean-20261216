"""Hosted fail-closed regression tests for mobile diagnostic redaction."""
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def expect_withheld(module, value):
    try:
        module.metadata(value)
    except RuntimeError:
        return
    raise AssertionError("unsafe diagnostic value was not withheld")


def main():
    for name in ("android_ui_diagnostic", "macos_ui_diagnostic"):
        module = load(name)
        assert module.RAW_PATH_RE.search("/Users/runner/private")
        assert module.RAW_PATH_RE.search("C:\\runner\\private")
        assert not module.RAW_PATH_RE.search("Dashboard")
        assert module.metadata("Dashboard")["label"] == "Dashboard"
        for value in ("https://invalid.example", "hy2://invalid.example", "tuic://invalid.example", "/Users/runner/private"):
            expect_withheld(module, value)
        source = (ROOT / f"{name}.py").read_text(encoding="utf-8")
        assert "raw_screenshot_persisted\": False" in source
        assert "image.save(out" not in source
        assert "rgb.save(out" not in source
        assert "idle_image_sha256" not in source
    android = load("android_ui_diagnostic")
    class InstallResult:
        returncode = 1
        stdout = b"adb: failed to install /private/path/app.apk: Failure [INSTALL_FAILED_NO_MATCHING_ABIS: failed to extract native libraries]\n"
        stderr = b"raw path /Users/runner/private must not be persisted\n"
    install = android.installer_diagnostics(InstallResult())
    assert install["error_codes"] == ["INSTALL_FAILED_NO_MATCHING_ABIS"]
    assert install["failure_codes"] == ["INSTALL_FAILED_NO_MATCHING_ABIS"]
    assert install["stdout_class"] == "other"
    serialized = json.dumps(install)
    assert "/private/path" not in serialized and "/Users/runner" not in serialized
    assert "raw path" not in serialized
    class LowercaseInstallResult:
        returncode = 1
        stdout = b"Performing Push Install\n"
        stderr = b"adb: failed to install /private/path/app.apk: Failure [install_failed_invalid_apk: bad package]\n"
    lowercase = android.installer_diagnostics(LowercaseInstallResult())
    assert lowercase["error_codes"] == ["INSTALL_FAILED_INVALID_APK"]
    assert lowercase["failure_codes"] == ["INSTALL_FAILED_INVALID_APK"]
    assert lowercase["stdout_class"] == "performing_push_install"
    assert "push" in lowercase["stdout_token_classes"]
    assert "/private/path" not in json.dumps(lowercase)
    class VersionResult:
        returncode = 1
        stdout = b"Performing Streamed Install\n"
        stderr = b"adb: failed to install /private/path/app.apk: The new package has an older version code than the currently installed package\n"
    version = android.installer_diagnostics(VersionResult())
    assert version["error_codes"] == []
    assert version["error_classes"] == ["version_downgrade"]
    assert "older version code" not in json.dumps(version)
    assert "/private/path" not in json.dumps(version)
    class SecurityResult:
        returncode = 1
        stdout = b""
        stderr = b"java.lang.SecurityException: fixed synthetic exception\n"
    security = android.installer_diagnostics(SecurityResult())
    assert security["exception_classes"] == ["SecurityException"]
    assert "fixed synthetic exception" not in json.dumps(security)
    class MultipleDevicesResult:
        returncode = 1
        stdout = b"Performing Streamed Install\n"
        stderr = b"adb: error: failed to get feature set: more than one device/emulator\n"
    multiple = android.installer_diagnostics(MultipleDevicesResult())
    assert multiple["stdout_class"] == "performing_streamed_install"
    assert multiple["error_classes"] == ["feature_set_failure", "multiple_devices"]
    assert "more than one" not in json.dumps(multiple)
    assert multiple["stderr_token_classes"] == ["adb", "device", "emulator", "error", "failed", "feature", "get", "more", "one", "set", "than"]
    class ClosedResult:
        returncode = 1
        stdout = b"Performing Streamed Install\n"
        stderr = b"adb: error: failed to get feature set: closed\n/private/path/must-not-leak\n"
    closed = android.installer_diagnostics(ClosedResult())
    assert closed["error_classes"] == ["connection_closed", "feature_set_failure"]
    assert "closed" in closed["stderr_token_classes"]
    assert "/private/path" not in json.dumps(closed)

    class DevicesResult:
        returncode = 0
        stdout = b"List of devices attached\nemulator-1234\tdevice\n127.0.0.1:5555\toffline\n"
        stderr = b"private serials must not be persisted\n"
    original_adb = android.adb
    android.adb = lambda *args, **kwargs: DevicesResult()
    try:
        devices = android.device_diagnostics()
    finally:
        android.adb = original_adb
    assert devices["device_count"] == 2
    assert devices["state_classes"] == ["device", "offline"]
    assert "emulator-1234" not in json.dumps(devices)
    assert "127.0.0.1" not in json.dumps(devices)
    assert "private serials" not in json.dumps(devices)

    verifier = load("verify_evidence")
    with tempfile.TemporaryDirectory() as temporary:
        missing = Path(temporary) / "missing"
        assert verifier.evidence_violations(missing) == ["evidence-directory-missing"]
        empty = Path(temporary) / "empty"
        empty.mkdir()
        assert "gates-result-missing" in verifier.evidence_violations(empty)
        json.dumps(verifier.evidence_violations(missing))
    print(json.dumps({"status": "passed", "suites": 3}))


if __name__ == "__main__":
    main()
