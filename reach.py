"""
Bot yetib bora olmaydigan foydalanuvchilar: botni bloklagan yoki Telegram akkaunti o'chirilgan.

Telegram ikkala holatda ham «Forbidden» (TelegramForbiddenError) qaytaradi:
  - «Forbidden: bot was blocked by the user» — botni bloklagan;
  - «Forbidden: user is deactivated»         — akkaunt o'chirilgan.

Bunday foydalanuvchining login-paroli, jadvali va eslatma tarixi DARHOL o'chiriladi (database.mark_user_left),
obuna muddati saqlanadi. Qaytsa — admin tasdig'i bilan (main.py: handle_returning_user, restore:).
"""

import logging
import os
from html import escape

import access
import database

logger = logging.getLogger(__name__)

try:
    OWNER_ID = int(os.getenv("OWNER_ID", "0") or 0)
except ValueError:
    OWNER_ID = 0

REASON_ICONS = {database.LEFT_BLOCKED: "📵", database.LEFT_DELETED: "🗑"}
REASON_NAMES = {
    database.LEFT_BLOCKED: "botni bloklagan",
    database.LEFT_DELETED: "Telegram akkaunti o'chirilgan",
}


def reason_from_error(error):
    """Telegram xatosidan sabab: akkaunt o'chirilgan yoki botni bloklagan."""

    text = str(getattr(error, "message", "") or error).lower()

    if "deactivated" in text or "deleted" in text:
        return database.LEFT_DELETED

    return database.LEFT_BLOCKED


def _admin_notice(row, reason):
    name = escape(str(row["full_name"] or "-"))
    username = f" · @{escape(str(row['username']))}" if row["username"] else ""

    if row["access_period"]:
        until = row["access_until"]
        term = (
            "obuna umrbod — saqlanadi" if until is None
            else f"obuna {until.astimezone(access.TZ):%d.%m.%Y} gacha — saqlanadi"
        )
    else:
        term = "obunasi bo'lmagan"

    return (
        f"{REASON_ICONS.get(reason, '🚫')} <b>{REASON_NAMES.get(reason, reason).capitalize()}</b>: "
        f"{name} (<code>{row['telegram_id']}</code>{username})\n"
        f"Login-parol va jadval o'chirildi; {term}."
        + ("\nQaytsa — tasdiqlashingiz so'raladi." if reason == database.LEFT_BLOCKED else "")
    )


async def handle_unreachable(bot, telegram_id, error, notify=False):
    """
    Foydalanuvchiga xabar yetmadi (Forbidden): belgilaydi, ma'lumotlarini o'chiradi va (birinchi marta)
    notify=True bo'lsa adminga xabar beradi (standart: yo'q — admin so'rovi bilan o'chirilgan; holat admin panel va /stats da ko'rinadi).
    Qaytaradi: sabab (database.LEFT_BLOCKED / LEFT_DELETED) — faqat SHU safar belgilangan bo'lsa ham, avval ham.
    """

    reason = reason_from_error(error)

    if OWNER_ID and telegram_id == OWNER_ID:
        return reason

    try:
        row = await database.mark_user_left(telegram_id, reason)
    except Exception:
        logger.exception("Yetib bo'lmaydigan foydalanuvchini belgilab bo'lmadi: %s", telegram_id)
        return reason

    if not row:
        return reason   # avval belgilangan

    logger.info("Foydalanuvchi %s: %s — ma'lumotlari o'chirildi", telegram_id, reason)

    if OWNER_ID and notify:
        notice = _admin_notice(row, reason)

        try:
            await bot.send_message(OWNER_ID, notice)
        except Exception:
            logger.warning("Adminga «%s» xabari yuborilmadi: %s", reason, telegram_id)

    return reason
