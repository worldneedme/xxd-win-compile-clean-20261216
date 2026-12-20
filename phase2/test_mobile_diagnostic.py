"""Hosted fail-closed regression tests for mobile diagnostic redaction."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
from unittest import mock
import xml.etree.ElementTree as ET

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
    macos = load("macos_ui_diagnostic")
    class Point:
        x = 1.25
        y = 2.5
    class Size:
        width = 30.0
        height = 40.0
    class Value:
        def pointValue(self):
            return Point()
        def sizeValue(self):
            return Size()
    assert macos.point_value(Value(), "point") == [1.25, 2.5]
    assert macos.point_value(Value(), "size") == [30.0, 40.0]
    class CoreGraphicsValue:
        def CGPointValue(self):
            return Point()
        def CGSizeValue(self):
            return Size()
    assert macos.point_value(CoreGraphicsValue(), "point") == [1.25, 2.5]
    assert macos.point_value(CoreGraphicsValue(), "size") == [30.0, 40.0]
    fake_accessibility = types.SimpleNamespace(
        AXUIElementCopyAttributeValue=lambda element, attribute, unused: (0, "Dashboard"),
        AXUIElementSetAttributeValue=lambda element, attribute, value: 0,
    )
    with mock.patch.dict(sys.modules, {"ApplicationServices": fake_accessibility}):
        assert macos.copy_attr_status(object(), "AXTitle") == (0, "Dashboard")
        assert macos.set_attr(object(), "AXManualAccessibility", True) == 0
    android = load("android_ui_diagnostic")
    class InstallResult:
        returncode = 1
        stdout = b"adb: failed to install /private/path/app.apk: Failure [INSTALL_FAILED_NO_MATCHING_ABIS: failed to extract native libraries]\n"
        stderr = b"raw path /Users/runner/private must not be persisted\n"
    install = android.installer_diagnostics(InstallResult())
    assert install["error_codes"] == ["INSTALL_FAILED_NO_MATCHING_ABIS"]
    assert install["failure_codes"] == ["INSTALL_FAILED_NO_MATCHING_ABIS"]
    assert install["failure_bracket_class"] == "install_failed_code"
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
    assert version["failure_bracket_class"] == "missing"
    assert "older version code" not in json.dumps(version)
    assert "/private/path" not in json.dumps(version)
    class UncodedVersionResult:
        returncode = 1
        stdout = b"Failure [currently installed version is newer]\n"
        stderr = b""
    uncoded = android.installer_diagnostics(UncodedVersionResult())
    assert uncoded["failure_bracket_class"] == "other"
    assert uncoded["error_classes"] == ["version_downgrade"]
    assert {"currently", "installed", "newer", "version"} <= set(uncoded["stdout_token_classes"])
    assert "currently installed version is newer" not in json.dumps(uncoded)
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

    class NestedParserResult:
        returncode = 1
        stdout = b"Performing Streamed Install\n"
        stderr = b"adb: failed to install /private/path/app.apk: Failure [INSTALL_PARSE_FAILED_BAD_MANIFEST: Failed parse during installPackageLI: /data/app/base.apk (at Binary XML file line #7)]\n"
    nested_parser = android.installer_diagnostics(NestedParserResult())
    assert nested_parser["error_codes"] == ["INSTALL_PARSE_FAILED_BAD_MANIFEST"]
    assert nested_parser["failure_codes"] == ["INSTALL_PARSE_FAILED_BAD_MANIFEST"]
    assert nested_parser["failure_bracket_class"] == "install_failed_code"
    assert "package_parse_error" in nested_parser["error_classes"]
    nested_serialized = json.dumps(nested_parser)
    assert "/private/path" not in nested_serialized
    assert "/data/app" not in nested_serialized
    assert "Failed parse during" not in nested_serialized
    class NumericFailureResult:
        returncode = 1
        stdout = b"Failure [-120]\n"
        stderr = b""
    numeric = android.installer_diagnostics(NumericFailureResult())
    assert numeric["failure_codes"] == ["-120"]
    assert numeric["failure_bracket_class"] == "numeric_code"
    class ResourcesArscResult:
        returncode = 1
        stdout = b"Failure [-124: Failed parse during installPackageLI: resources.arsc compressed /private/path]\n"
        stderr = b""
    resources_arsc = android.installer_diagnostics(ResourcesArscResult())
    assert resources_arsc["failure_codes"] == ["-124"]
    assert resources_arsc["failure_status_names"] == ["INSTALL_PARSE_FAILED_RESOURCES_ARSC_COMPRESSED"]
    assert resources_arsc["failure_bracket_class"] == "numeric_code"
    assert "resources_arsc_alignment" in resources_arsc["error_classes"]
    resources_serialized = json.dumps(resources_arsc)
    assert "/private/path" not in resources_serialized
    assert "Failed parse during" not in resources_serialized

    class LogcatResult:
        returncode = 0
        stdout = (b"AndroidRuntime: FATAL EXCEPTION: main private synthetic text\n"
                  b"UnsatisfiedLinkError: dlopen failed: libclash.so /private/path https://invalid.example\n"
                  b"SIGSEGV libflutter.so libapp.so FlutterJNI\n")
        stderr = b"raw serial and subscription must not be persisted"
    original_adb = android.adb
    logcat_calls = []
    def fake_logcat_adb(*args, **kwargs):
        logcat_calls.append(args)
        return LogcatResult()
    android.adb = fake_logcat_adb
    try:
        logcat = android.logcat_diagnostics(["98765"])
    finally:
        android.adb = original_adb
    assert logcat_calls == [("logcat", "-d", "-v", "brief", "--pid", "98765")]
    assert logcat["scope"] == "application_pids" and logcat["process_count"] == 1
    assert "pids" not in logcat and "98765" not in json.dumps(logcat)
    try:
        android.logcat_diagnostics([])
    except ValueError:
        pass
    else:
        raise AssertionError("unscoped logcat was accepted")
    assert logcat["signature_counts"]["fatal_exception"] == 1
    assert logcat["signature_counts"]["fatal_main"] == 1
    assert logcat["signature_counts"]["native_link_error"] == 1
    assert logcat["signature_counts"]["concord_native_mentioned"] == 1
    assert logcat["signature_counts"]["sigsegv"] == 1
    logcat_serialized = json.dumps(logcat)
    assert "/private/path" not in logcat_serialized
    assert "https://" not in logcat_serialized
    assert "private synthetic" not in logcat_serialized
    assert "raw serial" not in logcat_serialized

    launch_calls = []
    def fake_launch_adb(*args, **kwargs):
        launch_calls.append(args)
        return android.subprocess.CompletedProcess(args, 0, b"", b"")
    android.adb = fake_launch_adb
    try:
        cleared, launched = android.launch_explicit_activity()
    finally:
        android.adb = original_adb
    assert cleared.returncode == 0 and launched.returncode == 0
    assert launch_calls[0] == ("logcat", "-c")
    assert launch_calls[1][:6] == ("shell", "am", "start", "-W", "-n", "com.follow.clash/com.follow.clash.MainActivity")

    hierarchy = (b'UI hierchary dumped to: /dev/tty\n'
                 b'<hierarchy rotation="0"><node text="Dashboard" '
                 b'content-desc="private synthetic" bounds="[0,0][1,1]" />'
                 b'</hierarchy>\nraw serial https://invalid.example /private/path\n')
    parsed = android.parse_uia_hierarchy(hierarchy)
    assert parsed.tag == "hierarchy" and len(list(parsed.iter("node"))) == 1
    try:
        android.parse_uia_hierarchy(b"raw serial https://invalid.example /private/path")
    except ET.ParseError as exc:
        assert "private" not in str(exc) and "https://" not in str(exc)
    else:
        raise AssertionError("missing UI hierarchy envelope was accepted")

    original_adb = android.adb
    explicit_calls = []
    def fake_explicit_adb(*args, **kwargs):
        explicit_calls.append(args)
        if args[0] == "push":
            return android.subprocess.CompletedProcess(args, 0, b"", b"")
        if args[:3] == ("shell", "pm", "install"):
            # pm can print Failure while adb shell itself returns zero.
            return android.subprocess.CompletedProcess(
                args, 0, b"Failure [INSTALL_FAILED_INVALID_APK: synthetic]\n",
                b"raw /private/path must not be persisted\n")
        if args[:2] == ("shell", "rm"):
            return android.subprocess.CompletedProcess(args, 0, b"", b"")
        raise AssertionError("unexpected synthetic adb call")
    android.adb = fake_explicit_adb
    try:
        explicit, explicit_attempts = android.install_explicit_push("/private/path/app.apk")
    finally:
        android.adb = original_adb
    assert explicit.returncode == 1
    assert [row["stage"] for row in explicit_attempts] == ["push", "pm_install"]
    assert explicit_attempts[-1]["transport_returncode"] == 0
    assert explicit_attempts[-1]["error_codes"] == ["INSTALL_FAILED_INVALID_APK"]
    assert explicit_attempts[-1]["cleanup_returncode"] == 0
    assert any(call[:2] == ("shell", "rm") for call in explicit_calls)
    explicit_serialized = json.dumps(explicit_attempts)
    assert "/private/path" not in explicit_serialized
    assert "/data/local/tmp" not in explicit_serialized
    assert "v1-acceptance-" not in explicit_serialized

    push_calls = []
    def fake_failed_push(*args, **kwargs):
        push_calls.append(args)
        if args[0] == "push":
            return android.subprocess.CompletedProcess(
                args, 1, b"", b"adb: error: cannot stat '/private/path/app.apk'\n")
        if args[:2] == ("shell", "rm"):
            return android.subprocess.CompletedProcess(args, 0, b"", b"")
        raise AssertionError("pm must not run after a failed push")
    android.adb = fake_failed_push
    try:
        pushed, push_attempts = android.install_explicit_push("/private/path/app.apk")
    finally:
        android.adb = original_adb
    assert pushed.returncode == 1 and len(push_attempts) == 1
    assert push_attempts[0]["stage"] == "push"
    assert "cannot_stat_apk" in push_attempts[0]["error_classes"]
    assert not any(call[:3] == ("shell", "pm", "install") for call in push_calls)
    assert "/private/path" not in json.dumps(push_attempts)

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

    class PidResult:
        returncode = 0
        stdout = b"98765\n"
        stderr = b"private serial must not be persisted"
    pid_calls = []
    def fake_pid_adb(*args, **kwargs):
        pid_calls.append(args)
        return PidResult()
    android.adb = fake_pid_adb
    try:
        assert android.application_pids() == ["98765"]
    finally:
        android.adb = original_adb
    assert pid_calls == [("shell", "pidof", "com.follow.clash")]

    emulator = load("android_emulator_diagnostic")
    with tempfile.TemporaryDirectory() as temporary:
        synthetic_log = Path(temporary) / "emulator.log"
        synthetic_log.write_text(
            "HVF error arm64 qemu-system-aarch64 crashed\n"
            "raw serial https://invalid.example /Users/runner/private\n",
            encoding="utf-8",
        )
        emulator_report = emulator.emulator_log_diagnostics(synthetic_log)
    assert emulator_report["signature_counts"]["hypervisor_framework"] == 1
    assert emulator_report["signature_counts"]["native_arm64"] == 2
    assert emulator_report["signature_counts"]["crash"] == 1
    assert emulator_report["raw_lines_persisted"] is False
    emulator_serialized = json.dumps(emulator_report)
    assert "raw serial" not in emulator_serialized
    assert "https://" not in emulator_serialized
    assert "/Users/runner" not in emulator_serialized
    devices = emulator.parse_device_states(
        "List of devices attached\nemulator-1234\tdevice\n127.0.0.1:5555\toffline\n"
    )
    assert devices["device_count"] == 2
    assert devices["state_counts"] == {"device": 1, "offline": 1}
    assert "emulator-1234" not in json.dumps(devices)
    assert "127.0.0.1" not in json.dumps(devices)
    processes = emulator.classify_processes(
        "/private/qemu-system-aarch64\nemulator\nqemu-system-riscv64\n"
    )
    assert processes["process_counts"] == {"emulator": 1, "qemu_arm64": 1, "other_qemu": 1}
    assert processes["pids_persisted"] is False
    assert processes["command_lines_persisted"] is False
    assert "/private" not in json.dumps(processes)

    verifier = load("verify_evidence")
    with tempfile.TemporaryDirectory() as temporary:
        missing = Path(temporary) / "missing"
        assert verifier.evidence_violations(missing) == ["evidence-directory-missing"]
        empty = Path(temporary) / "empty"
        empty.mkdir()
        assert "gates-result-missing" in verifier.evidence_violations(empty)
        json.dumps(verifier.evidence_violations(missing))
    print(json.dumps({"status": "passed", "suites": 4}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Hosted tracebacks can contain runner paths; retain only a fixed label.
        print(json.dumps({"status": "failed", "error_class": "hosted_regression_failed"}))
        raise SystemExit(1) from None
