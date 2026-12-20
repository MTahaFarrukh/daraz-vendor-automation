import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.config import Settings
from app.core.errors import ConfigurationError

CIPHERTEXT_PREFIX = b"DVA1:"


def _derive_fernet_key(raw_secret: str) -> bytes:
    """Derive a deterministic 32-byte URL-safe base64 Fernet key from an app secret."""
    digest = hashlib.sha256(raw_secret.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def build_fernet(settings: Settings) -> MultiFernet:
    keys = [Fernet(_derive_fernet_key(settings.token_encryption_key.get_secret_value()))]
    if settings.token_encryption_key_previous is not None:
        keys.append(
            Fernet(_derive_fernet_key(settings.token_encryption_key_previous.get_secret_value()))
        )
    return MultiFernet(keys)


def encrypt_token(value: str, settings: Settings) -> bytes:
    if not value:
        raise ConfigurationError("Cannot encrypt an empty Daraz token")
    ciphertext = build_fernet(settings).encrypt(value.encode("utf-8"))
    return CIPHERTEXT_PREFIX + ciphertext


def decrypt_token(ciphertext: bytes, settings: Settings) -> str:
    payload = (
        ciphertext[len(CIPHERTEXT_PREFIX) :]
        if ciphertext.startswith(CIPHERTEXT_PREFIX)
        else ciphertext
    )
    try:
        return build_fernet(settings).decrypt(payload).decode("utf-8")
    except InvalidToken as exc:
        raise ConfigurationError(
            "Unable to decrypt stored Daraz token; check TOKEN_ENCRYPTION_KEY."
        ) from exc


def rotate_token_ciphertext(ciphertext: bytes, settings: Settings) -> bytes:
    payload = (
        ciphertext[len(CIPHERTEXT_PREFIX) :]
        if ciphertext.startswith(CIPHERTEXT_PREFIX)
        else ciphertext
    )
    try:
        rotated = build_fernet(settings).rotate(payload)
    except InvalidToken as exc:
        raise ConfigurationError(
            "Unable to rotate stored Daraz token; check TOKEN_ENCRYPTION_KEY and TOKEN_ENCRYPTION_KEY_PREVIOUS."
        ) from exc
    return CIPHERTEXT_PREFIX + rotated
