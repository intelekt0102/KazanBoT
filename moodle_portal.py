"""
Ikkinchi universitet: https://do-kazankiu.ru (Moodle + Google Calendar).

Birinchi saytdan (uz.do-kazankiu.ru) butunlay farq qiladi:
1. Kirish: /login/index.php. Formada yashirin «logintoken» bor, shuning uchun avval
   sahifa ochiladi, token olinadi, keyin login-parol yuboriladi (CAPTCHA yo'q).
2. Guruh: /my/ sahifasidagi «Группа 3260» kabi kurs (course/view.php?id=...).
3. Jadval: guruh kursidagi «Расписание онлайн занятий...» sahifasi ichida
   Google Calendar <iframe> bor. Uning «src=» parametrlari — kalendar ID'lari (base64).
4. Darslar: ochiq Google Calendar'ning .ics lentasidan olinadi
   (https://calendar.google.com/calendar/ical/<ID>/public/basic.ics).
   Lentani o'qish uchun login kerak emas, shuning uchun saytga faqat kalendar ID'sini
   topish uchun kiriladi (ulanishda va kuniga bir marta).

Brauzer (Playwright) kerak emas: hammasi oddiy HTTP so'rovlar bilan.
"""

import os
import re
import json
import base64
import asyncio
import hashlib
import http.client
import logging
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, date, time as dtime, timedelta, timezone
from http.cookiejar import CookieJar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bs4 import BeautifulSoup
from dateutil.rrule import rrulestr

from schedule import TZ, DAY_DISPLAY, split_title_teacher, looks_like_name as _looks_like_name

logger = logging.getLogger(__name__)

BASE_URL = os.getenv("MOODLE_BASE_URL", "https://do-kazankiu.ru").rstrip("/")
TIMEOUT = 20
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

# Kalendar vaqti ko'rsatilmagan bo'lsa (Moodle sayti Moskva vaqtida ishlaydi)
DEFAULT_CALENDAR_TZ = "Europe/Moscow"

# «Группа 3260», «Группа №3260-А», «Гр. 3260», «3260 группа», «3260-guruh»
_GROUP_WORD = r"(?:Групп[аы]|Гр\.|Guruhi?|Group)"
_GROUP_NUMBER = r"\d+(?:\s*[-/]\s*[0-9A-Za-zА-Яа-яЁё]{1,3}\b)?"
GROUP_RE = re.compile(rf"(?<!\w)({_GROUP_WORD})\s*[№#]?\s*({_GROUP_NUMBER})", re.IGNORECASE)
GROUP_AFTER_RE = re.compile(rf"(?<!\w)(\d+)\s*[-–]?\s*({_GROUP_WORD})(?!\w)", re.IGNORECASE)
# Guruh kursining nomi tanilmasa, talabaning shuncha kursidan jadval kalendari qidiriladi
MAX_FALLBACK_COURSES = 12
SCHEDULE_LINK_RE = re.compile(r"Расписани|jadval|schedule", re.IGNORECASE)
CALENDAR_URL_RE = re.compile(
    r"https?://(?:www\.)?calendar\.google\.com/calendar/[^\s\"'<>]*", re.IGNORECASE
)


# ==========================================
# 1. XATOLIKLAR
# ==========================================

class MoodleError(Exception):
    """Sayt bilan ishlashda umumiy xato (tarmoq, tuzilish o'zgargan va h.k.)."""


class MoodleAuthenticationError(MoodleError):
    """Sayt login yoki parolni qabul qilmadi."""


class MoodleGroupNotFound(MoodleError):
    """Hisobda «Группа ...» kursi topilmadi."""


class MoodleCalendarNotFound(MoodleError):
    """Guruh sahifasida Google Calendar topilmadi yoki u yopiq."""


# ==========================================
# 2. HTTP YORDAMCHILARI
# ==========================================

def _new_opener():
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(CookieJar())
    )
    opener.addheaders = [
        ("User-Agent", USER_AGENT),
        ("Accept-Language", "ru,uz;q=0.8,en;q=0.5"),
    ]
    return opener


def _open(opener, url, data=None, headers=None):
    request = urllib.request.Request(url, data=data, headers=headers or {})

    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            return response.read().decode(charset, errors="replace")

    except urllib.error.HTTPError:
        raise

    # HTTPException — javob yarmida uzilgan (IncompleteRead): yarim kalendar o'qilmaydi
    except (urllib.error.URLError, OSError, TimeoutError, http.client.HTTPException) as error:
        raise MoodleError(f"Tarmoq xatosi ({url}): {error}") from error


def _soup(html):
    return BeautifulSoup(html or "", "html.parser")


