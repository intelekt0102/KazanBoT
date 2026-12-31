"""
MOBIL DASTUR UCHUN SERVER (Android / iOS)

Bot bilan bitta jarayonda ishlaydi, lekin undan mustaqil: o'z jadvallari (app_*), o'z tsikli. Bot foydalanuvchilariga
hech narsa yozmaydi. Faqat MOBILE_API=1 bo'lsa ishga tushadi; bu yerdagi xato botni to'xtatmaydi.

Yo'llar (hammasi JSON; kirishdan keyin «Authorization: Bearer <token>»):
  GET    /app/health
  POST   /app/login            {site: "uz"|"ru", username, password, lang}   token bo'lsa — ikkinchi sayt qo'shiladi
  GET    /app/state?refresh=1  jadval (2 hafta), o'zgarishlar, muddat; refresh=1 — saytdan yangilaydi
  GET    /app/results?refresh=1  amaliy darslar, imtihonlar, muddatlar (Premium)
  POST   /app/logout           shu telefondan chiqish
  DELETE /app/site/{site}      bitta saytni uzish
  DELETE /app/account          hisob va hamma ma'lumotni o'chirish
"""

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
from datetime import date, datetime, timedelta

from aiohttp import web
from bs4 import BeautifulSoup

import access
import changes as change_rules
import database
import moodle_portal
import monitoring
import portal
import portal_http
import push
from schedule import (
    TEACHER_RULE, TZ, course_title, day_index, lesson_bounds, lesson_title_and_teacher, parse_schedule, shows_last_week,
)
from security import decrypt_text, encrypt_text

logger = logging.getLogger(__name__)

SITES = ("uz", "ru")
TRIAL_DAYS = 7
FRESH_SECONDS = 60            # shundan yangi ma'lumot qayta so'ralmaydi (ketma-ket pastga tortishdan himoya)
BACKGROUND_MINUTES = 60       # dastur yopiq bo'lganda tekshirish oralig'i (kunduzi)
BACKGROUND_HOURS = range(7, 23)
ACTIVE_DAYS = 14              # shuncha kun ochilmagan dastur uchun fonda tekshirilmaydi
RESULTS_MINUTES = 30
REDISCOVER = timedelta(hours=24)  # rus platformasi: guruh va kalendar kuniga bir marta qayta topiladi
DISCOVER_SECONDS = 30         # sayt shundan sekin bo'lsa, ma'lum kalendar bilan davom etiladi
LOGIN_FAILS = 5
LOGIN_FAILS_IP = 300          # universitet Wi-Fi'si va mobil operatorda yuzlab talaba bitta manzildan chiqadi
LOGIN_WINDOW_MINUTES = 30
MESSAGE_LIMIT = 2000          # adminga yoziladigan bitta xabar uzunligi (belgi)
MESSAGES_PER_HOUR = 20
SITE_TIMEOUT = 75
SITE_PARALLEL = 10            # kirish va ilovani ochish: saytga bir vaqtda shuncha so'rov, qolgani navbatda
BACKGROUND_PARALLEL = 2       # soatlik tekshiruv o'z navbatida: ilovani ochganlarga xalaqit bermaydi
QUEUE_SECONDS = 60            # navbat shundan uzun bo'lsa «birozdan keyin urinib ko'ring»
OPEN_WAIT = 6                 # ilova ochilganda sayt ko'pi bilan shuncha kutiladi, keyin saqlangan jadval ko'rsatiladi
BUSY_QUEUE = 20               # navbatda shuncha odam bo'lsa, BUSY_FRESH_SECONDS dan yangi jadval qayta so'ralmaydi
BUSY_FRESH_SECONDS = 15 * 60

_locks = {}                   # user_id -> Lock: bitta talaba uchun saytga bir vaqtda bitta kirish
_site_slots = asyncio.Semaphore(SITE_PARALLEL)
_background_slots = asyncio.Semaphore(BACKGROUND_PARALLEL)
_queue = [0]                  # hozir sayt navbatida turganlar
_opening = {}                 # (user_id, sayt) -> ilova ochilganda boshlangan yangilash
OWNER_ID = int(os.getenv("OWNER_ID") or 0)
DEFAULT_PRICES = {"1m": 15000, "3m": 39000, "6m": 69000, "1y": 119000}
notify_bot = None             # main.py qo'yadi: (telegram_id, til, tugash vaqti yoki None) — botda ochildi / tugadi
notify_admin = None           # main.py qo'yadi: talaba xabarini adminga Telegram orqali yetkazadi


SCHEMA = """
CREATE TABLE IF NOT EXISTS app_users (
    id BIGSERIAL PRIMARY KEY,
    lang TEXT NOT NULL DEFAULT 'uz',
    trial_until TIMESTAMPTZ NOT NULL,
    premium_until TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS app_accounts (
    user_id BIGINT NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
    site TEXT NOT NULL,
    login_hash TEXT NOT NULL,
    encrypted_username TEXT NOT NULL,
    encrypted_password TEXT NOT NULL,
    extra JSONB NOT NULL DEFAULT '{}'::jsonb,
    days JSONB NOT NULL DEFAULT '{}'::jsonb,
    fetched_at TIMESTAMPTZ,
    checked_at TIMESTAMPTZ,
    auth_error BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (user_id, site),
    UNIQUE (site, login_hash)
);
CREATE TABLE IF NOT EXISTS app_trials (
    login_hash TEXT PRIMARY KEY,
    trial_until TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS app_paid (
    login_hash TEXT PRIMARY KEY,
    paid_until TIMESTAMPTZ NOT NULL,
    user_id BIGINT
);
ALTER TABLE app_paid ADD COLUMN IF NOT EXISTS user_id BIGINT;
ALTER TABLE app_paid ADD COLUMN IF NOT EXISTS site TEXT;
ALTER TABLE app_paid ADD COLUMN IF NOT EXISTS period TEXT;
-- Obunasi SHU LOGINDAN kelgan Telegram'lar (ilovadan yoki o'sha login ulangan boshqa Telegram'dan).
-- old_* va extra — o'zining muddati: botda boshqa login ulansa, faqat shu qoladi
CREATE TABLE IF NOT EXISTS app_bot_terms (
    telegram_id BIGINT PRIMARY KEY REFERENCES users(telegram_id) ON DELETE CASCADE,
    until TIMESTAMPTZ NOT NULL,
    old_status TEXT NOT NULL,
    old_until TIMESTAMPTZ,
    old_period TEXT,
    extra INTERVAL NOT NULL DEFAULT INTERVAL '0'
);
ALTER TABLE app_bot_terms ADD COLUMN IF NOT EXISTS extra INTERVAL NOT NULL DEFAULT INTERVAL '0';
-- Botdagi bepul hafta ham loginga bir marta: yangi Telegram ochib, o'sha login bilan qayta olinmaydi
CREATE TABLE IF NOT EXISTS app_bot_trials (login_hash TEXT PRIMARY KEY, until TIMESTAMPTZ NOT NULL);
-- Botda oxirgi marta qaysi login ulangan: obuna bitta, ilovada ham shu orqali ishlaydi.
-- Talaba botdan chiqsa yoki botni o'chirsa ham bog'lanish qoladi (faqat login izi, parolsiz).
CREATE TABLE IF NOT EXISTS app_bot_links (
    site TEXT NOT NULL,
    telegram_id BIGINT NOT NULL,
    login_hash TEXT NOT NULL,
    PRIMARY KEY (site, telegram_id)
);
CREATE INDEX IF NOT EXISTS app_bot_links_login ON app_bot_links (login_hash);
CREATE TABLE IF NOT EXISTS app_messages (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
    from_admin BOOLEAN NOT NULL,
    body TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    seen_at TIMESTAMPTZ
);
ALTER TABLE app_messages ADD COLUMN IF NOT EXISTS broadcast BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE app_messages ADD COLUMN IF NOT EXISTS show_preview BOOLEAN NOT NULL DEFAULT FALSE;
CREATE INDEX IF NOT EXISTS app_messages_user ON app_messages (user_id, id);
CREATE TABLE IF NOT EXISTS app_tokens (
    token_hash TEXT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE app_tokens ADD COLUMN IF NOT EXISTS push_token TEXT;
CREATE TABLE IF NOT EXISTS app_admins (
    token_hash TEXT PRIMARY KEY REFERENCES app_tokens(token_hash) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS app_admin_code (
    id INT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    attempts INT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS app_blocked (login_hash TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value JSONB NOT NULL);
CREATE TABLE IF NOT EXISTS app_results (
    user_id BIGINT PRIMARY KEY REFERENCES app_users(id) ON DELETE CASCADE,
    data JSONB NOT NULL,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS app_changes (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
    day DATE NOT NULL,
    data JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS app_changes_user ON app_changes (user_id, id);
CREATE TABLE IF NOT EXISTS app_login_failures (
    key TEXT NOT NULL,
    failed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS app_login_failures_key ON app_login_failures (key, failed_at);
"""


class ApiError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status, self.code = status, code


class WrongPassword(Exception):
    pass


def _json(value):
    return json.loads(value) if isinstance(value, str) else value


def _digest(text):
    """Login va token bazada ochiq turmaydi: kalitli xesh."""

    key = (os.getenv("FERNET_KEY") or "").split(",")[-1].strip().encode()

    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).hexdigest()


def _login_hash(site, username):
    return _digest(f"{site}|{username.strip().lower()}")


def _now():
    return datetime.now(TZ)


# ==========================================
# 1. SAYTDAN OLISH -> kunlar {"2027-01-11": {"lessons": [...], "holiday": ..., "marks": [...]}}
# ==========================================

def _monday(day):
    return day - timedelta(days=day.weekday())


