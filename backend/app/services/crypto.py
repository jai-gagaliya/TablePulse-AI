"""Cryptographic helpers for protecting camera RTSP credentials at rest and masking in APIs."""

from __future__ import annotations

from urllib.parse import urlparse, urlunparse

from cryptography.fernet import Fernet, InvalidToken


class CredentialVault:
    """Encrypts and decrypts sensitive stream URLs using Fernet symmetric encryption."""

    def __init__(self, fernet_key: str) -> None:
        self._fernet = Fernet(fernet_key.encode("utf-8"))

    def encrypt(self, plaintext: str) -> str:
        if not plaintext:
            return ""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        if not ciphertext:
            return ""
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Unable to decrypt stored camera credentials; check CREDENTIAL_ENCRYPTION_KEY.") from exc


def mask_stream_url(raw_url: str) -> str:
    """
    Strip username and password from an RTSP/HTTP URL before returning to any frontend client.
    Example: rtsp://admin:secret@192.168.1.25:554/stream1 -> rtsp://***:***@192.168.1.25:554/stream1
    """
    if not raw_url:
        return ""
    parsed = urlparse(raw_url)
    if parsed.scheme in {"rtsp", "rtsps", "http", "https"} and (parsed.username or parsed.password):
        host_part = parsed.hostname or ""
        if parsed.port:
            host_part = f"{host_part}:{parsed.port}"
        netloc = f"***:***@{host_part}"
        return urlunparse((parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment))
    return raw_url