# ==========================================
# 3. KIRISH (LOGIN)
# ==========================================

def login_url():
    return f"{BASE_URL}/login/index.php"


def is_logged_in(html):
    """Kirilgan sahifada «Выход» havolasi (logout.php?sesskey=...) bo'ladi."""

    if "login/logout.php?sesskey=" in (html or ""):
        return True

    body = _soup(html).body

    if body is None:
        return False

    classes = body.get("class") or []

    return "notloggedin" not in classes and "path-login" not in classes and bool(classes)


def parse_login_form(html):
    """Login formasidagi barcha yashirin maydonlar (logintoken, anchor ...)."""

    soup = _soup(html)
    form = soup.select_one("form#login") or soup.select_one("form.login-form")

    if form is None:
        # Sayt dizayni (mavzusi) almashsa ham parol maydoni bor forma — kirish formasi
        form = next((item for item in soup.select("form") if item.select_one("input[type=password]")), None)

    if form is None:
        raise MoodleError("Login formasi topilmadi.")

    fields = {}

    for field in form.select("input[type=hidden][name]"):
        fields[field["name"]] = field.get("value", "")

    action = urllib.parse.urljoin(login_url(), form.get("action") or login_url())

    if urllib.parse.urlsplit(action)[:2] != urllib.parse.urlsplit(BASE_URL)[:2]:
        raise MoodleError("Kirish formasi boshqa saytga yo‘naltirildi")
    return action, fields


def has_login_error(html):
    soup = _soup(html)

    return bool(
        soup.select_one("#loginerrormessage")
        or soup.select_one(".loginerrors")
        or (soup.select_one("form#login") and soup.select_one(".alert-danger"))
    )


def login(opener, username, password):
    """Saytga kiradi. Kirgandan keyingi sahifa HTML'ini qaytaradi (odatda /my/)."""

    login_html = _open(opener, login_url())

    if is_logged_in(login_html):
        return login_html

    action, fields = parse_login_form(login_html)

    fields["username"] = username
    fields["password"] = password

    try:
        html = _open(
            opener,
            action,
            data=urllib.parse.urlencode(fields).encode("utf-8"),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Referer": login_url(),
                "Origin": BASE_URL,
            },
        )
    except urllib.error.HTTPError as error:
        raise MoodleError(f"Login so'rovi xatosi: HTTP {error.code}") from error

    if is_logged_in(html):
        return html

    if has_login_error(html) or _soup(html).select_one("form#login"):
        raise MoodleAuthenticationError("Sayt login yoki parolni qabul qilmadi.")

    raise MoodleError("Kirishdan keyin kutilmagan sahifa ochildi.")


def parse_full_name(html):
    """«Вы зашли под именем <a>Мирзабек Аллаёр угли Якубов</a>»."""

    soup = _soup(html)

    for selector in (
        ".logininfo a[href*='user/profile.php']",
        ".usermenu .usertext",
        ".userbutton .usertext",
    ):
        element = soup.select_one(selector)

        if element:
            text = element.get_text(" ", strip=True)

            if text:
                return text

    return None


def first_name_from_full(full_name):
    words = (full_name or "").split()

    return words[0] if words else None


def parse_sesskey(html):
    match = re.search(r'"sesskey"\s*:\s*"([^"]+)"', html or "")

    return match.group(1) if match else None


# ==========================================
# 4. GURUH VA JADVAL SAHIFASINI TOPISH
# ==========================================

def _course_id(href):
    try:
        url = urllib.parse.urlsplit(href or "")
    except ValueError:
        return None
    if not url.path.endswith("course/view.php"):
        return None
    ids = urllib.parse.parse_qs(url.query).get("id", [])
    return int(ids[0]) if len(ids) == 1 and ids[0].isdecimal() else None


def _group_name(text):
    """«Группа 3260» — kurs nomidagi guruh. Topilmasa None."""

    match = GROUP_RE.search(text or "")

    if match:
        word, number = match.groups()
    else:
        match = GROUP_AFTER_RE.search(text or "")

        if not match:
            return None

        number, word = match.groups()

    return f"{word[:1].upper()}{word[1:]} {''.join(number.split())}"


def find_courses(html):
    """HTML ichidagi hamma kurslar (guruh nomi tanilmagan bo'lsa kerak bo'ladi)."""

    result = {}

    for link in _soup(html).select("a[href*='course/view.php']"):
        course_id = _course_id(link.get("href"))
        name = " ".join(link.get_text(" ", strip=True).split())

        if course_id is not None and name:
            result.setdefault(course_id, {"id": course_id, "name": name[:80]})

    return list(result.values())


