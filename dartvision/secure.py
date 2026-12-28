"""The certificate for the secure (https) copy of the web page.

Browsers only let a page use the microphone if it's secure, so Settings > Announcer sounds > Record opens
the same page over https. The certificate is made here, on this computer, so nobody has vouched for it and
the browser warns once. It's kept in secure/ next to config.yaml, never in the repository.
"""
import os
import shutil
import socket
import ssl
import subprocess

DAYS = 800                  # Apple won't accept one that lasts more than 825 days


def _openssl(*args):
    return subprocess.run(["openssl", *args], capture_output=True, timeout=30).returncode == 0


def context(folder="secure"):
    """An ssl context for the https server, making the certificate first if there isn't one (or it's about
    to run out). None if it can't be made (no openssl)."""
    crt, key = os.path.join(folder, "cert.pem"), os.path.join(folder, "key.pem")
    try:
        have = os.path.exists(crt) and os.path.exists(key)
        if shutil.which("openssl") and not (have and _openssl("x509", "-in", crt, "-noout", "-checkend", str(30 * 86400))):
            os.makedirs(folder, mode=0o700, exist_ok=True)
            host = socket.gethostname().split(".")[0] or "dartvision"
            names = ",".join(dict.fromkeys(["DNS:dartvision.local", f"DNS:{host}.local", f"DNS:{host}", "DNS:localhost"]))
            if not _openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                            "-keyout", key + ".new", "-out", crt + ".new", "-days", str(DAYS), "-subj", "/CN=dartvision",
                            "-addext", "subjectAltName=" + names, "-addext", "extendedKeyUsage=serverAuth"):
                return None
            os.chmod(key + ".new", 0o600)
            os.replace(key + ".new", key)
            os.replace(crt + ".new", crt)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(crt, key)
        return ctx
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