def _lesson(lesson, day, site):
    title, teacher = lesson_title_and_teacher(lesson)
    bounds = lesson_bounds(lesson, day)
    start, end, exact = bounds or (None, None, False)
    identity = lesson.get("lesson_id") or f"{lesson.get('time')}|{course_title(title, lesson.get('course'))}"

    return {
        "id": hashlib.sha1(f"{site}|{day}|{identity}".encode()).hexdigest()[:14],
        "site": site,
        "time": f"{start:%H:%M}" if start else str(lesson.get("time") or ""),
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if exact else None,   # 1-saytda tugash vaqti yo'q — taxmin qilib ko'rsatilmaydi
        "title": title,
        "course": lesson.get("course") or "",
        "teacher": teacher or "",
        "tv": TEACHER_RULE,
        "status": lesson.get("status") or "upcoming",
    }


def _week_days(schedule, monday, site):
    """Haftaning 7 kuni: darssiz kun ham bo'sh holda qaytadi (solishtirish uchun «shu kun ko'rilgan»)."""

    days = {(monday + timedelta(days=i)).isoformat(): {"lessons": [], "holiday": None, "marks": []} for i in range(7)}

    for item in schedule or []:
        index = day_index(item.get("day"))

        if index is None:
            continue

        day = monday + timedelta(days=index)
        target = days[day.isoformat()]
        target["lessons"] += [_lesson(lesson, day, site) for lesson in item.get("lessons") or []]

        if item.get("holiday"):
            target["holiday"] = item["holiday"].get("name") or ""

        note = (item.get("holiday") or {}).get("note") or item.get("empty_note")
        if note and note != target["holiday"]:
            target["marks"].append(note)
        target["marks"] += [mark["name"] for mark in item.get("marks") or [] if mark.get("name")]

    return days


def parse_name(profile_html):
    """Profil sahifasidan faqat ism va familiya (boshqa shaxsiy ma'lumotlar olinmaydi)."""

    page = BeautifulSoup(profile_html, "html.parser")
    fields = [page.select_one(selector) for selector in ("#first_name", "#last_name")]

    return " ".join(filter(None, ((field.get("value") or "").strip() for field in fields if field)))[:100]


def _fetch_kiu_sync(username, password, lang, with_name=False):
    """Bitta kirish bilan ikki hafta (kerak bo'lsa ism ham: admin talabani shundan taniydi)."""

    opener = portal_http._new_opener()
    current = portal_http._login_sync(opener, username, password, lang)

    try:
        following = portal_http._open(opener, portal_http.schedule_url(lang, 1))
    except OSError:
        following = None

    name = None

    if with_name:
        try:
            name = parse_name(portal_http._open(opener, f"{portal_http.BASE_URL}/uz/profile/my"))
        except Exception as error:
            logger.info("Dastur: ism o'qilmadi: %s", type(error).__name__)   # jadvalga xalaqit bermaydi

    return current, following, name


async def fetch_uz(username, password, lang, extra):
    monday = _monday(_now().date())

    if portal.site_is_down():
        raise ApiError(503, "site_down")

    try:
        current, following, name = await asyncio.to_thread(
            _fetch_kiu_sync, username, password, lang, "name" not in extra
        )
        portal._note_site(True)
    except portal_http.HttpLoginFailed:
        # Parol xatosini aynan shu yo'l aniqlaydi (kerak bo'lsa brauzer bilan)
        try:
            current, following, name = await portal.get_portal_schedule(username, password, lang), None, None
        except portal.PortalAuthenticationError as error:
            raise WrongPassword from error

    current = parse_schedule(current)

    if shows_last_week(current, _now()):
        # Sayt hali o'tgan haftada: bu haftaning darslari uning «keyingi hafta» sahifasida
        if not following:
            raise ApiError(503, "site_down")

        current, following = parse_schedule(following), None

    days = _week_days(current, monday, "uz")

    if following:
        try:
            days.update(_week_days(parse_schedule(following), monday + timedelta(days=7), "uz"))
        except ValueError:
            logger.warning("Dastur: keyingi hafta sahifasi o'qilmadi")

    return days, extra if name is None else {**extra, "name": name}


def _group_info(info, now):
    return {
        "calendar_ids": info["calendar_ids"], "group": ", ".join(g["name"] for g in info["groups"]),
        "name": (info.get("full_name") or "")[:100], "link": info.get("schedule_url"), "found_at": now.isoformat(),
    }


async def fetch_ru(username, password, lang, extra):
    now = _now()
    monday = _monday(now.date())

    # Kuniga bir marta guruh saytdan qayta topiladi: talaba boshqa guruhga o'tsa yoki guruhga yangi kalendar
    # ochilsa, eskisi ochiq qolgan bo'lsa ham jadval yangisidan olinadi
    try:
        age = now - datetime.fromisoformat(extra.get("found_at") or extra.get("discovered_at") or "")
    except (TypeError, ValueError):
        age = REDISCOVER
    if extra.get("calendar_ids") and not timedelta(0) <= age < REDISCOVER:
        try:
            extra = _group_info(await asyncio.wait_for(moodle_portal.discover(username, password), DISCOVER_SECONDS), now)
        except (moodle_portal.MoodleError, OSError) as error:   # HTTP xatosi va kutish vaqti ham OSError
            # Kalendar ochiq: sayt ishlamasa yoki parol almashgan bo'lsa ham dars jadvali o'qilaveradi
            logger.info("Dastur: guruh qayta tekshirilmadi: %s", type(error).__name__)
            wait = REDISCOVER if isinstance(error, moodle_portal.MoodleAuthenticationError) else timedelta(hours=1)
            extra = {**extra, "found_at": (now - REDISCOVER + wait).isoformat()}

    try:
        if extra.get("calendar_ids"):
            try:
                events = await moodle_portal.fetch_events(extra["calendar_ids"], now)
            except moodle_portal.MoodleCalendarNotFound:
                extra = {}   # guruh kalendari almashgan: saytdan qayta topiladi

        if not extra.get("calendar_ids"):
            info, events = await moodle_portal.connect(username, password, now)
            extra = _group_info(info, now)
    except moodle_portal.MoodleAuthenticationError as error:
        raise WrongPassword from error

    days = {}

    for week in (0, 1):
        days.update(_week_days(
            moodle_portal.build_week(events, now, week, lang), monday + timedelta(weeks=week), "ru"
        ))

    return days, extra


async def fetch_site(site, username, password, lang, extra=None, background=False):
    slots = _background_slots if background else _site_slots
    _queue[0] += 0 if background else 1

    try:
        async with asyncio.timeout(None if background else QUEUE_SECONDS):
            await slots.acquire()
    except TimeoutError as error:
        raise ApiError(503, "site_down") from error
    finally:
        _queue[0] -= 0 if background else 1

    try:
        async with asyncio.timeout(SITE_TIMEOUT):
            if site == "uz":
                return await fetch_uz(username, password, lang, dict(extra or {}))

            return await fetch_ru(username, password, lang, dict(extra or {}))
    except (WrongPassword, ApiError):
        raise
    except Exception as error:
        logger.warning("Dastur: %s sayti o'qilmadi: %s", site, type(error).__name__)
        raise ApiError(503, "site_down") from error
    finally:
        slots.release()


# ==========================================
# 2. O'ZGARISHLAR
# ==========================================

def find_changes(old, new, now):
    """Bugundan boshlab, ikkala tekshiruvda ham KO'RILGAN kunlar solishtiriladi (qoidalar — changes.diff_day)."""

    result = []
    monday = _monday(now.date())
    # Universitet keyingi hafta darslarini keyinroq qo'yadi, undan oldin sahifa bo'sh (.ws-empty): jadval endi
    # chiqqani «hamma darslar qo'shildi» degan o'zgarish emas
    published = {
        _monday(date.fromisoformat(key)) for key, item in old.items() if item["lessons"] or item.get("holiday") is not None
    }

    for key in sorted(new):
        day = date.fromisoformat(key)

        if day < now.date() or key not in old or (_monday(day) > monday and _monday(day) not in published):
            continue

        def view(item):
            return {
                "holiday": item.get("holiday"),
                "lessons": [{**lesson, "source": lesson["site"]} for lesson in item["lessons"]],
            }

        diff = change_rules.diff_day(view(old[key]), view(new[key]), day, now)

        if not diff:
            continue

        def brief(item):
            return {"time": item["time"], "title": item["title"]}

        result.append((day, {
            "removed": [brief(item) for item in diff["removed"]],
            "added": [brief(item) for item in diff["added"]],
            "moved": [{**brief(after), "from": before["time"]} for before, after in diff["moved"]],
            # Shu vaqtdagi dars o'rniga boshqasi yoki shu darsga boshqa ustoz
            "changed": [
                {**brief(after), "from": before["title"]} if before["title"] != after["title"] else
                {**brief(after), "from": before["teacher"], "teacher": after["teacher"]}
                for before, after in diff["changed"]
            ],
            "holiday": diff["holiday"],
        }))

    return result


# ==========================================
# 3. NATIJALAR: amaliy darslar, imtihonlar, muddatlar
# ==========================================

_EXAM_HEADERS = {
    "name": {"fan", "fan nomi", "predmet", "дисциплина", "предмет"},
    "score": {"ball", "baho", "olingan ball", "to'plangan ball", "балл", "баллы", "оценка"},
    "need": {"o'tish bali", "o'tish balli", "minimal ball", "проходной балл", "минимальный балл"},
    "date": {"sana", "imtihon sanasi", "sana va vaqt", "дата", "дата экзамена"},
    "state": {"holat", "holati", "natija", "status", "статус", "результат"},
}
_EXAM_LEGACY = {"name": 1, "score": 3, "need": 4, "date": 5, "state": 6}


