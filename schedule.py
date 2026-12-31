import os
import re
from datetime import datetime, timedelta, time as dtime
from html import escape
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup


BASE_URL = os.getenv("PORTAL_BASE_URL", "https://uz.do-kazankiu.ru").rstrip("/")
TZ = ZoneInfo("Asia/Tashkent")

# Hafta kunlari (0 = dushanba). Nomlarni FAQAT to'liq so'z sifatida solishtiramiz:
# "shanba" so'zi "dushanba", "seshanba" ichida ham bor, shuning uchun "in" ishlatib bo'lmaydi.
DAY_NAMES = {
    0: ("dushanba", "душанба", "понедельник", "monday"),
    1: ("seshanba", "сешанба", "вторник", "tuesday"),
    2: ("chorshanba", "чоршанба", "среда", "wednesday"),
    3: ("payshanba", "пайшанба", "четверг", "thursday"),
    4: ("juma", "жума", "пятница", "friday"),
    5: ("shanba", "шанба", "суббота", "saturday"),
    6: ("yakshanba", "якшанба", "воскресенье", "sunday"),
}

_DAY_LOOKUP = {
    name: index for index, names in DAY_NAMES.items() for name in names
}

# Kun nomlari ko'rsatishda (sayt qaysi tilda bergan bo'lishidan qat'i nazar) foydalanuvchi tilida chiqadi
DAY_DISPLAY = {
    "uz": ("Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba"),
    "ru": ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"),
}


def day_with_date(moment, lang="uz"):
    """«Juma: 04.12.2026» — sarlavhalar uchun kun nomi va sana."""
    return f"{DAY_DISPLAY.get(lang, DAY_DISPLAY['uz'])[moment.weekday()]}: {moment:%d.%m.%Y}"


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
        "st_live": "🟢 Jadval bo‘yicha davom etmoqda",
        "st_late": "🟠 Dars tugagan bo‘lishi mumkin",
        "st_unknown": "Vaqti ko‘rsatilmagan",
        "st_live_estimated": "🟢 Davom etmoqda (taxminan)",
        "st_waiting": "⏳ Boshlanishi kutilmoqda",
        "st_open": "🟢 Saytda dars ochilgan",
        "st_planned": "⏳ Rejalashtirilgan",
        "st_past": "✓ Tugagan",
        "unknown": "Noma'lum dars",
        "empty": "📭 Hozircha darslar topilmadi.",
        "day_off": "🌿 Darslar yo‘q — dam olish kuni",
        "no_lessons_day": "📭 Dars yo‘q",
        "hours": "soat",
        "minutes": "daqiqa",
    },
    "ru": {
        "course": "📋 Предмет",
        "teacher": "👤 Преподаватель",
        "live": "🟢 Занятие идёт",
        "past": "✓ Урок прошел",
        "upcoming": "⏳ <i>Запланирован</i>",
        "st_live": "🟢 По расписанию идёт",
        "st_late": "🟠 Возможно, занятие уже закончилось",
        "st_unknown": "Время не указано",
        "st_live_estimated": "🟢 Идёт (примерно)",
        "st_waiting": "⏳ Ожидается начало",
        "st_open": "🟢 Занятие на сайте открыто",
        "st_planned": "⏳ Запланировано",
        "st_past": "✓ Закончилось",
        "unknown": "Неизвестное занятие",
        "empty": "📭 На данный момент занятия не найдены.",
        "day_off": "🌿 Занятий нет — выходной день",
        "no_lessons_day": "📭 Занятий нет",
        "hours": "ч",
        "minutes": "мин",
    },
}


# ---------- Fan nomi va ustoz ismini ajratish ----------

_TEACHER_LABEL_RE = re.compile(
    r"(?im)^\s*(?:преподавател[ьи]|учитель|лектор|устоз|ustoz|o['’ʻ`]?qituvchi|teacher)"
    r"\s*[:：\-–—]\s*(.+?)\s*$"
)
# Hurmat so'zlari, qo'shimchalari bilan: «Sultonbek Ustoz», «Hasanxon hazratlari», «Анвар домла»
_HONORIFIC = r"(?:ustoz|устоз|хазрат|хәзрәт|домла|абый|апа|opa|aka|hazrat|domla)(?:lari|lar|лари|лар)?"
_NAME_WORD = r"[A-ZА-ЯЁЎҚҒҲӘӨҮҖҢҺ][\w'’ʼ\-]*\.?"
_NAME_RE = re.compile(
    rf"^(?:{_NAME_WORD}(?:\s*{_NAME_WORD}){{0,3}})(?:\s+{_HONORIFIC})?$", re.IGNORECASE
)
_INITIALS_RE = re.compile(r"[A-ZА-ЯЁ]\.\s*[A-ZА-ЯЁ]?\.?")

