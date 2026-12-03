"""Web Push sender (RFC 8291 aes128gcm payload encryption + RFC 8292 VAPID), stdlib + cryptography only.

Desktop is the only sender: the Web Companion subscribes in the browser and publishes its subscription
through the synced prefs (key "push_sub.<deviceId>"); Desktop publishes its VAPID public key as
"push_vapid_public". No push server of our own is involved.
"""
from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

# Contact claim required by push services (Apple rejects a missing one). Generic on purpose: never the user's.
VAPID_SUBJECT = "mailto:job-auto@example.com"
RECORD_SIZE = 4096


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64u_decode(text: str) -> bytes:
    s = str(text or "").strip()
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def _raw_public(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def encrypt_payload(
    plaintext: bytes,
    ua_public_b64: str,
    auth_secret_b64: str,
    *,
    as_private: ec.EllipticCurvePrivateKey | None = None,
    salt: bytes | None = None,
) -> bytes:
    """aes128gcm body for one push message (single record). as_private/salt are for test vectors only."""
    ua_public = b64u_decode(ua_public_b64)
    auth_secret = b64u_decode(auth_secret_b64)
    as_key = as_private or ec.generate_private_key(ec.SECP256R1())
    as_public = _raw_public(as_key.public_key())
    salt = salt or os.urandom(16)
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    ecdh_secret = as_key.exchange(ec.ECDH(), ua_key)
    ikm = _hkdf(auth_secret, ecdh_secret, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    if len(plaintext) + 17 > RECORD_SIZE:
        raise ValueError("push payload too large for one record")
    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)  # \x02 = last-record delimiter
    header = salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(as_public)]) + as_public
    return header + ciphertext


def load_or_create_vapid(key_path: Path) -> tuple[ec.EllipticCurvePrivateKey, str]:
    """(private key, base64url uncompressed public key). The PEM is created once and kept local (never synced)."""
    if key_path.is_file():
        priv = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        assert isinstance(priv, ec.EllipticCurvePrivateKey)
    else:
        priv = ec.generate_private_key(ec.SECP256R1())
        key_path.parent.mkdir(parents=True, exist_ok=True)
        key_path.write_bytes(
            priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        )
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
    return priv, b64u(_raw_public(priv.public_key()))


def vapid_header(endpoint: str, priv: ec.EllipticCurvePrivateKey, public_b64: str, *, ttl_sec: int = 12 * 3600) -> str:
    parts = urllib.parse.urlsplit(endpoint)
    claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(time.time()) + ttl_sec, "sub": VAPID_SUBJECT}
    signing_input = (
        b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
        + "."
        + b64u(json.dumps(claims, separators=(",", ":")).encode())
    )
    r, s = decode_dss_signature(priv.sign(signing_input.encode("ascii"), ec.ECDSA(hashes.SHA256())))
    jwt = signing_input + "." + b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={jwt}, k={public_b64}"


def send_push(
    subscription: dict[str, Any],
    payload: dict[str, Any],
    priv: ec.EllipticCurvePrivateKey,
    public_b64: str,
    *,
    urgent: bool = False,
    ttl: int = 24 * 3600,
) -> str:
    """Send one notification. Returns "ok", "gone" (subscription expired: drop it) or an error string."""
    endpoint = str(subscription.get("endpoint") or "")
    keys = subscription.get("keys") or {}
    if not endpoint.startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
        return "gone"
    body = encrypt_payload(json.dumps(payload, ensure_ascii=False).encode("utf-8"), keys["p256dh"], keys["auth"])
    req = urllib.request.Request(
        endpoint,
        data=body,
        method="POST",
        headers={
            "Authorization": vapid_header(endpoint, priv, public_b64),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(int(ttl)),
            "Urgency": "high" if urgent else "normal",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10):
            return "ok"
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 410):
            return "gone"
        return f"HTTP {exc.code}"
    except Exception as exc:
        return str(exc).splitlines()[0] if str(exc) else exc.__class__.__name__