def parse_exams(html):
    """Ustunlar sarlavhadan aniqlanadi. Eski sarlavhasiz jadvalda yetti ustun bor."""
    sections = []
    for section in BeautifulSoup(html, "html.parser").select(".exam-results-section"):
        heading = section.select_one("h4, h3")
        rows = []
        for table in section.select("table.exam-results-table"):
            columns = {}
            headers = table.select("tr:has(th)")
            if headers:
                for index, th in enumerate(headers[-1].find_all(["td", "th"])):
                    label = th.get_text(" ", strip=True).lower().strip(" :.")
                    label = re.sub("[‘’ʻʼ`]", "'", label)
                    for key, labels in _EXAM_HEADERS.items():
                        if label in labels:
                            columns[key] = index

            for row in table.select("tr"):
                if row.find("th"):
                    continue
                cells = [cell.get_text(" ", strip=True) for cell in row.find_all("td")]
                if not cells or (len(cells) == 1 and row.select_one("td[colspan]")):
                    continue
                if "name" in columns and "score" in columns:
                    layout = columns
                elif len(cells) == 7 and all(_EXAM_LEGACY[key] == idx for key, idx in columns.items()):
                    layout = _EXAM_LEGACY
                else:
                    raise ValueError("Imtihon ustunlari tanilmadi")
                if max(layout.values()) >= len(cells):
                    raise ValueError("Imtihon qatori to‘liq emas")
                rows.append({key: cells[layout[key]] if key in layout else "" for key in _EXAM_HEADERS})
        if section.select_one("table") and not section.select_one("table.exam-results-table"):
            raise ValueError("Imtihon jadvali o‘zgargan")
        sections.append({"name": heading.get_text(" ", strip=True) if heading else "", "items": rows})

    if not sections:
        raise ValueError("Imtihon sahifasi tanilmadi")
    return sections


_MONTHS = {
    "yanvar": 1, "fevral": 2, "mart": 3, "aprel": 4, "may": 5, "iyun": 6, "iyul": 7,
    "avgust": 8, "sentyabr": 9, "oktyabr": 10, "noyabr": 11, "dekabr": 12,
}
_DATES_RE = re.compile(rf"(\d{{1,2}})\s*(?:-\s*(\d{{1,2}}))?\s*-?\s*({'|'.join(_MONTHS)})", re.I)
_CONTROL_RE = re.compile(r"^(\d+)\s*-?\s*oraliq\s+nazorat|^(yakuniy)\s+nazorat", re.I)
_ITEM_RE = re.compile(r"^(?:\d+\s*[.)]\s*)?(onlayn\s+test|jonli\s+imtihon|qayta\s+topshirish)", re.I)
_KINDS = {"onlayn": "test", "jonli": "oral", "qayta": "retake"}


def parse_deadlines(html, today):
    """
    /profile/lesson-deadlines oddiy matn: «2-oraliq nazorati: 1.Onlayn Test: 14-15-fevral».
    Yil yozilmagan — o'quv yili (sentyabrdan) bo'yicha topiladi. Tanilmagan qator tashlab ketiladi.
    """

    first_year = today.year if today.month >= 9 else today.year - 1
    control, result = None, []

    page = BeautifulSoup(html, "html.parser")
    for br in page.select("br"):
        br.replace_with("\n")
    for block in page.select("p, li, div, h3, h4, tr"):
        block.insert_before("\n")
        block.insert_after("\n")
    for line in page.get_text(" ").splitlines():
        line = re.sub("[–—−]", "-", line)
        line = re.sub(r"\s+", " ", line).strip()
        head = _CONTROL_RE.match(line)

        if head:
            control = head.group(1) or "final"
            continue

        item = _ITEM_RE.match(line)

        if not item or control is None:
            continue

        days = []

        for first, last, month in _DATES_RE.findall(line[item.end():]):
            number = _MONTHS[month.lower()]
            year = first_year if number >= 9 else first_year + 1

            try:
                days += [date(year, number, int(value)) for value in (first, last) if value]
            except ValueError:
                continue

        if days:
            result.append({
                "control": control,
                "kind": _KINDS[item.group(1).split()[0].lower()],
                "from": min(days).isoformat(),
                "to": max(days).isoformat(),
            })

    if control is None:
        raise ValueError("Nazorat muddatlari sahifasi tanilmadi")
    return result


def _fetch_results_sync(username, password):
    opener = portal_http._new_opener()
    portal_http._login_sync(opener, username, password, "uz")
    pages = {}

    for name in ("practical-lessons", "exam-results", "lesson-deadlines"):
        try:
            pages[name] = portal_http._open(opener, f"{portal_http.BASE_URL}/uz/profile/{name}")
        except OSError:
            pages[name] = None

    return pages


def build_results(pages, today):
    """Bitta sahifa o'qilmasa, qolganlari baribir ko'rinadi (None — «hozir o'qib bo'lmadi»)."""

    def attempt(name, parser):
        try:
            if pages.get(name) and BeautifulSoup(pages[name], "html.parser").select_one("#reg-form, input[type=password]"):
                raise ValueError("kirish sahifasi")   # sessiya uzilgan: «natija yo'q» deb ko'rsatilmasin

            return parser(pages[name]) if pages.get(name) else None
        except Exception as error:
            logger.warning("Dastur: %s sahifasi o'qilmadi: %s", name, type(error).__name__)
            return None

    def practical(html):
        report = monitoring.parse_report(html)

        return {
            "period": report.period,
            "attendance": report.stats.get("pct"),
            "subjects": [
                {"name": s.name, "target": s.target, "done": s.done, "need": s.need, "left": s.left, "next": s.next_date}
                for s in report.subjects
            ],
        }

    return {
        "practical": attempt("practical-lessons", practical),
        "exams": attempt("exam-results", parse_exams),
        "deadlines": attempt("lesson-deadlines", lambda html: parse_deadlines(html, today)),
    }


# ==========================================
# 4. BAZA
# ==========================================

FOREVER = datetime(2126, 1, 1, tzinfo=TZ)

# Botdagi amaldagi PULLIK muddat (bepul hafta — 1w — hisobga olinmaydi; umrbod — FOREVER).
# Botni tark etgan (left) yoki qaytgan (pending) talabaning to'langan kunlari ham saqlanadi.
_BOT_TERM = """(b.access_period IS DISTINCT FROM '1w' AND (b.access_until IS NULL OR b.access_until > NOW())
    AND (b.status = 'approved' OR (b.status IN ('left', 'pending') AND b.access_period IS NOT NULL)))"""
# Har safar bazadan jonli o'qiladi: botda uzaysa — ilovada ham uzayadi, tugasa — tugaydi
_FOREVER = "'2126-01-01 00:00:00+05'::timestamptz"
# Shu Telegram'ning O'ZIGA berilgan muddat (boshqasidan o'tgani emas): obuna faqat manbadan tarqaladi, zanjir bo'lmaydi
_OWN = f"""(CASE
    WHEN t.telegram_id IS NULL THEN CASE WHEN {_BOT_TERM} THEN COALESCE(b.access_until, {_FOREVER}) END
    WHEN b.status NOT IN ('approved', 'left', 'pending') THEN NULL
    WHEN COALESCE(b.access_until, {_FOREVER}) > GREATEST(t.until, NOW()) THEN COALESCE(b.access_until, {_FOREVER})
    WHEN t.old_status = 'approved' AND t.old_period IS DISTINCT FROM '1w' AND t.old_until > NOW() THEN t.old_until
END)"""
_BOT_UNTIL = f"""(SELECT MAX({_OWN})
    FROM app_accounts ba JOIN app_bot_links l ON l.site = ba.site AND l.login_hash = ba.login_hash
    JOIN users b ON b.telegram_id = l.telegram_id LEFT JOIN app_bot_terms t ON t.telegram_id = b.telegram_id
    WHERE ba.user_id = u.id)"""
_USER = f"SELECT u.*, {_BOT_UNTIL} AS bot_until FROM app_users u WHERE u.id = $1"

_link_cache = {}       # shifrlangan login -> izi (har safar qayta ochilmasin)


async def prepare():
    async with database.pool.acquire() as conn:
        async with conn.transaction():
            old = await conn.fetchval(
                "SELECT to_regclass('app_users') IS NOT NULL AND to_regclass('app_bot_links') IS NULL"
            )
            trials = await conn.fetchval("SELECT to_regclass('app_bot_trials') IS NULL")
            await conn.execute(SCHEMA)

            if old:
                # Avval botdagi muddat premium_until ga nusxalanardi; endi u jonli o'qiladi, nusxasi kerak emas
                await conn.execute("""
                    UPDATE app_users u SET premium_until = (
                        SELECT MAX(p.paid_until) FROM app_paid p JOIN app_accounts a ON a.login_hash = p.login_hash
                        WHERE a.user_id = u.id
                    )
                """)

    await sync_bot_links()

    if trials:      # avvaldan ulanganlar bepul haftasini olgan
        await database.pool.execute("""
            INSERT INTO app_bot_trials (login_hash, until)
            SELECT l.login_hash, MIN(CASE WHEN b.access_period = '1w' THEN COALESCE(b.access_until, NOW()) ELSE NOW() END)
            FROM app_bot_links l JOIN users b ON b.telegram_id = l.telegram_id GROUP BY 1 ON CONFLICT DO NOTHING
        """)


