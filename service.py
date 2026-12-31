"""
Jadvalni olish va keshlash. Ikki universitet:
1. uz.do-kazankiu.ru — portal sahifasidan (portal.py / portal_http.py).
2. do-kazankiu.ru    — Moodle + Google Calendar (moodle_portal.py).

Ikkalasining darslari bitta jadvalga birlashtiriladi (kun bo'yicha, vaqt tartibida),
shuning uchun bot, eslatmalar va ertalabki xabar hech qanday farqsiz ishlaydi.
Ikkala universitet ham ulangan bo'lsa, har bir darsda qaysi universitetniki ekani ko'rsatiladi.
"""

import os
import json
import asyncio
import logging
from datetime import datetime, timezone, timedelta

import database
import moodle_portal
from portal import get_portal_schedule, PortalAuthenticationError
from schedule import parse_schedule, parse_time, day_index, shows_last_week, TZ

logger = logging.getLogger(__name__)

UNI1_LABEL = os.getenv("UNI1_LABEL", "uz.do-kazankiu.ru")
UNI2_LABEL = os.getenv("UNI2_LABEL", "do-kazankiu.ru")

MOODLE_MAX_AGE_MINUTES = 60        # Google Calendar shundan eski bo'lsa qayta o'qiladi
MOODLE_MIN_AGE_MINUTES = 10        # bundan tez-tez o'qilmaydi («Yangilash» tugmasidan tashqari)
MOODLE_REDISCOVER = timedelta(hours=24)   # guruh/kalendar ID'si kuniga bir marta qayta tekshiriladi
MOODLE_LOST = timedelta(hours=1)          # kalendar o'chirilgan bo'lsa, yangisi shuncha vaqtda bir qidiriladi
NO_CACHE_AGE = 10 ** 9

# Bir foydalanuvchi uchun bir vaqtda faqat bitta yangilash (tugma + eslatma to'qnashmasin)
_locks = {}

# Birinchi sayt parolni qabul qilmadi, lekin ikkinchi sayt jadvali ko'rsatildi:
# eslatmalar tizimi foydalanuvchiga xabar berishi uchun belgi qoldiriladi.
_auth_failures = set()

_searched = {}   # telegram_id -> o'chirilgan kalendar o'rniga yangisi oxirgi marta qidirilgan vaqt


def _lock_for(telegram_id):
    lock = _locks.get(telegram_id)

    if lock is None:
        lock = _locks[telegram_id] = asyncio.Lock()

    return lock


def take_auth_failure(telegram_id):
    """True — oxirgi yangilashda birinchi sayt login/parolni qabul qilmagan."""

    if telegram_id in _auth_failures:
        _auth_failures.discard(telegram_id)
        return True

    return False


def has_auth_failure(telegram_id):
    return telegram_id in _auth_failures


def _same_week(dt, now=None):
    now = now or datetime.now(TZ)

    return dt.astimezone(TZ).isocalendar()[:2] == now.isocalendar()[:2]


def _covers_week(fetched_at, now):
    """Kalendar ikki haftaga olinadi: o'tgan hafta o'qilgani ham shu haftaning darslarini to'liq ko'rsatadi."""

    return _same_week(fetched_at, now) or _same_week(fetched_at, now - timedelta(days=7))


def _age_minutes(fetched_at):
    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)

    return (datetime.now(timezone.utc) - fetched_at).total_seconds() / 60


# ==========================================
# BIRLASHTIRISH
# ==========================================

def mark_stale(days):
    """
    Sayt ishlamay, eski keshdan olingan darslarga belgi: ularning holati (ws-lesson-live)
    eskirgan bo'lishi mumkin — «Hozirgi darslar» ularni dars vaqti bo'yicha taxmin qiladi.
    """

    return [
        {**day, "lessons": [{**lesson, "stale": True} for lesson in day.get("lessons", [])]}
        for day in days or []
    ]

def _sort_key(lesson):
    start = parse_time(lesson.get("time"))

    return (start is None, start.isoformat() if start else "")


