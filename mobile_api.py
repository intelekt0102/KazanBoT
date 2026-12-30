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

import changes as change_rules
import database
import moodle_portal
import monitoring
import portal
import portal_http
from schedule import TZ, day_index, lesson_bounds, lesson_title_and_teacher, parse_schedule
from security import decrypt_text, encrypt_text

logger = logging.getLogger(__name__)

SITES = ("uz", "ru")
TRIAL_DAYS = 7
FRESH_SECONDS = 60            # shundan yangi ma'lumot qayta so'ralmaydi (ketma-ket pastga tortishdan himoya)
BACKGROUND_MINUTES = 60       # dastur yopiq bo'lganda tekshirish oralig'i (kunduzi)
BACKGROUND_HOURS = range(7, 23)
ACTIVE_DAYS = 14              # shuncha kun ochilmagan dastur uchun fonda tekshirilmaydi
RESULTS_MINUTES = 30
LOGIN_FAILS = 5
LOGIN_FAILS_IP = 30
LOGIN_WINDOW_MINUTES = 30
SITE_TIMEOUT = 75

_locks = {}                   # user_id -> Lock: bitta talaba uchun saytga bir vaqtda bitta kirish
_site_slots = asyncio.Semaphore(5)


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
CREATE TABLE IF NOT EXISTS app_tokens (
    token_hash TEXT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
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
    identity = lesson.get("lesson_id") or f"{lesson.get('time')}|{title}"

    return {
        "id": hashlib.sha1(f"{site}|{day}|{identity}".encode()).hexdigest()[:14],
        "site": site,
        "time": f"{start:%H:%M}" if start else str(lesson.get("time") or ""),
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if exact else None,   # 1-saytda tugash vaqti yo'q — taxmin qilib ko'rsatilmaydi
        "title": title,
        "course": lesson.get("course") or "",
        "teacher": teacher or "",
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

        target["marks"] += [mark["name"] for mark in item.get("marks") or [] if mark.get("name")]

    return days


def _fetch_kiu_sync(username, password, lang):
    """Bitta kirish bilan ikki hafta."""

    opener = portal_http._new_opener()
    current = portal_http._login_sync(opener, username, password, lang)

    try:
        following = portal_http._open(opener, portal_http.schedule_url(lang, 1))
    except OSError:
        following = None

    return current, following


async def fetch_uz(username, password, lang):
    monday = _monday(_now().date())

    if portal.site_is_down():
        raise ApiError(503, "site_down")

    try:
        current, following = await asyncio.to_thread(_fetch_kiu_sync, username, password, lang)
        portal._note_site(True)
    except portal_http.HttpLoginFailed:
        # Parol xatosini aynan shu yo'l aniqlaydi (kerak bo'lsa brauzer bilan)
        try:
            current, following = await portal.get_portal_schedule(username, password, lang), None
        except portal.PortalAuthenticationError as error:
            raise WrongPassword from error

    days = _week_days(parse_schedule(current), monday, "uz")

    if following:
        try:
            days.update(_week_days(parse_schedule(following), monday + timedelta(days=7), "uz"))
        except ValueError:
            logger.warning("Dastur: keyingi hafta sahifasi o'qilmadi")

    return days, {}


async def fetch_ru(username, password, lang, extra):
    now = _now()
    monday = _monday(now.date())

    try:
        if extra.get("calendar_ids"):
            try:
                events = await moodle_portal.fetch_events(extra["calendar_ids"], now)
            except moodle_portal.MoodleError:
                extra = {}   # guruh kalendari almashgan bo'lishi mumkin: saytdan qayta topiladi

        if not extra.get("calendar_ids"):
            info, events = await moodle_portal.connect(username, password, now)
            extra = {"calendar_ids": info["calendar_ids"], "group": ", ".join(g["name"] for g in info["groups"])}
    except moodle_portal.MoodleAuthenticationError as error:
        raise WrongPassword from error

    days = {}

    for week in (0, 1):
        days.update(_week_days(
            moodle_portal.build_week(events, now, week, lang), monday + timedelta(weeks=week), "ru"
        ))

    return days, extra


async def fetch_site(site, username, password, lang, extra=None):
    async with _site_slots:
        try:
            async with asyncio.timeout(SITE_TIMEOUT):
                if site == "uz":
                    return await fetch_uz(username, password, lang)

                return await fetch_ru(username, password, lang, dict(extra or {}))
        except (WrongPassword, ApiError):
            raise
        except Exception as error:
            logger.warning("Dastur: %s sayti o'qilmadi: %s", site, type(error).__name__)
            raise ApiError(503, "site_down") from error


# ==========================================
# 2. O'ZGARISHLAR
# ==========================================

def find_changes(old, new, now):
    """Bugundan boshlab, ikkala tekshiruvda ham KO'RILGAN kunlar solishtiriladi (qoidalar — changes.diff_day)."""

    result = []

    for key in sorted(new):
        day = date.fromisoformat(key)

        if day < now.date() or key not in old:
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
            "holiday": diff["holiday"],
        }))

    return result


