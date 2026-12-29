
import os
import time
import asyncio
import logging
from pathlib import Path

import playwright
import portal_http

from playwright.sync_api import (
    sync_playwright,
    TimeoutError as PlaywrightTimeoutError
)


logger = logging.getLogger(__name__)

# Bir vaqtda ochiladigan brauzerlar soni (server xotirasini himoya qiladi)
_BROWSER_SLOTS = asyncio.Semaphore(int(os.getenv("BROWSER_SLOTS", "2")))


# ==========================================
# 1. MAXSUS XATOLIKLAR
# ==========================================

class PortalAuthenticationError(Exception):
    """Portal login yoki parolni qabul qilmagan holat."""
    pass


# ==========================================
# 2. PORTAL SOZLAMALARI
# ==========================================

BASE_URL = "https://uz.do-kazankiu.ru"


def get_login_url(lang="uz"):
    if lang not in ("uz", "ru"):
        lang = "uz"

    return f"{BASE_URL}/{lang}/auth"


def get_schedule_url(lang="uz", week=0):
    if lang not in ("uz", "ru"):
        lang = "uz"

    url = f"{BASE_URL}/{lang}/profile/lesson-schedule"

    # week: 0 = joriy hafta, 1 = keyingi hafta
    return f"{url}?week={int(week)}" if week else url


# ==========================================
# 3. YORDAMCHI FUNKSIYALAR
# ==========================================

def wait_for_schedule(page, timeout=10000):
    """
    Jadval elementi ko'rinishini kutadi.
    Topilsa True, vaqt tugasa False qaytaradi.
    """

    try:
        page.locator(".weekly-schedule").wait_for(
            state="visible",
            timeout=timeout
        )
        return True

    except PlaywrightTimeoutError:
        return False


def is_login_form_visible(page):
    """
    Login sahifasi hali ochiq ekanini tekshiradi.
    """

    try:
        return page.locator("#email_input").is_visible()

    except Exception:
        return False


# ==========================================
# 4. PORTALGA ULANISH
# ==========================================

def get_portal_schedule_sync(username, password, lang="uz", week=0, *, monitoring=False):
    """
    Universitet portaliga foydalanuvchi login-paroli orqali kiradi
    va shaxsiy dars jadvalining HTML kodini qaytaradi.
    """

    browser = None
    context = None

    try:
        with sync_playwright() as playwright:

            try:
                # 1. Brauzerni ishga tushirish
                browser = playwright.chromium.launch(
                    headless=True,
                    args=[
                        "--no-sandbox",
                        "--disable-dev-shm-usage"
                    ]
                )

                context = browser.new_context()

                # Rasm, video va shriftlar kerak emas — tezlik uchun to'xtatamiz
                context.route(
                    "**/*",
                    lambda route: (
                        route.abort()
                        if route.request.resource_type in (
                            "image", "media", "font"
                        )
                        else route.continue_()
                    )
                )

                page = context.new_page()

                page.set_default_timeout(15000)

                schedule_url = get_schedule_url(lang, week)
                login_url = get_login_url(lang)

                # ==========================================
                # 2. AVVAL JADVAL SAHIFASINI OCHISH
                # ==========================================

                page.goto(
                    schedule_url,
                    wait_until="domcontentloaded",
                    timeout=30000
                )

                if not wait_for_schedule(page, timeout=5000):

                    # ==========================================
                    # 3. LOGIN SAHIFASINI OCHISH
                    # ==========================================

                    page.goto(
                        login_url,
                        wait_until="domcontentloaded",
                        timeout=30000
                    )

                    # Login maydoni ko'rinishini kutish
                    try:
                        page.locator("#email_input").wait_for(
                            state="visible",
                            timeout=15000
                        )

                    except PlaywrightTimeoutError:
                        raise RuntimeError(
                            "Portal login sahifasi yoki login maydoni "
                            "ochilmadi."
                        )

                    # ==========================================
                    # 4. LOGIN VA PAROLNI KIRITISH
                    # ==========================================

                    page.locator("#email_input").fill(username)

                    page.locator("#homeSignupLastName").fill(password)

                    # ==========================================
                    # 5. KIRISH TUGMASINI BOSISH
                    # ==========================================

                    page.locator(
                        "#reg-form button[type='submit']"
                    ).click()

                    # ==========================================
                    # 6. JADVAL YUKLANISHINI TEKSHIRISH
                    # ==========================================

                    if week or not wait_for_schedule(page, timeout=15000):

                        # Jadval sahifasiga qayta o'tamiz
                        page.goto(
                            schedule_url,
                            wait_until="domcontentloaded",
                            timeout=30000
                        )

                        if not wait_for_schedule(
                            page,
                            timeout=15000
                        ):

                            # Login formasi hali ochiqmi?
                            if is_login_form_visible(page):
                                raise PortalAuthenticationError(
                                    "Universitet portali login yoki "
                                    "parolni qabul qilmadi."
                                )

                            raise RuntimeError(
                                "Portalga kirish amalga oshmadi yoki "
                                "dars jadvali sahifasi ochilmadi."
                            )

                # ==========================================
                # 7. JADVAL HTML KODINI OLISH
                # ==========================================

                if monitoring:
                    page.goto(f"{BASE_URL}/uz/profile/practical-lessons",
                              wait_until="domcontentloaded", timeout=15000)
                    page.locator(".pl-stats, .pl-mand").first.wait_for(timeout=8000)
                    return page.content()

                schedule_html = page.content()

                # HTML ichida jadval mavjudligini tekshirish
                if not page.locator(
                    ".weekly-schedule"
                ).is_visible():

                    raise RuntimeError(
                        "Jadval sahifasi ochildi, lekin jadval topilmadi."
                    )

                return schedule_html

            finally:

                # ==========================================
                # 8. BRAUZERNI TO'G'RI YOPISH
                # ==========================================

                if context:
                    try:
                        context.close()

                    except Exception:
                        logger.warning(
                            "Brauzer kontekstini yopishda xatolik."
                        )

                if browser:
                    try:
                        browser.close()

                    except Exception:
                        logger.warning(
                            "Brauzerni yopishda xatolik."
                        )

    except PortalAuthenticationError:
        # Login yoki parol xatosini alohida uzatamiz
        raise

    except PlaywrightTimeoutError as error:
        logger.warning(
            "Universitet portalida kutish vaqti tugadi: %s",
            error
        )

        raise RuntimeError(
            "Universitet portali o'z vaqtida javob bermadi. "
            "Keyinroq qayta urinib ko'ring."
        ) from error

    except Exception:
        logger.exception(
            "Universitet portaliga ulanishda xatolik yuz berdi."
        )
        raise


