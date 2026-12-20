"""Hosted stdlib tests for the subscription classifier; no network or secrets."""
import ast
import base64
import binascii
import hashlib
import re
from pathlib import Path
from types import SimpleNamespace

source = Path(__file__).with_name("gates_win_x64.py").read_text(encoding="utf-8")
tree = ast.parse(source, filename="gates_win_x64.py")
names = {"_named_yaml_entries", "subscription_payload_info", "response_content_metadata", "safe_error", "routable_node_selection"}
functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
assert {node.name for node in functions} == names
fixed_errors = next(node for node in tree.body if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "FIXED_ERROR_MESSAGES" for target in node.targets))
namespace = {"base64": base64, "binascii": binascii, "hashlib": hashlib, "re": re}
exec(compile(ast.Module(body=functions + [fixed_errors], type_ignores=[]), "gates_win_x64.py", "exec"), namespace)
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
flow_style = b"""mixed-port: 7890
proxies:
  - {name: test-node-a, type: ss, server: 192.0.2.1, port: 443}
  - {name: test-node-b, type: ss, server: 192.0.2.2, port: 443}
proxy-groups:
  - {name: test-group, type: select, proxies: [test-node-a, test-node-b]}
"""
html = b"<!doctype html><html><head><title>Error</title></head><body>" + b"x" * 5700 + b"</body></html>"
challenge = b"<!doctype html><html><head><title>Just a moment...</title></head><body>Cloudflare</body></html>"
misleading_html = b"<html><body><pre>proxies:\n  - name: not-a-real-node\n</pre></body></html>" + b"x" * 64
share_links = b"ss://Y2hhcmNoYXRyLXNlYW1zOnBhc3N3b3Jk@192.0.2.1:443\nvmess://eyJ2IjoiMiJ9\n"

cases = [
    ("yaml-despite-html-mime", yaml_payload, True, "clash-yaml", 1),
    ("proxies-only", proxies_only, True, "clash-yaml", 1),
    ("inline-proxies", inline, True, "clash-yaml", 1),
    ("flow-style-yaml", flow_style, True, "clash-yaml", 1),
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

mime_metadata = namespace["response_content_metadata"]({"Content-Type": "text/html; charset=utf-8"})
assert mime_metadata == {"content_type_class": "html", "content_type_sha256": hashlib.sha256(b"text/html").hexdigest()}
assert "text/html" not in str(mime_metadata)
print("MIME metadata redaction: hosted synthetic case passed")

select_node = namespace["routable_node_selection"]
fictional_names = ["测试甲", "测试乙", "测试丙", "测试丁", "测试戊"]
fictional_profile = {
    "proxies": [{"name": name, "type": "ss"} for name in fictional_names],
    "proxy-groups": [{"name": "路由组", "type": "select", "proxies": fictional_names}],
    "rules": ["MATCH,路由组"],
}
for round_number, expected_index in ((1, 0), (2, 1), (3, 2), (4, 4)):
    selected = select_node(fictional_profile, round_number)
    assert selected["node"] == fictional_names[expected_index]
    assert selected["metadata"] == {
        "round": round_number, "candidate_count": 5, "node_index": expected_index,
        "group_type": "select", "status": "parsed",
    }
overridden = select_node(fictional_profile, 1, 3)
assert overridden["node"] == fictional_names[3]
assert overridden["base_index"] == 3
assert overridden["metadata"]["node_index"] == 3
for invalid_base in (-1, len(fictional_names), True, "3"):
    try:
        select_node(fictional_profile, 1, invalid_base)
    except RuntimeError as exc:
        assert str(exc).startswith("round 1 base index ")
    else:
        raise AssertionError("invalid round 1 base index was accepted")
print("round 1 base-index bounds: hosted synthetic cases passed")
for invalid in (
    dict(fictional_profile, **{"proxy-groups": [{"name": "路由组", "type": "url-test", "proxies": fictional_names}]}),
    dict(fictional_profile, proxies=[{"name": "node-a", "type": "ss"}], **{"proxy-groups": [{"name": "路由组", "type": "select", "proxies": ["node-a"]}]}),
    dict(fictional_profile, rules=["MATCH,DIRECT"]),
):
    try:
        select_node(invalid, 1)
    except RuntimeError as exc:
        assert str(exc).startswith("MATCH ")
    else:
        raise AssertionError("invalid routable node selection was accepted")
print("routable Chinese-node selection: hosted synthetic cases passed")

safe_error = namespace["safe_error"]
assert safe_error(RuntimeError("G4 running Bloom control lacks the card-coloured centre disc")) == "G4 running Bloom control lacks the card-coloured centre disc"
assert safe_error(RuntimeError("https://invalid.example/secret node-name")) == "RuntimeError"
assert safe_error(RuntimeError("G4 https://invalid.example/secret node-name")) == "RuntimeError"
for forbidden in (
    'f"import-popup-ocr-{n}.txt"',
    'f"failure-{n}.png"',
    'f"{prefix}-{n}.{stream}.log"',
    '"cmdline": redact_value',
    '"command_raw"',
    '"db": str(db)', '"content_type":',
    'f"direct-legacy-{n}-error.txt"',
    "dst.write_bytes(raw)",
    "app_out = open(",
):
    assert forbidden not in source, f"raw-evidence regression: {forbidden}"
assert "screenshot withheld because OCR contains URL text" in source
assert "try: clear_clipboard()" in source
assert '"withheld_files": withheld' in source
assert 'print(json.dumps({"status": "failed", "error": safe_error(exc)}))' in source
print("evidence redaction regression checks passed")

fallback_node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "click_ui_label")
calls = []
def fake_accessible(label, timeout):
    calls.append(("uia", label, timeout))
    if label != "Profiles":
        raise RuntimeError("accessible target not found:")
