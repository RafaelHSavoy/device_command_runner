import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from dotenv import load_dotenv

load_dotenv()


class AESGCMCrypto:
    def __init__(self, key: str):
        if not key:
            raise ValueError("CRYPTO_KEY environment variable not set")
        key_bytes = key.encode()
        if len(key_bytes) not in (16, 24, 32):
            raise ValueError("CRYPTO_KEY must be 16, 24 or 32 bytes long")
        self.key = key_bytes

    def decrypt(self, text: str, aad: str):
        parts = text.split(':')
        if len(parts) != 3:
            raise ValueError("Invalid encrypted payload format (expected iv:tag:data)")

        iv = bytes.fromhex(parts[0])
        auth_tag = bytes.fromhex(parts[1])
        encrypted = bytes.fromhex(parts[2])

        aesgcm = AESGCM(self.key)

        try:
            decrypted = aesgcm.decrypt(iv, encrypted + auth_tag, aad.encode())
            return decrypted.decode('utf-8')
        except Exception:
            raise ValueError("Failed to decrypt password")


crypto_service = AESGCMCrypto(key=os.environ.get("CRYPTO_KEY", ""))