def release_browser_cache():
    """
    Brauzer yopilgach, uning fayllarini tizim keshidan bo'shatadi (fayllarning o'zi o'chmaydi).

    Chromium ishga tushganda 300 MB dan ortiq fayl xotira keshiga o'qiladi va yopilgandan keyin ham
    qoladi. Railway buni band xotira deb hisoblab, pul oladi (2026-12: 200 MB o'rniga 600 MB).
    Hozir ochiq turgan boshqa brauzerga zarari yo'q: tizim ishlatilayotgan sahifalarni bo'shatmaydi.
    """

    if not hasattr(os, "posix_fadvise"):
        return   # Windows / macOS

    browsers = os.getenv("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / ".cache" / "ms-playwright"

    for root in (Path(browsers), Path(playwright.__file__).parent / "driver"):
        for folder, _, names in os.walk(root):
            for name in names:
                try:
                    file = os.open(os.path.join(folder, name), os.O_RDONLY | os.O_NONBLOCK)
                except OSError:
                    continue

                try:
                    os.posix_fadvise(file, 0, 0, os.POSIX_FADV_DONTNEED)
                except OSError:
                    pass
                finally:
                    os.close(file)


def _fetch_with_browser(*args, **kwargs):
    """get_portal_schedule_sync + yopilgandan keyin keshni bo'shatish. Natija va xatolar o'zgarmaydi."""

    try:
        return get_portal_schedule_sync(*args, **kwargs)

    finally:
        try:
            release_browser_cache()
        except Exception:
            logger.warning("Brauzer keshini bo'shatib bo'lmadi.", exc_info=True)


# ==========================================
# 5. ASINXRON PORTAL FUNKSIYASI
# ==========================================

# HTTP yo'li ishlamay qolsa (lekin Playwright ishlasa), shu vaqtgacha HTTP'ni o'tkazib yuboramiz
_HTTP_RETRY_AFTER_SECONDS = 1800
_http_disabled_until = 0.0

# Bitta foydalanuvchidagi vaqtinchalik xato (tarmoq uzilishi) HTTP'ni HAMMA uchun o'chirmasin:
# 10 daqiqa ichida shuncha marta «HTTP o'xshamadi, Playwright ishladi» bo'lsagina o'chiriladi.
_HTTP_FAILS_TO_DISABLE = 3
_HTTP_FAIL_WINDOW_SECONDS = 600
# Sayt ketma-ket shuncha marta tarmoq xatosi bersa (yoki juda sekin bo'lsa), qisqa vaqt «ishlamayapti» deb
# hisoblanadi: eslatmalar uni kutmaydi, behuda brauzer ham ochilmaydi. Bitta muvaffaqiyatli javob buni bekor qiladi.
_SITE_FAILS_TO_DOWN = 3
_SITE_DOWN_SECONDS = 120
_SITE_SLOW_SECONDS = 15
_site_failures = 0
_site_down_until = 0.0


def site_is_down():
    """uz.do-kazankiu.ru hozir javob bermayaptimi (oxirgi urinishlar bo'yicha)."""
    return time.monotonic() < _site_down_until


def _note_site(reachable):
    global _site_failures, _site_down_until

    if reachable:
        if _site_failures >= _SITE_FAILS_TO_DOWN:
            logger.info("Sayt yana javob beryapti.")
        _site_failures, _site_down_until = 0, 0.0
        return

    _site_failures += 1

    if _site_failures >= _SITE_FAILS_TO_DOWN:
        if _site_failures == _SITE_FAILS_TO_DOWN:
            logger.warning("Sayt ketma-ket %s marta javob bermadi: eslatmalar uni kutmaydi.", _site_failures)
        _site_down_until = time.monotonic() + _SITE_DOWN_SECONDS


_http_fallbacks = []   # «HTTP o'xshamadi, Playwright ishladi» holatlari vaqti (time.monotonic)


async def get_portal_schedule(username, password, lang="uz", week=0):
    """
    1) Tez yo'l: brauzersiz HTTP-kirish (~1 soniya, xotira deyarli yo'q).
    2) Zaxira: Playwright (Chromium). Login/parol xatosini aynan shu yo'l aniqlaydi.
    """

    global _http_disabled_until

    use_http = (
        os.getenv("PORTAL_HTTP", "1") != "0"
        and time.monotonic() >= _http_disabled_until
    )

    if use_http:
        started = time.monotonic()

        try:
            html = await portal_http.get_schedule_html(username, password, lang, week)
            _note_site(time.monotonic() - started < _SITE_SLOW_SECONDS)
            _http_fallbacks.clear()   # HTTP ishlayapti — oldingi xatolar tasodifiy bo'lgan
            return html

        except Exception as error:
            # __cause__ — tarmoq xatosi. U bo'lmasa, sayt javob bergan (masalan parol xato).
            # 4xx (masalan 403) ham javob: sayt HTTP usulini rad etsa, brauzer ishlashi mumkin.
            cause = error.__cause__ or error
            network = isinstance(cause, OSError) and not 400 <= getattr(cause, "code", 0) < 500
            was_down = site_is_down()
            _note_site(not network and time.monotonic() - started < _SITE_SLOW_SECONDS)

            # Birinchi urinishlar va har tanaffusdan keyingisi baribir brauzergacha boradi: u kira olsa,
            # sayt ishlayapti, muammo faqat HTTP usulida.
            if network and was_down:
                raise RuntimeError("Universitet portali hozir javob bermayapti.") from error

            logger.info("HTTP-kirish o'xshamadi, Playwright'ga o'tilmoqda: %s", error)

    elif site_is_down():
        raise RuntimeError("Universitet portali hozir javob bermayapti.")

    try:
        async with _BROWSER_SLOTS:
            html = await asyncio.to_thread(
                _fetch_with_browser,
                username,
                password,
                lang,
                week
            )

    except PortalAuthenticationError:
        _note_site(True)
        raise

    except Exception:
        if not use_http:   # HTTP yoqilgan bo'lsa, xato yuqorida hisoblangan
            _note_site(False)
        raise

    _note_site(True)

    # HTTP o'xshamadi, Playwright esa ishladi -> muammo parolda emas, HTTP usulida (yoki tasodifiy xato).
    if use_http:
        moment = time.monotonic()
        _http_fallbacks[:] = [
            stamp for stamp in _http_fallbacks if moment - stamp < _HTTP_FAIL_WINDOW_SECONDS
        ]
        _http_fallbacks.append(moment)

        if len(_http_fallbacks) >= _HTTP_FAILS_TO_DISABLE:
            _http_disabled_until = moment + _HTTP_RETRY_AFTER_SECONDS
            _http_fallbacks.clear()
            logger.warning(
                "HTTP-kirish %s marta ishlamadi, Playwright ishladi. "
                "HTTP 30 daqiqaga o'chirildi.", _HTTP_FAILS_TO_DISABLE
            )
        else:
            logger.info(
                "HTTP-kirish bu safar ishlamadi, Playwright ishladi (%s/%s).",
                len(_http_fallbacks), _HTTP_FAILS_TO_DISABLE
            )

    return html


async def get_monitoring_html(username, password):
    if os.getenv("PORTAL_HTTP", "1") != "0" and time.monotonic() >= _http_disabled_until:
        try:
            return await asyncio.to_thread(portal_http.monitoring_html_sync, username, password)
        except (portal_http.HttpLoginFailed, OSError):
            logger.info("Monitoring uchun brauzer orqali qayta urinamiz.")
    async with _BROWSER_SLOTS:
        return await asyncio.to_thread(_fetch_with_browser, username, password, monitoring=True)