# ==========================================
# 3. NATIJALAR: amaliy darslar, imtihonlar, muddatlar
# ==========================================

def parse_exams(html):
    """/profile/exam-results: bo'limlar («Oraliq nazorat», «Yakuniy imtihon») va jadvallar."""

    sections = []

    for section in BeautifulSoup(html, "html.parser").select(".exam-results-section"):
        heading = section.select_one("h4")
        rows = []

        for row in section.select("table.exam-results-table tr"):
            cells = [cell.get_text(" ", strip=True) for cell in row.find_all("td")]

            if len(cells) < 7:
                continue

            rows.append({"name": cells[1], "score": cells[3], "need": cells[4], "date": cells[5], "state": cells[6]})

        sections.append({"name": heading.get_text(" ", strip=True) if heading else "", "items": rows})

    return sections


_MONTHS = {
    "yanvar": 1, "fevral": 2, "mart": 3, "aprel": 4, "may": 5, "iyun": 6, "iyul": 7,
    "avgust": 8, "sentyabr": 9, "oktyabr": 10, "noyabr": 11, "dekabr": 12,
}
_DATES_RE = re.compile(rf"(\d{{1,2}})\s*(?:-\s*(\d{{1,2}}))?\s*-?\s*({'|'.join(_MONTHS)})", re.I)
_CONTROL_RE = re.compile(r"^(\d)\s*-\s*oraliq\s+nazorat|^(yakuniy)\s+nazorat", re.I)
_ITEM_RE = re.compile(r"^\d\s*\.\s*(onlayn\s+test|jonli\s+imtihon|qayta\s+topshirish)", re.I)
_KINDS = {"onlayn": "test", "jonli": "oral", "qayta": "retake"}


def parse_deadlines(html, today):
    """
    /profile/lesson-deadlines oddiy matn: «2-oraliq nazorati: 1.Onlayn Test: 14-15-fevral».
    Yil yozilmagan — o'quv yili (sentyabrdan) bo'yicha topiladi. Tanilmagan qator tashlab ketiladi.
    """

    first_year = today.year if today.month >= 9 else today.year - 1
    control, result = None, []

    for line in BeautifulSoup(html, "html.parser").get_text("\n").splitlines():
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

async def prepare():
    async with database.pool.acquire() as conn:
        await conn.execute(SCHEMA)


async def bot_premium_until(site, username):
    """
    Shu login bilan BOTDA pullik muddati bor talaba dasturda ham Premium: ikki marta to'lamaydi.
    (Bepul hafta — 1w — hisobga olinmaydi.) Umrbod — 100 yil.
    """

    table = "student_credentials" if site == "uz" else "moodle_accounts"
    rows = await database.pool.fetch(f"""
        SELECT c.encrypted_username, u.access_until
        FROM {table} c JOIN users u ON u.telegram_id = c.telegram_id
        WHERE u.status = 'approved' AND u.access_period IS DISTINCT FROM '1w'
          AND (u.access_until IS NULL OR u.access_until > NOW())
    """)
    wanted, best = username.strip().lower(), None

    for row in rows:
        try:
            if decrypt_text(row["encrypted_username"]).strip().lower() != wanted:
                continue
        except (RuntimeError, ValueError):
            continue

        until = row["access_until"] or _now() + timedelta(days=36500)
        best = max(best, until) if best else until

    return best


def is_premium(user):
    now = _now()

    return user["trial_until"] > now or bool(user["premium_until"] and user["premium_until"] > now)