def find_group_courses(html):
    """HTML ichidagi «Группа 3260» kurslari: [{"id", "name"}] (takrorlarsiz)."""

    result = {}

    for link in _soup(html).select("a[href*='course/view.php']"):
        course_id = _course_id(link.get("href"))
        name = " ".join(link.get_text(" ", strip=True).split())

        if course_id is None or not _group_name(name):
            continue

        result.setdefault(course_id, {"id": course_id, "name": _group_name(name)})

    return list(result.values())


def group_courses_from_ajax(payload, groups_only=True):
    """
    Moodle AJAX javobidan (core_course_get_enrolled_courses_by_timeline_classification) guruhlar;
    groups_only=False — hamma kurslar.
    """

    result = []

    try:
        courses = payload[0]["data"]["courses"]
    except (KeyError, IndexError, TypeError):
        return result

    for course in courses:
        name = str(course.get("fullname") or course.get("shortname") or "")
        group = _group_name(name) or _group_name(str(course.get("shortname") or ""))

        if str(course.get("id")).isdecimal() and (group or (name and not groups_only)):
            result.append({"id": int(course["id"]), "name": group or name[:80]})

    return result


def _ajax_courses(opener, sesskey):
    body = json.dumps([{
        "index": 0,
        "methodname": "core_course_get_enrolled_courses_by_timeline_classification",
        "args": {"offset": 0, "limit": 0, "classification": "all", "sort": "fullname"},
    }]).encode("utf-8")

    url = (
        f"{BASE_URL}/lib/ajax/service.php?sesskey={urllib.parse.quote(sesskey)}"
        "&info=core_course_get_enrolled_courses_by_timeline_classification"
    )

    try:
        raw = _open(opener, url, data=body, headers={"Content-Type": "application/json"})
        return group_courses_from_ajax(json.loads(raw), groups_only=False)

    except (urllib.error.HTTPError, MoodleError, ValueError) as error:
        logger.info("Moodle AJAX orqali kurslarni olib bo'lmadi: %s", error)
        return []


def schedule_page_links(course_html, only_matching=False):
    """Guruh sahifasidagi «Расписание онлайн занятий...» havolalari (avval mos keladiganlari)."""

    matching, others = [], []

    for link in _soup(course_html).select("a[href*='/mod/']"):
        href = urllib.parse.urljoin(BASE_URL + "/", link["href"].split("#")[0])
        text = link.get_text(" ", strip=True)
        module = re.search(r"/mod/(\w+)/view\.php", href)

        # Jadval odatda «page» sahifasida; boshqa turga (kitob, papka ...) ko'chirilsa — nomidan topiladi
        if not module or not href.startswith(BASE_URL + "/") or (
            module.group(1) != "page" and not SCHEDULE_LINK_RE.search(text)
        ):
            continue

        bucket = matching if SCHEDULE_LINK_RE.search(text) else others

        if href not in matching and href not in others:
            bucket.append(href)

    return matching if only_matching else matching + others