async def sync_bot_links():
    """Botga hozir ulangan loginlarni eslab qoladi (kirishda, admin ochganda va fonda har 2 daqiqada)."""

    global _link_cache

    rows = await database.pool.fetch("""
        SELECT 'uz' AS site, telegram_id, encrypted_username FROM student_credentials
        UNION ALL SELECT 'ru', telegram_id, encrypted_username FROM moodle_accounts
    """)
    cache, links = {}, []

    for row in rows:
        key = (row["site"], row["encrypted_username"])
        login_hash = _link_cache.get(key)

        if login_hash is None:
            try:
                login_hash = _login_hash(row["site"], decrypt_text(row["encrypted_username"]))
            except (RuntimeError, ValueError):
                continue

        cache[key] = login_hash
        links.append((row["site"], row["telegram_id"], login_hash))

    _link_cache = cache

    await database.pool.execute("""
        INSERT INTO app_bot_links (site, telegram_id, login_hash)
        SELECT * FROM UNNEST($1::text[], $2::bigint[], $3::text[])
        ON CONFLICT (site, telegram_id) DO UPDATE SET login_hash = EXCLUDED.login_hash
        WHERE app_bot_links.login_hash <> EXCLUDED.login_hash
    """, *([link[index] for link in links] for index in range(3)))
    await database.pool.execute(
        "DELETE FROM app_bot_links l WHERE NOT EXISTS (SELECT 1 FROM users u WHERE u.telegram_id = l.telegram_id)"
    )


async def sync_terms():
    """
    Obuna LOGINGA tegishli: ilovada yoki bitta Telegram'da olingani o'sha login ulangan barcha Telegram'larda ochiladi
    (ilova botdagini o'zi jonli o'qiydi, _BOT_UNTIL). Telegram boshqa loginga o'tsa, begona obuna qaytarib olinadi.
    """

    await sync_bot_links()
    notices = []

    async with _lock("terms"), database.pool.acquire() as conn:
        async with conn.transaction():
            # Muddati o'zi tugagan bog'lanish kerak emas (keyin berilgan yangi muddat — Telegram'ning o'ziniki)
            await conn.execute("DELETE FROM app_bot_terms WHERE until <= NOW()")
            users = await conn.fetch(f"""
                SELECT b.telegram_id, b.status, b.language, b.access_until, b.access_period, {_OWN} AS own,
                       t.until, t.old_status, t.old_until, t.old_period, t.extra
                FROM users b LEFT JOIN app_bot_terms t ON t.telegram_id = b.telegram_id
                WHERE t.telegram_id IS NOT NULL OR EXISTS (SELECT 1 FROM app_bot_links l WHERE l.telegram_id = b.telegram_id)
                ORDER BY b.telegram_id FOR UPDATE OF b
            """)
            logins, sources = {}, {}

            for row in await conn.fetch("SELECT telegram_id, login_hash FROM app_bot_links"):
                logins.setdefault(row["telegram_id"], []).append(row["login_hash"])

            for row in await conn.fetch("SELECT login_hash, paid_until, period FROM app_paid WHERE paid_until > NOW()"):
                sources.setdefault(row["login_hash"], []).append((row["paid_until"], row["period"], None))

            for user in users:
                if user["own"]:
                    for login_hash in logins.get(user["telegram_id"], ()):
                        sources.setdefault(login_hash, []).append((user["own"], user["access_period"], user["telegram_id"]))

            for user in users:
                if user["telegram_id"] != OWNER_ID:
                    offers = [source for login_hash in logins.get(user["telegram_id"], ())
                              for source in sources.get(login_hash, ()) if source[2] != user["telegram_id"]]
                    until, period, _ = max(offers, key=lambda source: source[0], default=(None, None, None))
                    notice = await _apply_term(conn, dict(user), until, period)
                    notices += [notice] if notice else []

    for notice in notices if notify_bot else ():
        try:
            await notify_bot(*notice)
        except Exception:
            logger.warning("Dastur: obuna haqida botda xabar yuborilmadi: %s", notice[0])


async def _apply_term(conn, user, until, paid_period):
    """Bitta Telegram: loginidagi obunani (until) beradi yoki kelgan manbasi yo'qolgan bo'lsa qaytarib oladi."""

    target, now, given = user["telegram_id"], _now(), user["until"]
    current = user["access_until"] or (FOREVER if user["access_period"] != "1w" else now)
    closed = False

    if given and (until is None or until < given - timedelta(minutes=1)):
        await conn.execute("DELETE FROM app_bot_terms WHERE telegram_id = $1", target)

        if user["status"] in ("approved", "left") and current > now:
            # O'zining avvalgi muddati va keyin botda qo'shilgan kunlari qoladi
            own = user["old_until"] if user["old_status"] == "approved" and user["old_until"] else now
            current = max(own, now) + user["extra"] + max(timedelta(0), current - given)
            closed = current <= now
            period = user["old_period"] or "1m"
            await conn.execute("""
                UPDATE users SET access_until = $2, access_period = $3, updated_at = NOW(),
                    status = CASE WHEN status = 'approved' AND $4 THEN 'expired' ELSE status END
                WHERE telegram_id = $1
            """, target, current, period, closed)
            closed = closed and user["status"] == "approved"
            user.update(access_until=current, access_period=period, status="expired" if closed else user["status"])

        user.update(until=None, extra=timedelta(0))

    if until and user["status"] in ("approved", "expired") and (user["status"] == "expired" or until > current):
        forever = until > now + timedelta(days=3650)
        period = "life" if forever else paid_period or "1m"

        if period == "1w":
            period = "week"       # admin bergan bir hafta — obuna, bepul sinov haftasi emas (access.WEEK)

        extra = max(timedelta(0), current - user["until"]) if user["until"] else timedelta(0)
        await conn.execute("""
            INSERT INTO app_bot_terms (telegram_id, until, old_status, old_until, old_period) VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (telegram_id) DO UPDATE SET until = EXCLUDED.until, extra = app_bot_terms.extra + $6
        """, target, until, user["status"], user["access_until"], user["access_period"], extra)
        await conn.execute("""
            UPDATE users SET status = 'approved', access_until = $2, access_period = $3,
                expiry_warned = FALSE, updated_at = NOW() WHERE telegram_id = $1
        """, target, None if forever else until, period)

        return target, user["language"], until

    return (target, user["language"], None) if closed else None


async def claim_bot_trial(telegram_id):
    """
    Botda bepul hafta endigina boshlangan (yoki shu hafta ichida ikkinchi sayt ulangan): u loginga bir marta beriladi.
    Login avval boshqa Telegram'da ishlatgan bo'lsa, o'sha hafta davom etadi yoki tugagan bo'ladi.
    Qaytaradi: tugash vaqti; None — bu bepul hafta emas.
    """

    await sync_bot_links()

    async with _lock("terms"), database.pool.acquire() as conn:
        async with conn.transaction():
            user = await conn.fetchrow("SELECT * FROM users WHERE telegram_id = $1 FOR UPDATE", telegram_id)

            if not user or user["status"] != "approved" or user["access_period"] != "1w" or not user["access_until"]:
                return None

            until = user["access_until"]

            for row in await conn.fetch("SELECT login_hash FROM app_bot_links WHERE telegram_id = $1", telegram_id):
                until = min(until, await conn.fetchval("""
                    INSERT INTO app_bot_trials (login_hash, until) VALUES ($1, $2)
                    ON CONFLICT (login_hash) DO UPDATE SET until = app_bot_trials.until RETURNING until
                """, row["login_hash"], user["access_until"]))

            if until < user["access_until"]:
                await conn.execute("""
                    UPDATE users SET access_until = $2, updated_at = NOW(),
                        status = CASE WHEN $2 <= NOW() THEN 'expired' ELSE status END WHERE telegram_id = $1
                """, telegram_id, until)

    return until


async def end_terms(telegram_id=None, user_id=None):
    """
    Admin obunani tugatdi (botdan yoki ilovadan): shu login(lar)dagi hamma Telegram va ilova hisobida birga tugaydi.
    Qaytaradi: botda muddati tugatilganlar [(telegram_id, til)] — xabar yuborish uchun. Egasiniki tugamaydi.
    """

    await sync_bot_links()

    async with _lock("terms"), database.pool.acquire() as conn:
        async with conn.transaction():
            hashes = {row["login_hash"] for row in await conn.fetch("""
                SELECT login_hash FROM app_bot_links WHERE telegram_id = $1
                UNION SELECT login_hash FROM app_accounts WHERE user_id = $2
            """, telegram_id, user_id)}
            users = [row["user_id"] for row in await conn.fetch(
                "SELECT DISTINCT user_id FROM app_accounts WHERE login_hash = ANY($1::text[])", list(hashes)
            )]
            users = list({*users, *([user_id] if user_id else [])})
            hashes |= {row["login_hash"] for row in await conn.fetch(
                "SELECT login_hash FROM app_accounts WHERE user_id = ANY($1::bigint[])", users
            )}
            people = [row["telegram_id"] for row in await conn.fetch(
                "SELECT DISTINCT telegram_id FROM app_bot_links WHERE login_hash = ANY($1::text[])", list(hashes)
            )]
            people = [person for person in {*people, *([telegram_id] if telegram_id else [])} if person != OWNER_ID]

            await _end_terms(conn, users, hashes)
            await conn.execute("DELETE FROM app_bot_terms WHERE telegram_id = ANY($1::bigint[])", people)
            await conn.execute("""
                UPDATE app_bot_trials SET until = LEAST(until, NOW()) WHERE login_hash = ANY($1::text[])
            """, list(hashes))
            # Botni tark etgan yoki qaytishini kutayotganlar: holati o'zgarmaydi, qolgan kunlari o'chadi
            await conn.execute("""
                UPDATE users SET access_until = NOW() WHERE telegram_id = ANY($1::bigint[]) AND status IN ('left', 'pending')
                    AND access_period IS NOT NULL AND (access_until IS NULL OR access_until > NOW())
            """, people)

            ended = [(row["telegram_id"], row["language"]) for row in await conn.fetch("""
                UPDATE users SET status = 'expired', access_until = NOW(), expiry_warned = TRUE, trial_closed = TRUE,
                    updated_at = NOW()
                WHERE telegram_id = ANY($1::bigint[]) AND status = 'approved' RETURNING telegram_id, COALESCE(language, 'uz') AS language
            """, people)]

    await push.notify(users)      # ilovadagi obunali eslatmalar ham to'xtasin

    return ended