def merge_schedules(kiu_days, moodle_days, label_sources=False):
    """
    Ikki universitet jadvalini kunma-kun birlashtiradi.
    Faqat birinchi universitet bo'lsa, jadval O'ZGARISHSIZ qaytariladi.
    """

    if not moodle_days and not label_sources:
        return kiu_days or []

    if not kiu_days and not label_sources:
        return moodle_days or []

    def labeled(lessons, label):
        result = []

        for lesson in lessons or []:
            lesson = dict(lesson)

            if label_sources:
                lesson["uni"] = label

            result.append(lesson)

        return result

    merged, unknown = [], []

    for index in range(7):
        kiu_day = next(
            (day for day in kiu_days or [] if day_index(day.get("day")) == index), None
        )
        moodle_day = next(
            (day for day in moodle_days or [] if day_index(day.get("day")) == index), None
        )

        if kiu_day is None and moodle_day is None:
            continue

        lessons = (
            labeled((kiu_day or {}).get("lessons"), UNI1_LABEL)
            + labeled((moodle_day or {}).get("lessons"), UNI2_LABEL)
        )
        lessons.sort(key=_sort_key)

        merged_day = {
            "day": (kiu_day or moodle_day).get("day", ""),
            "is_today": bool(
                (kiu_day or {}).get("is_today") or (moodle_day or {}).get("is_today")
            ),
            "lessons": lessons,
        }

        # 1-sayt bu kunni «Dam olish kuni» deb belgilagan bo'lsa — belgi saqlanadi
        if (kiu_day or {}).get("holiday"):
            merged_day["holiday"] = kiu_day["holiday"]

        # 2-sayt kalendaridagi kun bo'yi yozuvlar (bayram, kanikul, imtihon)
        if (moodle_day or {}).get("marks"):
            merged_day["marks"] = moodle_day["marks"]

        merged.append(merged_day)

    # Kun nomi tanilmagan (kutilmagan) kunlar yo'qolmasin
    for day in kiu_days or []:
        if day_index(day.get("day")) is None:
            unknown.append({**day, "lessons": labeled(day.get("lessons"), UNI1_LABEL)})

    return merged + unknown


# ==========================================
# 1-UNIVERSITET (uz.do-kazankiu.ru)
# ==========================================

async def _load_kiu_cached(telegram_id):
    record = await database.get_student_schedule(telegram_id)

    if not record:
        return None

    data = record["schedule_data"]

    if isinstance(data, str):
        data = json.loads(data)

    return {
        "data": data,
        "age_minutes": _age_minutes(record["fetched_at"]),
        "same_week": _same_week(record["fetched_at"]),
        # Qaysi tilda olingan (eski yozuvlarda NULL -> noma'lum -> qayta olinadi)
        "lang": record["lang"],
    }


async def _kiu_schedule(telegram_id, lang, force_refresh, max_age_minutes):
    """Qaytaradi: (jadval, keshdanmi, eskirgan_keshmi). Avvalgi mantiq o'zgarmagan."""

    cached = await _load_kiu_cached(telegram_id)

    # Kesh faqat SHU TILDA olingan bo'lsa yaroqli: til almashtirilgan bo'lsa,
    # jadval (fan, o'qituvchi, dars nomlari) yangi tilda qayta olinadi.
    if (
        cached
        and cached["same_week"]
        and cached["lang"] == lang
        and not force_refresh
        and cached["age_minutes"] < max_age_minutes
    ):
        return cached["data"], True, False

    try:
        credentials = await database.get_student_credentials(telegram_id)

        if not credentials:
            raise ValueError("Portal hisobi ulanmagan.")

        # So'rov boshlangan vaqt: sayt sekin javob bersa, bu orada boshqa (yangiroq) so'rov jadvalni
        # yangilagan bo'lishi mumkin — eski javob uni o'chirib yubormasin
        started_at = datetime.now(timezone.utc)

        page_html = await get_portal_schedule(
            username=credentials["username"],
            password=credentials["password"],
            lang=lang
        )

        schedule = parse_schedule(page_html)

        if shows_last_week(schedule, datetime.now(TZ)):
            schedule = parse_schedule(await get_portal_schedule(
                username=credentials["username"], password=credentials["password"], lang=lang, week=1
            ))

        saved = await database.save_student_schedule(
            telegram_id, schedule, lang, fetched_at=started_at
        )

        if saved is False:
            newer = await _load_kiu_cached(telegram_id)

            if newer and newer["same_week"]:
                logger.info("Kechikkan javob tashlandi — bazada yangiroq jadval bor (ID: %s)", telegram_id)
                return newer["data"], False, False

        return schedule, False, False

    except PortalAuthenticationError:
        raise

    except Exception:
        logger.exception(
            "Jadvalni yangilashda xatolik. Telegram ID: %s",
            telegram_id
        )

        if cached and cached["same_week"]:
            return cached["data"], True, True

        raise


