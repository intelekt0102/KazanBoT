import os
from functools import lru_cache

from cryptography.fernet import Fernet, MultiFernet, InvalidToken


@lru_cache(maxsize=1)
def get_fernet():
    """
    FERNET_KEY bitta kalit yoki vergul bilan ajratilgan bir nechta kalit bo'lishi mumkin:
        FERNET_KEY=YANGI_KALIT,ESKI_KALIT
    Birinchi kalit bilan shifrlanadi, hammasi bilan ochiladi. Kalitni almashtirishda
    eski ma'lumotlar yo'qolmaydi (pastdagi rotate_text va FERNET_ROTATE=1 ga qarang).
    """

    raw = os.getenv("FERNET_KEY")

    if not raw:
        raise RuntimeError(
            "FERNET_KEY Railway Variables ichida topilmadi!"
        )

    keys = [part.strip() for part in raw.split(",") if part.strip()]

    try:
        return MultiFernet([Fernet(key.encode("utf-8")) for key in keys])
    except (ValueError, TypeError):
        raise RuntimeError(
            "FERNET_KEY noto‘g‘ri formatda. "
            "Fernet kalitini qayta tekshiring."
        )


def encrypt_text(text: str) -> str:
    if not isinstance(text, str) or not text:
        raise ValueError("Shifrlanadigan matn bo‘sh bo‘lmasligi kerak!")

    return get_fernet().encrypt(text.encode("utf-8")).decode("utf-8")


def decrypt_text(encrypted_text: str) -> str:
    if not encrypted_text:
        raise ValueError("Shifrlangan matn bo‘sh!")

    try:
        return get_fernet().decrypt(
            encrypted_text.encode("utf-8")
        ).decode("utf-8")

    except InvalidToken:
        raise RuntimeError(
            "Ma’lumotni ochib bo‘lmadi. "
            "FERNET_KEY to‘g‘riligini tekshiring."
        )


def rotate_text(encrypted_text: str) -> str:
    """Shifrlangan matnni birinchi (eng yangi) kalit bilan qayta shifrlaydi."""

    try:
        return get_fernet().rotate(
            encrypted_text.encode("utf-8")
        ).decode("utf-8")

    except InvalidToken:
        raise RuntimeError("Qayta shifrlab bo'lmadi: kalit mos emas.")
