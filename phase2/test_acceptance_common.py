"""Hosted synthetic regression tests; no emulator/build is run locally."""
import json
from pathlib import Path
import tempfile
import unittest
import sys

from PIL import Image, ImageDraw

# unittest discovery starts at the repository root; direct execution starts in
# phase2. Support both hosted invocation styles without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from acceptance_common import (
    country_from_trace, fetch_subscription, fixed_label, proxy_port,
    reject_sensitive_text, routable_node_selection, subscription_payload_info,
    validate_country, validate_g4,
)


class CommonTests(unittest.TestCase):
    def test_sensitive_values_fail_closed(self):
        for value in ("https://example.invalid/token", "hy2://example.invalid", "tuic://x", "/Users/runner/x"):
            with self.subTest(value_type=value.split(":", 1)[0]), self.assertRaises(RuntimeError):
                reject_sensitive_text(value)
        self.assertEqual(fixed_label(" Dashboard "), "Dashboard")
        self.assertIsNone(fixed_label("a raw node name"))

    def test_payload_and_match_selection(self):
        payload = """mixed-port: 7890
proxies:
  - {name: '中文甲', type: ss, server: invalid, port: 443}
  - {name: '中文乙', type: ss, server: invalid, port: 443}
  - {name: 'English', type: ss, server: invalid, port: 443}
proxy-groups:
  - {name: 'MATCH-GROUP', type: select, proxies: ['中文甲', '中文乙', 'English']}
rules: ['MATCH,MATCH-GROUP']
""".encode("utf-8")
        data, info = subscription_payload_info(payload)
        self.assertTrue(info["usable"] if "usable" in info else True)
        self.assertEqual(info["proxy_entries"], 3)
        self.assertEqual(proxy_port(data), 7890)
        first = routable_node_selection(data, 1)
        second = routable_node_selection(data, 2)
        self.assertEqual(first["metadata"]["candidate_count"], 2)
        self.assertNotEqual(first["node"], second["node"])
        self.assertNotIn("node", first["metadata"])
        self.assertNotIn("group", first["metadata"])

    def test_trace_returns_country_only(self):
        self.assertEqual(country_from_trace("fl=1\nip=192.0.2.1\nloc=sg\n"), "SG")
        self.assertEqual(validate_country("us"), "US")
        with self.assertRaises(RuntimeError):
            country_from_trace("ip=192.0.2.1\n")

    def _image(self, path, dark, running):
        background = (28, 28, 30) if dark else (248, 248, 250)
        image = Image.new("RGB", (260, 220), background)
        draw = ImageDraw.Draw(image)
        # Semantics-owned power bounds are 104x104; validation adds the same
        # card margin and normalizes to the Win x64 160x160 reference crop.
        bounds = (78, 58, 182, 162)
        draw.ellipse((78, 58, 182, 162), fill=(0, 122, 255))
        cx, cy = 130, 110
        if running:
            draw.ellipse((cx - 31, cy - 31, cx + 31, cy + 31), fill=background)
            ink = (0, 122, 255)
        else:
            ink = (255, 255, 255)
        draw.line((cx, cy - 25, cx, cy - 3), fill=ink, width=5)
        draw.arc((cx - 22, cy - 20, cx + 22, cy + 24), 300, 240, fill=ink, width=5)
        # Circle-clipped flag with a coloured signal and neutral outer corners.
        flag_bounds = (15, 15, 79, 79)
        draw.ellipse(flag_bounds, fill=(240, 248, 255))
        draw.rectangle((15, 35, 79, 48), fill=(210, 40, 50))
        draw.rectangle((15, 49, 79, 62), fill=(30, 80, 180))
        image.save(path)
        return bounds, flag_bounds

    def test_normalized_win_g4_idle_and_running(self):
        with tempfile.TemporaryDirectory() as temp:
            for dark, running in ((False, False), (True, True), (False, True), (True, False)):
                path = Path(temp) / f"{dark}-{running}.png"
                power, flag = self._image(path, dark, running)
                metrics = validate_g4(path, running, dark, power, flag if running else None)
                self.assertTrue(metrics["theme_verified"])
                self.assertGreaterEqual(metrics["exact_primary_pixels"], 20)
                # The accepted reference stem is 15 rows; arc pixels are disjoint.
                self.assertGreaterEqual(metrics["power_glyph_segment_pixels"], 15)
                row = json.loads((Path(temp) / f"{dark}-{running}-g4.json").read_text())
                self.assertEqual(row["running"], running)


if __name__ == "__main__":
    unittest.main()