# ==========================================
# 2-UNIVERSITET (do-kazankiu.ru, Google Calendar)
# ==========================================

def _needs_discovery(account, now):
    discovered_at = account.get("discovered_at")

    if not account.get("calendar_ids") or discovered_at is None:
        return True

    if discovered_at.tzinfo is None:
        discovered_at = discovered_at.replace(tzinfo=timezone.utc)

    return now - discovered_at > MOODLE_REDISCOVER


async def _refresh_moodle_events(telegram_id, account, now):
    """
    Kalendarni qayta o'qiydi. Saytga (login bilan) faqat kalendar ID'si noma'lum bo'lsa
    yoki kuniga bir marta kiriladi: guruh yoki kalendar almashgan bo'lsa ham topiladi.
    """

    calendar_ids = list(account.get("calendar_ids") or [])

    async def discover():
        nonlocal calendar_ids

        try:
            full = await database.get_moodle_account(telegram_id, with_credentials=True)
            info = await moodle_portal.discover(full["username"], full["password"])

            calendar_ids = info["calendar_ids"]

            await database.update_moodle_discovery(
                telegram_id,
                ", ".join(group["name"] for group in info["groups"]),
                info["schedule_url"],
                calendar_ids,
            )

            account.update(schedule_url=info["schedule_url"], calendar_ids=calendar_ids)

        except Exception as error:
            # Kalendar ochiq: ID ma'lum bo'lsa, parol o'zgargan bo'lsa ham jadval o'qilaveradi
            logger.warning(
                "do-kazankiu.ru: guruh/kalendarni qayta tekshirib bo'lmadi (ID: %s): %s",
                telegram_id, error
            )
            await database.touch_moodle_discovery(telegram_id)

            if isinstance(error, moodle_portal.MoodleAuthenticationError):
                _searched[telegram_id] = now + timedelta(hours=23)   # parol xato: saytga har soatda urinilmaydi

            if not calendar_ids:
                raise

    searched = _needs_discovery(account, now)

    if searched:
        await discover()

    started_at = datetime.now(timezone.utc)

    try:
        events = await moodle_portal.fetch_events(calendar_ids, now)
    except moodle_portal.MoodleCalendarNotFound:
        # Universitet kalendarni almashtirgan: ertagacha kutmasdan saytdan yangisi topiladi
        last = _searched.get(telegram_id)

        if searched or (last and now - last < MOODLE_LOST):
            raise

        _searched[telegram_id] = now
        old_ids = calendar_ids
        await discover()

        if calendar_ids == old_ids:
            raise

        events = await moodle_portal.fetch_events(calendar_ids, now)

    await database.save_moodle_events(
        telegram_id, moodle_portal.serialize_events(events), fetched_at=started_at
    )

    return events