async def save_login(user_id, site, username, password, lang, days, extra):
    """Muvaffaqiyatli kirish: hammasi bitta tranzaksiyada. Shu login avval ulangan bo'lsa — o'sha hisobga kiradi."""

    login_hash = _login_hash(site, username)
    bot_until = await bot_premium_until(site, username)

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
            """, user_id, lang, trial, bot_until)
            await conn.execute("""
                INSERT INTO app_accounts (user_id, site, login_hash, encrypted_username, encrypted_password,
                                          extra, days, fetched_at, checked_at)
                VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7::jsonb, NOW(), NOW())
                ON CONFLICT (user_id, site) DO UPDATE SET
                    login_hash = EXCLUDED.login_hash, encrypted_username = EXCLUDED.encrypted_username,
                    encrypted_password = EXCLUDED.encrypted_password, extra = EXCLUDED.extra, days = EXCLUDED.days,
                    fetched_at = NOW(), checked_at = NOW(), auth_error = FALSE
            """, user_id, site, login_hash, encrypt_text(username), encrypt_text(password),
                json.dumps(extra), json.dumps(days, ensure_ascii=False))

            token = secrets.token_urlsafe(32)
            await conn.execute("INSERT INTO app_tokens (token_hash, user_id) VALUES ($1, $2)", _digest(token), user_id)

    return user_id, token


def _lock(user_id):
    return _locks.setdefault(user_id, asyncio.Lock())


async def refresh_account(user_id, site, max_age_seconds):
    """Bitta saytni yangilaydi va o'zgarishlarni yozadi. Sayt o'qilmasa, saqlangan jadval joyida qoladi."""

    async with _lock((user_id, site)):
        row = await database.pool.fetchrow(
            "SELECT a.*, u.lang FROM app_accounts a JOIN app_users u ON u.id = a.user_id WHERE user_id = $1 AND site = $2",
            user_id, site,
        )

        if not row or row["auth_error"]:
            return

        if row["fetched_at"] and (_now() - row["fetched_at"]).total_seconds() < max_age_seconds:
            return

        try:
            days, extra = await fetch_site(
                site, decrypt_text(row["encrypted_username"]), decrypt_text(row["encrypted_password"]),
                row["lang"], _json(row["extra"]),
            )
        except WrongPassword:
            await database.pool.execute(
                "UPDATE app_accounts SET auth_error = TRUE, checked_at = NOW() WHERE user_id = $1 AND site = $2",
                user_id, site,
            )
            return
        except ApiError:
            await database.pool.execute(
                "UPDATE app_accounts SET checked_at = NOW() WHERE user_id = $1 AND site = $2", user_id, site
            )
            return

        old, monday = _json(row["days"]), _monday(_now().date()).isoformat()
        found = find_changes(old, days, _now())
        # Keyingi hafta bu safar o'qilmagan bo'lsa, oldingi ko'rinishi saqlanadi
        days = {**{key: value for key, value in old.items() if key >= monday}, **days}

        async with database.pool.acquire() as conn:
            async with conn.transaction():
                updated = await conn.fetchval("""
                    UPDATE app_accounts SET days = $3::jsonb, extra = $4::jsonb, fetched_at = NOW(), checked_at = NOW()
                    WHERE user_id = $1 AND site = $2 AND login_hash = $5 RETURNING TRUE
                """, user_id, site, json.dumps(days, ensure_ascii=False), json.dumps(extra), row["login_hash"])

                if updated:   # shu orada hisob o'chirilgan bo'lishi mumkin
                    for day, data in found:
                        await conn.execute(
                            "INSERT INTO app_changes (user_id, day, data) VALUES ($1, $2, $3::jsonb)",
                            user_id, day, json.dumps(data, ensure_ascii=False),
                        )


async def build_state(user_id):
    user = await database.pool.fetchrow("SELECT * FROM app_users WHERE id = $1", user_id)
    accounts = await database.pool.fetch("SELECT * FROM app_accounts WHERE user_id = $1 ORDER BY site DESC", user_id)
    premium = is_premium(user)
    days = {}

    monday = _monday(_now().date())

    for account in accounts:
        for key, day in _json(account["days"]).items():
            if date.fromisoformat(key) < monday:
                continue   # sayt uzoq vaqt o'qilmagan: o'tgan hafta ko'rsatilmaydi

            target = days.setdefault(key, {"date": key, "lessons": [], "holiday": None, "marks": []})
            target["lessons"] += day["lessons"]
            target["holiday"] = target["holiday"] if day["holiday"] is None else day["holiday"]
            target["marks"] += [mark for mark in day["marks"] if mark not in target["marks"]]

    for day in days.values():
        day["lessons"].sort(key=lambda lesson: (lesson["start"] or "9", lesson["title"]))

    rows = await database.pool.fetch("""
        SELECT id, day, data, created_at FROM app_changes
        WHERE user_id = $1 AND created_at > NOW() - INTERVAL '3 days' ORDER BY id DESC LIMIT 20
    """, user_id) if premium else []

    until = max(filter(None, (user["trial_until"], user["premium_until"])))

    return {
        "now": _now().isoformat(),
        "lang": user["lang"],
        "premium": premium,
        "trial": premium and not (user["premium_until"] and user["premium_until"] > _now()),
        "until": until.isoformat() if premium else None,
        "sites": [{
            "site": account["site"],
            "updated": account["fetched_at"].isoformat() if account["fetched_at"] else None,
            "problem": "password" if account["auth_error"] else (
                "site_down" if account["checked_at"] and account["fetched_at"]
                and account["checked_at"] > account["fetched_at"] else None
            ),
            "group": _json(account["extra"]).get("group", ""),
        } for account in accounts],
        "days": [days[key] for key in sorted(days)],
        "changes": [
            {"id": row["id"], "day": row["day"].isoformat(), "at": row["created_at"].isoformat(), **_json(row["data"])}
            for row in rows
        ],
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

    user_id, token = await save_login(user_id, site, username, password, lang, days, extra)
    logger.info("Dastur: %s sayti ulandi. ID: %s", site, user_id)

    return web.json_response({"token": token, "state": await build_state(user_id)})


async def state(request):
    user_id = await _user(request)
    lang = request.query.get("lang")

    await database.pool.execute(
        "UPDATE app_users SET last_seen = NOW(), lang = COALESCE($2, lang) WHERE id = $1",
        user_id, lang if lang in ("uz", "ru") else None,
    )

    if request.query.get("refresh") == "1":
        await asyncio.gather(*(refresh_account(user_id, site, FRESH_SECONDS) for site in SITES))

    return web.json_response(await build_state(user_id))


async def results(request):
    user_id = await _user(request)
    user = await database.pool.fetchrow("SELECT * FROM app_users WHERE id = $1", user_id)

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

                if saved:   # hozir o'qilmagan bo'lim o'rnida oldingisi qoladi
                    old = _json(saved["data"])
                    data = {key: old.get(key) if value is None else value for key, value in data.items()}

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

    return web.json_response({
        **_json(saved["data"]), "updated": saved["fetched_at"].isoformat(), "problem": problem,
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

    return web.json_response(await build_state(user_id))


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
    jadvali dasturni ochganda yangilanadi. Birma-bir: universitet saytiga bir vaqtda ko'p so'rov ketmaydi.
    """

    rows = await database.pool.fetch("""
        SELECT a.user_id, a.site FROM app_accounts a JOIN app_users u ON u.id = a.user_id
        WHERE NOT a.auth_error
          AND (u.trial_until > NOW() OR u.premium_until > NOW())
          AND u.last_seen > NOW() - make_interval(days => $1)
          AND COALESCE(a.checked_at, '-infinity') < NOW() - make_interval(mins => $2)
        ORDER BY a.checked_at NULLS FIRST LIMIT 200
    """, ACTIVE_DAYS, BACKGROUND_MINUTES)

    for row in rows:
        if row["site"] == "uz" and portal.site_is_down():
            continue

        try:
            await refresh_account(row["user_id"], row["site"], BACKGROUND_MINUTES * 60 - 30)
        except Exception:
            logger.exception("Dastur: fonda tekshirib bo'lmadi. ID: %s", row["user_id"])

        await asyncio.sleep(1)

    return len(rows)