def fake_ocr(pattern, timeout):
    calls.append(("ocr", pattern, timeout))
    return "link"
fallback_namespace = {"click_accessible": fake_accessible, "click_text": fake_ocr}
exec(compile(ast.Module(body=[fallback_node], type_ignores=[]), "gates_win_x64.py", "exec"), fallback_namespace)
fallback = fallback_namespace["click_ui_label"]
assert fallback("Profiles", "profiles-pattern", 25) == "uia"
assert fallback("Link", "link-pattern", 15) == "ocr"
assert calls == [("uia", "Profiles", 5), ("uia", "Link", 5), ("ocr", "link-pattern", 15)]
assert 'ui_import_subscription(n)' in source
assert 'stage("wait-for-profile")' in source
assert '"fixed_labels": labels' in source
assert 'page_bounds = wait_for_content_page("Profiles"' in source

# Hosted synthetic UIA regression: a labelled Text child must be pressed by
# coordinates, Button semantics win within the same app window, and the side
# navigation label must not be mistaken for the Profiles content header.
class FakeRect:
    def __init__(self, left, top, right, bottom):
        self.left, self.top, self.right, self.bottom = left, top, right, bottom
    def width(self): return self.right - self.left
    def height(self): return self.bottom - self.top

class FakeElement:
    def __init__(self, text, rect, control="Text"):
        self.text, self.rect = text, rect
        self.element_info = SimpleNamespace(control_type=control)
    def is_visible(self): return True
    def window_text(self): return self.text
    def rectangle(self): return self.rect

class FakeWindow(FakeElement):
    def __init__(self, elements):
        super().__init__("V1", FakeRect(0, 0, 1000, 800), "Window")
        self.elements = elements
        self.focus_calls = []
    def descendants(self): return self.elements
    def set_focus(self): self.focus_calls.append(self)

side = FakeElement("Profiles", FakeRect(10, 100, 110, 140))
button = FakeElement("Profiles", FakeRect(400, 300, 600, 360), "Button")
header = FakeElement("Profiles", FakeRect(400, 50, 520, 80))
window = FakeWindow([side, button, header])
clicks = []
uia_namespace = {
    "owned_windows": lambda: [window],
    "pyautogui": SimpleNamespace(click=lambda x, y: clicks.append((x, y))),
    "time": SimpleNamespace(time=lambda: 0, sleep=lambda _: None),
}
uia_nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in {"click_accessible", "wait_for_content_page"}]
exec(compile(ast.Module(body=uia_nodes, type_ignores=[]), "gates_win_x64.py", "exec"), uia_namespace)
uia_namespace["click_accessible"]("Profiles", timeout=5)
assert clicks == [(500, 330)]
assert window.focus_calls == [window]
assert uia_namespace["wait_for_content_page"]("Profiles", timeout=5) == [400, 50, 520, 80]