def _decode_calendar_id(value):
    value = urllib.parse.unquote(value or "").strip()

    if not value:
        return None

    if "@" in value:
        return value

    try:
        padded = value + "=" * (-len(value) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
    except (ValueError, UnicodeError):
        return None

    return decoded if "@" in decoded else None


def _is_holiday_calendar(calendar_id):
    return "#holiday@" in calendar_id or calendar_id.endswith("holiday.calendar.google.com")


def lesson_calendars(calendar_ids):
    """Darslar kalendarlari (bayramlar kalendarisiz)."""

    return [calendar_id for calendar_id in calendar_ids or [] if not _is_holiday_calendar(calendar_id)]


def extract_calendar_ids(html):
    """
    Sahifadagi Google Calendar ID'lari (iframe src, havola yoki matn ichidan).
    Bayramlar kalendari (ru.russian#holiday@...) ham olinadi — undan faqat kun bo'yi
    yozuvlar («Новый Год», «Новогодние каникулы») kun izohi sifatida ko'rsatiladi, dars emas.
    """

    urls = []
    soup = _soup(html)

    for element in soup.select("iframe[src], a[href]"):
        url = element.get("src") or element.get("href") or ""

        if "calendar.google.com" in url:
            urls.append(url)

    # Matn ko'rinishida (masalan, &amp; bilan) yozilgan havolalar ham
    urls.extend(CALENDAR_URL_RE.findall((html or "").replace("&amp;", "&")))

    ids = []

    for url in urls:
        parsed = urllib.parse.urlparse(url.replace("&amp;", "&"))
        query = urllib.parse.parse_qs(parsed.query)

        candidates = query.get("src", []) + query.get("cid", [])

        # .../calendar/ical/<ID>/public/basic.ics
        match = re.search(r"/calendar/ical/([^/]+)/", parsed.path)

        if match:
            candidates.append(match.group(1))

        for candidate in candidates:
            calendar_id = _decode_calendar_id(candidate)

            if calendar_id and calendar_id not in ids:
                ids.append(calendar_id)

    return ids


def discover_sync(username, password):
    """
    Saytga kiradi, guruh(lar)ni va jadval kalendarini topadi.
    Qaytaradi: {"full_name", "groups": [...], "calendar_ids": [...], "schedule_url"}.
    """

    opener = _new_opener()
    home_html = login(opener, username, password)

    full_name = parse_full_name(home_html)

    # 1) /my/ sahifasi, 2) «Мои курсы», 3) AJAX (blok JavaScript bilan yuklansa)
    groups, courses = find_group_courses(home_html), find_courses(home_html)

    if not groups:
        sesskey = parse_sesskey(home_html)

        try:
            courses_html = _open(opener, f"{BASE_URL}/my/courses.php")
            groups = find_group_courses(courses_html)
            courses += find_courses(courses_html)
            full_name = full_name or parse_full_name(courses_html)
            sesskey = parse_sesskey(courses_html) or sesskey
        except (urllib.error.HTTPError, MoodleError):
            pass

        if not groups and sesskey:
            courses += _ajax_courses(opener, sesskey)
            groups = [{**course, "name": _group_name(course["name"])} for course in courses if _group_name(course["name"])]

    calendar_ids, schedule_url = [], None

    if groups:
        for group in groups:
            group["schedule_url"], found = _course_calendars(opener, group["id"])
            calendar_ids += [item for item in found if item not in calendar_ids]
            schedule_url = schedule_url or group["schedule_url"]
    else:
        # Universitet guruh kursining nomini o'zgartirgan bo'lishi mumkin: jadval kalendari bor kurs — guruh kursi
        unique = {course["id"]: course for course in courses}

        for course in list(unique.values())[:MAX_FALLBACK_COURSES]:
            page_url, found = _course_calendars(opener, course["id"], only_matching=True)

            if lesson_calendars(found):
                logger.warning("do-kazankiu.ru: guruh nomi tanilmadi, jadval «%s» kursidan olindi", course["name"])
                groups = [{**course, "schedule_url": page_url}]
                calendar_ids, schedule_url = found, page_url
                break

        if not groups:
            raise MoodleGroupNotFound("Hisobda «Группа ...» kursi topilmadi.")

    if not lesson_calendars(calendar_ids):
        raise MoodleCalendarNotFound("Guruh sahifasida Google Calendar topilmadi.")

    return {
        "full_name": full_name,
        "groups": groups,
        "calendar_ids": calendar_ids,
        "schedule_url": schedule_url or f"{BASE_URL}/my/",
    }


def _open_page(opener, url):
    """Sahifa yoki None (yopiq/yo'q). Sayt nosozligi (5xx) — xato: aks holda guruhning darslari «yo'qolib» qoladi."""

    try:
        return _open(opener, url)
    except urllib.error.HTTPError as error:
        if error.code >= 500 or error.code == 429:
            raise MoodleError(f"Sayt xatosi ({url}): HTTP {error.code}") from error

        logger.info("Sahifa ochilmadi (%s): %s", url, error)
        return None


def _course_calendars(opener, course_id, only_matching=False):
    """Kurs sahifasi yoki undagi jadval sahifasidan kalendarlar: (sahifa manzili yoki None, [ID])."""

    course_url = f"{BASE_URL}/course/view.php?id={course_id}"
    course_html = _open_page(opener, course_url)

    if course_html is None:
        return None, []

    found = extract_calendar_ids(course_html)

    if found:
        return course_url, found

    for link in schedule_page_links(course_html, only_matching)[:5]:
        found = extract_calendar_ids(_open_page(opener, link))

        if found:
            return link, found

    return None, []


# ==========================================
# 5. GOOGLE CALENDAR (.ics) NI O'QISH
# ==========================================

def ics_url(calendar_id):
    return (
        "https://calendar.google.com/calendar/ical/"
        f"{urllib.parse.quote(calendar_id, safe='@')}/public/basic.ics"
    )


def fetch_ics_sync(calendar_id):
    opener = urllib.request.build_opener()
    opener.addheaders = [("User-Agent", USER_AGENT)]

    try:
        text = _open(opener, ics_url(calendar_id))

    except urllib.error.HTTPError as error:
        if 400 <= error.code < 500 and error.code not in (408, 429):
            raise MoodleCalendarNotFound(
                f"Kalendar ochiq emas yoki o'chirilgan (HTTP {error.code})."
            ) from error

        raise MoodleError(f"Kalendarni olishda xato: HTTP {error.code}") from error

    # Kalendar o'rniga boshqa sahifa (masalan Google ogohlantirishi) yoki chala fayl kelsa, bu «darslar yo'q» EMAS
    if "BEGIN:VCALENDAR" not in text.upper() or "END:VCALENDAR" not in text.upper():
        raise MoodleError("Kalendar o'rniga tushunarsiz javob keldi.")

    return text


def _unfold(text):
    lines = []

    for raw in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)

    return lines


