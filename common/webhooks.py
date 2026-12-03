"""Checking signed webhooks: the sender signs the raw body with a shared secret (HMAC-SHA256)."""

import hashlib
import hmac


def has_valid_signature(body: bytes, signature: str, secret: str) -> bool:
    """Whether `signature` is `sha256=<hex HMAC-SHA256 of body>`. Checked on the raw bytes, before parsing them,
    and compared in constant time so the answer time doesn't leak how much of a guess was right."""
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)
