"""Hosted stdlib tests for the subscription classifier; no network or secrets."""
import ast
import base64
import binascii
import re
from pathlib import Path

source = Path(__file__).with_name("gates_win_x64.py").read_text(encoding="utf-8")
tree = ast.parse(source, filename="gates_win_x64.py")
names = {"_named_yaml_entries", "subscription_payload_info", "safe_error"}
functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
assert {node.name for node in functions} == names
namespace = {"base64": base64, "binascii": binascii, "re": re}
exec(compile(ast.Module(body=functions, type_ignores=[]), "gates_win_x64.py", "exec"), namespace)
classify = namespace["subscription_payload_info"]

yaml_payload = b"""mixed-port: 7890
allow-lan: false
proxies:
  - name: test-node-a
    type: ss
    server: 192.0.2.1
    port: 443
  - name: test-node-b
    type: ss
    server: 192.0.2.2
    port: 443
proxy-groups:
  - name: test-group
    type: select
    proxies:
      - test-node-a
      - test-node-b
"""
proxies_only = b"""proxies:
  - name: test-node-a
    type: trojan
    server: 192.0.2.1
    port: 443
"""
inline = b"proxies: [{name: test-node-a, type: ss, server: 192.0.2.1, port: 443}]\n"
html = b"<!doctype html><html><head><title>Error</title></head><body>" + b"x" * 5700 + b"</body></html>"
challenge = b"<!doctype html><html><head><title>Just a moment...</title></head><body>Cloudflare</body></html>"
misleading_html = b"<html><body><pre>proxies:\n  - name: not-a-real-node\n</pre></body></html>" + b"x" * 64
share_links = b"ss://Y2hhcmNoYXRyLXNlYW1zOnBhc3N3b3Jk@192.0.2.1:443\nvmess://eyJ2IjoiMiJ9\n"

cases = [
    ("yaml-despite-html-mime", yaml_payload, True, "clash-yaml", 1),
    ("proxies-only", proxies_only, True, "clash-yaml", 1),
    ("inline-proxies", inline, True, "clash-yaml", 1),
    ("html-error", html, False, "unknown", 0),
    ("cloudflare-challenge", challenge, False, "unknown", 0),
    ("misleading-html", misleading_html, False, "unknown", 0),
    ("plain-share-links", share_links, True, "share-links", 2),
    ("base64-share-links", base64.b64encode(share_links), True, "share-links", 2),
    ("base64-yaml", base64.b64encode(yaml_payload), True, "clash-yaml", 1),
    ("too-small", b"{}", False, "unknown", 0),
    ("not-yaml", b"a" * 128, False, "unknown", 0),
]
for name, payload, usable, fmt, entries in cases:
    row = classify(payload)
    actual = (row["usable"], row["format"], row["importable_entries"])
    expected = (usable, fmt, entries)
    if actual != expected:
        raise AssertionError(f"{name}: expected {expected}, got {actual}; metadata={row}")
print(f"subscription classifier: {len(cases)} hosted cases passed")

safe_error = namespace["safe_error"]
assert safe_error(RuntimeError("G4 running Bloom control lacks the card-coloured centre disc")) == "G4 "
assert safe_error(RuntimeError("https://invalid.example/secret node-name")) == "RuntimeError"
for forbidden in (
    'f"import-popup-ocr-{n}.txt"',
    'f"failure-{n}.png"',
    'f"{prefix}-{n}.{stream}.log"',
    '"cmdline": redact_value',
    "dst.write_bytes(raw)",
    "app_out = open(",
):
    assert forbidden not in source, f"raw-evidence regression: {forbidden}"
assert "screenshot withheld because OCR contains URL text" in source
assert "try: clear_clipboard()" in source
print("evidence redaction regression checks passed")
