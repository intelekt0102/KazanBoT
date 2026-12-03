import json
import asyncio
import logging
from datetime import datetime, timezone

import database
from portal import get_portal_schedule, PortalAuthenticationError
from schedule import parse_schedule, TZ

logger = logging.getLogger(__name__)

# Bir foydalanuvchi uchun bir vaqtda faqat bitta yangilash (tugma + eslatma to'qnashmasin)
_locks = {}


def _lock_for(telegram_id):
    lock = _locks.get(telegram_id)

    if lock is None:
        lock = _locks[telegram_id] = asyncio.Lock()

    return lock


def _same_week(dt, now=None):
    now = now or datetime.now(TZ)

    return dt.astimezone(TZ).isocalendar()[:2] == now.isocalendar()[:2]


async def load_cached_schedule(telegram_id):
    """
    Bazadagi jadval: {"data", "age_minutes", "same_week"} yoki None.
    same_week=False bo'lsa jadval o'tgan haftaniki — undan foydalanib bo'lmaydi.
    """

    record = await database.get_student_schedule(telegram_id)

    if not record:
        return None

    data = record["schedule_data"]

    if isinstance(data, str):
        data = json.loads(data)

    fetched_at = record["fetched_at"]

    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)

    age = datetime.now(timezone.utc) - fetched_at

    return {
        "data": data,
        "age_minutes": age.total_seconds() / 60,
        "same_week": _same_week(fetched_at),
        # Qaysi tilda olingan (eski yozuvlarda NULL -> noma'lum -> qayta olinadi)
        "lang": record["lang"],
    }


async def get_student_schedule_data(
    telegram_id,
    lang="uz",
    force_refresh=False,
    max_age_minutes=120
):
    """
    Qaytaradi: (jadval, keshdanmi, eskirgan_keshmi)
    - Kesh yangi va shu haftaniki bo'lsa, portalga bormaymiz.
    - Portal ishlamasa, shu haftaning eski keshi ko'rsatiladi (eskirgan_keshmi=True).
    - Login/parol xato bo'lsa PortalAuthenticationError ko'tariladi.
    """

    async with _lock_for(telegram_id):

        cached = await load_cached_schedule(telegram_id)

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

            page_html = await get_portal_schedule(
                username=credentials["username"],
                password=credentials["password"],
                lang=lang
            )

            schedule = parse_schedule(page_html)

            await database.save_student_schedule(telegram_id, schedule, lang)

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


async def fetch_schedule_for_week(telegram_id, lang="uz", week=1):
    """
    Boshqa hafta jadvali (masalan yakshanba kuni ertangi dars — keyingi hafta dushanbasi).
    Keshlanmaydi: faqat kerak bo'lganda olinadi.
    """

    credentials = await database.get_student_credentials(telegram_id)

    if not credentials:
        raise ValueError("Hisob ulanmagan.")

    page_html = await get_portal_schedule(
        username=credentials["username"],
        password=credentials["password"],
        lang=lang,
        week=week
    )

    return parse_schedule(page_html)
