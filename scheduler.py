import math
import asyncio
import urllib.parse
import logging
from datetime import datetime, timedelta

from aiogram.exceptions import (
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import changes
import database
import reach
from portal import PortalAuthenticationError, get_schedule_url
from schedule import (
    TZ,
    get_today_schedule,
    lessons_due,
    format_lesson,
    lesson_start,
    lesson_state,
    EARLY_OPEN_MINUTES,
)
from service import (
    get_student_schedule_data,
    load_cached_schedule,
    take_auth_failure,
    has_auth_failure,
    mark_stale,
    refresh_moodle_if_stale,
)
import moodle_portal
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
DIGEST_REFRESH_MINUTES = 60
FAILURE_BACKOFF = timedelta(minutes=10)
AUTH_BACKOFF = timedelta(hours=6)
MAX_PARALLEL_USERS = 10

# «🟢 DARS BOSHLANDI!» xabari:
# - do-kazankiu.ru (Google Calendar): kalendardagi aniq boshlanish vaqtida;
# - uz.do-kazankiu.ru: sayt darsni «davom etmoqda» (ws-lesson-live) deb belgilaganda. Buning uchun
#   sayt darsni vaqtidan OLDIN ham ochishi mumkin, shuning uchun bot dars vaqtidan START_EARLY_MINUTES
#   oldin shu foydalanuvchining jadvalini tekshira boshlaydi: boshlanishgacha har START_SLOW_CHECK_SECONDS da,
#   dars vaqtidan keyin har START_CHECK_SECONDS da (ustoz kechiksa — START_SLOW_AFTER_MINUTES dan keyin
#   yana siyrakroq, START_LOOK_MINUTES gacha). Sayt javob bermasa — jadvaldagi vaqt bo'yicha.
START_CHECK_SECONDS = 120
START_SLOW_CHECK_SECONDS = 300     # boshlanishgacha va dars vaqtidan 20 daqiqa o'tgach — 5 daqiqada bir
START_SLOW_AFTER_MINUTES = 20
START_EARLY_MINUTES = EARLY_OPEN_MINUTES   # 30: sayt «ochiq» belgisiga shundan ishoniladi (schedule.py)
START_LOOK_MINUTES = 60            # 1-sayt: ustoz kech boshlasa ham shu vaqtgacha kutiladi
START_LATE_MINUTES = 10            # aniq vaqt / taxmin bo'yicha: shundan kech bo'lsa xabar yuborilmaydi
START_FETCH_TIMEOUT = 25           # soniya: sayt shundan sekin bo'lsa — saqlangan jadval

# 2-sayt (Google Calendar) fonda shuncha daqiqada bir qayta o'qiladi: bekor qilingan / ko'chirilgan darslar
# eslatma yuborilishidan OLDIN bilinadi. Kalendar ochiq — 1-saytga login qilinmaydi.
MOODLE_REFRESH_MINUTES = 60
MOODLE_REFRESH_TIMEOUT = 15        # soniya: kalendar shundan sekin bo'lsa, eslatmalar keshdan (kutmaydi)


_backoff = {}      # telegram_id -> shu vaqtgacha portalga murojaat qilmaymiz
_done = set()      # shu jarayonda allaqachon yuborilgan xabarlar (bazaga so'rovni kamaytiradi)
_start_checked = {}  # telegram_id -> 1-saytni oxirgi marta «dars boshlandimi?» deb tekshirgan vaqt
_moodle_backoff = {}  # telegram_id -> shu vaqtgacha 2-sayt kalendarini qayta o'qishga urinmaymiz
_moodle_inflight = {}  # telegram_id -> fonda ketayotgan kalendar yangilash vazifasi
_open_logged = set()   # (sana, vaqt, fan) — «sayt darsni N daqiqa oldin ochdi» logi har dars uchun bir marta
_done_date = None


def _texts(lang):
    return EXTRA_TEXTS.get(lang) or EXTRA_TEXTS["uz"]


def _field(row, key, default=None):
    try:
        value = row[key]
    except (KeyError, IndexError, TypeError):
        return default

    return default if value is None else value


def _is_moodle(lesson):
    return lesson.get("source") == "moodle"


def _lang_ok(cached, lang):
    """Faqat ikkinchi universitet ulangan bo'lsa jadval tilga bog'liq emas ("*")."""

    return cached["lang"] in (lang, "*")


def portal_url_for(lesson, lang):
    """Darsning «Saytdagi jadval» manzili (har bir universitet o'z sayti)."""

    if _is_moodle(lesson):
        return lesson.get("portal_url") or f"{moodle_portal.BASE_URL}/my/"

    return get_schedule_url(lang)


# ==========================================
# JADVALNI YANGILASH
# ==========================================

async def refresh_if_needed(telegram_id, lang, now, max_age_minutes):
    """Kerak bo'lsa jadvalni portaldan yangilaydi. Ishlatsa bo'ladigan jadvalni qaytaradi."""

    cached = await load_cached_schedule(telegram_id, lang)

    usable = cached["data"] if cached and cached["same_week"] else None

    # Til almashtirilgan bo'lsa jadval yangi tilda qayta olinadi
    # (portal ishlamasa, vaqt muhimroq: eski tildagi jadval bilan eslatma yuboriladi)
    stale = (
        usable is None
        or cached["age_minutes"] > max_age_minutes
        or not _lang_ok(cached, lang)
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

    if has_auth_failure(telegram_id):
        # Birinchi sayt parolni qabul qilmadi (ikkinchi saytning jadvali baribir ishlaydi):
        # birinchi saytga 6 soat murojaat qilinmaydi, xabarni process_user yuboradi.
        _backoff[telegram_id] = now + AUTH_BACKOFF

    elif from_stale_cache:
        _backoff[telegram_id] = now + FAILURE_BACKOFF
    else:
        _backoff.pop(telegram_id, None)

    return data


async def refresh_moodle_calendar(telegram_id, now):
    """
    2-sayt kalendari MOODLE_REFRESH_MINUTES dan eski bo'lsa — qayta o'qiydi.
    Eslatmalar MOODLE_REFRESH_TIMEOUT soniyadan ortiq kutmaydi: undan sekin bo'lsa, yangilash fonda
    oxirigacha davom etadi (kuniga bir marta login bilan guruh/kalendarni qayta topish uzoqroq bo'lishi
    mumkin) va natijasi keyingi tekshiruvda ishlatiladi. Xato bo'lsa FAILURE_BACKOFF davomida
    qayta urinilmaydi, eslatmalar esa saqlangan jadval bo'yicha davom etadi.
    """

    blocked_until = _moodle_backoff.get(telegram_id)

    if blocked_until and now < blocked_until:
        return

    task = _moodle_inflight.get(telegram_id)

    if task is None or task.done():
        task = asyncio.ensure_future(
            refresh_moodle_if_stale(telegram_id, MOODLE_REFRESH_MINUTES, now)
        )
        _moodle_inflight[telegram_id] = task
        task.add_done_callback(
            lambda done, tid=telegram_id, at=now: _moodle_refresh_done(tid, done, at)
        )

    try:
        await asyncio.wait_for(asyncio.shield(task), MOODLE_REFRESH_TIMEOUT)

    except asyncio.TimeoutError:
        logger.info(
            "do-kazankiu.ru kalendari %s soniyada yangilanmadi — fonda davom etadi (ID: %s)",
            MOODLE_REFRESH_TIMEOUT, telegram_id
        )

    except asyncio.CancelledError:
        raise

    except Exception:
        pass   # xato _moodle_refresh_done da qayd etiladi


def _moodle_refresh_done(telegram_id, task, started_at):
    if _moodle_inflight.get(telegram_id) is task:
        _moodle_inflight.pop(telegram_id, None)

    if task.cancelled():
        return

    error = task.exception()

    if error is None:
        _moodle_backoff.pop(telegram_id, None)
        return

    logger.warning(
        "do-kazankiu.ru kalendarini fonda yangilab bo'lmadi (ID: %s): %r", telegram_id, error
    )
    _moodle_backoff[telegram_id] = started_at + FAILURE_BACKOFF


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
    """Davomatsiz rejim: faqat darsning o'z saytidagi jadval tugmasi (dars havolasi yo'q)."""

    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text=_texts(lang)["btn_portal"], url=portal_url_for(lesson, lang)
        )
    ]])