async def background_loop():
    while True:
        try:
            if _now().hour in BACKGROUND_HOURS:
                await background_round()

            await database.pool.execute("DELETE FROM app_changes WHERE created_at < NOW() - INTERVAL '30 days'")
            await database.pool.execute("DELETE FROM app_login_failures WHERE failed_at < NOW() - INTERVAL '1 day'")
        except Exception:
            logger.exception("Dastur: fon tsiklida xato")

        await asyncio.sleep(120)


def create_app():
    app = web.Application(middlewares=[errors], client_max_size=16 * 1024)
    app.add_routes([
        web.get("/app/health", health),
        web.post("/app/login", login),
        web.get("/app/state", state),
        web.get("/app/results", results),
        web.post("/app/logout", logout),
        web.delete("/app/site/{site}", remove_site),
        web.delete("/app/account", remove_account),
    ])

    return app


async def run():
    """Server ishlayotguncha turadi. Xato bo'lsa — faqat jurnalga yoziladi, bot ishlayveradi."""

    runner = None

    try:
        await prepare()
        runner = web.AppRunner(create_app(), access_log=None)
        await runner.setup()
        port = int(os.getenv("PORT") or 8080)
        await web.TCPSite(runner, "0.0.0.0", port).start()
        logger.info("Mobil dastur serveri ishga tushdi (port %s).", port)
        await background_loop()
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Mobil dastur serveri ishga tushmadi. Bot ishlashda davom etadi.")
    finally:
        if runner:
            await runner.cleanup()