def _parse_line(line):
    """'DTSTART;TZID=Europe/Moscow:20261201T183000' -> ('DTSTART', {'TZID': ...}, '2026...')."""

    in_quotes = False
    split_at = None

    for index, char in enumerate(line):
        if char == '"':
            in_quotes = not in_quotes
        elif char == ":" and not in_quotes:
            split_at = index
            break

    if split_at is None:
        return None, {}, ""

    head, value = line[:split_at], line[split_at + 1:]
    parts = head.split(";")
    params = {}

    for part in parts[1:]:
        key, _, param_value = part.partition("=")
        params[key.upper()] = param_value.strip('"')

    return parts[0].upper(), params, value


def _unescape(value):
    return (
        value.replace("\\n", "\n").replace("\\N", "\n")
        .replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")
    )


def _zone(name, fallback):
    if not name:
        return fallback

    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return fallback


def _parse_dt(value, params, default_tz):
    """Qaytaradi: (aware datetime yoki date, all_day)."""

    value = value.strip()

    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value[:8], "%Y%m%d").date(), True

    if value.endswith("Z"):
        return datetime.strptime(value[:-1], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc), False

    naive = datetime.strptime(value[:15], "%Y%m%dT%H%M%S")

    return naive.replace(tzinfo=_zone(params.get("TZID"), default_tz)), False


_DURATION_RE = re.compile(
    r"^(?P<sign>[+-])?P(?:(?P<w>\d+)W)?(?:(?P<d>\d+)D)?"
    r"(?:T(?:(?P<h>\d+)H)?(?:(?P<m>\d+)M)?(?:(?P<s>\d+)S)?)?$"
)


def _parse_duration(value):
    match = _DURATION_RE.match((value or "").strip())

    if not match:
        return None

    delta = timedelta(
        weeks=int(match.group("w") or 0), days=int(match.group("d") or 0),
        hours=int(match.group("h") or 0), minutes=int(match.group("m") or 0),
        seconds=int(match.group("s") or 0),
    )

    return -delta if match.group("sign") == "-" else delta


def _fix_rrule(rule, event_tz):
    """
    dateutil talabi: DTSTART vaqt mintaqali bo'lsa, UNTIL UTC (…Z) bo'lishi kerak.
    Google ba'zan UNTIL'ni sana (20261231) yoki mahalliy vaqt bilan yozadi — tuzatamiz.
    """

    parts = []

    for part in rule.split(";"):
        key, _, value = part.partition("=")

        if key.upper() == "UNTIL":
            if re.fullmatch(r"\d{8}", value):
                local = datetime.combine(
                    datetime.strptime(value, "%Y%m%d").date(), dtime(23, 59, 59), event_tz
                )
                value = local.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

            elif not value.endswith("Z"):
                local = datetime.strptime(value[:15], "%Y%m%dT%H%M%S").replace(tzinfo=event_tz)
                value = local.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

        parts.append(f"{key}={value}" if value else key)

    return ";".join(parts)


def _read_events(text):
    """VEVENT bloklari: har biri {nom: [(params, qiymat), ...]}."""

    calendar_tz_name = None
    events, current, depth = [], None, 0

    for line in _unfold(text):
        name, params, value = _parse_line(line)

        if name == "X-WR-TIMEZONE" and current is None:
            calendar_tz_name = value.strip()

        elif name == "BEGIN":
            if value.upper() == "VEVENT" and current is None:
                current, depth = {}, 0
            elif current is not None:
                depth += 1

        elif name == "END":
            if current is not None and value.upper() == "VEVENT" and depth == 0:
                events.append(current)
                current = None
            elif current is not None:
                depth -= 1

        elif current is not None and depth == 0 and name:
            current.setdefault(name, []).append((params, value))

    return events, calendar_tz_name


def _first(event, name):
    values = event.get(name)

    return values[0] if values else ({}, "")


def _text(event, name):
    return _unescape(_first(event, name)[1]).strip()


# ---------- Takrorlanuvchi darslarni yoyish ----------

