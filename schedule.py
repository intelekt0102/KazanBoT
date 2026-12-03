import re
from datetime import datetime, timedelta, time as dtime
from html import escape
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup


BASE_URL = "https://uz.do-kazankiu.ru"
TZ = ZoneInfo("Asia/Tashkent")

# Hafta kunlari (0 = dushanba). Nomlarni FAQAT to'liq so'z sifatida solishtiramiz:
# "shanba" so'zi "dushanba", "seshanba" ichida ham bor, shuning uchun "in" ishlatib bo'lmaydi.
DAY_NAMES = {
    0: ("dushanba", "понедельник", "monday"),
    1: ("seshanba", "вторник", "tuesday"),
    2: ("chorshanba", "среда", "wednesday"),
    3: ("payshanba", "четверг", "thursday"),
    4: ("juma", "пятница", "friday"),
    5: ("shanba", "суббота", "saturday"),
    6: ("yakshanba", "воскресенье", "sunday"),
}

_DAY_LOOKUP = {
    name: index for index, names in DAY_NAMES.items() for name in names
}

# Kun nomlari ko'rsatishda (sayt qaysi tilda bergan bo'lishidan qat'i nazar) foydalanuvchi tilida chiqadi
DAY_DISPLAY = {
    "uz": ("Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba"),
    "ru": ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"),
}


def localized_day_name(raw_name, lang="uz"):
    index = day_index(raw_name)

    if index is None:
        return str(raw_name or "")

    return DAY_DISPLAY.get(lang, DAY_DISPLAY["uz"])[index]


LABELS = {
    "uz": {
        "course": "📋 Fan",
        "teacher": "👤 O'qituvchi",
        "live": "🟢 Dars davom etmoqda",
        "past": "✓ Dars o'tib ketgan",
        "upcoming": "⏳ <i>Rejalashtirilgan</i>",
        "unknown": "Noma'lum dars",
        "empty": "📭 Hozircha darslar topilmadi.",
        "hours": "soat",
        "minutes": "daqiqa",
    },
    "ru": {
        "course": "📋 Предмет",
        "teacher": "👤 Преподаватель",
        "live": "🟢 Занятие идёт",
        "past": "✓ Урок прошел",
        "upcoming": "⏳ <i>Запланирован</i>",
        "unknown": "Неизвестное занятие",
        "empty": "📭 На данный момент занятия не найдены.",
        "hours": "ч",
        "minutes": "мин",
    },
}


# ==========================================
# 1. YORDAMCHI FUNKSIYALAR
# ==========================================

def day_index(day_name):
    """'Seshanba bugun' -> 1. Topilmasa None."""

    words = str(day_name or "").strip().lower().split()

    if not words:
        return None

    return _DAY_LOOKUP.get(words[0].strip(".,:;!()"))


def parse_time(text):
    """'18:45' -> datetime.time(18, 45). Topilmasa None."""

    match = re.search(r"(\d{1,2})[:.](\d{2})", str(text or ""))

    if not match:
        return None

    hour, minute = int(match.group(1)), int(match.group(2))

    if hour > 23 or minute > 59:
        return None

    return dtime(hour, minute)


def day_date(day_name, now):
    """Jadvaldagi kunning shu haftadagi sanasi."""

    index = day_index(day_name)

    if index is None:
        return None

    monday = now.date() - timedelta(days=now.weekday())

    return monday + timedelta(days=index)


def lesson_start(lesson, date):
    """Darsning boshlanish vaqti (Toshkent vaqti bilan)."""

    start_time = parse_time(lesson.get("time"))

    if start_time is None or date is None:
        return None

    return datetime.combine(date, start_time, tzinfo=TZ)


def humanize_minutes(total_minutes, lang="uz"):
    labels = LABELS.get(lang, LABELS["uz"])

    total_minutes = max(0, int(total_minutes))
    hours, minutes = divmod(total_minutes, 60)

    parts = []

    if hours:
        parts.append(f"{hours} {labels['hours']}")

    if minutes or not parts:
        parts.append(f"{minutes} {labels['minutes']}")

    return " ".join(parts)


# ==========================================
# 2. HTML DAN DARS JADVALINI AJRATISH
# ==========================================

