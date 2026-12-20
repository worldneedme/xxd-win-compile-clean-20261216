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