# «Sultonbek Ustoz 2 ta dars ketma ket» — boshida ism + hurmat so'zi, keyin qo'shimcha izoh
_LEAD_NAME_RE = re.compile(
    rf"^((?:{_NAME_WORD}\s+){{1,3}}{_HONORIFIC})\b[\s,.;:–—-]+(.+)$", re.IGNORECASE
)


def looks_like_name(text):
    text = " ".join((text or "").split())

    if not text or len(text) > 60 or any(char.isdigit() for char in text):
        return False

    words = text.split()

    # Hurmat so'zi bilan: «Sultonbek Ustoz», «Мансур Алий домла Тожимуҳаммад ўғли» — bosh harf bilan
    # boshlanadi va 5 so'zdan oshmaydi («praktika ustoz bilan birga» — ism emas)
    if re.search(rf"\b{_HONORIFIC}\b", text, re.IGNORECASE) and len(words) >= 2:
        return words[0][0].isupper() and len(words) <= 5

    # Har bir so'z bosh harf bilan (yoki initsial): «Иванов И.И.», «Хабибуллин Рустам Рашидович»
    capitalized = all(word[0].isupper() for word in words)

    if not capitalized:
        return False

    if _INITIALS_RE.search(text):
        return True

    # Hammasi katta harf bo'lgan qisqartmalar (ОПД, КИУ) ism emas
    if any(len(word) > 1 and word.isupper() for word in words):
        return False

    return 2 <= len(words) <= 4 and bool(_NAME_RE.match(text))


def split_title_teacher(summary, description=""):
    """
    «Исламское вероучение - Хабибуллин Р.Р.» -> («Исламское вероучение», «Хабибуллин Р.Р.»).
    Tavsifda «Преподаватель: ...» qatori bo'lsa, ustoz ismi o'sha yerdan olinadi.
    """

    summary = " ".join((summary or "").split())

    labeled = _TEACHER_LABEL_RE.search(description or "")

    if labeled:
        return summary, labeled.group(1).strip()

    # Oxiridagi qavs ichida: «Фикх (Иванов И.И.)»
    match = re.match(r"^(.*?)\s*\(([^()]+)\)\s*$", summary)

    if match and match.group(1) and looks_like_name(match.group(2)):
        return match.group(1).strip(), match.group(2).strip()

    # Vergul bilan: «Заучивание Корана (хифз), Фозилов Джололуддин Абдурашидович»
    if "," in summary:
        head, _, tail = summary.rpartition(",")

        if head.strip() and looks_like_name(tail):
            return head.strip(), tail.strip()

    parts = [part.strip() for part in re.split(r"\s+[-–—|/]\s+", summary) if part.strip()]

    # Tartib doim «Fan - Ustoz»: ism faqat OXIRGI qismdan olinadi. (Avval birinchi qism ham tekshirilardi —
    # «Amaliy Mabdaul Qiroat - Sultonbek Ustoz 2 ta dars ketma ket» da fan nomi ustoz deb olinardi.)
    if len(parts) >= 2:
        title = " - ".join(parts[:-1])

        if looks_like_name(parts[-1]):
            return title, parts[-1]

        # «Sultonbek Ustoz 2 ta dars ketma ket»: ustoz — ism + hurmat so'zi, qolgani fan nomiga qavsda
        lead = _LEAD_NAME_RE.match(parts[-1])

        if lead and lead.group(1)[0].isupper() and looks_like_name(lead.group(1)):
            extra = lead.group(2).strip()
            return f"{title} ({extra})", lead.group(1).strip()

    return summary, ""


# ==========================================
# 1. YORDAMCHI FUNKSIYALAR
# ==========================================

