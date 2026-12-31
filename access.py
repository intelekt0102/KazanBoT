"""
Foydalanish muddati: admin har bir foydalanuvchini ma'lum muddatga tasdiqlaydi
(1 hafta, 1 oy, 3 oy, 6 oy, 1 yil yoki umrbod). Muddat tugagach foydalanuvchi holati «expired» bo'ladi
va bot undan foydalanib bo'lmaydi (admin muddatni uzaytirmaguncha).

Bazada: users.access_until (NULL — umrbod), users.access_period («1w», «1m», «3m», «6m», «1y», «life»).
Avval tasdiqlangan foydalanuvchilarda access_until NULL — ular umrbod qoladi.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta

TZ = ZoneInfo("Asia/Tashkent")

# Tartib — admin tugmalaridagi tartib
PERIODS = ("1w", "1m", "3m", "6m", "1y", "life")

# Ulanib bo'lgan talabaga admin bergan bir hafta: «1w» (bepul sinov haftasi) bilan adashmasligi uchun alohida kod.
# U obuna hisoblanadi — shu login ulangan boshqa Telegram'larda va ilovada ham ishlaydi
WEEK = "week"

_DELTAS = {
    "1w": timedelta(days=7),
    "1m": relativedelta(months=1),
    "3m": relativedelta(months=3),
    "6m": relativedelta(months=6),
    "1y": relativedelta(years=1),
}

PERIOD_LABELS = {
    "uz": {"1w": "1 hafta", "week": "1 hafta", "1m": "1 oy", "3m": "3 oy", "6m": "6 oy", "1y": "1 yil", "life": "umrbod"},
    "ru": {"1w": "1 неделя", "week": "1 неделя", "1m": "1 месяц", "3m": "3 месяца", "6m": "6 месяцев", "1y": "1 год", "life": "бессрочно"},
}

# Muddat tugashidan qancha oldin ogohlantiriladi
WARN_BEFORE = timedelta(days=1)


def is_period(value):
    return value in PERIODS


def period_label(period, lang="uz"):
    labels = PERIOD_LABELS.get(lang, PERIOD_LABELS["uz"])
    return labels.get(period or "", "")


def compute_until(period, now=None, current_until=None):
    """
    Yangi tugash vaqti (None — umrbod).
    Muddati hali tugamagan foydalanuvchiga uzaytirilsa — joriy tugash vaqtidan boshlab qo'shiladi,
    aks holda hozirdan boshlab.
    """

    if period == "life":
        return None

    if period not in _DELTAS:
        raise ValueError(f"Noma'lum muddat: {period}")

    now = now or datetime.now(TZ)
    base = now

    if current_until is not None and current_until > now:
        base = current_until

    return base + _DELTAS[period]


def is_expired(user, now=None):
    """Tasdiqlangan, lekin muddati o'tib ketgan (fon tekshiruvi hali «expired» qilmagan bo'lsa ham)."""

    if not user:
        return False

    until = _get(user, "access_until")

    if until is None:
        return False

    return until <= (now or datetime.now(TZ))


def format_until(until, lang="uz"):
    """«04.01.2027 01:25» (Toshkent vaqti)."""

    return f"{until.astimezone(TZ):%d.%m.%Y %H:%M}"


def describe(period, until, lang="uz"):
    """Foydalanuvchiga ko'rinadigan muddat: «1 oy — 04.01.2027 01:25 gacha» yoki «umrbod»."""

    if until is None:
        return period_label("life", lang)

    label = period_label(period, lang)
    date = format_until(until, lang)

    if lang == "ru":
        return f"{label} — до {date}" if label else f"до {date}"

    return f"{label} — {date} gacha" if label else f"{date} gacha"


def _get(row, key):
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return getattr(row, key, None)
