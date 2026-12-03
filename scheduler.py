import math
import asyncio
import logging
from datetime import datetime, timedelta

from aiogram.exceptions import (
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import database
from portal import PortalAuthenticationError, get_schedule_url
from schedule import (
    TZ,
    get_today_schedule,
    lessons_due,
    format_lesson,
)
from service import get_student_schedule_data, load_cached_schedule
from texts_extra import EXTRA_TEXTS

logger = logging.getLogger(__name__)


# ==========================================
# SOZLAMALAR
# ==========================================

TICK_SECONDS = 30                  # eslatmalar necha soniyada tekshiriladi
ACTIVE_FROM_HOUR = 5               # shundan oldin (Toshkent vaqti) portalga murojaat qilmaymiz
DIGEST_FROM_HOUR = 7               # ertalabki jadval yuboriladigan soat
DIGEST_UNTIL_HOUR = 13             # bundan keyin ertalabki xabar yuborilmaydi
DAILY_REFRESH_MINUTES = 360        # jadval kamida har 6 soatda yangilanadi
PRE_LESSON_REFRESH_MINUTES = 4     # dars yaqinlashganda jadval shu yoshdan eski bo'lmasin (havola paydo bo'ladi)
DIGEST_REFRESH_MINUTES = 60
FAILURE_BACKOFF = timedelta(minutes=10)
AUTH_BACKOFF = timedelta(hours=6)
MAX_PARALLEL_USERS = 10


_backoff = {}      # telegram_id -> shu vaqtgacha portalga murojaat qilmaymiz
_done = set()      # shu jarayonda allaqachon yuborilgan xabarlar (bazaga so'rovni kamaytiradi)
_done_date = None


def _texts(lang):
    return EXTRA_TEXTS.get(lang) or EXTRA_TEXTS["uz"]


# ==========================================
# JADVALNI YANGILASH
# ==========================================

async def refresh_if_needed(telegram_id, lang, now, max_age_minutes):
    """Kerak bo'lsa jadvalni portaldan yangilaydi. Ishlatsa bo'ladigan jadvalni qaytaradi."""

    cached = await load_cached_schedule(telegram_id)

    usable = cached["data"] if cached and cached["same_week"] else None

    # Til almashtirilgan bo'lsa jadval yangi tilda qayta olinadi
    # (portal ishlamasa, vaqt muhimroq: eski tildagi jadval bilan eslatma yuboriladi)
    stale = (
        usable is None
        or cached["age_minutes"] > max_age_minutes
        or cached["lang"] != lang
    )

    blocked_until = _backoff.get(telegram_id)

    if not stale or (blocked_until and now < blocked_until):
        return usable

    try:
        data, _, from_stale_cache = await get_student_schedule_data(
            telegram_id, lang, force_refresh=True
        )

    except PortalAuthenticationError:
        _backoff[telegram_id] = now + AUTH_BACKOFF
        raise

    except Exception:
        _backoff[telegram_id] = now + FAILURE_BACKOFF
        return usable

    if from_stale_cache:
        _backoff[telegram_id] = now + FAILURE_BACKOFF
    else:
        _backoff.pop(telegram_id, None)

    return data


# ==========================================
# XABARLARNI YUBORISH
# ==========================================

async def _send(bot, telegram_id, text, keyboard=None):
    try:
        await bot.send_message(
            telegram_id,
            text,
            reply_markup=keyboard,
            disable_web_page_preview=True
        )

    except TelegramRetryAfter as error:
        await asyncio.sleep(error.retry_after + 1)

        await bot.send_message(
            telegram_id,
            text,
            reply_markup=keyboard,
            disable_web_page_preview=True
        )


def _lesson_keyboard(lesson, lang):
    texts = _texts(lang)
    rows = []

    visit_id = lesson.get("visit_id") or lesson.get("lesson_id")

    if lesson.get("meet_link") and visit_id:
        # Portaldagi tugma avval davomatni belgilaydi, keyin Meet'ga o'tkazadi.
        # Bot ham xuddi shunday qiladi: foydalanuvchi tugmani bosganda (avtomatik emas!).
        rows.append([
            InlineKeyboardButton(
                text=texts["btn_meet"], callback_data=f"join:{visit_id}"
            )
        ])

    # Davomatsiz darsga kirish taqiqlangan: davomat belgilanmaguncha
    # to'g'ridan-to'g'ri Meet havolasi HECH QACHON berilmaydi.

    rows.append([
        InlineKeyboardButton(text=texts["btn_portal"], url=get_schedule_url(lang))
    ])

    return InlineKeyboardMarkup(inline_keyboard=rows)


async def send_reminder(bot, telegram_id, lang, item):
    texts = _texts(lang)
    lesson = item["lesson"]

    if item["diff"] > 0:
        head = texts["remind_in"].format(n=math.ceil(item["diff"]))
    else:
        head = texts["remind_started"]

    body = format_lesson(lesson, lang, with_link=False)

    if not lesson.get("meet_link"):
        body += "\n\n" + texts["no_link_hint"]

    elif not (lesson.get("visit_id") or lesson.get("lesson_id")):
        body += "\n\n" + texts["join_via_site"]

    await _send(
        bot,
        telegram_id,
        f"{head}\n\n{body}",
        _lesson_keyboard(lesson, lang)
    )


async def send_digest(bot, telegram_id, lang, schedule, now):
    texts = _texts(lang)

    today = get_today_schedule(schedule, now=now)

    lessons = today[0].get("lessons", []) if today else []

    lessons = [item for item in lessons if item.get("status") != "past"]

    if not lessons:
        return False

    body = "\n\n".join(
        format_lesson(lesson, lang, with_link=False) for lesson in lessons
    )

    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text=texts["btn_portal"], url=get_schedule_url(lang)
        )
    ]])

    await _send(bot, telegram_id, f"{texts['digest_title']}\n\n{body}", keyboard)

    return True