def day_index(day_name):
    """'Seshanba bugun' -> 1. Topilmasa None."""

    # Sana yoki bugun belgisi kun nomidan oldin ham kelishi mumkin.
    words = re.findall(r"[^\W\d_]+", str(day_name or "").lower())
    found = {_DAY_LOOKUP[word] for word in words if word in _DAY_LOOKUP}
    return next(iter(found)) if len(found) == 1 else None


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
    day_elements = schedule_container.select(".ws-day")

    if not day_elements and not schedule_container.select_one(".ws-empty"):
        # Sayt «Bu haftaga rejalashtirilgan onlayn dars yo'q» (.ws-empty) demagan, kunlar ham yo'q —
        # sahifa tuzilishi o'zgargan bo'lishi mumkin: admin loglarda ko'rsin
        raise ValueError(
            "1-sayt jadvalida kunlar (.ws-day) ham, «dars yo'q» belgisi (.ws-empty) ham topilmadi — "
            "sahifa tuzilishi o'zgargan bo'lishi mumkin"
        )

    unread = False   # darsi bor-u, darslari topilmagan kun

    seen = set()
    for position, day_element in enumerate(day_elements):

        day_name_element = day_element.select_one(".ws-day-name")

        if not day_name_element or not day_name_element.get_text(strip=True):
            raise ValueError("Jadvalda kun nomi topilmadi.")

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

        index = day_index(day_data["day"])
        if index is None:
            if len(day_elements) != 7:
                raise ValueError("Kun nomi tanilmadi")
            index = position
            day_data["day"] = DAY_DISPLAY["uz"][position]
        if index in seen:
            raise ValueError("Kun takrorlangan")
        seen.add(index)

        # Sayt bu kunni «Dam olish kuni» (ws-day-holiday) deb belgilagan: jadvalda dars turgan
        # bo'lsa ham o'tkazilmaydi (saytning o'z izohi) — darslar olinmaydi, kun belgilanadi.
        if "ws-day-holiday" in day_element.get("class", []) or day_element.select_one(".ws-holiday"):
            name_element = day_element.select_one(".ws-holiday-name")
            note_element = day_element.select_one(".ws-holiday-note")
            day_data["holiday"] = {
                "name": name_element.get_text(" ", strip=True) if name_element else "Dam olish kuni",
                "note": note_element.get_text(" ", strip=True) if note_element else "",
            }
            schedule.append(day_data)
            continue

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

            # Vaqt belgisi (.ws-time) o'zgarsa ham dars vaqti matndan topiladi
            time_text = get_text(".ws-time")

            if not time_text:
                clock = re.search(r"\b\d{1,2}:\d{2}\b", lesson_element.get_text(" ", strip=True))
                time_text = clock.group(0) if clock else ""

            day_data["lessons"].append({
                "time": time_text,
                "title": get_text(".ws-title") or get_text(".ws-course"),
                "course": get_text(".ws-course"),
                "teacher": get_text(".ws-teacher"),
                "lesson_id": lesson_id,
                "status": status
            })

        if not day_data["lessons"] and "ws-day-empty" not in day_element.get("class", []) and re.search(
            r"\b\d{1,2}:\d{2}\b", day_element.get_text(" ", strip=True)
        ):
            unread = True

        empty_note = day_element.select_one(".ws-no-lesson")
        if not day_data["lessons"] and empty_note:
            day_data["empty_note"] = empty_note.get_text(" ", strip=True)

        schedule.append(day_data)

    if day_elements and not schedule_container.select_one(".ws-day-empty, .ws-empty") and not any(
        day["lessons"] or day.get("holiday") for day in schedule
    ):
        raise ValueError("Bo‘sh hafta saytda tasdiqlanmagan")
    _check_structure(schedule, unread)

    return schedule


def shows_last_week(schedule, now):
    """
    Dushanba kechasi sayt hali yakshanbada bo'lishi mumkin (serveri Moskva vaqtida, 2 soat orqada): «joriy hafta»
    sahifasi o'tgan haftaniki. Saytning o'z «bugun» belgisidan bilinadi, vaqt mintaqasi taxmin qilinmaydi.
    """

    return now.weekday() == 0 and any(day.get("is_today") and day_index(day.get("day")) == 6 for day in schedule)