async def refresh_moodle_if_stale(telegram_id, max_age_minutes=MOODLE_MAX_AGE_MINUTES, now=None):
    """
    Fon tekshiruvi uchun: faqat 2-sayt (Google Calendar) keshini yangilaydi, agar u max_age_minutes dan
    eski bo'lsa. 1-saytga login qilinmaydi. Qaytaradi: True — kalendar qayta o'qildi, False — kerak emas edi
    (yoki 2-sayt ulanmagan). Xato bo'lsa — xato ko'tariladi (eski kesh o'z joyida qoladi).
    """

    account = await database.get_moodle_account(telegram_id)

    if not account:
        return False

    async with _lock_for(telegram_id):
        now = now or datetime.now(TZ)
        cached = await database.get_moodle_events(telegram_id)

        if (
            cached
            and _age_minutes(cached["fetched_at"]) < max_age_minutes
            and _same_week(cached["fetched_at"], now)
        ):
            return False

        await _refresh_moodle_events(telegram_id, account, now)

        return True


async def _moodle_schedule(
    telegram_id, account, lang, now, force_refresh=False, max_age_minutes=120, week=0
):
    """Qaytaradi: (jadval, keshdanmi, eskirgan_keshmi)."""

    cached = await database.get_moodle_events(telegram_id)
    age = _age_minutes(cached["fetched_at"]) if cached else NO_CACHE_AGE

    limit = max(MOODLE_MIN_AGE_MINUTES, min(max_age_minutes, MOODLE_MAX_AGE_MINUTES))

    fresh = cached is not None and (age < 2 if force_refresh else age < limit)

    # Kesh oynasi joriy haftaning dushanbasidan boshlanadi: hafta almashgan bo'lsa yangilanadi
    if fresh and cached and not _same_week(cached["fetched_at"], now):
        fresh = False

    def build(events):
        return moodle_portal.build_week(
            events, now, week=week, lang=lang, portal_url=account.get("schedule_url")
        )

    if fresh:
        return build(moodle_portal.deserialize_events(cached["events"])), True, False

    try:
        events = await _refresh_moodle_events(telegram_id, account, now)
        return build(events), False, False

    except Exception:
        logger.exception("do-kazankiu.ru jadvalini yangilashda xatolik. ID: %s", telegram_id)

        if cached:
            return build(moodle_portal.deserialize_events(cached["events"])), True, True

        raise


# ==========================================
# UMUMIY FUNKSIYALAR (bot va eslatmalar shularni chaqiradi)
# ==========================================

async def _run_parallel(first, second):
    """
    Ikkala saytni BIR VAQTDA so'raydi: kutish vaqti yig'indi emas, eng sekinining vaqti.
    Qaytaradi: (natija_yoki_xato, natija_yoki_xato). Bittasining xatosi ikkinchisini to'xtatmaydi.
    """

    results = await asyncio.gather(first, second, return_exceptions=True)

    # Bekor qilish (CancelledError) xato emas — yuqoriga uzatiladi
    for result in results:
        if isinstance(result, BaseException) and not isinstance(result, Exception):
            raise result

    return results


async def _nothing():
    return None


# Muddat o'tgach ham saytga so'rov fonda davom etadi va keshni yangilaydi (keyingi safar uchun)
_background = set()

# Oxirgi so'rovda qaysi saytlar javob bermadi (eski keshdan olindi yoki umuman olinmadi)
_failed_sites = {}


def failed_sites(telegram_id):
    """Oxirgi tekshiruvda javob bermagan saytlar: ["uz.do-kazankiu.ru", "do-kazankiu.ru"] tartibida."""

    failed = _failed_sites.get(telegram_id, set())

    return [label for label in (UNI1_LABEL, UNI2_LABEL) if label in failed]


def _finish_background(task):
    _background.discard(task)

    if not task.cancelled():
        task.exception()   # xato bo'lsa ham «retrieved» — log'ni ifloslamasin