async def send_reminder(bot, telegram_id, lang, item):
    texts = _texts(lang)
    lesson = item["lesson"]

    if item["diff"] > 0:
        head = texts["remind_in"].format(n=math.ceil(item["diff"]))
    else:
        head = texts["remind_started"]

    body = format_lesson(lesson, lang)

    await _send(
        bot,
        telegram_id,
        f"{head}\n\n{body}",
        _lesson_keyboard(lesson, lang)
    )


def _sites_keyboard(lessons, lang):
    """Har bir universitet uchun o'z saytidagi jadval tugmasi."""

    texts = _texts(lang)
    urls = []

    for lesson in lessons:
        url = portal_url_for(lesson, lang)

        if url not in urls:
            urls.append(url)

    labels = len(urls) > 1

    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=(
                f"{texts['btn_portal']} ({urllib.parse.urlparse(url).netloc})"
                if labels else texts["btn_portal"]
            ),
            url=url,
        )]
        for url in urls
    ])


async def send_digest(bot, telegram_id, lang, schedule, now):
    texts = _texts(lang)

    today = get_today_schedule(schedule, now=now)

    lessons = today[0].get("lessons", []) if today else []

    lessons = [item for item in lessons if item.get("status") != "past"]

    if not lessons:
        return False

    body = "\n\n".join(
        format_lesson(lesson, lang) for lesson in lessons
    )

    # Har bir universitet uchun o'z saytidagi jadval tugmasi
    keyboard = _sites_keyboard(lessons, lang)

    await _send(bot, telegram_id, f"{texts['digest_title']}\n\n{body}", keyboard)

    return True