def _check_structure(schedule, unread):
    """
    Sayt belgilarini o'zgartirsa, xato ko'tariladi va saqlangan jadval qoladi: aks holda hamma darslar
    «olib tashlandi» deb xabar qilinib, eslatmalar to'xtab qolardi.
    """

    lessons = [lesson for day in schedule for lesson in day["lessons"]]

    if unread or (lessons and not any(parse_time(item["time"]) for item in lessons)) or any(
        not item["title"] or (item["time"] and not parse_time(item["time"])) for item in lessons
    ):
        raise ValueError("1-sayt jadvalida darslar o'qilmadi — sahifa tuzilishi o'zgargan bo'lishi mumkin")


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

            if start is None or start <= now or lesson.get("status") == "past":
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

# 1-sayt darsni jadvaldagi vaqtdan OLDIN ochishi mumkin (masalan 17:30 darsi 17:10 da). Sayt kunning
# darslarini oldindan ham «ochiq» ko'rsatishi mumkin, shuning uchun «ochiq» belgisi faqat boshlanishdan
# shuncha daqiqa oldingacha «dars boshlandi» deb hisoblanadi.
EARLY_OPEN_MINUTES = 30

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


def lesson_state(lesson, now=None):
    """
    Bugungi darsning holati (bot hamma joyda shu bitta qoidadan foydalanadi):
    {"state": "live" | "upcoming" | "waiting" | "past", "start", "end",
     "estimated", "overtime", "maybe"} yoki None (vaqti noma'lum).

    - 2-sayt (Google Calendar): kalendardagi aniq boshlanish-tugash vaqti.
    - 1-sayt, saytdan yangi: saytning belgisi (ws-lesson-live / past) + vaqt; dars eng ko'pi 2 soat 45 daqiqa.
      Vaqti kelgan, lekin sayt hali ochmagan dars — "waiting". Sayt darsni vaqtidan OLDIN ochgan
      bo'lsa (ws-lesson-live, boshlanishga EARLY_OPEN_MINUTES yoki kamroq qolganda) — "open"
      («🟢 Saytda dars ochilgan»): dars hali boshlanmagan, jadvaldagi vaqtda — "live" (2026-12-25).
    - 1-sayt, eski keshdan (lesson["stale"]): vaqt bo'yicha; 80 daqiqa ichida "live" (estimated),
      80 daqiqadan 2:45 gacha ham "live" (maybe — faqat ichki belgi, ko'rinishda «taxminan»), keyin "past".
    Darslar ustma-ust tushishi mumkin: boshqa darslarga qaralmaydi.
    """

    now = now or datetime.now(TZ)

    bounds = lesson_bounds(lesson, now.date())

    if bounds is None:
        return None

    start, end, _ = bounds
    hard_end = start + timedelta(minutes=MAX_LESSON_MINUTES)

    info = {"start": start, "end": end, "estimated": False, "overtime": False, "maybe": False}

    if lesson.get("source") == "moodle":
        state = "upcoming" if now < start else "live" if now < end else "past"

    elif lesson.get("status") == "past" or now >= hard_end:
        state = "past"

    elif now < start:
        # Sayt darsni jadvaldagi vaqtdan OLDIN ochishi mumkin (masalan 17:30 darsi 17:10 da), lekin dars
        # jadvaldagi vaqtda boshlanadi (bot xabarlari ham shunday): bu «🟢 Saytda dars ochilgan» (2026-12-25).
        # Faqat saytdan YANGI ma'lumot: eski keshdagi «ochiq» belgisi qachon qo'yilgani noma'lum
        if (
            lesson.get("status") == "live"
            and not lesson.get("stale")
            and now >= start - timedelta(minutes=EARLY_OPEN_MINUTES)
        ):
            state = "open"
        else:
            state = "upcoming"

    elif lesson.get("stale"):
        state = "live"
        info["estimated"] = True
        info["maybe"] = now >= end

    elif lesson.get("status") == "live":
        state = "live"
        info["overtime"] = now >= end

    else:
        state = "waiting"

    # The portal leaves its join button visible after a class ends. This
    # affects the wording only, never the scheduler or the 165-minute cutoff.
    if state == "live" and lesson.get("source") != "moodle":
        double = re.search(r"\b(?:2|ikki)\s*ta\s+dars\s+ketma[ -]*ket|\b2\s+занятия\s+подряд", str(lesson.get("title") or ""), re.I)
        info["uncertain"] = now >= start + timedelta(minutes=150 if double else 75)
    info["state"] = state

    return info


