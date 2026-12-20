import hashlib
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest import mock

from phase2 import macos_smoke


class MacosSmokeTests(unittest.TestCase):
    def test_command_timeout_is_fixed_status(self):
        with mock.patch.object(macos_smoke.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired(["open"], 30)):
            rc, output = macos_smoke.command(["open"], 30)
        self.assertEqual((rc, output), (124, b""))

    def test_exact_pids_rejects_name_only_and_child_process_matches(self):
        target = "/Applications/WONDERX.app/Contents/MacOS/WONDERX"
        output = (f" 10 {target}\n 11 /Applications/Other.app/Contents/MacOS/WONDERX\n"
                  f" 12 /bin/sh -c {target}\n 13 {target}\n").encode()
        completed = subprocess.CompletedProcess(["ps"], 0, stdout=output, stderr=b"")
        with mock.patch.object(macos_smoke.subprocess, "run", return_value=completed):
            self.assertEqual(macos_smoke.exact_pids(target), [10, 13])

    def test_png_metadata_and_hash(self):
        header = (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" +
                  struct.pack(">II", 1280, 800) + b"\x08\x02\x00\x00\x00")
        payload = header + b"\x00" * 16
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "screen.png"
            path.write_bytes(payload)
            row = macos_smoke.png_metadata(path)
        self.assertEqual((row["width"], row["height"]), (1280, 800))
        self.assertEqual(row["sha256"], hashlib.sha256(payload).hexdigest())

    def test_invalid_png_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "screen.png"
            path.write_bytes(b"not a png")
            with self.assertRaises(macos_smoke.StageFailure):
                macos_smoke.png_metadata(path)


if __name__ == "__main__":
    unittest.main()