def _site1_reminder_due(telegram_id, schedule, now, remind_minutes):
    """Hali yuborilmagan, boshlanishi kutilayotgan 1-sayt darsiga eslatma vaqti keldimi."""

    return any(
        not _is_moodle(item["lesson"])
        and item["diff"] > 0
        and (telegram_id, item["key"]) not in _done
        for item in lessons_due(schedule, now, remind_minutes)
    )


def _opened_early(lesson, now):
    """1-sayt darsi vaqtidan oldin ochilgan (saytdan yangi ma'lumot, EARLY_OPEN_MINUTES ichida)."""

    if _is_moodle(lesson):
        return False

    info = lesson_state(lesson, now)

    return bool(info and info["state"] == "live" and now < info["start"])


async def send_due_reminders(bot, telegram_id, lang, schedule, now, remind_minutes, skip_started=False):
    """
    Vaqti kelgan eslatmalarni yuboradi. Takror yuborilmaydi (xotira + baza belgisi).
    skip_started=True: dars vaqti o'tib ketgan eslatma yuborilmaydi — buni «🟢 DARS BOSHLANDI!» qiladi.
    """

    for item in lessons_due(schedule, now, remind_minutes):
        if skip_started and item["diff"] <= 0:
            continue

        if skip_started and _opened_early(item["lesson"], now):
            # Sayt darsni vaqtidan oldin ochgan — «🟢 DARS BOSHLANDI!» yuboriladi (yoki yuborilgan),
            # «N daqiqadan keyin boshlanadi» eslatmasi unga zid bo'lardi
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
# «🟢 DARS BOSHLANDI!»
# ==========================================

def _start_key(lesson, date):
    return f"{date.isoformat()}|{lesson.get('time')}|{lesson.get('title')}|{lesson.get('source') or 'kiu'}"


