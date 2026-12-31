"""
Brauzersiz (Chromium'siz) tez kirish: oddiy HTTP-so'rovlar.

Nega ishlaydi (siz yuborgan sahifalar asosida):
- Login formasi oddiy: POST, maydonlar submit / email / code, CSRF yoki CAPTCHA yo'q.
- Dars jadvali serverda tayyor HTML bo'lib keladi (JavaScript talab qilinmaydi).

Faqat standart kutubxona ishlatiladi (qo'shimcha o'rnatish kerak emas).
Bu yo'l muvaffaqiyatsiz bo'lsa, portal.py avtomatik ravishda Playwright'ga o'tadi.
"""

import os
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


def _login_form(soup):
    return (
        soup.select_one("#reg-form")
        or next((form for form in soup.select("form")
                 if form.select_one("input[type=password], input[name=code]")), None)
        or soup.select_one("form")
    )


def _login_payload(login_html, username, password):
    """Formadagi barcha yashirin maydonlarni ham qo'shib yuboramiz (kelajakda token paydo bo'lsa ham ishlaydi)."""

    soup = BeautifulSoup(login_html, "html.parser")
    form = _login_form(soup)

    payload = {"submit": "submit"}
    login_field, password_field = "email", "code"

    if form:
        for field in form.select("input[type=hidden][name]"):
            payload[field["name"]] = field.get("value", "")

        # Maydon nomlari formaning o'zidan olinadi: sayt ularni o'zgartirsa ham kirish ishlaydi
        visible = [
            field for field in form.select("input[name]")
            if (field.get("type") or "text").lower() in ("text", "email", "tel", "password")
        ]
        names = [field["name"] for field in visible]

        if not {"email", "code"} <= set(names) and len(visible) >= 2:
            secret = next((field for field in visible if field.get("type") == "password"), visible[1])
            login_field = next(field["name"] for field in visible if field is not secret)
            password_field = secret["name"]

    payload[login_field] = username
    payload[password_field] = password

    return payload


def _candidate_actions(login_html, lang):
    """
    Forma qayerga yuboriladi? action bo'sh bo'lgani uchun brauzerlar turlicha
    tushunishi mumkin (sahifa manzili yoki <base>/bosh sahifa) — ikkalasini ham sinaymiz.
    """

    candidates = []

    form = _login_form(BeautifulSoup(login_html, "html.parser"))
    action = (form.get("action") or "").strip() if form else ""

    if action:
        target = urllib.parse.urljoin(login_url(lang), action)
        if urllib.parse.urlsplit(target)[:2] == urllib.parse.urlsplit(BASE_URL)[:2]:
            candidates.append(target)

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



def monitoring_html_sync(username, password):
    """Use the authenticated session only for this student's own report."""
    opener = _new_opener()
    _login_sync(opener, username, password, "uz")
    return _open(opener, f"{BASE_URL}/uz/profile/practical-lessons")