# Only a unique visible OK control in a modal owned by the app may be dismissed.
class FakeModal(FakeWindow):
    def __init__(self, title, pid, elements):
        super().__init__(elements)
        self.text, self.pid, self.visible = title, pid, True
    def process_id(self): return self.pid
    def is_visible(self): return self.visible
    def descendants(self, control_type=None):
        if control_type is None:
            return self.elements
        return [element for element in self.elements
                if str(element.element_info.control_type) == control_type]

main_window = FakeModal("V1", 42, [])
ok_button = FakeElement("OK", FakeRect(600, 470, 700, 510), "Button")
modal = FakeModal("", 42, [ok_button])
other_process = FakeModal("", 99, [FakeElement("OK", FakeRect(0, 0, 90, 40), "Button")])
modal_clicks = []
def click_modal(x, y):
    modal_clicks.append((x, y))
    modal.visible = False
modal_namespace = {
    "owned_windows": lambda: [main_window],
    "Desktop": lambda backend: SimpleNamespace(windows=lambda: [main_window, modal, other_process]),
    "pyautogui": SimpleNamespace(click=click_modal),
    "time": SimpleNamespace(sleep=lambda _: None),
}
modal_node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "dismiss_owned_ok_dialog")
exec(compile(ast.Module(body=[modal_node], type_ignores=[]), "gates_win_x64.py", "exec"), modal_namespace)
assert modal_namespace["dismiss_owned_ok_dialog"]() is True
assert modal_clicks == [(650, 490)]
assert modal_namespace["dismiss_owned_ok_dialog"]() is False
# Flutter text-child OK controls use the identical ownership/uniqueness checks.
modal.visible = True
modal.elements = [FakeElement("OK", FakeRect(600, 470, 700, 510), "Text")]
modal_namespace["Desktop"] = lambda backend: SimpleNamespace(windows=lambda: [main_window, modal, other_process])
modal_clicks.clear()
assert modal_namespace["dismiss_owned_ok_dialog"]() is True
assert modal_clicks == [(650, 490)]
# Two visible app-owned OK windows are ambiguous and must not be dismissed.
modal.visible = True
second_modal = FakeModal("", 42, [FakeElement("确定", FakeRect(700, 470, 800, 510), "Button")])
modal_namespace["Desktop"] = lambda backend: SimpleNamespace(windows=lambda: [main_window, modal, second_modal, other_process])
modal_clicks.clear()
assert modal_namespace["dismiss_owned_ok_dialog"]() is False
assert modal_clicks == []
# Multiple controls, invalid rectangles, other-process windows and inspection
# errors are all fail-closed with zero clicks.
modal_namespace["Desktop"] = lambda backend: SimpleNamespace(windows=lambda: [main_window, modal])
modal.elements = [FakeElement("OK", FakeRect(600, 470, 700, 510), "Text"),
                  FakeElement("确定", FakeRect(700, 470, 800, 510), "Button")]
assert modal_namespace["dismiss_owned_ok_dialog"]() is False
assert modal_clicks == []
modal.elements = [FakeElement("OK", FakeRect(600, 470, 600, 510), "Text")]
assert modal_namespace["dismiss_owned_ok_dialog"]() is False
assert modal_clicks == []
modal_namespace["Desktop"] = lambda backend: SimpleNamespace(windows=lambda: [main_window, other_process])
other_process.visible = True
assert modal_namespace["dismiss_owned_ok_dialog"]() is False
assert modal_clicks == []
class BrokenModal(FakeModal):
    def descendants(self, control_type=None):
        raise RuntimeError("synthetic inspection failure")