def current_lessons(schedule, now=None):
    """
    Ayni vaqtda davom etayotgan darslar: [{"lesson", "start", "end", "estimated", "overtime", "maybe"}].
    Bir vaqtda bir nechta dars bo'lishi mumkin (darslar ustma-ust tushadi). Qoida — lesson_state().
    """

    now = now or datetime.now(TZ)

    today = get_today_schedule(schedule, now=now)

    if not today:
        return []

    result = []

    for lesson in today[0].get("lessons", []):
        info = lesson_state(lesson, now)

        if info and info["state"] == "live":
            result.append({
                "lesson": lesson,
                **{key: value for key, value in info.items() if key != "state"},
            })

    return result


def notification_key(lesson, date):
    """Vaqti bir xil bo‘lgan turli darslarni ajratish. ID bo‘lmasa nomga tayanamiz."""
    source = lesson.get("source") or "kiu"
    identity = lesson.get("lesson_id") or course_title(lesson.get("title"), lesson.get("course"))
    return f"{date.isoformat()}|{source}|{lesson.get('time')}|{identity}"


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
                    "key": notification_key(lesson, date)
                })

    result.sort(key=lambda item: item["start"])

    return result


# ==========================================
# 4. TELEGRAM UCHUN FORMATLASH
# ==========================================

def _status_text(info, labels):
    if not info:
        return labels["st_unknown"]
    state = info["state"]
    if state == "live":
        if info.get("uncertain"):
            return labels["st_late"]
        return labels["st_live_estimated"] if info["estimated"] else labels["st_live"]

    if state == "waiting":
        return labels["st_waiting"]

    if state == "open":
        return labels["st_open"]

    if state == "past":
        return labels["st_past"]

    return labels["st_planned"]


TEACHER_RULE = 2   # ustoz ismini tanlash qoidasi o'zgarsa oshiriladi: eski yozuvlar «ustoz almashdi» bo'lib chiqmasin

_LATIN = {
    **dict(zip("абвгдезийклмнопрстуф", "abvgdeziyklmnoprstuf")),
    "ё": "yo", "ж": "j", "х": "h", "x": "h", "ў": "o", "қ": "q", "ғ": "g", "ҳ": "h", "ц": "s", "ч": "ch", "ш": "sh",
    "щ": "sh", "ъ": "", "ь": "", "ы": "i", "э": "e", "ю": "yu", "я": "ya", "ә": "a", "ө": "o", "ү": "u", "җ": "j",
    "ң": "n", "һ": "h", "'": "",
}


def same_person(first, second):
    """Ikki yozuv bitta ustozmi: «Sulton Ustoz» — «Sultonbek Ustoz», «Anvar Ahmad hazratlari» — «Анвар Ахмад»."""

    def words(text):
        text = re.sub(rf"\b{_HONORIFIC}\b|\bhazratlari\b|\bхазратлари\b", " ", _plain(text))
        latin = "".join(_LATIN.get(char, char) for char in text)
        return [word for word in re.findall(r"[^\W\d_]+", latin) if len(word) > 2]

    ones, others = words(first), words(second)

    if not ones or not others:   # «Ustoz A»: solishtirib bo'lmaydi, boshqa odam deyilmaydi
        return True

    return any(a.startswith(b[:5]) or b.startswith(a[:5]) for a in ones for b in others)


def course_title(title, course):
    """Bir xil «Amaliy mashg‘ulot» sarlavhali turli fanlarni ajratadi."""
    course = (course or "").strip()
    title = (title or "").strip()
    if not title:
        return course
    if not course or _plain(course) in _plain(title):
        return title
    return f"{course} — {title}"