def start_candidates(schedule, now):
    """
    Bugungi, hali e'lon qilinmagan bo'lishi mumkin bo'lgan darslar: boshlanish vaqti
    [hozir - START_LOOK_MINUTES, hozir + START_EARLY_MINUTES] oralig'ida, «tugagan» emas.
    """

    result = []
    date = now.date()

    for day in get_today_schedule(schedule or [], now=now):
        for lesson in day.get("lessons", []):
            if lesson.get("status") == "past":
                continue

            start = lesson_start(lesson, date)

            if start is None:
                continue

            minutes = (now - start).total_seconds() / 60

            if -START_EARLY_MINUTES <= minutes <= START_LOOK_MINUTES:
                result.append({"lesson": lesson, "start": start, "key": _start_key(lesson, date)})

    result.sort(key=lambda item: item["start"])

    return result


def has_started(item, now):
    """
    Dars boshlandimi:
    - 2-sayt: kalendardagi vaqt keldi (START_LATE_MINUTES ichida);
    - 1-sayt: sayt «davom etmoqda» deb belgiladi (ustoz kechiksa ham START_LOOK_MINUTES ichida);
      sayt javob bermagan bo'lsa (eski kesh) — jadvaldagi vaqt bo'yicha (START_LATE_MINUTES ichida).
    """

    lesson = item["lesson"]
    info = lesson_state(lesson, now)

    if not info or info["state"] != "live":
        return False

    minutes = (now - item["start"]).total_seconds() / 60

    if _is_moodle(lesson) or lesson.get("stale"):
        return minutes <= START_LATE_MINUTES

    return minutes <= START_LOOK_MINUTES


async def _fresh_for_start(telegram_id, lang, now, cached_schedule, interval=START_CHECK_SECONDS):
    """
    1-saytdan «dars boshlandimi?» ni bilish uchun jadvalni yangilaydi (START_CHECK_SECONDS da bir marta).
    Sayt javob bermasa yoki login xato bo'lsa — saqlangan jadval «eski» belgisi bilan (vaqt bo'yicha taxmin).
    Qaytaradi: (jadval, yangilandimi).
    """

    last = _start_checked.get(telegram_id)

    if last and (now - last).total_seconds() < interval:
        return cached_schedule, False

    blocked_until = _backoff.get(telegram_id)

    if blocked_until and now < blocked_until:
        return mark_stale(cached_schedule), False

    _start_checked[telegram_id] = now

    try:
        data, _, _ = await get_student_schedule_data(
            telegram_id, lang, force_refresh=True, timeout_seconds=START_FETCH_TIMEOUT
        )

    except PortalAuthenticationError:
        _backoff[telegram_id] = now + AUTH_BACKOFF
        return mark_stale(cached_schedule), False

    except Exception:
        logger.warning("Dars boshlanishini tekshirib bo'lmadi (sayt javob bermadi). ID: %s", telegram_id)
        return mark_stale(cached_schedule), False

    return data, True


async def send_started_lessons(bot, telegram_id, lang, cached_schedule, now):
    """
    Boshlangan darslar haqida bitta xabar: «🟢 DARS BOSHLANDI!» va ostida darslar ro'yxati.
    Qaytaradi: ishlatilgan jadval (1-sayt tekshirilgan bo'lsa — saytdan yangisi), eslatmalar shu bilan
    hisoblanishi uchun.
    """

    pending = [
        item for item in start_candidates(cached_schedule, now)
        if (telegram_id, "start", item["key"]) not in _done
    ]

    if not pending:
        return cached_schedule

    schedule = cached_schedule

    # 1-sayt darsi vaqti keldi, lekin keshda hali «boshlandi» emas — saytning o'zidan so'raymiz
    waiting = [
        item for item in pending
        if not _is_moodle(item["lesson"]) and not has_started(item, now)
    ]

    if waiting:
        # Dars vaqtidan keyingi 20 daqiqa — har 2 daqiqada; boshlanishgacha va undan keyin — har 5 daqiqada
        fast = any(
            0 <= (now - item["start"]).total_seconds() / 60 <= START_SLOW_AFTER_MINUTES
            for item in waiting
        )
        interval = START_CHECK_SECONDS if fast else START_SLOW_CHECK_SECONDS
        schedule, _ = await _fresh_for_start(telegram_id, lang, now, cached_schedule, interval)

        pending = [
            item for item in start_candidates(schedule, now)
            if (telegram_id, "start", item["key"]) not in _done
        ]

    started = [item for item in pending if has_started(item, now)]

    claimed = []

    for item in started:
        _done.add((telegram_id, "start", item["key"]))

        if await database.claim_notification(telegram_id, "start", item["key"]):
            claimed.append(item)

    if not claimed:
        return schedule

    texts = _texts(lang)
    lessons = [item["lesson"] for item in claimed]

    early = [
        item for item in claimed
        if not _is_moodle(item["lesson"]) and not item["lesson"].get("stale") and now < item["start"]
    ]

    for item in claimed:
        _log_opened(item, now)

    parts = [texts["started_title"]]
    parts.extend(format_lesson(lesson, lang) for lesson in lessons)

    if early:
        parts.append(texts["started_early"])

    if any(lesson.get("stale") and not _is_moodle(lesson) for lesson in lessons):
        parts.append(texts["started_estimated"])

    try:
        await _send(bot, telegram_id, "\n\n".join(parts), _sites_keyboard(lessons, lang))

    except (TelegramForbiddenError, asyncio.CancelledError):
        raise

    except Exception:
        logger.exception("«Dars boshlandi» xabari yuborilmadi: %s", telegram_id)

        for item in claimed:
            await database.release_notification(telegram_id, "start", item["key"])
            _done.discard((telegram_id, "start", item["key"]))

    return schedule