def _all_day_span(event, default_tz):
    """Kun bo'yi yozuv: (birinchi kun, oxirgi kundan keyingi kun) yoki None (vaqtli yozuv)."""

    params, value = _first(event, "DTSTART")
    start, all_day = _parse_dt(value, params, default_tz)

    if not all_day:
        return None

    end = None

    if "DTEND" in event:
        end_params, end_value = _first(event, "DTEND")
        end, _ = _parse_dt(end_value, end_params, default_tz)

    if isinstance(end, datetime):
        end = end.date()

    if not isinstance(end, date) or end <= start:
        end = start + timedelta(days=1)

    return start, min(end, start + timedelta(days=60))


def _repeat_all_day(event, first_day, after_last, window_start, window_end):
    """Kun bo'yi yozuv takrorlansa (har yilgi bayram, har haftalik imtihon kuni) — oynadagi hamma takrori."""

    if "RRULE" not in event:
        return [(first_day, after_last)]

    length = after_last - first_day
    excluded = {
        item.strip()[:8] for _, value in event.get("EXDATE", []) for item in value.split(",")
    }
    rule = re.sub(r"(UNTIL=\d{8})T\d{6}Z?", r"\1", _first(event, "RRULE")[1])

    try:
        found = rrulestr("RRULE:" + rule, dtstart=datetime.combine(first_day, dtime(0, 0))).between(
            window_start.replace(tzinfo=None) - length, window_end.replace(tzinfo=None), inc=True
        )
    except (ValueError, TypeError) as error:
        logger.info("RRULE o'qilmadi (%s): %s", _text(event, "UID"), error)
        return [(first_day, after_last)]

    return [(item.date(), item.date() + length) for item in found if f"{item:%Y%m%d}" not in excluded]


def parse_ics(text, window_start, window_end, holiday=False):
    """
    .ics matnidan [window_start, window_end) oralig'idagi darslar.
    Takrorlanuvchi (RRULE), bekor qilingan (EXDATE / STATUS:CANCELLED) va
    ko'chirilgan (RECURRENCE-ID) darslar hisobga olinadi.
    Kun bo'yi yozuvlar (bayram, kanikul, imtihon) dars EMAS: {"all_day": True, "title": …} bo'lib
    qaytadi (start/end — kunlarning TZ dagi yarim tuni), bot ularni kun izohi qilib ko'rsatadi.
    holiday=True — bayramlar kalendari: undan faqat kun bo'yi yozuvlar olinadi.
    Qaytaradi: [{"uid", "start", "end", "title", "teacher"[, "all_day", "holiday"]}] (TZ bo'yicha).
    Davomatsiz rejim: dars havolalari (Meet, Kontur Talk) o'qilmaydi va saqlanmaydi.
    """

    raw_events, calendar_tz_name = _read_events(text)
    default_tz = _zone(calendar_tz_name, ZoneInfo(DEFAULT_CALENDAR_TZ))

    masters, overrides = [], {}

    for event in raw_events:
        if "DTSTART" not in event:
            continue

        if "RECURRENCE-ID" in event:
            params, value = _first(event, "RECURRENCE-ID")

            try:
                recurrence_id, _ = _parse_dt(value, params, default_tz)
            except ValueError:
                continue

            if isinstance(recurrence_id, datetime):
                overrides[(_text(event, "UID"), recurrence_id.timestamp())] = event

            continue

        masters.append(event)

    occurrences = []

    def add(event, start, end):
        if _text(event, "STATUS").upper() == "CANCELLED":
            return

        if end <= window_start or start >= window_end:
            return

        title, teacher = split_title_teacher(_text(event, "SUMMARY"), _text(event, "DESCRIPTION"))

        occurrences.append({
            "uid": _text(event, "UID"),
            "start": start.astimezone(TZ),
            "end": end.astimezone(TZ),
            "title": title,
            "teacher": teacher,
        })

    def times(event):
        params, value = _first(event, "DTSTART")
        start, all_day = _parse_dt(value, params, default_tz)

        if all_day:
            return None

        if "DTEND" in event:
            end_params, end_value = _first(event, "DTEND")
            end, _ = _parse_dt(end_value, end_params, default_tz)
        else:
            end = start + (_parse_duration(_text(event, "DURATION")) or timedelta(minutes=90))

        if not isinstance(end, datetime) or end <= start:
            end = start + timedelta(minutes=90)

        return start, end

    used_overrides = set()

    for event in list(masters):
        try:
            span = _all_day_span(event, default_tz)
        except ValueError:
            continue

        if span is None:
            if holiday:
                masters.remove(event)

            continue

        masters.remove(event)

        if _text(event, "STATUS").upper() == "CANCELLED" or not _text(event, "SUMMARY").strip():
            continue

        for first_day, after_last in _repeat_all_day(event, *span, window_start, window_end):
            start = datetime.combine(first_day, dtime(0, 0), TZ)
            end = datetime.combine(after_last, dtime(0, 0), TZ)

            if end <= window_start or start >= window_end:
                continue

            occurrences.append({
                "uid": _text(event, "UID"),
                "start": start,
                "end": end,
                "title": " ".join(_text(event, "SUMMARY").split()),
                "teacher": "",
                "all_day": True,
                "holiday": bool(holiday),
            })

    for event in masters:
        try:
            parsed = times(event)
        except ValueError:
            logger.info("Kalendar yozuvi vaqtini o'qib bo'lmadi: %s", _text(event, "UID"))
            continue

        if parsed is None:
            continue

        start, end = parsed
        duration = end - start
        uid = _text(event, "UID")

        if "RRULE" not in event:
            add(event, start, end)
            continue

        excluded = set()

        for params, value in event.get("EXDATE", []):
            for item in value.split(","):
                try:
                    excluded_dt, _ = _parse_dt(item, params, start.tzinfo)
                except ValueError:
                    continue

                if isinstance(excluded_dt, datetime):
                    excluded.add(excluded_dt.timestamp())

        try:
            rule = rrulestr(
                "RRULE:" + _fix_rrule(_first(event, "RRULE")[1], start.tzinfo),
                dtstart=start,
            )
            instances = rule.between(window_start - duration, window_end, inc=True)
        except (ValueError, TypeError) as error:
            logger.info("RRULE o'qilmadi (%s): %s", uid, error)
            instances = [start]

        for instance in instances:
            key = (uid, instance.timestamp())

            if instance.timestamp() in excluded:
                continue

            if key in overrides:
                used_overrides.add(key)
                override = overrides[key]

                try:
                    override_times = times(override)
                except ValueError:
                    continue

                if override_times:
                    add(override, *override_times)

                continue

            add(event, instance, instance + duration)

    # Asosiy yozuvi oynadan tashqarida, lekin o'zi oynaga ko'chirilgan darslar
    for key, override in overrides.items():
        if key in used_overrides:
            continue

        try:
            override_times = times(override)
        except ValueError:
            continue

        if override_times:
            add(override, *override_times)

    occurrences.sort(key=lambda item: item["start"])

    return occurrences