async def send_due_reminders(
    bot, telegram_id, lang, schedule, now, remind_minutes, only_with_link=False
):
    """Vaqti kelgan eslatmalarni yuboradi. Takror yuborilmaydi (xotira + baza belgisi)."""

    for item in lessons_due(schedule, now, remind_minutes):
        if only_with_link and not item["lesson"].get("meet_link"):
            continue

        marker = (telegram_id, item["key"])

        if marker in _done:
            continue

        _done.add(marker)

        if not await database.claim_notification(
            telegram_id, "lesson", item["key"]
        ):
            continue

        try:
            await send_reminder(bot, telegram_id, lang, item)

        except (TelegramForbiddenError, asyncio.CancelledError):
            raise

        except Exception:
            logger.exception("Eslatma yuborilmadi: %s", telegram_id)
            await database.release_notification(
                telegram_id, "lesson", item["key"]
            )
            _done.discard(marker)


# ==========================================
# BITTA FOYDALANUVCHINI TEKSHIRISH
# ==========================================

async def process_user(bot, target, now):
    telegram_id = target["telegram_id"]
    lang = target["language"] if target["language"] in EXTRA_TEXTS else "uz"

    wants_reminders = target["reminders_enabled"]
    wants_digest = target["morning_digest"]

    if now.hour < ACTIVE_FROM_HOUR:
        return

    digest_key = f"digest|{now.date().isoformat()}"

    digest_pending = (
        wants_digest
        and DIGEST_FROM_HOUR <= now.hour < DIGEST_UNTIL_HOUR
        and (telegram_id, digest_key) not in _done
    )

    cached = await load_cached_schedule(telegram_id)

    # 0. Havolasi keshda bor darslarning eslatmasi DARHOL yuboriladi:
    #    portal sekin yoki navbat uzun bo'lsa ham eslatma kechikmaydi.
    if wants_reminders and cached and cached["same_week"] and cached["lang"] == lang:
        await send_due_reminders(
            bot, telegram_id, lang, cached["data"], now,
            target["remind_minutes"], only_with_link=True
        )

    # Qaysi darslar uchun eslatma hali yuborilmagan?
    pending = []

    if wants_reminders and cached and cached["same_week"]:
        pending = [
            item for item in lessons_due(
                cached["data"], now, target["remind_minutes"]
            )
            if (telegram_id, item["key"]) not in _done
        ]

    # Jadval qanchalik yangi bo'lishi kerak
    max_age = DAILY_REFRESH_MINUTES

    if digest_pending:
        max_age = min(max_age, DIGEST_REFRESH_MINUTES)

    # Dars oldidan portalga FAQAT havola hali ko'rinmagan bo'lsa boramiz.
    # Havola keshda bo'lsa, ko'p foydalanuvchi bir vaqtda darsga kirganda
    # ham portalga ortiqcha yuk tushmaydi.
    if any(not item["lesson"].get("meet_link") for item in pending):
        max_age = min(max_age, PRE_LESSON_REFRESH_MINUTES)

    try:
        schedule = await refresh_if_needed(telegram_id, lang, now, max_age)

    except PortalAuthenticationError:
        if await database.claim_notification(
            telegram_id, "authfail", now.date().isoformat()
        ):
            await _send(bot, telegram_id, _texts(lang)["auth_failed"])

        return

    if not schedule:
        return

    # 1. Ertalabki jadval
    if digest_pending:
        _done.add((telegram_id, digest_key))

        if await database.claim_notification(telegram_id, "digest", digest_key):
            try:
                await send_digest(bot, telegram_id, lang, schedule, now)

            except (TelegramForbiddenError, asyncio.CancelledError):
                raise

            except Exception:
                logger.exception("Ertalabki jadval yuborilmadi: %s", telegram_id)
                await database.release_notification(
                    telegram_id, "digest", digest_key
                )
                _done.discard((telegram_id, digest_key))

    # 2. Qolgan eslatmalar (jadval yangilangan bo'lishi mumkin — qayta hisoblaymiz)
    if wants_reminders:
        await send_due_reminders(
            bot, telegram_id, lang, schedule, now, target["remind_minutes"]
        )


# ==========================================
# ASOSIY SIKL
# ==========================================

async def tick(bot):
    global _done_date

    now = datetime.now(TZ)

    # Kuniga bir marta eski belgilarni tozalaymiz
    if _done_date != now.date():
        _done.clear()
        _done_date = now.date()

        try:
            await database.cleanup_notifications()
        except Exception:
            logger.exception("Eski eslatma belgilarini tozalashda xatolik")

    targets = await database.get_notification_targets()

    semaphore = asyncio.Semaphore(MAX_PARALLEL_USERS)

    async def guarded(target):
        async with semaphore:
            try:
                await process_user(bot, target, now)

            except TelegramForbiddenError:
                # Foydalanuvchi botni bloklagan — eslatmalarni o'chiramiz
                await database.update_user_settings(
                    target["telegram_id"],
                    reminders_enabled=False,
                    morning_digest=False
                )

            except Exception:
                logger.exception(
                    "Eslatmani tekshirishda xatolik. Telegram ID: %s",
                    target["telegram_id"]
                )

    await asyncio.gather(*(guarded(target) for target in targets))


async def reminder_loop(bot):
    logger.info("Eslatmalar tizimi ishga tushdi.")

    await asyncio.sleep(5)

    while True:
        try:
            await tick(bot)

        except asyncio.CancelledError:
            raise

        except Exception:
            logger.exception("Eslatmalar siklida xatolik")

        await asyncio.sleep(TICK_SECONDS)