def _log_opened(item, now):
    """
    Sayt (1-sayt) darsni jadvaldagi vaqtga nisbatan qachon ochgani — har dars uchun bir marta logga
    (bir guruhdagi barcha talabalar uchun takrorlanmaydi). Tekshiruv 5 daqiqada bir: aniqlik ±5 daqiqa.
    Railway loglarida «sayt darsni» deb qidirib, haqiqiy ochilish vaqtini bilib olish mumkin.
    """

    lesson = item["lesson"]

    if _is_moodle(lesson) or lesson.get("stale"):
        return

    key = (now.date().isoformat(), lesson.get("time"), lesson.get("title"))

    if key in _open_logged:
        return

    _open_logged.add(key)

    minutes = round((item["start"] - now).total_seconds() / 60)

    if minutes >= START_EARLY_MINUTES:
        note = f"kamida {minutes} daqiqa oldin (birinchi tekshiruvdayoq ochiq edi)"
    elif minutes > 0:
        note = f"{minutes} daqiqa oldin"
    elif minutes == 0:
        note = "o'z vaqtida"
    else:
        note = f"{-minutes} daqiqa kech"

    logger.info(
        "1-sayt darsni ochdi: jadvalda %s, ochiq topildi %s — %s (%s)",
        lesson.get("time"), f"{now:%H:%M}", note, lesson.get("title")
    )


# ==========================================
# BITTA FOYDALANUVCHINI TEKSHIRISH
# ==========================================

