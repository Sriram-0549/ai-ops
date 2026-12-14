import base64
import binascii
import os
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class VaultConfigurationError(Exception):
    """Raised when the master encryption key is missing or invalid."""


class VaultDecryptionError(Exception):
    """Raised when ciphertext authentication or decryption fails."""


def parse_master_key(raw_key: str) -> bytes:
    """Decode and validate a 32-byte (256-bit) base64/urlsafe-base64 master key."""
    cleaned = (raw_key or "").strip()
    if not cleaned or "CHANGE_ME" in cleaned:
        raise VaultConfigurationError(
            "NEXUS_MASTER_ENCRYPTION_KEY is not configured. "
            "Secrets Vault cannot encrypt or decrypt without a valid 32-byte base64 key."
        )

    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            padded = cleaned + "=" * (-len(cleaned) % 4)
            decoded = decoder(padded.encode("ascii"))
            if len(decoded) == 32:
                return decoded
        except (binascii.Error, ValueError):
            continue

    raise VaultConfigurationError(
        "NEXUS_MASTER_ENCRYPTION_KEY must decode to exactly 32 bytes (256 bits)."
    )


def build_aad(
    *,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID | None,
    secret_name: str,
    key_version: int,
) -> bytes:
    """Bind ciphertext to its exact tenant scope, secret name, and key version."""
    proj_part = str(project_id) if project_id is not None else "workspace"
    return f"{workspace_id}:{proj_part}:{secret_name}:v{key_version}".encode("utf-8")


def encrypt_secret_value(
    plaintext: str,
    *,
    raw_master_key: str,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID | None,
    secret_name: str,
    key_version: int = 1,
) -> tuple[bytes, bytes, int]:
    """Encrypt plaintext using AES-256-GCM with a unique 96-bit nonce and AAD."""
    key = parse_master_key(raw_master_key)
    nonce = os.urandom(12)
    aad = build_aad(
        workspace_id=workspace_id,
        project_id=project_id,
        secret_name=secret_name,
        key_version=key_version,
    )
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), aad)
    return ciphertext, nonce, key_version


def decrypt_secret_value(
    ciphertext: bytes,
    nonce: bytes,
    *,
    raw_master_key: str,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID | None,
    secret_name: str,
    key_version: int,
) -> str:
    """Authenticate and decrypt AES-256-GCM ciphertext; fail closed on tampering."""
    key = parse_master_key(raw_master_key)
    if not ciphertext or len(nonce) != 12:
        raise VaultDecryptionError("Secret ciphertext or nonce is missing or malformed.")
    aad = build_aad(
        workspace_id=workspace_id,
        project_id=project_id,
        secret_name=secret_name,
        key_version=key_version,
    )
    try:
        plaintext_bytes = AESGCM(key).decrypt(nonce, ciphertext, aad)
        return plaintext_bytes.decode("utf-8")
    except (InvalidTag, UnicodeDecodeError) as exc:
        raise VaultDecryptionError(
            "Secret authentication failed; ciphertext may have been tampered with or "
            "encrypted under a different key version."
        ) from exc


def mask_secret_hint(plaintext: str) -> str:
    """Return a safe non-recoverable hint without exposing secret material."""
    if len(plaintext) <= 6:
        return "****"
    return f"****{plaintext[-4:]}"
