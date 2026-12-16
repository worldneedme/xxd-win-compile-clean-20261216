#!/usr/bin/env python3
"""Validate V1's regenerated lock, without changing source or invoking Flutter."""
import argparse
import hashlib
import json
import pathlib
import re
import urllib.request

import yaml

BASE_BLOB = "28a60599758aa368b0e5f15b16c394bd8a8ea8e0"
MANIFEST_BLOB = "c49dbcba549e7302f8892b42d5dc3a775ac209f9"
HOSTED = {
    "app_links": "7.2.2", "app_links_linux": "1.0.5",
    "app_links_platform_interface": "2.0.4", "app_links_web": "1.0.5",
    "connectivity_plus": "7.0.0", "connectivity_plus_platform_interface": "2.1.0",
    "nm": "0.5.0", "screen_retriever": "0.2.2", "screen_retriever_linux": "0.2.2",
    "screen_retriever_macos": "0.2.2", "screen_retriever_platform_interface": "0.2.2",
    "screen_retriever_windows": "0.2.2",
}
PATH_DEPS = {n: "0.0.1" for n in ("proxy", "tray", "wifi_ssid", "window")}
DIRECT_HOSTED = {"app_links", "connectivity_plus", "screen_retriever"}
HASH = re.compile(r"[0-9a-f]{64}\Z")

class AuditError(Exception):
    pass

def gate(ok, reason):
    if not ok:
        raise AuditError(reason)

class Strict(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = {}
        for k, v in node.value:
            key = self.construct_object(k, deep=deep)
            gate(isinstance(key, str) and key not in result, "duplicate or non-string YAML key")
            result[key] = self.construct_object(v, deep=deep)
        return result

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def official_hash(name, version):
    api = f"https://pub.dev/api/packages/{name}/versions/{version}"
    archive = f"https://pub.dev/api/archives/{name}-{version}.tar.gz"
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(urllib.request.Request(api, headers={"Accept": "application/json"}), timeout=20) as res:
            gate(res.status == 200 and res.geturl() == api, "unexpected official response: " + name)
            raw = res.read(2_000_001)
        gate(len(raw) <= 2_000_000, "official metadata exceeds bound: " + name)
        obj = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise AuditError("official metadata unavailable: " + name) from exc
    gate(obj.get("version") == version and obj.get("pubspec", {}).get("name") == name
         and obj.get("archive_url") == archive, "official metadata identity mismatch: " + name)
    h = obj.get("archive_sha256")
    gate(isinstance(h, str) and HASH.fullmatch(h), "missing official hash: " + name)
    return h

def read_small(path):
    with pathlib.Path(path).open("rb") as f:
        raw = f.read(250_001)
    gate(len(raw) <= 250_000, "input exceeds permitted size")
    return raw

def git_blob(raw):
    return hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()

def load_lock(raw):
    data = yaml.load(raw, Loader=Strict)
    gate(isinstance(data, dict) and set(data) == {"packages", "sdks"}, "unexpected lock top-level fields")
    gate(isinstance(data["packages"], dict) and isinstance(data["sdks"], dict), "unexpected lock structure")
    return data

def audit(baseline, regen_a, regen_b, verify_official, baseline_blob=BASE_BLOB):
    gate(git_blob(baseline) == baseline_blob, "baseline blob mismatch")
    before, after, other = map(load_lock, (baseline, regen_a, regen_b))
    gate(after == other and regen_a == regen_b, "A/B regenerated locks differ")
    gate(after["sdks"] == before["sdks"], "SDK constraints changed")
    prev, next_ = before["packages"], after["packages"]
    gate(len(prev) == 196 and len(next_) == 212, "unexpected package counts")
    old_changed = sorted(k for k, row in prev.items() if next_.get(k) != row)
    gate(not old_changed, "original entries changed: " + ", ".join(old_changed))
    new = set(next_) - set(prev)
    gate(new == set(HOSTED) | set(PATH_DEPS), "unexpected additions or missing historical dependencies")
    for n, v in PATH_DEPS.items():
        gate(next_[n] == {"version": v, "dependency": "direct main", "source": "path",
                         "description": {"path": "plugins/" + n, "relative": True}},
             "path identity mismatch: " + n)
    for n, v in HOSTED.items():
        row = next_[n]
        gate(isinstance(row, dict), "bad hosted row: " + n)
        d = row.get("description")
        gate(isinstance(d, dict) and set(d) == {"name", "url", "sha256"},
             "hosted description mismatch: " + n)
        digest = d.get("sha256")
        gate(row == {"version": v, "dependency": "direct main" if n in DIRECT_HOSTED else "transitive",
                     "source": "hosted", "description": {"name": n, "url": "https://pub.dev", "sha256": digest}}
             and isinstance(digest, str) and HASH.fullmatch(digest), "hosted identity mismatch: " + n)
    # Stage all static checks before using the fixed official GET endpoints.
    for n, v in HOSTED.items():
        gate(next_[n]["description"]["sha256"] == verify_official(n, v), "official archive hash mismatch: " + n)
    return {"preserved": 196, "added_official_hosted": 12, "added_pinned_paths": 4,
            "sdk_constraints": "unchanged", "ab_byte_identical": True}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("original_lock")
    p.add_argument("regenerated_baseline_lock")
    p.add_argument("regenerated_preview_lock")
    p.add_argument("--baseline-manifest", required=True)
    p.add_argument("--preview-manifest", required=True)
    args = p.parse_args()
    try:
        gate(all(git_blob(read_small(f)) == MANIFEST_BLOB
                 for f in (args.baseline_manifest, args.preview_manifest)), "pinned manifest blob mismatch")
        print(json.dumps(audit(*map(read_small, (args.original_lock, args.regenerated_baseline_lock,
                                                args.regenerated_preview_lock)), official_hash), sort_keys=True))
    except (AuditError, OSError, yaml.YAMLError):
        # CLI never echoes untrusted document contents, paths, package source text or exceptions.
        raise SystemExit("V1_LOCK_AUDIT_FAILED; inspect internally on the private runner")

if __name__ == "__main__":
    main()