# ==========================================
# 6. BOT FORMATIGA O'GIRISH
# ==========================================

def window_for(now):
    """Kesh oynasi: joriy haftaning dushanbasidan 2 hafta oldinga."""

    monday = datetime.combine(now.date() - timedelta(days=now.weekday()), dtime(0, 0), TZ)

    return monday - timedelta(days=1), monday + timedelta(days=15)


def serialize_events(events):
    return [
        {**event, "start": event["start"].isoformat(), "end": event["end"].isoformat()}
        for event in events
    ]


def deserialize_events(data):
    result = []

    for event in data or []:
        try:
            event = {key: value for key, value in event.items() if key != "meet_link"}
            result.append({
                **event,
                "start": datetime.fromisoformat(event["start"]).astimezone(TZ),
                "end": datetime.fromisoformat(event["end"]).astimezone(TZ),
            })
        except (KeyError, TypeError, ValueError):
            continue

    return result


def _lesson_id(event):
    raw = f"{event.get('uid')}|{event['start'].isoformat()}"

    return "m:" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def build_week(events, now=None, week=0, lang="uz", portal_url=None):
    """
    Darslarni bot jadvali formatiga o'giradi (birinchi sayt bilan bir xil tuzilma):
    [{"day", "is_today", "lessons": [{"time", "title", "course", "teacher",
    "lesson_id", "status", "source", "portal_url"}]}].
    Faqat darsi yoki kun bo'yi yozuvi (day["marks"]) bor kunlar qaytariladi.
    """

    now = now or datetime.now(TZ)
    names = DAY_DISPLAY.get(lang, DAY_DISPLAY["uz"])

    monday = now.date() - timedelta(days=now.weekday()) + timedelta(weeks=week)
    days = {}

    for event in events or []:
        if event.get("all_day"):
            # Kun bo'yi yozuv (bayram, kanikul, imtihon): dars emas — kun izohi («📌 …»)
            first = event["start"].astimezone(TZ).date()
            last = event["end"].astimezone(TZ).date()

            for offset in range(7):
                current = monday + timedelta(days=offset)

                if not first <= current < last:
                    continue

                day = days.setdefault(offset, {
                    "day": names[offset],
                    "is_today": current == now.date(),
                    "lessons": [],
                })
                marks = day.setdefault("marks", [])
                name = event.get("title") or ""

                if name and all(mark["name"] != name for mark in marks):
                    marks.append({"name": name, "holiday": bool(event.get("holiday"))})

            continue

        start, end = event["start"].astimezone(TZ), event["end"].astimezone(TZ)
        offset = (start.date() - monday).days

        if not 0 <= offset < 7:
            continue

        if end <= now:
            status = "past"
        elif start <= now:
            status = "live"
        else:
            status = "upcoming"

        day = days.setdefault(offset, {
            "day": names[offset],
            "is_today": start.date() == now.date(),
            "lessons": [],
        })

        title, teacher = event.get("title") or "", event.get("teacher") or ""

        # Eski keshdagi darslar uchun ham (ustoz ismi sarlavhada qolgan bo'lsa)
        if not teacher:
            title, teacher = split_title_teacher(title)

        day["lessons"].append({
            "time": f"{start:%H:%M}–{end:%H:%M}",
            "title": title,
            "course": "",
            "teacher": teacher,
            "lesson_id": _lesson_id(event),
            "status": status,
            "source": "moodle",
            "portal_url": portal_url or f"{BASE_URL}/my/",
            "start_iso": start.isoformat(),
        })

    for day in days.values():
        day["lessons"].sort(key=lambda lesson: lesson["start_iso"])

    return [days[offset] for offset in sorted(days)]


