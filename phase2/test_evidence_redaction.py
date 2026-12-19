"""Hosted synthetic tests for fail-closed evidence hygiene; no network or secrets."""
import importlib.util
import json
import tempfile
from pathlib import Path

module_path = Path(__file__).with_name("verify_evidence.py")
spec = importlib.util.spec_from_file_location("verify_evidence", module_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
secret = "https://invalid.example/secret"

with tempfile.TemporaryDirectory() as temporary:
    base = Path(temporary)

    def fixture(name):
        root = base / name
        root.mkdir()
        (root / "gates.json").write_text(json.dumps({
            "status": "passed", "node_selection": {"node_index": 1, "group_type": "select"},
            "command_basename_sha256": "abc", "content_type_class": "html",
        }), encoding="utf-8")
        return root

    clean = fixture("clean")
    (clean / "idle-1.png").write_bytes(b"synthetic")
    (clean / "failure-screenshot-2.json").write_text('{"omitted": true}', encoding="utf-8")
    assert module.evidence_violations(clean, secret) == []

    cases = []
    root = fixture("url")
    (root / "bad.json").write_text(json.dumps({"error": secret}), encoding="utf-8")
    cases.append((root, {"url-or-share-link", "subscription-secret"}))
    root = fixture("path")
    (root / "bad.json").write_text(json.dumps({"error": "C:\\private\\app.log"}), encoding="utf-8")
    cases.append((root, {"raw-path"}))
    root = fixture("command")
    (root / "bad.json").write_text(json.dumps({"cmdline": "fixed-placeholder"}), encoding="utf-8")
    cases.append((root, {"forbidden-evidence-key"}))
    root = fixture("failed-image")
    (root / "failure-screenshot-1.json").write_text('{"omitted": true}', encoding="utf-8")
    (root / "idle-1.png").write_bytes(b"synthetic")
    cases.append((root, {"failed-round-image"}))
    root = fixture("raw-text")
    (root / "app.txt").write_text("fixed-placeholder", encoding="utf-8")
    cases.append((root, {"raw-text-file"}))
    root = fixture("raw-log")
    (root / "app.log").write_text("fixed-placeholder", encoding="utf-8")
    cases.append((root, {"unexpected-file-type"}))
    root = base / "missing-gates"
    root.mkdir()
    cases.append((root, {"gates-result-missing"}))

    for root, expected in cases:
        actual = set(module.evidence_violations(root, secret))
        assert expected <= actual, (root.name, sorted(actual))
        assert secret not in str(actual)
    print(f"evidence verifier: {len(cases) + 1} hosted cases passed")