async def wake_app(telegram_id):
    """Botda muddat berildi: shu login ilovada ham bo'lsa, telefon obunali eslatmalarni darhol rejalashtiradi."""

    await push.notify([row["user_id"] for row in await database.pool.fetch("""
        SELECT DISTINCT a.user_id FROM app_accounts a
        JOIN app_bot_links l ON l.site = a.site AND l.login_hash = a.login_hash WHERE l.telegram_id = $1
    """, telegram_id)])


async def _end_terms(conn, users, hashes=()):
    await conn.execute("""
        UPDATE app_users SET premium_until = NULL, trial_until = LEAST(trial_until, NOW()) WHERE id = ANY($1::bigint[])
    """, users)
    hashes = [*hashes, *(row["login_hash"] for row in await conn.fetch(
        "SELECT login_hash FROM app_accounts WHERE user_id = ANY($1::bigint[])", users
    ))]
    # user_id: hozir uzib qo'yilgan sayt qayta ulanganda ham muddat tiklanmasin
    await conn.execute(
        "DELETE FROM app_paid WHERE login_hash = ANY($1::text[]) OR user_id = ANY($2::bigint[])", hashes, users
    )
    await conn.execute(
        "UPDATE app_trials SET trial_until = LEAST(trial_until, NOW()) WHERE login_hash = ANY($1::text[])", hashes
    )


def paid_until(user):
    """Pullik tugash vaqti: ilovada berilgani yoki botdagi obuna — qaysi biri kechroq. Yo'q bo'lsa None."""

    return max((value for value in (user["premium_until"], user["bot_until"]) if value and value > _now()), default=None)


async def prices():
    saved = await database.pool.fetchval("SELECT value FROM app_settings WHERE key = 'prices'")

    return {**DEFAULT_PRICES, **(_json(saved) if saved else {})}


def is_premium(user):
    return user["trial_until"] > _now() or paid_until(user) is not None


async def save_login(user_id, site, username, password, lang, days, extra):
    """Muvaffaqiyatli kirish: hammasi bitta tranzaksiyada. Shu login avval ulangan bo'lsa — o'sha hisobga kiradi."""

    login_hash = _login_hash(site, username)

    async with database.pool.acquire() as conn:
        async with conn.transaction():
            owner = await conn.fetchval(
                "SELECT user_id FROM app_accounts WHERE site = $1 AND login_hash = $2 FOR UPDATE", site, login_hash
            )

            if user_id is None:
                user_id = owner

            # Bepul hafta har bir login uchun bir marta: hisob o'chirilsa ham sanasi eslab qolinadi
            trial = await conn.fetchval("""
                INSERT INTO app_trials (login_hash, trial_until) VALUES ($1, $2)
                ON CONFLICT (login_hash) DO UPDATE SET trial_until = app_trials.trial_until
                RETURNING trial_until
            """, login_hash, _now() + timedelta(days=TRIAL_DAYS))

            # Admin bergan (keyin to'langan) muddat ham: hisob o'chirilib, qayta ochilsa yo'qolmaydi
            paid = await conn.fetchval("SELECT paid_until FROM app_paid WHERE login_hash = $1", login_hash)

            if user_id is None:
                user_id = await conn.fetchval(
                    "INSERT INTO app_users (lang, trial_until) VALUES ($1, $2) RETURNING id", lang, trial
                )
            elif owner is not None and owner != user_id:
                # Parol to'g'ri: bu o'sha talabaning o'zi, sayt joriy hisobga ko'chadi
                await conn.execute("DELETE FROM app_accounts WHERE user_id = $1 AND site = $2", owner, site)

            await conn.execute("""
                UPDATE app_users SET lang = $2, last_seen = NOW(),
                    trial_until = LEAST(trial_until, $3),
                    premium_until = GREATEST(premium_until, $4)
                WHERE id = $1
            """, user_id, lang, trial, paid)
            await conn.execute("""
                INSERT INTO app_accounts (user_id, site, login_hash, encrypted_username, encrypted_password,
                                          extra, days, fetched_at, checked_at)
                VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7::jsonb, NOW(), NOW())
                ON CONFLICT (user_id, site) DO UPDATE SET
                    login_hash = EXCLUDED.login_hash, encrypted_username = EXCLUDED.encrypted_username,
                    encrypted_password = EXCLUDED.encrypted_password, extra = EXCLUDED.extra, days = EXCLUDED.days,
                    fetched_at = NOW(), checked_at = NOW(), auth_error = FALSE
            """, user_id, site, login_hash, encrypt_text(username), encrypt_text(password),
                json.dumps({**extra, "lang": lang}), json.dumps(days, ensure_ascii=False))

            # Pullik muddat hisob bilan yuradi: har bir sayt bo'yicha faqat HOZIR ulangan login pullik hisoblanadi
            premium = await conn.fetchval(
                "SELECT premium_until FROM app_users WHERE id = $1 AND premium_until > NOW()", user_id
            )

            if premium:
                period = await conn.fetchval(
                    "SELECT period FROM app_paid WHERE user_id = $1 OR login_hash = $2 ORDER BY paid_until DESC LIMIT 1",
                    user_id, login_hash,
                )
                await conn.execute(
                    "DELETE FROM app_paid WHERE user_id = $1 AND site = $2 AND login_hash <> $3", user_id, site, login_hash
                )
                await conn.execute("""
                    INSERT INTO app_paid (login_hash, paid_until, user_id, site, period) VALUES ($1, $2, $3, $4, $5)
                    ON CONFLICT (login_hash) DO UPDATE SET paid_until = EXCLUDED.paid_until, user_id = EXCLUDED.user_id,
                        site = EXCLUDED.site, period = EXCLUDED.period
                """, login_hash, premium, user_id, site, period)

            token = secrets.token_urlsafe(32)
            await conn.execute("INSERT INTO app_tokens (token_hash, user_id) VALUES ($1, $2)", _digest(token), user_id)

    try:
        await sync_terms()           # botda hozirgina ulangan bo'lsa, obunasi darhol ko'rinsin
    except Exception:
        logger.exception("Dastur: botdagi loginlar bilan solishtirilmadi")

    return user_id, token


def _lock(user_id):
    return _locks.setdefault(user_id, asyncio.Lock())


async def refresh_open(user_id, site, phone):
    """
    Ilova ochildi: sayt OPEN_WAIT soniyagacha kutiladi. Ulgurmasa True — yangilash fonda davom etadi, telefon saqlangan
    jadvalni ko'rsatib turadi va qayta so'raydi. Talaba ko'p bo'lsa ham ilova qotib qolmaydi.
    """

    key = (user_id, site)

    if key not in _opening:
        waiting = {"phone": phone}
        # Hamma birdan ochsa (dars boshlanishida), yaqinda o'qilgan jadval uchun saytga qayta borilmaydi
        age = FRESH_SECONDS if _queue[0] < BUSY_QUEUE else BUSY_FRESH_SECONDS
        task = asyncio.create_task(refresh_account(user_id, site, age, waiting))
        _opening[key] = (task, waiting)
        task.add_done_callback(lambda _: _opening.pop(key, None))
    else:
        task, waiting = _opening[key]

        if waiting["phone"] != phone:
            waiting["phone"] = None      # ikki telefon kutyapti: natija haqida ikkalasi ham xabar oladi

    try:
        done, _ = await asyncio.wait([task], timeout=OPEN_WAIT)
    except asyncio.CancelledError:
        waiting["phone"] = None
        raise

    if not done:
        # The phone got cached data and may close before the next poll.
        waiting["phone"] = None
        return True

    if task.exception():
        logger.error("Dastur: jadval yangilanmadi. ID: %s", user_id, exc_info=task.exception())

    return False