def lesson_title_and_teacher(lesson):
    """
    Fan nomi va ustoz. 1-saytda ustoz ko'pincha fan nomining oxirida turadi
    («Tajvid amaliy - Sultonbek Ustoz»): u ajratib olinadi. Sarlavha hamma guruhga bir xil yoziladi, «O'qituvchi»
    maydoni esa talabaning O'Z ustozi (2026-12-31, ikki talaba hisobida ko'rildi: sarlavhada ikkalasida ham bir ism,
    maydonda va amaliy darslar jurnalida har birining o'z ustozi). Shuning uchun ular boshqa-boshqa odam bo'lsa,
    maydondagisi olinadi; bir odam bo'lsa — sarlavhadagi tanish yozilishi qoladi.
    """

    title = str(lesson.get("title") or "").strip()
    teacher = str(lesson.get("teacher") or "").strip()

    if lesson.get("source") != "moodle" and title:
        short, from_title = split_title_teacher(title)

        if from_title:
            return short, from_title if not teacher or same_person(from_title, teacher) else teacher

    return title, teacher


def format_lesson(lesson, lang="uz", show_status=False, now=None):
    """A complete Telegram HTML block. Never split inside a lesson."""
    labels = LABELS.get(lang, LABELS["uz"])
    title, teacher = lesson_title_and_teacher(lesson)
    when = str(lesson.get("time") or "").strip()
    title = course_title(title, lesson.get("course"))
    name = escape((title or labels["unknown"])[:360], quote=False)
    first = f"{escape(when[:36])} · {name}" if when else name
    lines = [f"<b>{first}</b>"]
    details = []
    if teacher:
        details.append(escape(teacher[:150], quote=False))
    if lesson.get("uni"):
        details.append(escape(str(lesson["uni"])[:80]))
    if details:
        lines.append("<i>" + " · ".join(details) + "</i>")
    if show_status:
        lines.append(_status_text(lesson_state(lesson, now), labels))
    return "<blockquote>" + "\n".join(lines) + "</blockquote>"


def message_pages(blocks, limit=3500):
    """Keep complete HTML blocks together, allowing for Telegram's size limit."""
    pages = []
    current = ""
    for block in blocks:
        if not block:
            continue
        candidate = current + "\n\n" + block if current else block
        if current and len(candidate) > limit:
            pages.append(current)
            current = block
        else:
            current = candidate
    if current:
        pages.append(current)
    return pages


def overlap_note(lessons, lang="uz"):
    """Only show confirmed schedule conflicts, never infer a missing end time."""
    spans = []
    for lesson in lessons:
        bounds = lesson_bounds(lesson, datetime(2000, 1, 1).date())
        if bounds:
            spans.append(bounds)
    conflicts = []
    end = None
    previous = None
    for start, stop, exact in sorted(spans):
        if start == previous or (end and start < end):
            stamp = start.strftime("%H:%M")
            if stamp not in conflicts:
                conflicts.append(stamp)
        if exact and (end is None or stop > end):
            end = stop
        previous = start
    if not conflicts:
        return ""
    text = "Время занятий пересекается" if lang == "ru" else "Darslar ustma-ust tushadi"
    return f"⚠️ {text} · {', '.join(conflicts)}"


DEFAULT_HOLIDAY_NAME = "Dam olish kuni"
DEFAULT_HOLIDAY_NOTE = "Onlayn darslar bo'lmaydi"


def _plain(text):
    """Solishtirish uchun: kichik harf, apostrof turlari bir xil, ortiqcha bo'shliqsiz."""

    text = str(text or "").lower()

    for mark in ("‘", "’", "ʻ", "ʼ", "`", "´"):
        text = text.replace(mark, "'")

    return " ".join(text.split()).rstrip(".")

# Saytdagi kun belgilari (o'zbekcha) — ruscha tarjimasi; noma'lumi o'zgarishsiz ko'rsatiladi
HOLIDAY_NAMES_RU = {
    "dam olish kuni": "Выходной день",
    "oraliq imtihoni": "Промежуточный экзамен",
    "yakuniy imtihon": "Итоговый экзамен",
    "imtihon": "Экзамен",
    "bayram": "Праздник",
    "qishki dam olish": "Зимние каникулы",
    "yozgi dam olish": "Летние каникулы",
    "ta'til": "Каникулы",
    "qishki ta'til": "Зимние каникулы",
    "yozgi ta'til": "Летние каникулы",
}