broken = BrokenModal("", 42, [])
modal_namespace["Desktop"] = lambda backend: SimpleNamespace(windows=lambda: [main_window, broken])
assert modal_namespace["dismiss_owned_ok_dialog"]() is False
assert modal_clicks == []
assert '"process_relation": "application" if pid in app_pids else "other"' in source
assert '"process_class": fixed_process_class(pid)' in source
assert '"parent_relation": parent_relation' in source
assert '"control_type": control_type, "visible": visible' in source
assert 'click_add_profile_button(n)' in source

# The legacy startup path must not find/click a foreign Application Error
# window by title or OCR. It delegates to the strict owned-modal gate only.
startup_node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "dismiss_startup_error_dialog")
startup_source = ast.get_source_segment(source, startup_node)
assert "FindWindow" not in startup_source and "click_text" not in startup_source
assert "click_input" not in startup_source and "pyautogui" not in startup_source
startup_namespace = {"dismiss_owned_ok_dialog": lambda: True}
exec(compile(ast.Module(body=[startup_node], type_ignores=[]), "gates_win_x64.py", "exec"), startup_namespace)
assert startup_namespace["dismiss_startup_error_dialog"]() is True

process_node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "fixed_process_class")
process_names = {1: "WONDERX-V1.exe", 2: "WONDERX-V1-Helper.exe", 3: "WerFault.exe", 4: "unlisted.exe"}
class FakeProcess:
    def __init__(self, pid): self.pid = pid
    def name(self): return process_names[self.pid]
process_namespace = {"psutil": SimpleNamespace(Process=FakeProcess)}
exec(compile(ast.Module(body=[process_node], type_ignores=[]), "gates_win_x64.py", "exec"), process_namespace)
assert process_namespace["fixed_process_class"](1) == "application"
assert process_namespace["fixed_process_class"](2) == "application_helper"
assert process_namespace["fixed_process_class"](3) == "windows_error_reporting"
assert process_namespace["fixed_process_class"](4) == "other"

# A modal-intercepted Profiles click retries through UIA only after strict
# owned-modal dismissal; the content-header gate and OCR fallback remain.
open_profiles_node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "open_profiles_page")
navigation_calls = []
navigation_stages = []
def navigation_wait(label, timeout):
    navigation_calls.append(("wait", label, timeout))
    if len([call for call in navigation_calls if call[0] == "wait"]) == 1:
        raise RuntimeError("owned UI content page did not open")
    return [400, 50, 520, 80]
navigation_namespace = {
    "wait_for_content_page": navigation_wait,
    "dismiss_owned_ok_dialog": lambda: navigation_calls.append(("dismiss",)) or True,
    "click_accessible": lambda label, timeout: navigation_calls.append(("uia-retry", label, timeout)) or "uia",
    "click_ui_label": lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("implicit OCR fallback must not run after owned-modal retry")),
    "click_text": lambda pattern, timeout: (_ for _ in ()).throw(AssertionError("OCR must not run after owned-modal retry")),
}
exec(compile(ast.Module(body=[open_profiles_node], type_ignores=[]), "gates_win_x64.py", "exec"), navigation_namespace)
method, bounds = navigation_namespace["open_profiles_page"]("uia", navigation_stages.append)
assert method == "uia+owned-modal-page-retry"
assert bounds == [400, 50, 520, 80]
assert navigation_stages == ["profiles-owned-modal-retry"]
assert [call[0] for call in navigation_calls] == ["wait", "dismiss", "uia-retry", "wait"]

navigation_calls.clear()
navigation_stages.clear()
navigation_namespace["dismiss_owned_ok_dialog"] = lambda: False
navigation_namespace["click_text"] = lambda pattern, timeout: navigation_calls.append(("ocr-retry", timeout))
method, bounds = navigation_namespace["open_profiles_page"]("uia", navigation_stages.append)
assert method == "uia+ocr-page-retry"
assert navigation_stages == ["profiles-ocr-retry"]
assert [call[0] for call in navigation_calls] == ["wait", "ocr-retry", "wait"]
print("Windows UIA-first import fallback, coordinate, content-page, owned-modal, and fixed-stage regressions passed")
