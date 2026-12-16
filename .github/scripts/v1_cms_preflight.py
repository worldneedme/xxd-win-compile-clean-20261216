"""Validate the configured CMS recipient before a private checkout."""
import base64
import binascii
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess


def stop(reason):
    raise SystemExit(f"V1_CMS_PREFLIGHT_FAILED reason={reason}")


def invoke(tool, args, payload=None):
    try:
        return subprocess.run(
            [tool, *args], input=payload, capture_output=True, timeout=15
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def main():
    expected = os.environ.get("CERT_DER_SHA256", "")
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        stop("FINGERPRINT_FORMAT")
    try:
        raw = base64.b64decode(os.environ.get("PUBLIC_CERT_B64", ""), validate=True)
    except (binascii.Error, ValueError):
        stop("CERT_BASE64")
    if len(raw) > 8192 or not re.fullmatch(
        rb"-----BEGIN CERTIFICATE-----\r?\n[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----\s*", raw
    ):
        stop("CERT_PEM")

    root = Path(os.environ["RUNNER_TEMP"]) / "v1-sealed"
    root.mkdir(mode=0o700, exist_ok=False)
    for folder in ("logs", "output", "cipher"):
        (root / folder).mkdir(mode=0o700)
    cert = root / "recipient.pem"
    cert.write_bytes(raw)
    probe = root / "proof.cms"
    candidates = [
        shutil.which("openssl"),
        "/opt/homebrew/opt/openssl@3/bin/openssl",
        "/usr/local/opt/openssl@3/bin/openssl",
    ]
    reason = "OPENSSL_MISSING"
    for tool in dict.fromkeys(candidates):
        if tool is None or not Path(tool).is_file():
            continue
        der = invoke(tool, ["x509", "-in", str(cert), "-outform", "DER"])
        if der is None or der.returncode or not der.stdout:
            if reason == "OPENSSL_MISSING":
                reason = "CERT_PARSE"
            continue
        if hashlib.sha256(der.stdout).hexdigest() != expected:
            stop("FINGERPRINT_MISMATCH")
        reason = "CMS_AES_256_GCM_UNAVAILABLE"
        try:
            encrypted = invoke(
                tool,
                ["cms", "-encrypt", "-binary", "-aes-256-gcm", "-outform", "DER",
                 "-out", str(probe), str(cert)],
                payload=b"unclassified probe",
            )
            if encrypted is None or encrypted.returncode or not probe.is_file():
                continue
            envelope = invoke(
                tool, ["cms", "-cmsout", "-inform", "DER", "-in", str(probe), "-noout"]
            )
            if probe.stat().st_size <= 128 or envelope is None or envelope.returncode:
                continue
            (root / "sealer.txt").write_text(tool, encoding="utf-8")
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                output.write("ready=yes\n")
            print("V1_CMS_PREFLIGHT_OK")
            return
        finally:
            probe.unlink(missing_ok=True)
    stop(reason)


if __name__ == "__main__":
    main()