async def refresh_account(user_id, site, max_age_seconds, waiting=None, background=False):
    """Bitta saytni yangilaydi va o'zgarishlarni yozadi. Sayt o'qilmasa, saqlangan jadval joyida qoladi."""

    async with _lock((user_id, site)):
        row = await database.pool.fetchrow(
            "SELECT a.*, a.xmin::text AS row_version, u.lang FROM app_accounts a JOIN app_users u ON u.id = a.user_id WHERE user_id = $1 AND site = $2",
            user_id, site,
        )

        if not row or row["auth_error"]:
            return

        if row["fetched_at"] and (_now() - row["fetched_at"]).total_seconds() < max_age_seconds:
            return

        try:
            days, extra = await fetch_site(
                site, decrypt_text(row["encrypted_username"]), decrypt_text(row["encrypted_password"]),
                row["lang"], _json(row["extra"]), background,
            )
        except WrongPassword:
            await database.pool.execute(
                "UPDATE app_accounts SET auth_error = TRUE, checked_at = NOW() WHERE user_id = $1 AND site = $2 "
                "AND login_hash = $3 AND xmin::text = $4",
                user_id, site, row["login_hash"], row["row_version"],
            )
            return
        except ApiError:
            await database.pool.execute(
                "UPDATE app_accounts SET checked_at = NOW() WHERE user_id = $1 AND site = $2 "
                "AND login_hash = $3 AND xmin::text = $4", user_id, site, row["login_hash"], row["row_version"]
            )
            return

        old, monday = _json(row["days"]), _monday(_now().date()).isoformat()
        # Til almashganda fan va ustoz nomlari boshqa tilda keladi: bu jadval o'zgargani emas
        same_lang = site == "ru" or _json(row["extra"]).get("lang", row["lang"]) == row["lang"]
        extra = {**extra, "lang": row["lang"]}
        found = find_changes(old, days, _now()) if same_lang else []
        # Keyingi hafta bu safar o'qilmagan bo'lsa, oldingi ko'rinishi saqlanadi
        days = {**{key: {**value, "stale": True} for key, value in old.items() if key >= monday}, **days}

        async with database.pool.acquire() as conn:
            async with conn.transaction():
                updated = await conn.fetchval("""
                    UPDATE app_accounts SET days = $3::jsonb, extra = $4::jsonb, fetched_at = NOW(), checked_at = NOW()
                    WHERE user_id = $1 AND site = $2 AND login_hash = $5 AND xmin::text = $6 RETURNING TRUE
                """, user_id, site, json.dumps(days, ensure_ascii=False), json.dumps(extra), row["login_hash"], row["row_version"])

                if updated:   # shu orada hisob o'chirilgan bo'lishi mumkin
                    for day, data in found:
                        await conn.execute(
                            "INSERT INTO app_changes (user_id, day, data) VALUES ($1, $2, $3::jsonb)",
                            user_id, day, json.dumps(data, ensure_ascii=False),
                        )

        group_changed = any(_json(row["extra"]).get(key) != extra.get(key) for key in ("group", "link", "calendar_ids"))
        if updated and (found or group_changed or _plan(old) != _plan(days)):
            # Telefon xabarni o'zi ko'rsatadi va eslatmalarini yangi vaqtga ko'chiradi (so'ragan telefon javobdan biladi)
            await push.notify([user_id], urgent=bool(found), skip=(waiting or {}).get("phone"))


def _plan(days):
    """Eslatmalarga ta'sir qiladigan qismi: qaysi kuni, soat nechada, qaysi dars."""

    today = _now().date().isoformat()

    # A date can change from empty to annotated without any lesson moving.
    return {
        key: (day.get("holiday"), tuple(day.get("marks") or []), bool(day.get("stale")),
              [(lesson.get("time"), lesson.get("title"), lesson.get("course"), lesson.get("teacher"),
                lesson.get("start"), lesson.get("end")) for lesson in day["lessons"]])
        for key, day in days.items() if key >= today
    }


def _site_link(site, extra, lang):
    """Darsga kirish sahifasi. Sayt manzili o'zgarsa, ilovani yangilamasdan shu yerdan almashadi."""

    if site == "uz":
        return f"{portal_http.BASE_URL}/{portal_http._lang(lang)}/profile/my-online-lessons"

    return extra.get("link") or f"{moodle_portal.BASE_URL}/my/"


def _combined_days(accounts, monday, lang):
    days = {}
    for account in accounts:
        for key, day in _json(account["days"]).items():
            if date.fromisoformat(key) < monday:
                continue
            target = days.setdefault(key, {"date": key, "lessons": [], "holiday": None, "marks": [], "perSite": {}})
            # A missing platform is different from an explicitly empty timetable.
            target["perSite"][account["site"]] = {
                "marks": day["marks"], "stale": bool(day.get("stale")),
            }
            for lesson in day["lessons"]:
                title = course_title(lesson["title"], lesson.get("course"))
                target["lessons"].append({**lesson, "title": title})
            if day["holiday"] is not None:
                target["holiday"] = day["holiday"]
            target["marks"] += [mark for mark in day["marks"] if mark not in target["marks"]]

    for day in days.values():
        # Dam olish kuni faqat birinchi platformaga tegishli.
        if day["holiday"] is not None and day["lessons"]:
            default = "Выходной" if lang == "ru" else "Dam olish kuni"
            day["marks"].append("UZ · " + (day["holiday"] or default))
            day["holiday"] = None
        day["lessons"].sort(key=lambda lesson: (lesson["start"] or "9", lesson["title"]))
    return days


async def _inbox(user_id):
    # Only an explicitly public announcement may appear on a locked screen.
    # Neither private replies nor older broadcasts expose their text by default.
    row = await database.pool.fetchrow("""
        SELECT COUNT(*) AS count, COALESCE(MAX(id), 0) AS last,
               MAX(id) FILTER (WHERE NOT broadcast) AS reply,
               MAX(id) FILTER (WHERE broadcast) AS announcement,
               (SELECT CASE WHEN show_preview THEN left(body, 181) END
                  FROM app_messages
                 WHERE user_id = $1 AND from_admin AND broadcast AND seen_at IS NULL
                 ORDER BY id DESC LIMIT 1) AS preview
        FROM app_messages WHERE user_id = $1 AND from_admin AND seen_at IS NULL
    """, user_id)
    result = {"unread": row["count"], "last": row["last"]}
    if row["announcement"]:
        result["announcement"] = row["announcement"]
        result["reply"] = row["reply"] or 0
        if row["preview"]:
            text = row["preview"]
            result["preview"] = text[:180].rstrip() + ("…" if len(text) > 180 else "")
    return result


async def build_state(user_id):
    user = await database.pool.fetchrow(_USER, user_id)
    accounts = await database.pool.fetch("SELECT * FROM app_accounts WHERE user_id = $1 ORDER BY site DESC", user_id)
    premium = is_premium(user)
    days = _combined_days(accounts, _monday(_now().date()), user["lang"])

    rows = await database.pool.fetch("""
        SELECT id, day, data, created_at FROM app_changes
        WHERE user_id = $1 AND created_at > NOW() - INTERVAL '3 days' ORDER BY id DESC LIMIT 20
    """, user_id) if premium else []

    inbox = await _inbox(user_id)
    until = max(user["trial_until"], paid_until(user) or user["trial_until"])

    return {
        "now": _now().isoformat(),
        "lang": user["lang"],
        "premium": premium,
        "trial": premium and paid_until(user) is None,
        "until": until.isoformat() if premium else None,
        "sites": [{
            "site": account["site"],
            "updated": account["fetched_at"].isoformat() if account["fetched_at"] else None,
            "problem": "password" if account["auth_error"] else (
                "site_down" if account["checked_at"] and account["fetched_at"]
                and account["checked_at"] > account["fetched_at"] else None
            ),
            "group": _json(account["extra"]).get("group", ""),
            "link": _site_link(account["site"], _json(account["extra"]), user["lang"]),
        } for account in accounts],
        "days": [days[key] for key in sorted(days)],
        "changes": [
            {"id": row["id"], "day": row["day"].isoformat(), "at": row["created_at"].isoformat(), **_json(row["data"])}
            for row in rows
        ],
        "messages": inbox,
        "prices": await prices(),
    }


# ==========================================
# 5. SO'ROVLAR
# ==========================================

async def _user(request, required=True):
    header = request.headers.get("Authorization", "")
    token = header[7:].strip() if header.startswith("Bearer ") else ""

    if token:
        user_id = await database.pool.fetchval("SELECT user_id FROM app_tokens WHERE token_hash = $1", _digest(token))

        if user_id is not None:
            return user_id

    if required or token:
        raise ApiError(401, "signed_out")

    return None


def _ip(request):
    # Railway proksisi haqiqiy manzilni oxirgi bo'lib qo'shadi; mijoz o'zi yozgan boshidagilarga ishonilmaydi
    return (request.headers.get("X-Forwarded-For", "").split(",")[-1].strip() or request.remote or "")


async def _fails(key):
    return await database.pool.fetchval(
        "SELECT COUNT(*) FROM app_login_failures WHERE key = $1 AND failed_at > NOW() - make_interval(mins => $2)",
        key, LOGIN_WINDOW_MINUTES,
    )


async def login(request):
    user_id = await _user(request, required=False)

    try:
        body = await request.json()
        site, username, password = body["site"], body["username"].strip(), body["password"]
        lang = body.get("lang") if body.get("lang") in ("uz", "ru") else "uz"
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ApiError(400, "bad_request")

    if site not in SITES or not isinstance(password, str) or not 0 < len(username) <= 255 or not 0 < len(password) <= 1024:
        raise ApiError(400, "bad_request")

    keys = {f"login:{_login_hash(site, username)}": LOGIN_FAILS, f"ip:{_digest(_ip(request))}": LOGIN_FAILS_IP}

    for key, limit in keys.items():
        if await _fails(key) >= limit:
            raise ApiError(429, "too_many")

    try:
        days, extra = await fetch_site(site, username, password, lang)
    except WrongPassword:
        await database.pool.executemany("INSERT INTO app_login_failures (key) VALUES ($1)", [(key,) for key in keys])
        raise ApiError(403, "wrong_password")

    if await database.pool.fetchval("SELECT TRUE FROM app_blocked WHERE login_hash = $1", _login_hash(site, username)):
        raise ApiError(403, "blocked")

    user_id, token = await save_login(user_id, site, username, password, lang, days, extra)
    logger.info("Dastur: %s sayti ulandi. ID: %s", site, user_id)

    # Admin telefonida ikkinchi sayt ulansa (yangi token), admin ruxsati saqlanadi
    old = request.headers.get("Authorization", "")[7:].strip()

    if old:
        await database.pool.execute(
            "UPDATE app_admins SET token_hash = $1 WHERE token_hash = $2",
            _digest(token), _digest(old),
        )

    return web.json_response({"token": token, "state": await _state_for(user_id, _digest(token), request)})


def _legacy_changes(items):
    """Eski ilova changed maydonini bilmaydi. Fan almashganda eski formatni saqlaymiz."""
    for change in items:
        for item in change.pop("changed", []):
            if item.get("teacher"):
                continue  # Eski ilovada ustoz yangilanadi, soxta bekor qilish chiqmasin.
            change["removed"].append({"time": item["time"], "title": item["from"]})
            change["added"].append({"time": item["time"], "title": item["title"]})
    return [c for c in items if c["added"] or c["removed"] or c["moved"] or c.get("holiday") is not None]