async def _with_deadline(coro, timeout_seconds, fallback):
    """
    Sayt timeout_seconds ichida javob bermasa — kutmasdan fallback() (saqlangan jadval) qaytariladi.
    Saytga so'rov esa to'xtatilmaydi: fonda tugab, keshni yangilaydi.
    """

    if not timeout_seconds:
        return await coro

    task = asyncio.ensure_future(coro)

    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout_seconds)

    except asyncio.TimeoutError:
        _background.add(task)
        task.add_done_callback(_finish_background)

        logger.warning("Sayt %s soniyada javob bermadi — saqlangan jadval ishlatildi.", timeout_seconds)

        return await fallback()

async def load_cached_schedule(telegram_id, lang="uz"):
    """
    Bazadagi jadval (portalga bormaydi): {"data", "age_minutes", "same_week", "lang"} yoki None.
    same_week=False bo'lsa jadval o'tgan haftaniki — undan foydalanib bo'lmaydi.
    Faqat ikkinchi universitet ulangan bo'lsa lang="*" (jadval tilga bog'liq emas).
    """

    kiu_connected = await database.has_kiu_account(telegram_id)
    kiu = await _load_kiu_cached(telegram_id) if kiu_connected else None

    account = await database.get_moodle_account(telegram_id)

    # Birinchi universitet ulangan-u, keshi yo'q: yangilash kerak
    if kiu_connected and kiu is None and not account:
        return None

    if not account:
        if kiu:
            kiu = {**kiu, "site_ages": {"kiu": kiu["age_minutes"]}}

        return kiu

    cached_events = await database.get_moodle_events(telegram_id)
    now = datetime.now(TZ)

    moodle_age = _age_minutes(cached_events["fetched_at"]) if cached_events else NO_CACHE_AGE

    moodle_days = moodle_portal.build_week(
        moodle_portal.deserialize_events(cached_events["events"]) if cached_events else [],
        now,
        lang=(kiu or {}).get("lang") or lang,
        portal_url=account.get("schedule_url"),
    )

    # 1-saytning shu haftalik jadvali yo'q (sayt ishlamayapti yoki paroli o'zgargan): 2-sayt eslatmalari to'xtamaydi.
    # Yoshi «juda eski» — 1-sayt fonda qayta so'ralaveradi, uning darslari «olib tashlandi» deb hisoblanmaydi
    if kiu_connected and cached_events and _covers_week(cached_events["fetched_at"], now) and not (kiu and kiu["same_week"]):
        return {
            "data": merge_schedules(None, moodle_days, label_sources=True),
            "age_minutes": NO_CACHE_AGE,
            "same_week": True,
            "lang": lang,
            "site_ages": {"kiu": NO_CACHE_AGE, "moodle": moodle_age},
        }

    if kiu:
        return {
            "data": merge_schedules(kiu["data"], moodle_days, label_sources=True),
            "age_minutes": max(kiu["age_minutes"], moodle_age),
            "same_week": kiu["same_week"],
            "lang": kiu["lang"],
            # Har bir saytning o'z yoshi (jadval o'zgarishini solishtirish uchun)
            "site_ages": {"kiu": kiu["age_minutes"], "moodle": moodle_age},
        }

    if not cached_events or kiu_connected:
        return None

    return {
        "data": moodle_days,
        "age_minutes": moodle_age,
        "same_week": _covers_week(cached_events["fetched_at"], now),
        "lang": "*",
        "site_ages": {"moodle": moodle_age},
    }


async def get_student_schedule_data(
    telegram_id,
    lang="uz",
    force_refresh=False,
    max_age_minutes=120,
    timeout_seconds=None,
):
    """
    Qaytaradi: (jadval, keshdanmi, eskirgan_keshmi) — batafsil: _schedule_data_locked.
    Bitta talabaning so'rovlari navbat bilan (qulf). timeout_seconds berilsa, qulfni kutish ham shu vaqtga
    kiradi: shu talabaning boshqa so'rovi (fondagi yangilash, kalendar) hali tugamagan bo'lsa —
    kutib qolmasdan saqlangan jadval («Hozirgi darslar» 10 soniyadan oshmasin).
    """

    lock = _lock_for(telegram_id)

    if not timeout_seconds:
        async with lock:
            return await _schedule_data_locked(
                telegram_id, lang, force_refresh, max_age_minutes, None
            )

    waited_from = asyncio.get_running_loop().time()

    try:
        await asyncio.wait_for(lock.acquire(), timeout_seconds)

    except asyncio.TimeoutError:
        logger.warning(
            "Shu talabaning boshqa so'rovi %s soniyada tugamadi (ID: %s) — saqlangan jadval.",
            timeout_seconds, telegram_id
        )
        return await _saved_schedule_only(telegram_id, lang)

    try:
        left = timeout_seconds - (asyncio.get_running_loop().time() - waited_from)

        return await _schedule_data_locked(
            telegram_id, lang, force_refresh, max_age_minutes, max(left, 0.01)
        )

    finally:
        lock.release()