# ==========================================
# 7. ASINXRON FUNKSIYALAR
# ==========================================

def fetch_events_sync(calendar_ids, now=None):
    """Barcha kalendarlardan oyna ichidagi darslar. Hech biri ochilmasa — xato."""

    now = now or datetime.now(TZ)
    window_start, window_end = window_for(now)

    events, errors = [], []

    lessons_ids = lesson_calendars(calendar_ids)
    if not lessons_ids:
        raise MoodleCalendarNotFound("Dars kalendari topilmadi")

    for calendar_id in calendar_ids:
        holiday = _is_holiday_calendar(calendar_id)

        try:
            raw = fetch_ics_sync(calendar_id).lstrip("\ufeff").strip()
            if not raw.upper().startswith("BEGIN:VCALENDAR") or not raw.upper().endswith("END:VCALENDAR"):
                raise MoodleError("Kalendar javobi to‘liq emas")
            events.extend(parse_ics(raw, window_start, window_end, holiday=holiday))
        except MoodleError as error:
            if holiday:
                # Bayramlar kalendari ochilmasa — darslar baribir ko'rsatiladi
                logger.info("do-kazankiu.ru: bayramlar kalendari o'qilmadi: %s", error)
                continue

            errors.append(error)

    # O'chirilgan kalendar qolganlariga xalaqit bermaydi. Vaqtinchalik xatoda esa saqlangan jadval qoladi:
    # aks holda shu kalendarning darslari «olib tashlandi» bo'lib ko'rinardi
    temporary = [error for error in errors if not isinstance(error, MoodleCalendarNotFound)]

    if errors and (temporary or len(errors) == len(lessons_ids)):
        raise (temporary or errors)[0]

    # Ikki guruh kalendarida bitta umumiy dars (yoki bayram) turgan bo'lsa, u bir marta ko'rsatiladi
    unique = {}

    for item in events:
        unique.setdefault((item["start"], item["end"], item["title"], item["teacher"]), item)

    return sorted(unique.values(), key=lambda item: item["start"])


async def discover(username, password):
    return await asyncio.to_thread(discover_sync, username, password)


_EVENTS_SECONDS = 120
_events_cache = {}     # kalendarlar -> (olingan vaqt, vazifa)


async def fetch_events(calendar_ids, now=None):
    """Bir guruhning kalendari bitta: 2 daqiqa ichida so'ragan guruhdoshlarga (bot va ilova) bitta o'qish yetadi."""

    key, loop = tuple(sorted(calendar_ids)), asyncio.get_running_loop()

    for old in [item for item, (at, task) in _events_cache.items()
                if task.get_loop() is not loop or loop.time() - at > _EVENTS_SECONDS]:
        _events_cache.pop(old)

    if key not in _events_cache:
        task = asyncio.ensure_future(asyncio.to_thread(fetch_events_sync, list(calendar_ids), now))
        _events_cache[key] = (loop.time(), task)
        # Xato saqlanmaydi: keyingi so'rov qayta urinadi
        task.add_done_callback(
            lambda done: _events_cache.pop(key, None) if done.cancelled() or done.exception() else None
        )

    return [dict(event) for event in await asyncio.shield(_events_cache[key][1])]


async def connect(username, password, now=None):
    """Ulanish: kirish + guruh + kalendar + darslar. Qaytaradi: (discovery, events)."""

    info = await discover(username, password)
    events = await fetch_events(info["calendar_ids"], now)

    return info, events