async def _state_for(user_id, token_hash, request):
    """Talaba holati; admin telefonida javob kutayotganlar soni ham."""

    result = await build_state(user_id)
    if request.query.get("changes") != "2":
        result["changes"] = _legacy_changes(result["changes"])

    if await database.pool.fetchval("SELECT TRUE FROM app_admins WHERE token_hash = $1", token_hash):
        row = await database.pool.fetchrow(f"""
            SELECT (SELECT COUNT(*) FROM app_users u WHERE {_WAITING}) AS waiting,
                   (SELECT COALESCE(MAX(id), 0) FROM app_messages WHERE NOT from_admin) AS last
        """)
        result["admin"] = {"waiting": row["waiting"], "last": row["last"]}

    return result


async def state(request):
    user_id = await _user(request)
    lang = request.query.get("lang")

    await database.pool.execute(
        "UPDATE app_users SET last_seen = NOW(), lang = COALESCE($2, lang) WHERE id = $1",
        user_id, lang if lang in ("uz", "ru") else None,
    )

    if request.query.get("refresh") == "1":
        phone = _digest(request.headers["Authorization"][7:].strip())
        pending = any(await asyncio.gather(*(refresh_open(user_id, site, phone) for site in SITES)))
    else:
        pending = False

    result = await _state_for(user_id, _digest(request.headers["Authorization"][7:].strip()), request)

    return web.json_response({**result, "pending": True} if pending else result)


async def push_token(request):
    """Ilova shu telefonning Firebase manzilini beradi."""

    await _user(request)

    try:
        value = (await request.json())["token"]
    except (ValueError, KeyError, TypeError):
        raise ApiError(400, "bad_request")

    if not isinstance(value, str) or not re.fullmatch(r"[\w:.%-]{20,1000}", value):
        raise ApiError(400, "bad_request")

    await push.save_token(_digest(request.headers["Authorization"][7:].strip()), value)

    return web.json_response({"ok": True})


async def results(request):
    user_id = await _user(request)
    user = await database.pool.fetchrow(_USER, user_id)

    if not is_premium(user):
        raise ApiError(402, "premium")

    row = await database.pool.fetchrow(
        "SELECT * FROM app_accounts WHERE user_id = $1 AND site = 'uz'", user_id
    )

    if not row:
        raise ApiError(404, "no_uz_site")   # rus platformasida bunday hisobot yo'q

    async with _lock((user_id, "results")):
        saved = await database.pool.fetchrow("SELECT data, fetched_at FROM app_results WHERE user_id = $1", user_id)
        max_age = FRESH_SECONDS if request.query.get("refresh") == "1" else RESULTS_MINUTES * 60
        problem = None

        if not saved or (_now() - saved["fetched_at"]).total_seconds() > max_age:
            try:
                if row["auth_error"] or portal.site_is_down():
                    raise ApiError(503, "site_down")

                async with _site_slots, asyncio.timeout(SITE_TIMEOUT):
                    pages = await asyncio.to_thread(
                        _fetch_results_sync, decrypt_text(row["encrypted_username"]), decrypt_text(row["encrypted_password"])
                    )

                data = build_results(pages, _now().date())

                partial = any(value is None for value in data.values())
                if saved:   # hozir o'qilmagan bo'lim o'rnida oldingisi qoladi
                    old = _json(saved["data"])
                    data = {key: old.get(key) if value is None else value for key, value in data.items()}

                if partial:
                    data["partial"] = True

                saved = await database.pool.fetchrow("""
                    INSERT INTO app_results (user_id, data, fetched_at) VALUES ($1, $2::jsonb, NOW())
                    ON CONFLICT (user_id) DO UPDATE SET data = EXCLUDED.data, fetched_at = NOW()
                    RETURNING data, fetched_at
                """, user_id, json.dumps(data, ensure_ascii=False))
            except Exception as error:
                if not isinstance(error, ApiError):
                    logger.warning("Dastur: natijalar o'qilmadi: %s", type(error).__name__)
                if not saved:
                    raise ApiError(503, "site_down") from error
                problem = "site_down"

    data = _json(saved["data"])
    if data.pop("partial", False):
        problem = problem or "site_down"
    return web.json_response({
        **data, "updated": saved["fetched_at"].isoformat(), "problem": problem,
    })


async def logout(request):
    await _user(request)
    await database.pool.execute(
        "DELETE FROM app_tokens WHERE token_hash = $1", _digest(request.headers["Authorization"][7:].strip())
    )

    return web.json_response({"ok": True})


async def remove_site(request):
    user_id, site = await _user(request), request.match_info["site"]

    await database.pool.execute("DELETE FROM app_accounts WHERE user_id = $1 AND site = $2", user_id, site)

    if site == "uz":
        await database.pool.execute("DELETE FROM app_results WHERE user_id = $1", user_id)

    return web.json_response(await _state_for(user_id, _digest(request.headers["Authorization"][7:].strip()), request))


async def _messages(user_id):
    """Oxirgi 100 ta xabar; talaba ochgani uchun admin javoblari o'qilgan bo'ladi."""

    await database.pool.execute(
        "UPDATE app_messages SET seen_at = NOW() WHERE user_id = $1 AND from_admin AND seen_at IS NULL", user_id
    )
    rows = await database.pool.fetch(
        "SELECT id, from_admin, body, created_at FROM app_messages WHERE user_id = $1 ORDER BY id DESC LIMIT 100", user_id
    )

    return {"messages": [
        {"id": row["id"], "admin": row["from_admin"], "text": row["body"], "at": row["created_at"].isoformat()}
        for row in reversed(rows)
    ]}


async def messages(request):
    return web.json_response(await _messages(await _user(request)))


async def send_message(request):
    user_id = await _user(request)

    try:
        text = (await request.json())["text"].strip().replace("\x00", "")
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ApiError(400, "bad_request")

    if not 0 < len(text) <= MESSAGE_LIMIT:
        raise ApiError(400, "bad_request")

    async with _lock((user_id, "messages")):
        sent = await database.pool.fetchval(
            "SELECT COUNT(*) FROM app_messages WHERE user_id = $1 AND NOT from_admin "
            "AND created_at > NOW() - INTERVAL '1 hour'", user_id
        )

        if sent >= MESSAGES_PER_HOUR:
            raise ApiError(429, "too_many_messages")

        await database.pool.execute(
            "INSERT INTO app_messages (user_id, from_admin, body) VALUES ($1, FALSE, $2)", user_id, text
        )

    await push.notify_admins()

    if notify_admin:
        try:
            await notify_admin(user_id, text)
        except Exception:
            # Xabar bazada: admin uni «📱 Ilova» → «💬 Murojaatlar» da baribir ko'radi
            logger.exception("Dastur: talaba xabari Telegram'ga yetkazilmadi. ID: %s", user_id)

    return web.json_response(await _messages(user_id))


async def remove_account(request):
    """Login-parol, jadval, natijalar va barcha tokenlar o'chadi (faqat bepul hafta sanasi, xeshda, qoladi)."""

    await database.pool.execute("DELETE FROM app_users WHERE id = $1", await _user(request))

    return web.json_response({"ok": True})


async def health(request):
    return web.json_response({"ok": True})


@web.middleware
async def errors(request, handler):
    try:
        return await handler(request)
    except ApiError as error:
        return web.json_response({"error": error.code}, status=error.status)
    except web.HTTPException as error:
        return web.json_response({"error": "not_found" if error.status == 404 else "bad_request"}, status=error.status)
    except Exception:
        logger.exception("Dastur: so'rovda kutilmagan xato (%s)", request.path)
        return web.json_response({"error": "server"}, status=500)


# ==========================================
# 6. FONDA TEKSHIRISH
# ==========================================

async def background_round():
    """
    Premium talabalarning jadvalini kunduzi har soatda tekshiradi («Jadval o'zgardi» uchun). Bepul foydalanuvchining
    jadvali dasturni ochganda yangilanadi. BACKGROUND_PARALLEL tadan: universitet saytiga bir vaqtda ko'p so'rov ketmaydi.
    """

    rows = await database.pool.fetch("""
        SELECT a.user_id, a.site FROM app_accounts a JOIN app_users u ON u.id = a.user_id
        WHERE NOT a.auth_error
          AND NOT EXISTS (SELECT 1 FROM app_blocked x WHERE x.login_hash = a.login_hash)
          AND (u.trial_until > NOW() OR u.premium_until > NOW() OR """ + _BOT_UNTIL + """ IS NOT NULL)
          AND u.last_seen > NOW() - make_interval(days => $1)
          AND COALESCE(a.checked_at, '-infinity') < NOW() - make_interval(mins => $2)
        ORDER BY a.checked_at NULLS FIRST LIMIT 200
    """, ACTIVE_DAYS, BACKGROUND_MINUTES)

    queue = iter(rows)

    async def worker():
        for row in queue:
            if row["site"] == "uz" and portal.site_is_down():
                continue

            try:
                await refresh_account(row["user_id"], row["site"], BACKGROUND_MINUTES * 60 - 30, background=True)
            except Exception:
                logger.exception("Dastur: fonda tekshirib bo'lmadi. ID: %s", row["user_id"])

            await asyncio.sleep(0.5)

    await asyncio.gather(*(worker() for _ in range(BACKGROUND_PARALLEL)))

    return len(rows)


async def schedules_loop():
    """Soatlik tekshiruv alohida: talaba ko'p bo'lib cho'zilsa ham, obunalarni moslash (background_loop) kutmaydi."""

    while True:
        count = 0

        try:
            if _now().hour in BACKGROUND_HOURS:
                count = await background_round()
        except Exception:
            logger.exception("Dastur: soatlik tekshiruvda xato")

        await asyncio.sleep(5 if count >= 200 else 60)


