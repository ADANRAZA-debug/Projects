"""Authenticated encryption for vault originals, with read support for legacy files."""
import hmac
import secrets
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.config import settings
from backend.integrity import receipt_key


MAGIC = b"SDW-AES256-GCM\x01"


def original_path(image) -> Path:
    stored = Path(image["storage_path"])
    return settings.PRIVATE_EVIDENCE_DIR / str(image["user_id"]) / stored.name


def _cipher() -> AESGCM:
    return AESGCM(hmac.digest(receipt_key(), b"SecureDigitalWallet original encryption v1", "sha256"))


def encrypt_original(image_id: str, data: bytes) -> bytes:
    nonce = secrets.token_bytes(12)
    return MAGIC + nonce + _cipher().encrypt(nonce, data, image_id.encode())


def read_original(image, *, require_encryption=False) -> bytes:
    data = original_path(image).read_bytes()
    if not data.startswith(MAGIC) and not require_encryption:
        return data
    return decrypt_envelope(image["id"], data)


def decrypt_envelope(identifier: str, data: bytes) -> bytes:
    if not data.startswith(MAGIC):
        raise ValueError("Invalid encrypted envelope")
    encrypted = data[len(MAGIC):]
    return _cipher().decrypt(encrypted[:12], encrypted[12:], identifier.encode())