async def process_user(bot, target, now):
    telegram_id = target["telegram_id"]
    lang = target["language"] if target["language"] in EXTRA_TEXTS else "uz"

    wants_reminders = target["reminders_enabled"]
    wants_digest = target["morning_digest"]
    wants_start = _field(target, "start_alerts", True)

    if now.hour < ACTIVE_FROM_HOUR:
        return

    digest_key = f"digest|{now.date().isoformat()}"

    digest_pending = (
        wants_digest
        and DIGEST_FROM_HOUR <= now.hour < DIGEST_UNTIL_HOUR
        and (telegram_id, digest_key) not in _done
    )

    # 2-sayt kalendari soatiga bir yangilanadi (eslatmalardan oldin: bekor qilingan dars eslatilmasin)
    await refresh_moodle_calendar(telegram_id, now)

    cached = await load_cached_schedule(telegram_id, lang)

    # 0. Keshdagi jadval bo'yicha eslatmalar DARHOL yuboriladi:
    #    sayt sekin yoki ishlamasa ham eslatma kechikmaydi (dars havolasi kutilmaydi).
    cached_ok = bool(cached and cached["same_week"] and _lang_ok(cached, lang))

    # Eslatma va «🟢 DARS BOSHLANDI!» bir-biriga zid bo'lmasin: 1-sayt darsiga eslatma vaqti kelgan bo'lsa,
    # avval sayt tekshiriladi (dars vaqtidan oldin ochilgan bo'lishi mumkin) — keyin eslatma shu yangi
    # jadval bo'yicha. Aks holda eslatma darhol (sayt sekin bo'lsa ham kechikmaydi).
    check_first = (
        wants_reminders and wants_start and cached_ok
        and _site1_reminder_due(telegram_id, cached["data"], now, target["remind_minutes"])
    )

    if check_first:
        fresh = await send_started_lessons(bot, telegram_id, lang, cached["data"], now)
        await send_due_reminders(
            bot, telegram_id, lang, fresh or cached["data"], now, target["remind_minutes"],
            skip_started=True,
        )

    else:
        if wants_reminders and cached_ok:
            await send_due_reminders(
                bot, telegram_id, lang, cached["data"], now, target["remind_minutes"],
                skip_started=wants_start,
            )

        # «🟢 DARS BOSHLANDI!»: 2-sayt — vaqt bo'yicha, 1-sayt — saytning o'z belgisi bo'yicha
        if wants_start and cached_ok:
            await send_started_lessons(bot, telegram_id, lang, cached["data"], now)

    # Jadval o'zgargan bo'lsa (dars olib tashlangan / qo'shilgan / vaqti o'zgargan) — xabar
    if cached_ok:
        await check_schedule_changes(bot, target, lang, cached, now)

    # Jadval qanchalik yangi bo'lishi kerak
    max_age = DAILY_REFRESH_MINUTES

    if digest_pending:
        max_age = min(max_age, DIGEST_REFRESH_MINUTES)

    try:
        schedule = await refresh_if_needed(telegram_id, lang, now, max_age)

    except PortalAuthenticationError:
        if await database.claim_notification(
            telegram_id, "authfail", now.date().isoformat()
        ):
            await _send(bot, telegram_id, _texts(lang)["auth_failed"])

        return

    # Birinchi sayt parolni qabul qilmadi, ikkinchisining jadvali ishlayapti: kuniga bir marta xabar
    if take_auth_failure(telegram_id):
        if await database.claim_notification(
            telegram_id, "authfail", now.date().isoformat()
        ):
            await _send(bot, telegram_id, _texts(lang)["auth_failed_uni1"])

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
            bot, telegram_id, lang, schedule, now, target["remind_minutes"],
            skip_started=wants_start,
        )


async def check_schedule_changes(bot, target, lang, cached, now):
    telegram_id = target["telegram_id"]

    async def send(text, lessons):
        await _send(bot, telegram_id, text, _sites_keyboard(lessons, lang) if lessons else None)

    try:
        await changes.check_changes(
            telegram_id, lang, cached, now,
            _field(target, "on_site1", False), _field(target, "on_site2", False), send,
        )

    except (TelegramForbiddenError, asyncio.CancelledError):
        raise

    except Exception:
        logger.exception("Jadval o'zgarishini tekshirishda xatolik: %s", telegram_id)


# ==========================================
# ASOSIY SIKL
# ==========================================

async def tick(bot):
    global _done_date

    now = datetime.now(TZ)

    # Kuniga bir marta eski belgilarni tozalaymiz
    if _done_date != now.date():
        _done.clear()
        _open_logged.clear()
        changes.forget_old(now.date())
        _done_date = now.date()

        try:
            await database.cleanup_notifications()
            await database.cleanup_support_links()
        except Exception:
            logger.exception("Eski eslatma belgilarini tozalashda xatolik")

    targets = await database.get_notification_targets()

    semaphore = asyncio.Semaphore(MAX_PARALLEL_USERS)

    async def guarded(target):
        async with semaphore:
            try:
                await process_user(bot, target, now)

            except TelegramForbiddenError as error:
                # Botni bloklagan yoki Telegram akkaunti o'chirilgan: login-parol va jadval darhol
                # o'chiriladi, holati 'left' (xabarlar ham, saytga kirish ham to'xtaydi), adminga xabar
                await reach.handle_unreachable(bot, target["telegram_id"], error)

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