def parse_schedule(page_html):

    soup = BeautifulSoup(page_html, "html.parser")

    schedule_container = soup.select_one(".weekly-schedule")

    if not schedule_container:
        raise ValueError(
            "HTML ichidan .weekly-schedule elementi topilmadi."
        )

    schedule = []

    for day_element in schedule_container.select(".ws-day"):

        day_name_element = day_element.select_one(".ws-day-name")

        if not day_name_element:
            continue

        # "bugun" belgisini kun nomidan ajratib olamiz
        is_today = "ws-day-today" in day_element.get("class", [])

        badge = day_name_element.select_one(".ws-today-badge")

        if badge:
            is_today = True
            badge.extract()

        day_data = {
            "day": day_name_element.get_text(" ", strip=True),
            "is_today": is_today,
            "lessons": []
        }

        for lesson_element in day_element.select(".ws-lesson"):

            def get_text(selector):
                element = lesson_element.select_one(selector)

                if element:
                    return element.get_text(" ", strip=True)

                return ""

            # Davomatsiz rejim: dars havolasi (Meet) va davomat raqami umuman o'qilmaydi.
            lesson_id = (
                lesson_element.get("data-lesson-id")
                or lesson_element.get("data-id")
                or lesson_element.get("id")
            )

            classes = lesson_element.get("class", [])

            if "ws-lesson-live" in classes:
                status = "live"
            elif "ws-lesson-past" in classes:
                status = "past"
            else:
                status = "upcoming"

            day_data["lessons"].append({
                "time": get_text(".ws-time"),
                "title": get_text(".ws-title"),
                "course": get_text(".ws-course"),
                "teacher": get_text(".ws-teacher"),
                "lesson_id": lesson_id,
                "status": status
            })

        schedule.append(day_data)

    return schedule


# ==========================================
# 3. JADVAL BO'YICHA QIDIRUV FUNKSIYALARI
# ==========================================

def get_today_schedule(schedule, lang="uz", now=None):
    """Bugungi kunni [day] ko'rinishida qaytaradi (yo'q bo'lsa [])."""

    now = now or datetime.now(TZ)

    for day in schedule or []:
        if day_index(day.get("day")) == now.weekday():
            return [day]

    return []


def get_tomorrow_schedule(schedule, now=None):
    """Ertangi kunni [day] ko'rinishida qaytaradi (yo'q bo'lsa [])."""

    now = now or datetime.now(TZ)

    tomorrow = (now + timedelta(days=1)).weekday()

    for day in schedule or []:
        if day_index(day.get("day")) == tomorrow:
            return [day]

    return []


def find_next_lesson(schedule, now=None):
    """Hozirdan keyingi eng yaqin dars: (kun, dars, boshlanish vaqti) yoki None."""

    now = now or datetime.now(TZ)

    best = None

    for day in schedule or []:
        date = day_date(day.get("day"), now)

        for lesson in day.get("lessons", []):
            start = lesson_start(lesson, date)

            if start is None or start < now - timedelta(minutes=1):
                continue

            if best is None or start < best[2]:
                best = (day, lesson, start)

    return best


# Birinchi saytda faqat boshlanish vaqti bor, darslar ustma-ust tushishi mumkin (oldingi dars
# tugamay turib keyingisi boshlanadi). Sayt javob bermaganda har bir dars kamida shuncha davom etadi deb olinadi.
LAST_LESSON_MIN_MINUTES = 80

# Bitta dars eng ko'pi 2 soat 30 daqiqa, ba'zan 2 soat 45 daqiqa davom etadi. Sayt darsni «o'tib ketgan»ga
# kechikib o'tkazadi: boshlanganidan shuncha vaqt o'tgach, sayt hali «davom etmoqda» desa ham, dars tugagan.
MAX_LESSON_MINUTES = 165

_RANGE_RE = re.compile(r"(\d{1,2})[:.](\d{2})\D+(\d{1,2})[:.](\d{2})")


def lesson_bounds(lesson, lesson_date):
    """
    Darsning boshlanishi va tugashi (TZ): (start, end, exact) yoki None.
    exact=True — tugash vaqti yozilgan («17:30–18:50», 2-sayt kalendari).
    exact=False — tugash noma'lum: end = boshlanish + 80 daqiqa (bu MINIMUM, dars uzoqroq ham bo'lishi mumkin).
    Boshqa darslarga qaralmaydi: darslar ustma-ust tushishi mumkin.
    """

    start_time = parse_time(lesson.get("time"))

    if start_time is None:
        return None

    start = datetime.combine(lesson_date, start_time, TZ)

    match = _RANGE_RE.search(str(lesson.get("time") or ""))

    if match:
        end = datetime.combine(
            lesson_date, dtime(int(match.group(3)) % 24, int(match.group(4)) % 60), TZ
        )

        if end > start:
            return start, end, True

    return start, start + timedelta(minutes=LAST_LESSON_MIN_MINUTES), False


