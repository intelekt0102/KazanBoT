import os
from cryptography.fernet import Fernet, InvalidToken


def get_fernet():
    key = os.getenv("FERNET_KEY")

    if not key:
        raise RuntimeError(
            "FERNET_KEY Railway Variables ichida topilmadi!"
        )

    try:
        return Fernet(key.encode("utf-8"))
    except (ValueError, TypeError):
        raise RuntimeError(
            "FERNET_KEY noto‘g‘ri formatda. "
            "Fernet kalitini qayta tekshiring."
        )


def encrypt_text(text: str) -> str:
    if not isinstance(text, str) or not text:
        raise ValueError("Shifrlanadigan matn bo‘sh bo‘lmasligi kerak!")

    fernet = get_fernet()

    encrypted = fernet.encrypt(text.encode("utf-8"))

    return encrypted.decode("utf-8")


def decrypt_text(encrypted_text: str) -> str:
    if not encrypted_text:
        raise ValueError("Shifrlangan matn bo‘sh!")

    fernet = get_fernet()

    try:
        decrypted = fernet.decrypt(
            encrypted_text.encode("utf-8")
        )

        return decrypted.decode("utf-8")

    except InvalidToken:
        raise RuntimeError(
            "Ma’lumotni ochib bo‘lmadi. "
            "FERNET_KEY to‘g‘riligini tekshiring."
        )