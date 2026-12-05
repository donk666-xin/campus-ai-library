import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException
from pydantic import SecretStr

from app.ai.models import AIConfiguration
from app.config import Settings


def cipher(settings: Settings) -> AESGCM:
    key = settings.ai_encryption_key.get_secret_value()
    if not key:
        raise HTTPException(503, "站点尚未启用 AI 凭证加密，请联系 OWNER；其他功能不受影响")
    return AESGCM(bytes.fromhex(key))


def binding(config: AIConfiguration) -> bytes:
    return f"v1:{config.user_id}:{config.id}:{config.provider}:{config.endpoint}".encode()


def encrypt(config: AIConfiguration, key: SecretStr, settings: Settings) -> bytes:
    nonce = os.urandom(12)
    return (
        b"\x01"
        + nonce
        + cipher(settings).encrypt(nonce, key.get_secret_value().encode(), binding(config))
    )


def decrypt(config: AIConfiguration, settings: Settings) -> SecretStr:
    aes = cipher(settings)
    try:
        data = config.credential
        if data[0] != 1:
            raise ValueError
        return SecretStr(aes.decrypt(data[1:13], data[13:], binding(config)).decode())
    except Exception:
        raise HTTPException(503, "AI 凭证无法解密，请重新保存 Key 或联系站点维护者") from None