async def _saved_schedule_only(telegram_id, lang):
    """
    Saytga bormasdan saqlangan jadval (qulf band bo'lganda). 1-sayt darslarining holati eskirgan bo'lishi
    mumkin — «taxminan» belgisi bilan; 2-sayt darslari kalendar vaqti bo'yicha (aniq).
    """

    cached = await load_cached_schedule(telegram_id, lang)

    if not cached or not cached["same_week"]:
        raise TimeoutError("Sayt hozir band va saqlangan jadval yo'q")

    kiu_connected = await database.has_kiu_account(telegram_id)
    _failed_sites[telegram_id] = {UNI1_LABEL} if kiu_connected else set()

    if not kiu_connected:
        return cached["data"], True, False

    data = [
        {**day, "lessons": [
            lesson if lesson.get("source") == "moodle" else {**lesson, "stale": True}
            for lesson in day.get("lessons", [])
        ]}
        for day in cached["data"] or []
    ]

    return data, True, True


async def _schedule_data_locked(
    telegram_id,
    lang="uz",
    force_refresh=False,
    max_age_minutes=120,
    timeout_seconds=None,
):
    """
    Qaytaradi: (jadval, keshdanmi, eskirgan_keshmi)
    - Kesh yangi va shu haftaniki bo'lsa, saytga bormaymiz.
    - Sayt ishlamasa, shu haftaning eski keshi ko'rsatiladi (eskirgan_keshmi=True).
    - Bitta universitet ishlamasa, ikkinchisining jadvali baribir ko'rsatiladi (eskirgan=True).
    - Faqat birinchi universitet ulangan va login/parol xato bo'lsa PortalAuthenticationError.
    - timeout_seconds berilsa: sayt shu vaqtda javob bermasa, kutmasdan saqlangan jadval olinadi.
    Qaysi saytlar javob bermagani — failed_sites(telegram_id).
    """

    now = datetime.now(TZ)

    kiu_connected = await database.has_kiu_account(telegram_id)
    account = await database.get_moodle_account(telegram_id)

    if not kiu_connected and not account:
        raise ValueError("Portal hisobi ulanmagan.")

    async def kiu_fallback():
        cached = await _load_kiu_cached(telegram_id)

        if cached and cached["same_week"]:
            return cached["data"], True, True

        raise TimeoutError(f"{UNI1_LABEL} javob bermadi va saqlangan jadval yo'q")

    async def moodle_fallback():
        cached = await database.get_moodle_events(telegram_id)

        if cached:
            days = moodle_portal.build_week(
                moodle_portal.deserialize_events(cached["events"]), now,
                lang=lang, portal_url=account.get("schedule_url"),
            )
            return days, True, True

        raise TimeoutError(f"{UNI2_LABEL} javob bermadi va saqlangan jadval yo'q")

    # Ikkala sayt parallel: 1-sayt (portal) va 2-sayt (Google Calendar) bir vaqtda
    kiu_result, moodle_result = await _run_parallel(
        _with_deadline(
            _kiu_schedule(telegram_id, lang, force_refresh, max_age_minutes),
            timeout_seconds, kiu_fallback,
        ) if kiu_connected else _nothing(),
        _with_deadline(
            _moodle_schedule(telegram_id, account, lang, now, force_refresh, max_age_minutes),
            timeout_seconds, moodle_fallback,
        ) if account else _nothing(),
    )

    failed = set()

    if kiu_connected and (
        isinstance(kiu_result, Exception) or (kiu_result is not None and kiu_result[2])
    ):
        failed.add(UNI1_LABEL)

    if account and (
        isinstance(moodle_result, Exception) or (moodle_result is not None and moodle_result[2])
    ):
        failed.add(UNI2_LABEL)

    _failed_sites[telegram_id] = failed

    kiu_data, kiu_cache, kiu_stale, kiu_error = None, True, False, None

    if isinstance(kiu_result, Exception):
        kiu_error = kiu_result
    elif kiu_result is not None:
        kiu_data, kiu_cache, kiu_stale = kiu_result

        if kiu_stale:
            kiu_data = mark_stale(kiu_data)

    if not account:
        if kiu_error is not None:
            raise kiu_error

        return kiu_data, kiu_cache, kiu_stale

    if isinstance(moodle_result, Exception):
        if not kiu_connected or kiu_error is not None:
            raise (kiu_error or moodle_result)

        # Ikkinchi sayt ishlamadi — birinchisining jadvali ko'rsatiladi
        return kiu_data, kiu_cache, True

    moodle_days, moodle_cache, moodle_stale = moodle_result

    if kiu_error is not None:
        if isinstance(kiu_error, PortalAuthenticationError):
            _auth_failures.add(telegram_id)

        logger.warning(
            "uz.do-kazankiu.ru jadvali olinmadi, faqat do-kazankiu.ru ko'rsatildi. ID: %s",
            telegram_id
        )

        return merge_schedules(None, moodle_days, label_sources=True), moodle_cache, True

    return (
        merge_schedules(kiu_data, moodle_days, label_sources=kiu_connected),
        kiu_cache and moodle_cache,
        kiu_stale or moodle_stale,
    )