async def background_loop():
    while True:
        try:
            await sync_terms()

            await database.pool.execute("DELETE FROM app_changes WHERE created_at < NOW() - INTERVAL '30 days'")
            await database.pool.execute("DELETE FROM app_login_failures WHERE failed_at < NOW() - INTERVAL '1 day'")
        except Exception:
            logger.exception("Dastur: fon tsiklida xato")

        await asyncio.sleep(120)


# ==========================================
# 7. ADMIN UCHUN (botdagi «📱 Ilova» bo'limi va mobile_admin.py ishlatadi)
# ==========================================

_PAID = f"(COALESCE(u.premium_until > NOW(), FALSE) OR {_BOT_UNTIL} IS NOT NULL)"
_TRIAL = f"(NOT {_PAID} AND u.trial_until > NOW())"
_WAITING = """COALESCE((SELECT NOT m.from_admin FROM app_messages m WHERE m.user_id = u.id AND NOT m.broadcast ORDER BY m.id DESC LIMIT 1), FALSE)"""
_BLOCKED = """EXISTS (SELECT 1 FROM app_blocked x JOIN app_accounts xa ON xa.login_hash = x.login_hash WHERE xa.user_id = u.id)"""
_USER_KINDS = {"all": "TRUE", "paid": _PAID, "trial": _TRIAL, "free": f"NOT {_PAID} AND NOT {_TRIAL}", "waiting": _WAITING,
               "blocked": _BLOCKED}


async def admin_ready():
    """Dastur jadvallari yaratilganmi (MOBILE_API hech qachon yoqilmagan bo'lsa — yo'q)."""

    return bool(await database.pool.fetchval("SELECT to_regclass('app_messages') IS NOT NULL"))


async def _admin_rows(where, *args):
    """Talabalar: saytdagi ismi, loginlari va guruhi bilan. Parol hech qachon qaytarilmaydi."""

    users = await database.pool.fetch(f"""
        SELECT u.*, {_BOT_UNTIL} AS bot_until, {_PAID} AS paid, {_TRIAL} AS trial, {_WAITING} AS waiting,
               {_BLOCKED} AS blocked FROM app_users u {where}
    """, *args)
    accounts = await database.pool.fetch(
        "SELECT user_id, site, login_hash, encrypted_username, extra, auth_error, fetched_at FROM app_accounts "
        "WHERE user_id = ANY($1::bigint[]) ORDER BY site DESC", [user["id"] for user in users]
    )
    result = []

    for user in users:
        sites = []

        for account in accounts:
            if account["user_id"] != user["id"]:
                continue

            try:
                login = decrypt_text(account["encrypted_username"])
            except (RuntimeError, ValueError):
                login = "—"

            extra = _json(account["extra"])
            sites.append({"site": account["site"], "login": login, "name": extra.get("name") or "",
                          "group": extra.get("group") or "", "auth_error": account["auth_error"],
                          "fetched_at": account["fetched_at"], "login_hash": account["login_hash"]})

        # Ismning to'liqrog'i (rus platformasida odatda familiyasi bilan)
        name = max((site["name"] for site in sites), key=lambda value: len(value.split()), default="")
        result.append({**dict(user), "sites": sites, "name": name or next((site["login"] for site in sites), "")})

    return result


async def admin_list(kind, offset, limit):
    condition = _USER_KINDS.get(kind, "TRUE")
    total = await database.pool.fetchval(f"SELECT COUNT(*) FROM app_users u WHERE {condition}")
    rows = await _admin_rows(f"WHERE {condition} ORDER BY u.created_at DESC, u.id DESC OFFSET $1 LIMIT $2", offset, limit)

    return rows, total


async def admin_find(query, limit=20):
    """Ism, login yoki ID bo'yicha (login shifrlangan, shuning uchun hammasi ochib solishtiriladi)."""

    wanted = query.strip().lstrip("#").lower()

    if not wanted:
        return []

    return [
        row for row in await _admin_rows("ORDER BY u.created_at DESC")
        if str(row["id"]) == wanted
        or any(wanted in site["login"].lower() or wanted in site["name"].lower() for site in row["sites"])
    ][:limit]


async def admin_user(user_id):
    await sync_bot_links()
    rows = await _admin_rows("WHERE u.id = $1", user_id)

    if not rows:
        return None

    row = rows[0]
    row["telegram"] = await _telegram_of(row["sites"])

    return row


async def _telegram_of(sites):
    """Shu universitet logini bilan botga ham ulangan odam(lar)."""

    return [dict(row) for row in await database.pool.fetch(f"""
        SELECT DISTINCT b.telegram_id, b.full_name, b.username, b.status, b.access_until, {_BOT_TERM} AS active
        FROM app_bot_links l JOIN users b ON b.telegram_id = l.telegram_id
        WHERE l.login_hash = ANY($1::text[]) ORDER BY b.telegram_id
    """, [site["login_hash"] for site in sites])]


async def admin_stats():
    row = await database.pool.fetchrow(f"""
        SELECT COUNT(*) AS total,
               COUNT(*) FILTER (WHERE u.created_at >= $1) AS new_today,
               COUNT(*) FILTER (WHERE u.last_seen >= $1) AS seen_today,
               COUNT(*) FILTER (WHERE u.last_seen >= NOW() - INTERVAL '7 days') AS seen_week,
               COUNT(*) FILTER (WHERE {_PAID}) AS paid,
               COUNT(*) FILTER (WHERE {_TRIAL}) AS trial,
               COUNT(*) FILTER (WHERE {_WAITING}) AS waiting,
               COUNT(*) FILTER (WHERE {_BLOCKED}) AS blocked
        FROM app_users u
    """, _now().replace(hour=0, minute=0, second=0, microsecond=0))
    sites = await database.pool.fetch("""
        SELECT site, COUNT(*) AS count, COUNT(*) FILTER (WHERE auth_error) AS broken FROM app_accounts GROUP BY site
    """)

    return {**dict(row), "sites": {item["site"]: item["count"] for item in sites},
            "broken": sum(item["broken"] for item in sites), "push": push.enabled(), "phones": await push.phones()}


async def admin_grant(user_id, period):
    """
    Premium berish (to'lov ham shuni chaqiradi): bepul hafta, ilovadagi yoki botdagi muddat tugamagan bo'lsa,
    shuning ustiga qo'shiladi. Botda shu login ulangan bo'lsa, u yerda ham ochiladi.
    """

    async with database.pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SELECT 1 FROM app_users WHERE id = $1 FOR UPDATE", user_id)
            user = await conn.fetchrow(_USER, user_id)

            if not user:
                return None

            current = max(filter(None, (user["trial_until"], user["premium_until"], user["bot_until"])))
            until = access.compute_until(period, _now(), current) or _now() + timedelta(days=36500)

            await conn.execute("UPDATE app_users SET premium_until = $2 WHERE id = $1", user_id, until)
            await conn.execute("""
                INSERT INTO app_paid (login_hash, paid_until, user_id, site, period)
                SELECT login_hash, $2, user_id, site, $3 FROM app_accounts WHERE user_id = $1
                ON CONFLICT (login_hash) DO UPDATE SET paid_until = EXCLUDED.paid_until, user_id = EXCLUDED.user_id,
                    site = EXCLUDED.site, period = EXCLUDED.period
            """, user_id, until, period)

    await sync_terms()
    await push.notify([user_id])

    return until


async def admin_messages(user_id, limit=10):
    rows = await database.pool.fetch(
        "SELECT id, from_admin, body, created_at, seen_at, broadcast FROM app_messages WHERE user_id = $1 ORDER BY id DESC LIMIT $2",
        user_id, limit,
    )

    return list(reversed(rows))


async def admin_reply(user_id, text):
    """Javob ilovadagi suhbatga tushadi. False — talaba hisobini o'chirgan."""

    sent = bool(await database.pool.fetchval("""
        INSERT INTO app_messages (user_id, from_admin, body)
        SELECT id, TRUE, $2 FROM app_users WHERE id = $1 RETURNING TRUE
    """, user_id, text))

    if sent:
        await push.notify([user_id])

    return sent


def create_app():
    import mobile_admin       # u ham shu modulni import qiladi

    app = web.Application(middlewares=[errors], client_max_size=16 * 1024)
    app.add_routes([
        web.get("/app/health", health),
        web.post("/app/login", login),
        web.get("/app/state", state),
        web.get("/app/results", results),
        web.get("/app/messages", messages),
        web.post("/app/messages", send_message),
        web.post("/app/push", push_token),
        web.post("/app/logout", logout),
        web.delete("/app/site/{site}", remove_site),
        web.delete("/app/account", remove_account),
        *mobile_admin.routes(),
    ])

    return app


async def run():
    """Server ishlayotguncha turadi. Xato bo'lsa — faqat jurnalga yoziladi, bot ishlayveradi."""

    runner = None

    try:
        await prepare()
        logger.info("Ilovaga push: %s.", "yoqilgan" if push.load_key() else "o'chiq (FIREBASE_KEY yo'q yoki noto'g'ri)")
        runner = web.AppRunner(create_app(), access_log=None)
        await runner.setup()
        port = int(os.getenv("PORT") or 8080)
        await web.TCPSite(runner, "0.0.0.0", port).start()
        logger.info("Mobil dastur serveri ishga tushdi (port %s).", port)
        await asyncio.gather(background_loop(), schedules_loop())
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Mobil dastur serveri ishga tushmadi. Bot ishlashda davom etadi.")
    finally:
        if runner:
            await runner.cleanup()
