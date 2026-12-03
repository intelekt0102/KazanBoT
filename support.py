"""
Admin ↔ foydalanuvchi suhbati. Faqat MATN va RASM yuboriladi
(musiqa, video, ovozli xabar, video-doira, stiker va boshqa fayllar qabul qilinmaydi).

Qanday ishlaydi:
- Foydalanuvchi «💬 Admin bilan aloqa» tugmasini bosadi va suhbat rejimiga o'tadi:
  yozgan matni yoki yuborgan rasmi adminga kim yuborgani yozilgan sarlavha bilan nusxalanadi.
- Admin javob berish uchun o'sha xabarga Telegram'da «Reply» qiladi yoki
  xabar ostidagi «↩️ Javob berish» tugmasini bosadi.
- Har bir yetkazilgan xabar `support_links` jadvaliga yoziladi (chat, xabar → suhbatdosh),
  shuning uchun bot qayta ishga tushsa ham «Reply» to'g'ri odamga boradi.
"""

import asyncio
import logging
from html import escape

from aiogram.exceptions import TelegramRetryAfter

logger = logging.getLogger(__name__)

TEXT_LIMIT = 4096
CAPTION_LIMIT = 1024

# Telegram bitta chatga juda tez-tez yozishni cheklaydi (429 «Too Many Requests, retry after N»).
# Bir vaqtda ko'p foydalanuvchi yozsa, admin chatiga xabarlar navbat bilan, kerak bo'lsa kutib yuboriladi.
SEND_ATTEMPTS = 4
MAX_RETRY_WAIT = 30      # soniya: bitta kutish shundan uzoq bo'lmaydi
_chat_locks = {}


def _chat_lock(chat_id):
    lock = _chat_locks.get(chat_id)

    if lock is None:
        if len(_chat_locks) > 1000:
            # Band bo'lmagan eski qulflarni tozalaymiz
            for key in [k for k, v in _chat_locks.items() if not v.locked()]:
                _chat_locks.pop(key, None)

        lock = _chat_locks[chat_id] = asyncio.Lock()

    return lock


async def _send(chat_id, call, *args, **kwargs):
    """
    Bitta yuborish. Telegram «kuting» desa (TelegramRetryAfter) — aytilgan vaqt kutib, qayta urinadi.
    Bitta chatga yuborishlar navbat bilan (qulf), shuning uchun xabarlar tartibi ham buzilmaydi.
    """

    async with _chat_lock(chat_id):
        for attempt in range(1, SEND_ATTEMPTS + 1):
            try:
                return await call(chat_id, *args, **kwargs)

            except TelegramRetryAfter as error:
                if attempt == SEND_ATTEMPTS:
                    raise

                wait = min(max(float(getattr(error, "retry_after", 1) or 1), 0.5), MAX_RETRY_WAIT)
                logger.warning("Telegram cheklovi: %s soniya kutib qayta yuboriladi (chat %s)", wait, chat_id)
                await asyncio.sleep(wait)


def content_kind(message):
    """«text» | «photo» | «image» (rasm fayl sifatida) | None (ruxsat etilmagan tur)."""

    if getattr(message, "photo", None):
        return "photo"

    document = getattr(message, "document", None)

    if document is not None:
        mime = str(getattr(document, "mime_type", "") or "")

        # GIF — aslida animatsiya (video), u qabul qilinmaydi
        if mime.startswith("image/") and mime != "image/gif":
            return "image"

        return None

    text = getattr(message, "text", None)

    if isinstance(text, str) and text.strip():
        return "text"

    return None


def sender_header(user):
    """Admin ko'radigan sarlavha: kim yozdi."""

    name = escape(str(getattr(user, "full_name", "") or "—"))
    username = getattr(user, "username", None)
    handle = f" · @{escape(str(username))}" if isinstance(username, str) and username else ""

    return f"📩 <b>{name}</b>{handle} · <code>{user.id}</code>"


async def deliver(bot, message, chat_id, header=None, reply_markup=None):
    """
    Matn yoki rasmni (sarlavha bilan) chat_id ga yuboradi va yuborilgan xabarlar ro'yxatini qaytaradi.
    header=None — sarlavhasiz (albomdagi 2-, 3-... rasmlar uchun).
    """

    kind = content_kind(message)
    sent = []

    if kind == "text":
        body = escape(message.text)
        full = f"{header}\n\n{body}" if header else body

        if len(full) <= TEXT_LIMIT:
            sent.append(await _send(
                chat_id, bot.send_message, full, reply_markup=reply_markup, disable_web_page_preview=True
            ))
        else:
            # Juda uzun matn: sarlavha alohida, matn o'zgarishsiz (HTML'siz)
            if header:
                sent.append(await _send(chat_id, bot.send_message, header))

            sent.append(await _send(
                chat_id, bot.send_message, message.text, parse_mode=None,
                reply_markup=reply_markup, disable_web_page_preview=True
            ))

        return sent

    if kind not in ("photo", "image"):
        raise ValueError("Faqat matn yoki rasm yuborish mumkin")

    caption_text = getattr(message, "caption", None)
    caption_text = caption_text if isinstance(caption_text, str) else ""
    caption = escape(caption_text)

    parse_mode_kw = {}

    if header and caption:
        caption = f"{header}\n\n{caption}"
    elif header:
        caption = header

    if len(caption) > CAPTION_LIMIT:
        # Izoh juda uzun: sarlavha alohida xabarda, izoh o'zgarishsiz
        if header:
            sent.append(await _send(chat_id, bot.send_message, header))

        caption = caption_text
        parse_mode_kw = {"parse_mode": None}

    if kind == "photo":
        file_id = message.photo[-1].file_id
        sent.append(await _send(
            chat_id, bot.send_photo, file_id, caption=caption or None, reply_markup=reply_markup, **parse_mode_kw
        ))
    else:
        sent.append(await _send(
            chat_id, bot.send_document, message.document.file_id, caption=caption or None,
            reply_markup=reply_markup, **parse_mode_kw
        ))

    return sent


class AlbumTracker:
    """
    Albom (bir nechta rasm bir yo'la) Telegram'da alohida-alohida xabar bo'lib keladi.
    Sarlavha va «✅ Yuborildi» faqat albomning birinchi rasmi uchun chiqadi.
    """

    def __init__(self, size=500):
        self._last = {}
        self._size = size

    def is_continuation(self, sender_id, message):
        group = getattr(message, "media_group_id", None)

        if not isinstance(group, str) or not group:
            self._last.pop(sender_id, None)
            return False

        if self._last.get(sender_id) == group:
            return True

        if len(self._last) >= self._size:
            self._last.clear()

        self._last[sender_id] = group
        return False
