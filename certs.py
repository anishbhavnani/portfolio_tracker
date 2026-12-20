"""Make Python HTTPS clients trust the same root certificates as Windows. Certificate verification stays ON.

Why: antivirus HTTPS scanning (e.g. AVG/Avast "Web Shield") and corporate proxies re-sign TLS traffic with
their own root certificate, which they install into the Windows certificate store. Browsers trust it, but
Python libraries use certifi's bundle and fail with "unable to get local issuer certificate".

Fix: on Windows, build <data>/ca-bundle.pem = certifi roots + Windows trusted roots, and point SSL_CERT_FILE,
CURL_CA_BUNDLE (curl_cffi, used by yfinance) and REQUESTS_CA_BUNDLE at it. It must run before yfinance or
curl_cffi is imported, because curl_cffi reads these once at import. config.py calls it first thing.

Skipped when not on Windows, when the user already set one of those variables, or when USE_SYSTEM_CERTS=0.
"""
import os
import ssl
import sys
from pathlib import Path

ENV_VARS = ("SSL_CERT_FILE", "CURL_CA_BUNDLE", "REQUESTS_CA_BUNDLE")
SERVER_AUTH_OID = "1.3.6.1.5.5.7.3.1"


def _windows_root_pems():
    pems = []
    for store in ("ROOT", "CA"):
        try:
            entries = ssl.enum_certificates(store)
        except Exception:
            continue
        for der, encoding, trust in entries:
            # trust is True (all purposes) or a set of OIDs; keep only certs trusted for TLS server auth
            if encoding == "x509_asn" and (trust is True or SERVER_AUTH_OID in trust):
                pems.append(ssl.DER_cert_to_PEM_cert(der))
    return pems


def use_system_certificates(dest_dir) -> str:
    """Returns the bundle path in use, or "" if skipped. Never raises."""
    if sys.platform != "win32" or os.getenv("USE_SYSTEM_CERTS", "1") == "0":
        return ""
    if any(os.getenv(v) for v in ENV_VARS):
        return ""
    try:
        import certifi
        system = _windows_root_pems()
        if not system:
            return ""
        bundle = Path(certifi.where()).read_text(encoding="ascii") + "\n# --- Windows trusted roots ---\n" + "".join(system)
        dest = Path(dest_dir) / "ca-bundle.pem"
        if not dest.exists() or dest.read_text(encoding="ascii") != bundle:
            dest.write_text(bundle, encoding="ascii")
        for v in ENV_VARS:
            os.environ[v] = str(dest)
        return str(dest)
    except Exception:
        return ""
