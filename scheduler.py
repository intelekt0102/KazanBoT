import math
from contextlib import asynccontextmanager
from uuid import uuid4
import asyncio
import urllib.parse
import logging
from datetime import datetime, timedelta
from html import escape

from aiogram.exceptions import (
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import changes
import database
import reach
from concurrency import telegram_pace
from portal import PortalAuthenticationError, get_schedule_url, site_is_down
from schedule import (
    TZ,
    get_today_schedule,
    lessons_due,
    format_lesson,
    message_pages,
    overlap_note,
    lesson_start,
    notification_key,
    lesson_title_and_teacher,
    EARLY_OPEN_MINUTES,
)
from service import (
    get_student_schedule_data,
    load_cached_schedule,
    take_auth_failure,
    has_auth_failure,
    mark_stale,
    refresh_moodle_if_stale,
    failed_sites,
    UNI1_LABEL,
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

# Sayt bilan ishlash eslatmalardan ALOHIDA, fonda (1000+ talaba): eslatma saytni kutmaydi, saqlangan jadval bilan
# o'z vaqtida ketadi. Shuning uchun tekshiruv eslatmadan biroz oldin boshlanadi (_lead_minutes).
CHECK_PARALLEL = 8                 # darsdan oldingi tekshiruvlar
REFRESH_PARALLEL = 2               # kunlik yangilash (shoshilinch emas)
MOODLE_PARALLEL = 5
DIGEST_WAIT = timedelta(minutes=10)   # ertalabki jadval yangilanishni ko'pi bilan shuncha kutadi

# «🟢 DARS BOSHLANDI!» xabari:
# - do-kazankiu.ru (Google Calendar): kalendardagi aniq boshlanish vaqtida;
# - uz.do-kazankiu.ru: ham JADVALDAGI VAQTDA (2026-12-25, foydalanuvchi: sayt darsni jadval vaqtida o'zi
#   ochadi — «Onlayn darslar» sahifasidagi teskari sanoq ham shu vaqtgacha).
#   Sayt «dars ochilganmi?» (ws-lesson-live) deb faqat ikki marta tekshiriladi: «⏰ N daqiqadan keyin» eslatmasidan
#   OLDIN (ochilgan bo'lsa — eslatmaga «🔓 Saytda dars ochilgan.», ochilmagan bo'lsa — hech narsa) va dars vaqtidan
#   PRECHECK_MINUTES oldin (ochilgan bo'lsa — «DARS BOSHLANDI» ga «🔓 Saytda dars allaqachon ochilgan.»).
#   Sayt javob bermasa — izohsiz.
START_CHECK_SECONDS = 120
START_SLOW_CHECK_SECONDS = 300     # boshlanishgacha va dars vaqtidan 20 daqiqa o'tgach — 5 daqiqada bir
START_SLOW_AFTER_MINUTES = 20
START_EARLY_MINUTES = EARLY_OPEN_MINUTES   # 30: sayt «ochiq» belgisiga shundan ishoniladi (schedule.py)
START_LOOK_MINUTES = 60            # 1-sayt: ustoz kech boshlasa ham shu vaqtgacha kutiladi
START_LATE_MINUTES = 10            # dars vaqtidan shundan kech bo'lsa xabar yuborilmaydi (masalan qayta ishga tushganda)
PRECHECK_MINUTES = 3               # 1-sayt: «DARS BOSHLANDI» izohi uchun dars vaqtidan shuncha oldin tekshiriladi
START_FETCH_TIMEOUT = 25           # soniya: sayt shundan sekin bo'lsa — saqlangan jadval

# 2-sayt (Google Calendar) fonda shuncha daqiqada bir qayta o'qiladi: bekor qilingan / ko'chirilgan darslar
# eslatma yuborilishidan OLDIN bilinadi. Kalendar ochiq — 1-saytga login qilinmaydi.
MOODLE_REFRESH_MINUTES = 55
MOODLE_LOOK_MINUTES = 3            # kalendar yoshi bazadan shuncha daqiqada bir qaraladi


_backoff = {}      # telegram_id -> shu vaqtgacha portalga murojaat qilmaymiz
_done = set()      # shu jarayonda allaqachon yuborilgan xabarlar (bazaga so'rovni kamaytiradi)
_start_checked = {}  # telegram_id -> 1-saytni oxirgi marta «dars boshlandimi?» deb tekshirgan vaqt
_moodle_backoff = {}  # telegram_id -> shu vaqtgacha 2-sayt kalendarini qayta o'qishga urinmaymiz
_moodle_inflight = {}  # telegram_id -> fonda ketayotgan kalendar yangilash vazifasi
_moodle_looked = {}    # telegram_id -> kalendar yoshi oxirgi marta qaralgan vaqt
_jobs = {}             # (telegram_id, turi) -> (fondagi vazifa, boshlangan vaqti)
_check_slots = asyncio.Semaphore(CHECK_PARALLEL)
_refresh_slots = asyncio.Semaphore(REFRESH_PARALLEL)
_moodle_slots = asyncio.Semaphore(MOODLE_PARALLEL)
_open_logged = set()   # (sana, vaqt, fan) — «sayt darsni N daqiqa oldin ochdi» logi har dars uchun bir marta
_site_open = {}        # (telegram_id, dars kaliti) -> oxirgi tekshiruvda saytda ochiq edimi (True/False)
_marks_checked = set() # (telegram_id, dars kaliti, daqiqa) — shu belgida tekshirildi
_mark_retries = {}  # Birinchi tekshiruv amalga oshmasa, yana bir marta urinamiz.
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

    # 1-sayt hozir ishlamayapti: fondagi yangilash navbatni band qilib, boshqalarning eslatmasini kechiktirmasin
    if usable is not None and "kiu" in (cached.get("site_ages") or {}) and site_is_down():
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
    2-sayt kalendari MOODLE_REFRESH_MINUTES dan eski bo'lsa — fonda qayta o'qiydi, eslatmalar uni kutmaydi.
    Xato bo'lsa FAILURE_BACKOFF davomida qayta urinilmaydi, eslatmalar esa saqlangan jadval bo'yicha davom etadi.
    """

    blocked_until = _moodle_backoff.get(telegram_id)
    looked = _moodle_looked.get(telegram_id)

    if (blocked_until and now < blocked_until) or telegram_id in _moodle_inflight or (
        looked and timedelta(0) <= now - looked < timedelta(minutes=MOODLE_LOOK_MINUTES)
    ):
        return

    async def refresh():
        async with _moodle_slots:
            return await refresh_moodle_if_stale(telegram_id, MOODLE_REFRESH_MINUTES, None)

    _moodle_looked[telegram_id] = now
    task = asyncio.ensure_future(refresh())
    _moodle_inflight[telegram_id] = task
    task.add_done_callback(lambda done, tid=telegram_id, at=now: _moodle_refresh_done(tid, done, at))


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
    """Sekundiga 25 tagacha (Telegram chegarasi ~30). «Kuting» desa, hamma yuborishlar kutadi va qayta uriniladi."""

    for attempt in range(4):
        await telegram_pace.wait()

        try:
            await bot.send_message(
                telegram_id,
                text,
                reply_markup=keyboard,
                disable_web_page_preview=True
            )
            return

        except TelegramRetryAfter as error:
            if attempt == 3:
                raise

            telegram_pace.hold(error.retry_after + 1)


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

    # 1-sayt: dars saytda ochilganmi (oxirgi tekshiruv bo'yicha; noma'lum bo'lsa — izohsiz)
    if item["diff"] > 0 and not _is_moodle(lesson):
        opened = _site_open.get((telegram_id, notification_key(lesson, item["start"].date())))

        if opened:
            body += "\n\n" + texts["remind_site_open"]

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

    blocks = [texts["digest_title"], overlap_note(lessons, lang)]
    blocks.extend(format_lesson(lesson, lang) for lesson in lessons)

    # Har bir universitet uchun o'z saytidagi jadval tugmasi
    keyboard = _sites_keyboard(lessons, lang)

    pages = message_pages(blocks)
    for i, page in enumerate(pages):
        await _send(bot, telegram_id, page, keyboard if i == len(pages)-1 else None)

    return True


@asynccontextmanager
async def _delivery(telegram_id, kind, keys, delivery_id):
    """Only cache successful sends. A crashed worker loses its lease after 3 minutes."""
    try:
        async with asyncio.timeout(120):
            yield
    except (Exception, asyncio.CancelledError) as error:
        for key in keys:
            try:
                await database.release_notification(telegram_id, kind, key, delivery_id)
            except Exception:
                logger.exception("Bandlikni yechib bo‘lmadi, muddat tugaganda qayta uriniladi")
        if isinstance(error, (asyncio.CancelledError, TelegramForbiddenError)):
            raise
        logger.exception("Xabar yuborilmadi: %s (%s)", telegram_id, kind)
    else:
        _done.update((telegram_id, "start", key) if kind == "start" else (telegram_id, key)
                     for key in keys)
        # A successful send must never be released as an unsuccessful attempt.
        for attempt in range(3):
            try:
                await database.finish_delivery(telegram_id, kind, keys, delivery_id)
                break
            except Exception:
                if attempt == 2:
                    logger.exception("Yuborilgan xabar bazada tasdiqlanmadi: %s", telegram_id)
                else:
                    await asyncio.sleep(0.5 * (attempt + 1))


async def send_due_reminders(bot, telegram_id, lang, schedule, now, remind_minutes, skip_started=False):
    """
    Vaqti kelgan eslatmalarni yuboradi. Takror yuborilmaydi (xotira + baza belgisi).
    skip_started=True: dars vaqti o'tib ketgan eslatma yuborilmaydi — buni «🟢 DARS BOSHLANDI!» qiladi.
    """

    for item in lessons_due(schedule, now, remind_minutes):
        if skip_started and item["diff"] <= 0:
            continue

        marker = (telegram_id, item["key"])

        if marker in _done:
            continue

        delivery_id = uuid4()
        claimed = await database.claim_lesson_batch(
            telegram_id, "lesson", {item["key"]: _legacy_key(item, "lesson")}, delivery_id
        )
        if claimed:
            async with _delivery(telegram_id, "lesson", [item["key"]], delivery_id):
                await send_reminder(bot, telegram_id, lang, item)


# ==========================================
# «🟢 DARS BOSHLANDI!»
# ==========================================

def _legacy_key(item, kind):
    """Yangilanishdan avval yuborilgan xabarlarni qayta jo‘natmaslik uchun."""
    lesson = item["lesson"]
    key = f"{item['start'].date().isoformat()}|{lesson.get('time')}|{lesson.get('title')}"
    return key if kind == "lesson" else f"{key}|{lesson.get('source') or 'kiu'}"


def start_candidates(schedule, now):
    """
    Bugungi, hali e'lon qilinmagan bo'lishi mumkin bo'lgan darslar: boshlanish vaqti
    [hozir - START_LATE_MINUTES, hozir] oralig'ida.
    """

    result = []
    date = now.date()

    for day in get_today_schedule(schedule or [], now=now):
        for lesson in day.get("lessons", []):
            start = lesson_start(lesson, date)

            if start is None or lesson.get("status") == "past":
                continue

            minutes = (now - start).total_seconds() / 60

            if 0 <= minutes <= START_LATE_MINUTES:
                result.append({"lesson": lesson, "start": start, "key": notification_key(lesson, date)})

    result.sort(key=lambda item: item["start"])

    return result


def has_started(item, now):
    """Dars boshlandimi: ikkala saytda ham jadvaldagi vaqt keldi (START_LATE_MINUTES ichida)."""

    minutes = (now - item["start"]).total_seconds() / 60

    return 0 <= minutes <= START_LATE_MINUTES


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
        data, _, stale = await get_student_schedule_data(
            telegram_id, lang, force_refresh=True, timeout_seconds=START_FETCH_TIMEOUT
        )

    except PortalAuthenticationError:
        _backoff[telegram_id] = now + AUTH_BACKOFF
        return mark_stale(cached_schedule), False

    except Exception:
        logger.warning("Dars boshlanishini tekshirib bo'lmadi (sayt javob bermadi). ID: %s", telegram_id)
        return mark_stale(cached_schedule), False

    if stale:
        failed = failed_sites(telegram_id)
        if not failed or UNI1_LABEL in failed:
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

    started = [item for item in pending if has_started(item, now)]

    by_key = {item["key"]: item for item in started}
    keys = {key: _legacy_key(item, "start") for key, item in by_key.items()}
    delivery_id = uuid4()
    acquired = await database.claim_lesson_batch(telegram_id, "start", keys, delivery_id)
    claimed = [item for key, item in by_key.items() if key in acquired]

    if not claimed:
        return schedule

    async with _delivery(telegram_id, "start", acquired, delivery_id):
        texts = _texts(lang)
        lessons = [item["lesson"] for item in claimed]

        # Dars vaqtidan oldin saytda allaqachon ochilganlar
        opened = [item for item in claimed if _site_open.get((telegram_id, item["key"]))]

        parts = [texts["started_title"]]
        parts.extend(format_lesson(lesson, lang) for lesson in lessons)

        if opened and len(opened) == len(claimed):
            parts.append(texts["started_site_open"])

        elif opened:
            titles = ", ".join(
                escape(lesson_title_and_teacher(item["lesson"])[0] or "") for item in opened
            )
            parts.append(texts["started_site_open_some"].format(titles=titles))

        pages = message_pages(parts)
        for i, page in enumerate(pages):
            await _send(bot, telegram_id, page, _sites_keyboard(lessons, lang) if i == len(pages)-1 else None)

    return schedule


def _site1_upcoming(schedule, now, within):
    """Bugungi 1-sayt darslari: boshlanishiga 0..within daqiqa qolgan."""

    result = []
    date = now.date()

    for day in get_today_schedule(schedule or [], now=now):
        for lesson in day.get("lessons", []):
            if _is_moodle(lesson):
                continue

            start = lesson_start(lesson, date)

            if start is None or lesson.get("status") == "past":
                continue

            left = (start - now).total_seconds() / 60

            if 0 < left <= within:
                result.append({"lesson": lesson, "start": start, "left": left,
                               "key": notification_key(lesson, date)})

    return result


def _checks_due(telegram_id, schedule, now, marks):
    """Hozir saytni tekshirish kerakmi (bekorga fon vazifasi ochmaslik uchun)."""

    return any(
        item["left"] <= mark
        and (telegram_id, item["key"], mark) not in _marks_checked
        and now >= _mark_retries.get((telegram_id, item["key"], mark), now)
        for item in _site1_upcoming(schedule, now, max(marks)) for mark in marks
    )


async def check_site_before_lessons(telegram_id, lang, cached_schedule, now, marks):
    """
    1-sayt «dars ochilganmi?» — har dars uchun har belgida (boshlanishiga shuncha daqiqa qolganda) bir marta:
    marks = (eslatma daqiqasi, PRECHECK_MINUTES) dan kerakligi. Bir nechta dars / belgi — bitta so'rov.
    Qaytaradi: yangi jadval (sayt javob bergan bo'lsa) yoki saqlangani.
    """

    if not marks:
        return cached_schedule

    due = []

    for item in _site1_upcoming(cached_schedule, now, max(marks)):
        item_marks = [
            mark for mark in marks
            if item["left"] <= mark
            and (telegram_id, item["key"], mark) not in _marks_checked
            and now >= _mark_retries.get((telegram_id, item["key"], mark), now)
        ]

        if item_marks:
            due.append((item, item_marks))

    if not due:
        return cached_schedule

    # Sayt ishlamayapti: 25 soniya kutmaymiz, eslatma o'z vaqtida va izohsiz ketadi
    if site_is_down():
        for item, _ in due:
            _site_open.pop((telegram_id, item["key"]), None)
        return cached_schedule

    fresh, ok = await _fresh_for_start(telegram_id, lang, now, cached_schedule, interval=0)

    for item, item_marks in due:
        if not ok:
            _site_open.pop((telegram_id, item["key"]), None)
        for mark in item_marks:
            marker = (telegram_id, item["key"], mark)
            if ok or marker in _mark_retries:
                _mark_retries.pop(marker, None)
                _marks_checked.add(marker)
            else:
                _mark_retries[marker] = now + timedelta(seconds=60)

    if not ok:
        return cached_schedule

    found = {item["key"]: item for item in _site1_upcoming(fresh, now, max(marks))}

    for item, _ in due:
        match = found.get(item["key"])

        if match is None:
            _site_open.pop((telegram_id, item["key"]), None)
            continue

        opened = match["lesson"].get("status") == "live"

        if opened and not _site_open.get((telegram_id, item["key"])):
            _log_opened(item, now)

        _site_open[(telegram_id, item["key"])] = opened

    return fresh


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

def _lead_minutes(count):
    """Tekshiruv eslatmadan necha daqiqa oldin boshlanadi: talaba ko'p bo'lsa ertaroq, hammasi ulgursin."""

    return min(1 + count // 200, 6)


def _start_job(bot, telegram_id, kind, now, work):
    """Bitta talabaga bir turdan bitta fon vazifasi. Undagi xato eslatmalarga ta'sir qilmaydi."""

    key = (telegram_id, kind)

    if key in _jobs:
        return

    async def run():
        try:
            async with _check_slots if kind == "check" else _refresh_slots:
                await work()

        except TelegramForbiddenError as error:
            await reach.handle_unreachable(bot, telegram_id, error)

        except Exception:
            logger.exception("Fondagi tekshiruvda xatolik (%s). Telegram ID: %s", kind, telegram_id)

        finally:
            _jobs.pop(key, None)

    _jobs[key] = (asyncio.ensure_future(run()), now)


async def wait_jobs():
    """Sinovlar uchun: fondagi hamma vazifalar tugashini kutadi."""

    while _jobs or _moodle_inflight:
        await asyncio.gather(*(job for job, _ in _jobs.values()), *_moodle_inflight.values(), return_exceptions=True)
        await asyncio.sleep(0)


async def _refresh_schedule(bot, telegram_id, lang, now, max_age):
    try:
        await refresh_if_needed(telegram_id, lang, now, max_age)

    except PortalAuthenticationError:
        if await database.claim_notification(telegram_id, "authfail", now.date().isoformat()):
            await _send(bot, telegram_id, _texts(lang)["auth_failed"])


async def process_user(bot, target, now, lead=1):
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

    # 2-sayt kalendari soatiga bir fonda yangilanadi (bekor qilingan dars eslatilmasin)
    if _field(target, "on_site2", True):
        await refresh_moodle_calendar(telegram_id, now)

    cached = await load_cached_schedule(telegram_id, lang)

    # 0. Keshdagi jadval bo'yicha eslatmalar DARHOL yuboriladi:
    #    sayt sekin yoki ishlamasa ham eslatma kechikmaydi (dars havolasi kutilmaydi).
    cached_ok = bool(cached and cached["same_week"] and _lang_ok(cached, lang))

    current = cached["data"] if cached_ok else None

    # 1-sayt: «dars saytda ochilganmi?» — eslatmadan OLDIN (izoh uchun) va dars vaqtidan 3 daqiqa oldin.
    # Fonda, `lead` daqiqa oldinroq boshlanadi; yangilangan jadval bazaga yoziladi va keyingi aylanishda ishlatiladi
    marks = set()

    if wants_reminders:
        marks.add(target["remind_minutes"] + lead)

    if wants_start:
        marks.add(PRECHECK_MINUTES + lead)

    if cached_ok and marks and _checks_due(telegram_id, current, now, marks):
        _start_job(bot, telegram_id, "check", now,
                   lambda: check_site_before_lessons(telegram_id, lang, current, now, marks))

    # Oldindan eslatma — talaba tanlagan vaqtda
    if wants_reminders and cached_ok:
        await send_due_reminders(
            bot, telegram_id, lang, current, now, target["remind_minutes"],
            skip_started=wants_start,
        )

    # «🟢 DARS BOSHLANDI!» — jadvaldagi vaqtda
    if wants_start and cached_ok:
        await send_started_lessons(bot, telegram_id, lang, current, now)

    # Jadval o'zgargan bo'lsa (dars olib tashlangan / qo'shilgan / vaqti o'zgargan) — xabar
    if cached_ok:
        await check_schedule_changes(bot, target, lang, cached, now)

    # Jadval qanchalik yangi bo'lishi kerak
    max_age = DAILY_REFRESH_MINUTES

    if digest_pending:
        max_age = min(max_age, DIGEST_REFRESH_MINUTES)

    blocked_until = _backoff.get(telegram_id)

    if (not cached_ok or cached["age_minutes"] > max_age) and not (blocked_until and now < blocked_until):
        _start_job(bot, telegram_id, "refresh", now, lambda: _refresh_schedule(bot, telegram_id, lang, now, max_age))

    # Birinchi sayt parolni qabul qilmadi, ikkinchisining jadvali ishlayapti: kuniga bir marta xabar
    if take_auth_failure(telegram_id):
        if await database.claim_notification(
            telegram_id, "authfail", now.date().isoformat()
        ):
            await _send(bot, telegram_id, _texts(lang)["auth_failed_uni1"])

    # Til almashtirilgan-u, sayt ishlamayotgan bo'lsa: vaqt muhimroq, eski tildagi jadval ishlatiladi
    schedule = cached["data"] if cached and cached["same_week"] else None

    if not schedule:
        return

    # 1. Ertalabki jadval: yangilanayotgan bo'lsa, biroz kutiladi
    refreshing = _jobs.get((telegram_id, "refresh"))

    if digest_pending and not (refreshing and now - refreshing[1] < DIGEST_WAIT):
        delivery_id = uuid4()
        if await database.claim_notification(telegram_id, "digest", digest_key, delivery_id):
            async with _delivery(telegram_id, "digest", [digest_key], delivery_id):
                await send_digest(bot, telegram_id, lang, schedule, now)

    # 2. Til hali almashtirilmagan jadval bo'yicha eslatma (yuqorida yuborilmagan)
    if wants_reminders and not cached_ok and not refreshing:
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
        _site_open.clear()
        _marks_checked.clear()
        _mark_retries.clear()
        changes.forget_old(now.date())
        _done_date = now.date()

        try:
            await database.cleanup_notifications()
            await database.cleanup_support_links()
        except Exception:
            logger.exception("Eski eslatma belgilarini tozalashda xatolik")

    targets = await database.get_notification_targets()

    semaphore = asyncio.Semaphore(MAX_PARALLEL_USERS)
    lead = _lead_minutes(len(targets))

    async def guarded(target):
        async with semaphore:
            try:
                await process_user(bot, target, now, lead)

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
