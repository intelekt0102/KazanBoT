"""
Brauzersiz (Chromium'siz) tez kirish: oddiy HTTP-so'rovlar.

Nega ishlaydi (siz yuborgan sahifalar asosida):
- Login formasi oddiy: POST, maydonlar submit / email / code, CSRF yoki CAPTCHA yo'q.
- Dars jadvali serverda tayyor HTML bo'lib keladi (JavaScript talab qilinmaydi).

Faqat standart kutubxona ishlatiladi (qo'shimcha o'rnatish kerak emas).
Bu yo'l muvaffaqiyatsiz bo'lsa, portal.py avtomatik ravishda Playwright'ga o'tadi.
"""

import os
import json
import asyncio
import logging
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

BASE_URL = os.getenv("PORTAL_BASE_URL", "https://uz.do-kazankiu.ru").rstrip("/")
TIMEOUT = 20
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


class HttpLoginFailed(Exception):
    """HTTP orqali kirib bo'lmadi (sabab: parol xato YOKI usul ishlamadi — farqlab bo'lmaydi)."""


def _lang(lang):
    return lang if lang in ("uz", "ru") else "uz"


def login_url(lang="uz"):
    return f"{BASE_URL}/{_lang(lang)}/auth"


def schedule_url(lang="uz", week=0):
    """week: 0 = joriy hafta, 1 = keyingi hafta, -1 = oldingi hafta."""

    url = f"{BASE_URL}/{_lang(lang)}/profile/lesson-schedule"

    return f"{url}?week={int(week)}" if week else url


def _open(opener, url, data=None, headers=None):
    request = urllib.request.Request(url, data=data, headers=headers or {})

    with opener.open(request, timeout=TIMEOUT) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


def _new_opener():
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(CookieJar())
    )
    opener.addheaders = [
        ("User-Agent", USER_AGENT),
        ("Accept-Language", "uz,ru;q=0.8,en;q=0.5"),
    ]
    return opener


def _has_schedule(html):
    return BeautifulSoup(html, "html.parser").select_one(".weekly-schedule") is not None


def _login_payload(login_html, username, password):
    """Formadagi barcha yashirin maydonlarni ham qo'shib yuboramiz (kelajakda token paydo bo'lsa ham ishlaydi)."""

    soup = BeautifulSoup(login_html, "html.parser")
    form = soup.select_one("#reg-form") or soup.select_one("form")

    payload = {"submit": "submit"}

    if form:
        for field in form.select("input[type=hidden][name]"):
            payload[field["name"]] = field.get("value", "")

    payload["email"] = username
    payload["code"] = password

    return payload


def _candidate_actions(login_html, lang):
    """
    Forma qayerga yuboriladi? action bo'sh bo'lgani uchun brauzerlar turlicha
    tushunishi mumkin (sahifa manzili yoki <base>/bosh sahifa) — ikkalasini ham sinaymiz.
    """

    candidates = []

    form = BeautifulSoup(login_html, "html.parser").select_one("#reg-form")
    action = (form.get("action") or "").strip() if form else ""

    if action:
        candidates.append(urllib.parse.urljoin(login_url(lang), action))

    candidates.append(login_url(lang))
    candidates.append(BASE_URL + "/")

    unique = []
    for url in candidates:
        if url not in unique:
            unique.append(url)

    return unique


def _login_sync(opener, username, password, lang, week=0):
    """Kiradi va dars jadvali HTML'ini qaytaradi."""

    try:
        # Avval cookie olish uchun login sahifasi
        login_html = _open(opener, login_url(lang))

        payload = urllib.parse.urlencode(
            _login_payload(login_html, username, password)
        ).encode("utf-8")

        for action in _candidate_actions(login_html, lang):
            try:
                _open(
                    opener,
                    action,
                    data=payload,
                    headers={
                        "Content-Type": "application/x-www-form-urlencoded",
                        "Referer": login_url(lang),
                        "Origin": BASE_URL,
                    },
                )
            except urllib.error.HTTPError:
                continue

            schedule_html = _open(opener, schedule_url(lang, week))

            if _has_schedule(schedule_html):
                return schedule_html

    except (urllib.error.URLError, OSError, TimeoutError) as error:
        raise HttpLoginFailed(f"Tarmoq xatosi: {error}") from error

    raise HttpLoginFailed("Jadval sahifasi ochilmadi.")


def get_schedule_html_sync(username, password, lang="uz", week=0):
    return _login_sync(_new_opener(), username, password, lang, week)


def visit_online_lesson_sync(username, password, lesson_id, lang="uz"):
    """
    Portaldagi "Darsga kirish" tugmasi avval shu so'rovni yuboradi (davomat belgilanadi),
    keyin Meet'ga o'tkazadi. Qaytaradi: (ok, xato_matni).
    """

    opener = _new_opener()
    _login_sync(opener, username, password, lang)

    body = urllib.parse.urlencode({"lesson_id": lesson_id}).encode("utf-8")

    try:
        raw = _open(
            opener,
            f"{BASE_URL}/api/visitOnlineLesson",
            data=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": schedule_url(lang),
                "Accept": "application/json, text/javascript, */*; q=0.01",
            },
        )
        data = json.loads(raw)

    except (urllib.error.URLError, OSError, ValueError) as error:
        raise HttpLoginFailed(f"Davomat so'rovi xatosi: {error}") from error

    if data.get("ok"):
        return True, None

    return False, str(data.get("error") or "Noma'lum xato")


def parse_first_name(profile_html):
    """Profil sahifasidagi <input id="first_name" value="..."> dan ismni oladi."""

    field = BeautifulSoup(profile_html, "html.parser").select_one("#first_name")

    if not field:
        return None

    value = (field.get("value") or "").strip()

    return value or None


def get_first_name_sync(username, password):
    """Portalga kirib, profil sahifasidan ismni qaytaradi (topilmasa None)."""

    opener = _new_opener()

    _login_sync(opener, username, password, "uz")

    try:
        return parse_first_name(_open(opener, f"{BASE_URL}/uz/profile/my"))

    except (urllib.error.URLError, OSError, TimeoutError) as error:
        raise HttpLoginFailed(f"Profil sahifasi ochilmadi: {error}") from error


async def get_first_name(username, password):
    return await asyncio.to_thread(get_first_name_sync, username, password)


async def get_schedule_html(username, password, lang="uz", week=0):
    return await asyncio.to_thread(
        get_schedule_html_sync, username, password, lang, week
    )


async def visit_online_lesson(username, password, lesson_id, lang="uz"):
    return await asyncio.to_thread(
        visit_online_lesson_sync, username, password, lesson_id, lang
    )