async def fetch_schedule_for_week(telegram_id, lang="uz", week=1):
    """
    Boshqa hafta jadvali (masalan yakshanba kuni ertangi dars — keyingi hafta dushanbasi).
    Birinchi universitet uchun keshlanmaydi: faqat kerak bo'lganda olinadi.
    """

    now = datetime.now(TZ)

    credentials = await database.get_student_credentials(telegram_id)
    account = await database.get_moodle_account(telegram_id)

    if not credentials and not account:
        raise ValueError("Hisob ulanmagan.")

    async def kiu_week():
        page_html = await get_portal_schedule(
            username=credentials["username"],
            password=credentials["password"],
            lang=lang,
            week=week
        )
        return parse_schedule(page_html)

    # Ikkala sayt parallel
    kiu_result, moodle_result = await _run_parallel(
        kiu_week() if credentials else _nothing(),
        _moodle_schedule(telegram_id, account, lang, now, week=week) if account else _nothing(),
    )

    kiu_days, kiu_error = None, None

    # «Ertangi darslar» (yakshanba) ogohlantirishi uchun: qaysi sayt javob bermadi
    failed = set()

    if credentials and isinstance(kiu_result, Exception):
        failed.add(UNI1_LABEL)

    if account and (
        isinstance(moodle_result, Exception) or (moodle_result is not None and moodle_result[2])
    ):
        failed.add(UNI2_LABEL)

    _failed_sites[telegram_id] = failed

    if isinstance(kiu_result, Exception):
        if not account:
            raise kiu_result

        kiu_error = kiu_result
        logger.warning("uz.do-kazankiu.ru keyingi hafta jadvali olinmadi: %s", kiu_result)
    else:
        kiu_days = kiu_result

    if not account:
        return kiu_days

    if isinstance(moodle_result, Exception):
        if kiu_days is None:
            raise (kiu_error or moodle_result)

        return kiu_days

    moodle_days, _, _ = moodle_result

    return merge_schedules(kiu_days, moodle_days, label_sources=bool(credentials))
