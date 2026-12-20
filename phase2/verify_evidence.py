"""Fail-closed evidence hygiene check; never prints offending values or paths."""
import json
import os
import re
import sys
from pathlib import Path

FORBIDDEN_KEYS = {
    "cmdline", "command_raw", "command", "db", "path", "text", "window_text",
    "ocr_text", "content_type", "node", "group", "name", "node_name", "group_name",
    "profile", "subscription", "url", "uri",
}
URL_RE = re.compile(r"(?i)(?:https?|ss|ssr|vmess|vless|trojan|hysteria2?|hy2|tuic)://")
RAW_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\|/(?:root|home|Users|tmp|var|private)/)")
IMAGE_RE = re.compile(r"^(idle|connected)-([1-4])(?:-(?:status-card|power-control|flag))?\.png$")
FAILURE_RE = re.compile(r"^failure-screenshot-([1-4])\.json$")
FALLBACK_TEXT = "runas restricted token unavailable; direct same-user interactive fallback\n"


def evidence_violations(root, subscription_url=""):
    root = Path(root)
    violations = set()
    if not root.is_dir():
        return ["evidence-directory-missing"]
    files = [path for path in root.rglob("*") if path.is_file()]
    if not (root / "gates.json").is_file():
        violations.add("gates-result-missing")
    failed_rounds = set()
    for path in files:
        match = FAILURE_RE.fullmatch(path.name)
        if match:
            failed_rounds.add(match.group(1))

    def scan_string(value):
        if URL_RE.search(value):
            violations.add("url-or-share-link")
        if RAW_PATH_RE.search(value):
            violations.add("raw-path")
        if subscription_url and subscription_url in value:
            violations.add("subscription-secret")

    def scan_json(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if str(key).lower() in FORBIDDEN_KEYS:
                    violations.add("forbidden-evidence-key")
                scan_string(str(key))
                scan_json(child)
        elif isinstance(value, list):
            for child in value:
                scan_json(child)
        elif isinstance(value, str):
            scan_string(value)

    for path in files:
        suffix = path.suffix.lower()
        if suffix == ".json":
            try:
                scan_json(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, UnicodeError, json.JSONDecodeError):
                violations.add("invalid-json")
        elif suffix == ".png":
            match = IMAGE_RE.fullmatch(path.name)
            if path.name.startswith("failure-"):
                violations.add("failure-image")
            if not match:
                violations.add("unexpected-image")
            elif match.group(2) in failed_rounds:
                violations.add("failed-round-image")
        elif suffix == ".txt":
            if path.name != "restricted-launch-fallback.txt":
                violations.add("raw-text-file")
            else:
                try:
                    if path.read_text(encoding="utf-8") != FALLBACK_TEXT:
                        violations.add("unexpected-text-content")
                except (OSError, UnicodeError):
                    violations.add("invalid-text-file")
        else:
            violations.add("unexpected-file-type")
    return sorted(violations)


def main():
    root = Path(os.environ.get("EVIDENCE_DIR", "evidence"))
    violations = evidence_violations(root, os.environ.get("SUBSCRIPTION_URL", ""))
    if violations:
        print(json.dumps({"status": "failed", "error": "evidence redaction verification failed", "signatures": violations}))
        return 1
    count = sum(1 for path in root.rglob("*") if path.is_file())
    print(json.dumps({"status": "passed", "files": count}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