def current_lessons(schedule, now=None):
    """
    Ayni vaqtda davom etayotgan darslar: [{"lesson", "start", "end", "estimated", "overtime"}].
    Bir vaqtda bir nechta dars bo'lishi mumkin (darslar ustma-ust tushadi).

    - 2-sayt (Google Calendar): kalendardagi aniq boshlanish-tugash vaqti.
    - 1-sayt, saytdan YANGI olingan: saytning o'z belgisi hal qiladi — ws-lesson-live va
      boshlanish vaqti kelgan bo'lsa «davom etmoqda», lekin boshlanganidan ko'pi bilan 2 soat 45 daqiqa
      (sayt «o'tib ketgan»ni kechikib qo'yadi); sayt hali ochmagan (upcoming) yoki «o'tib ketgan» (past)
      dars ko'rsatilmaydi. overtime=True — dars 80 daqiqadan oshgan, sayt hali «davom etmoqda» deb ko'rsatmoqda.
    - 1-sayt, eski keshdan (sayt javob bermagan, lesson["stale"]): belgi eskirgan bo'lishi mumkin —
      har bir dars boshlanganidan 80 daqiqa ichida «davom etmoqda» deb taxmin qilinadi (estimated=True);
      80 daqiqadan 2 soat 45 daqiqagacha — «ehtimol davom etmoqda» (maybe=True).
    """

    now = now or datetime.now(TZ)

    today = get_today_schedule(schedule, now=now)

    if not today:
        return []

    result = []

    for lesson in today[0].get("lessons", []):
        bounds = lesson_bounds(lesson, now.date())

        if bounds is None:
            continue

        start, end, _ = bounds

        if now < start:
            continue

        stale = bool(lesson.get("stale"))
        overtime = maybe = False

        if lesson.get("source") == "moodle":
            live = now < end

        elif stale:
            live = (
                lesson.get("status") != "past"
                and now < start + timedelta(minutes=MAX_LESSON_MINUTES)
            )
            maybe = live and now >= end

        else:
            live = (
                lesson.get("status") == "live"
                and now < start + timedelta(minutes=MAX_LESSON_MINUTES)
            )
            overtime = live and now >= end

        if live:
            result.append({
                "lesson": lesson,
                "start": start,
                "end": end,
                "estimated": stale,
                "overtime": overtime,
                "maybe": maybe,
            })

    return result


def lessons_due(schedule, now, remind_minutes, late_minutes=5):
    """
    Eslatma yuborish kerak bo'lgan bugungi darslar.
    Dars boshlanishiga remind_minutes daqiqa qolganidan to
    boshlangandan keyin late_minutes daqiqagacha oraliq.
    """

    result = []

    for day in get_today_schedule(schedule, now=now):
        date = now.date()

        for lesson in day.get("lessons", []):
            if lesson.get("status") == "past":
                continue

            start = lesson_start(lesson, date)

            if start is None:
                continue

            diff = (start - now).total_seconds() / 60

            if -late_minutes <= diff <= remind_minutes:
                result.append({
                    "lesson": lesson,
                    "start": start,
                    "diff": diff,
                    "key": f"{date.isoformat()}|{lesson.get('time')}|{lesson.get('title')}"
                })

    result.sort(key=lambda item: item["start"])

    return result


# ==========================================
# 4. TELEGRAM UCHUN FORMATLASH
# ==========================================

def format_lesson(lesson, lang="uz", show_status=False):

    labels = LABELS.get(lang, LABELS["uz"])

    time = escape(str(lesson.get("time") or ""))
    title = escape(str(lesson.get("title") or labels["unknown"]))
    course = escape(str(lesson.get("course") or ""))
    teacher = escape(str(lesson.get("teacher") or ""))

    lines = []

    if time:
        lines.append(f"🕒 <b>{time}</b>")

    lines.append(f"📘 <b>{title}</b>")

    # Ikkala universitet ulangan bo'lsa: dars qaysi universitetniki
    if lesson.get("uni"):
        lines.append(f"🏫 {escape(str(lesson['uni']))}")

    if course:
        lines.append(f"{labels['course']}: {course}")

    if teacher:
        lines.append(f"{labels['teacher']}: {teacher}")

    if show_status:
        status = lesson.get("status", "upcoming")

        if status in ("live", "past", "upcoming"):
            lines.append(labels[status])

    return "\n".join(lines)


def format_schedule(schedule, lang="uz", show_status=False):

    labels = LABELS.get(lang, LABELS["uz"])

    if not schedule:
        return labels["empty"]

    messages = []

    for day in schedule:
        day_name = escape(localized_day_name(day.get("day", ""), lang))

        parts = [f"📅 <b>{day_name}</b>"]

        for lesson in day.get("lessons", []):
            parts.append(format_lesson(lesson, lang, show_status=show_status))

        messages.append("\n\n".join(parts))

    return "\n\n".join(messages)