def holiday_text(day, lang="uz", when=None, other_lessons=False):
    """
    Sayt belgilagan dam olish kuni (1-sayt, ws-day-holiday) matni; belgilanmagan bo'lsa — "".
    when: None (haftalik), "today" yoki "tomorrow". other_lessons — shu kuni 2-sayt darslari ham bor.
    """

    holiday = (day or {}).get("holiday")

    if not holiday:
        return ""

    name = str(holiday.get("name") or DEFAULT_HOLIDAY_NAME).strip().rstrip(".")

    note = str(holiday.get("note") or DEFAULT_HOLIDAY_NOTE).strip().rstrip(".")
    standard_note = _plain(note) == _plain(DEFAULT_HOLIDAY_NOTE)

    if lang == "ru":
        title = HOLIDAY_NAMES_RU.get(_plain(name), name)
        prefix = {"today": "Сегодня — ", "tomorrow": "Завтра — "}.get(when, "")
        rest = (
            "На uz.do-kazankiu.ru онлайн-занятий не будет."
            if other_lessons
            else "Онлайн-занятий не будет."
        )

        if not standard_note:
            # Sayt boshqacha izoh yozgan — o'zi (o'zbekcha) ham ko'rsatiladi, ma'nosi yo'qolmasin
            rest += f" ({escape(note, quote=False)})"

        return f"⭐ {escape(prefix, quote=False)}{escape(title if not prefix else title[0].lower() + title[1:], quote=False)}. {rest}"

    prefix = {"today": "Bugun — ", "tomorrow": "Ertaga — "}.get(when, "")
    title = name if not prefix else name[0].lower() + name[1:]

    if other_lessons:
        note = "uz.do-kazankiu.ru da " + note[0].lower() + note[1:]

    return f"⭐ {escape(prefix, quote=False)}{escape(title, quote=False)}. {escape(note, quote=False)}."


MARKS_SITE = "do-kazankiu.ru"


def marks_text(day, lang="uz", when=None):
    """
    2-sayt kalendaridagi kun bo'yi yozuvlar (bayram, kanikul, imtihon) — har biri alohida qatorda:
    «📌 Новый Год (do-kazankiu.ru)», «📌 Bugun: Новый Год (do-kazankiu.ru)». Yo'q bo'lsa — "".
    """

    prefix = {
        "uz": {"today": "Bugun: ", "tomorrow": "Ertaga: "},
        "ru": {"today": "Сегодня: ", "tomorrow": "Завтра: "},
    }.get(lang, {}).get(when, "")

    lines = []

    for mark in (day or {}).get("marks") or []:
        name = str(mark.get("name") or "").strip()

        if name:
            lines.append(f"📌 {escape(prefix, quote=False)}{escape(name, quote=False)} ({MARKS_SITE})")

    return "\n".join(lines)


def day_notice(day, lang="uz", when=None):
    """Kun haqida izohlar: 1-sayt belgisi (⭐) va 2-sayt kun bo'yi yozuvlari (📌)."""

    other = bool((day or {}).get("lessons"))
    parts = [holiday_text(day, lang, when, other_lessons=other), marks_text(day, lang, when)]

    return "\n".join(part for part in parts if part)


def schedule_blocks(schedule, lang="uz", show_status=False, now=None, show_day=True):

    labels = LABELS.get(lang, LABELS["uz"])

    if not schedule:
        return [labels["empty"]]

    messages = []

    for day in schedule:
        day_name = escape(localized_day_name(day.get("day", ""), lang))

        # Bugungi/ertangi jadvalda kun nomi sarlavhada turadi — takrorlanmaydi
        parts = [f"📅 <b>{day_name}</b>"] if show_day else []
        holiday = day_notice(day, lang)

        if holiday and show_day:
            parts[0] += "\n" + holiday
        elif holiday:
            parts.append(holiday)

        note = overlap_note(day.get("lessons", []), lang)
        if note:
            parts.append(note)
        for lesson in day.get("lessons", []):
            parts.append(format_lesson(lesson, lang, show_status=show_status, now=now))

        if show_day and not day.get("lessons") and not holiday:
            # Haftalik jadvalda darssiz kun bo'sh sarlavha bo'lib qolmasin
            parts[0] += "\n" + (
                labels["day_off"] if day_index(day.get("day")) == 6 else labels["no_lessons_day"]
            )

        messages.extend(parts)

    return messages


def format_schedule(schedule, lang="uz", show_status=False, now=None, show_day=True):
    return "\n\n".join(schedule_blocks(schedule, lang, show_status, now, show_day))

