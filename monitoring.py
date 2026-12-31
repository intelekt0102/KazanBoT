"""Read-only practical lesson reports for uz.do-kazankiu.ru."""

import asyncio
import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from html import escape

from aiogram.exceptions import TelegramForbiddenError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from asyncpg import PostgresError
from bs4 import BeautifulSoup
from playwright.sync_api import Error as BrowserError

import database
import portal
import reach
from schedule import message_pages

logger = logging.getLogger(__name__)
LABELS = {
    "uz": {
        "button": "📊 Amaliy darslar monitoringi",
        "title": "📊 Amaliy darslar",
        "loading": "⏳ Sayt jurnali tekshirilmoqda…",
        "connect": "Avval «🔐 Tizimga kirish/chiqish» tugmasi orqali universitet hisobingizga kiring.\n<i>Ushbu tugma faqatgina O‘zbek platformasi (uz.do-kazankiu.ru) uchun ishlaydi!</i>",
        "error": "Jurnalni o‘qib bo‘lmadi. Birozdan keyin /monitor buyrug‘ini qayta yuboring.",
        "attendance": "Semestr davomati",
        "passed": "O‘tdi",
        "failed": "O‘tmadi",
        "missed": "Dars topshirmadi",
        "note": "Davomatni portal faqat ustoz belgi qo‘ygan darslar bo‘yicha hisoblaydi.",
        "quota": "Majburiy amaliy darslar",
        "units": "Topshirildi <b>{done}</b> · Talab <b>{target}</b> ({pct}%)",
        "need": "Yana {need} ta kerak · Rejada {left} ta",
        "next": "Navbatdagi dars",
        "risk": "Qolgan barcha darslarni topshirish kerak.",
        "short": "Rejadagi darslar yetmaydi. Ustoz bilan bog‘laning.",
        "none": "Sizga amaliy darslar biriktirilmagan.",
        "journal": "✅ Jurnalga «O‘tdi» belgisi qo‘yildi",
        "refresh": "🔄 Yangilash",
        "enable": "🔔 «O‘tdi» xabarlarini yoqish",
        "disable": "🔕 Jurnal xabarlarini o‘chirish",
        "off": "Jurnal xabarlari o‘chirildi.",
        "on": "🔔 «O‘tdi» xabarlari yoqilgan.",
        "consent": "Xabarlarni yoqsangiz, bot jurnalni har soatda tekshiradi va topshirilgan darslarning kodlarini saqlaydi.",
        "denied": "Monitoring uchun faol obuna kerak.",
    },
    "ru": {
        "button": "📊 Практические занятия",
        "title": "📊 Практические занятия",
        "loading": "⏳ Проверяем журнал…",
        "connect": "Подключите аккаунт uz.do-kazankiu.ru через /connect.",
        "error": "Не удалось прочитать журнал. Попробуйте /monitor позже.",
        "attendance": "Посещаемость за семестр",
        "passed": "Сдано",
        "failed": "Не сдано",
        "missed": "Не сдавал",
        "note": "Портал учитывает только занятия с отметкой преподавателя.",
        "quota": "Обязательные практические занятия",
        "units": "Сдано <b>{done}</b> · Требуется <b>{target}</b> ({pct}%)",
        "need": "Нужно ещё {need} · Запланировано {left}",
        "next": "Следующее занятие",
        "risk": "Нужно сдать все оставшиеся занятия.",
        "short": "Запланированных занятий недостаточно. Свяжитесь с преподавателем.",
        "none": "Практические занятия вам не назначены.",
        "journal": "✅ Новая отметка в журнале — «Сдано»",
        "refresh": "🔄 Обновить",
        "enable": "🔔 Включить уведомления о сдаче",
        "disable": "🔕 Отключить уведомления",
        "off": "Уведомления о сдаче отключены.",
        "on": "🔔 Уведомления о сдаче включены.",
        "consent": "При включении уведомлений бот проверяет журнал каждый час и сохраняет коды сданных занятий.",
        "denied": "Для просмотра нужна активная подписка.",
    },
}


@dataclass(frozen=True)
class Subject:
    name: str
    pct: int
    target: int
    done: int
    need: int
    left: int
    next_date: str = ""


@dataclass
class Report:
    period: str
    subjects: list[Subject]
    stats: dict
    passed: dict | None


def _number(node):
    if node is None:
        raise ValueError("Missing monitoring field")
    return int(node.get_text(strip=True).rstrip("%"))


def parse_report(html):
    soup = BeautifulSoup(html, "html.parser")
    period = soup.select_one(".pl-mand-sub")
    dates = re.findall(r"\d{2}\.\d{2}\.\d{4}", period.get_text()) if period else []
    subjects = []
    stats = {}
    passed = {}
    for key in ("pct", "passed", "failed", "nowork"):
        value = soup.select_one(f".pl-stats .pl-{key} b")
        if value:
            stats[key] = value.get_text(strip=True)

    for table in soup.select("table.pl-table"):
        mandatory = table.find_parent(class_="pl-mand") is not None
        for row in table.select("tr"):
            cells = row.find_all("td", recursive=False)
            if not cells or not row.select_one(".pl-subject"):
                continue
            subject = row.select_one(".pl-subject b")
            if not subject:
                raise ValueError("Missing subject")
            name = subject.get_text(" ", strip=True)
            if mandatory:
                if len(cells) != 8:
                    raise ValueError("Unexpected quota table")
                pct, target, done, need, left = [
                    _number(cells[i]) for i in (1, 3, 4, 5, 6)
                ]
                dates_planned = []
                for entry in row.select(".pl-sessions li"):
                    stamp = entry.select_one(".pl-date")
                    if stamp and entry.select_one(".pl-badge-planned"):
                        try:
                            dates_planned.append(
                                datetime.strptime(
                                    stamp.get_text(strip=True), "%d.%m.%Y %H:%M"
                                )
                            )
                        except ValueError:
                            continue
                upcoming = (
                    min(dates_planned).strftime("%d.%m.%Y · %H:%M")
                    if dates_planned
                    else ""
                )
                subjects.append(Subject(name, pct, target, done, need, left, upcoming))
                continue
            # Only the semester table counts for alerts. A planned class is not a pass.
            for item in row.select(".pl-sessions li"):
                date = item.select_one(".pl-date")
                if date and item.select_one(".resut-badge.badge-light-success"):
                    stamp = date.get_text(" ", strip=True)
                    title = item.select_one(".pl-lesson")
                    identity = (
                        name,
                        stamp,
                        title.get_text(" ", strip=True) if title else "",
                    )
                    key = hashlib.sha256(repr(identity).encode()).hexdigest()
                    passed[key] = (name, stamp)

    if not subjects and not stats:
        # Sahifa tanildi, lekin bu talabaga (yo'nalishi yoki kursi bo'yicha) amaliy darslar biriktirilmagan
        if soup.select_one(".pl-period, .pl-legend, .pl-mand"):
            return Report("", [], {}, None)
        raise ValueError("Unrecognized monitoring page")
    # Never establish a baseline from an incomplete semester journal.
    if not stats.get("passed", "").isdigit() or len(passed) != int(stats["passed"]):
        passed = None
    return Report(" – ".join(dates[:2]), subjects, stats, passed)


def report_pages(report, lang, enabled):
    labels = LABELS[lang]
    blocks = [f"<b>{labels['title']}</b>"]
    stats = report.stats
    if "pct" in stats:
        counts = " · ".join(
            f"{labels[k]} {escape(stats[v])}"
            for k, v in (
                ("passed", "passed"),
                ("failed", "failed"),
                ("missed", "nowork"),
            )
            if v in stats
        )
        blocks.append(
            f"{labels['attendance']}  <b>{escape(stats['pct'])}</b>\n{counts}\n<i>{labels['note']}</i>"
        )
    if not report.subjects and not stats:
        blocks.append(labels["none"])
    if report.subjects:
        blocks.append(f"<b>{labels['quota']}</b>\n{report.period}".rstrip())
    for sub in sorted(report.subjects, key=lambda x: (not x.need, x.left - x.need)):
        icon = "✅" if not sub.need else "⚠️" if sub.need >= sub.left else "⏳"
        lines = [
            f"{icon} <b>{escape(sub.name[:180])}</b>",
            labels["units"].format(**vars(sub)),
        ]
        if sub.need:
            lines.append(labels["need"].format(**vars(sub)))
            if sub.next_date and sub.left:
                lines.append(f"{labels['next']} · {sub.next_date}")
            if sub.need >= sub.left:
                lines.append(
                    "<i>" + labels["risk" if sub.need == sub.left else "short"] + "</i>"
                )
        blocks.append("<blockquote>" + "\n".join(lines) + "</blockquote>")
    if enabled or report.passed is not None:
        blocks.append(labels["on" if enabled else "consent"])
    return message_pages(blocks)


def keyboard(lang, enabled, available=True):
    labels = LABELS[lang]
    rows = [
        [InlineKeyboardButton(text=labels["refresh"], callback_data="journal:refresh")]
    ]
    if enabled or available:
        action = "disable" if enabled else "enable"
        rows.append(
            [
                InlineKeyboardButton(
                    text=labels[action], callback_data="journal:" + action
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def read_report(user_id):
    credentials = await database.get_student_credentials(user_id)
    if not credentials:
        return None
    html = await asyncio.wait_for(portal.get_monitoring_html(**credentials), timeout=40)
    return await asyncio.to_thread(parse_report, html)


async def show(message, user_id, lang, action="refresh"):
    labels = LABELS[lang]
    if action == "refresh":
        loading = await message.answer(labels["loading"])
    else:
        loading = await message.edit_text(labels["loading"])
    enabled = False
    try:
        enabled = await database.journal_enabled(user_id)
        report = await read_report(user_id)
        if report is None:
            await loading.edit_text(labels["connect"])
            return
        if action == "enable" and not enabled:
            if report.passed is None:
                raise ValueError("Incomplete journal")
            enabled = await database.enable_journal(user_id, list(report.passed))
        pages = report_pages(report, lang, enabled)
    except (
        ValueError,
        RuntimeError,
        OSError,
        PostgresError,
        BrowserError,
        portal.PortalAuthenticationError,
    ) as exc:
        logger.warning("Monitoring: %s", type(exc).__name__)
        # Keep the opt-out available even when the portal is unavailable.
        await loading.edit_text(
            labels["error"], reply_markup=keyboard(lang, enabled, False)
        )
        return
    for i, page in enumerate(pages):
        send = loading.edit_text if i == 0 else message.answer
        markup = (
            keyboard(lang, enabled, report.passed is not None)
            if i == len(pages) - 1
            else None
        )
        await send(page, reply_markup=markup)


async def check_journal(bot, row):
    user_id = row["telegram_id"]
    lang = row["language"] if row["language"] in LABELS else "uz"
    report = await read_report(user_id)
    if not report or report.passed is None:
        return
    previous = set(row["journal_passes"])
    new = [(key, value) for key, value in report.passed.items() if key not in previous]
    for key, (name, stamp) in new:
        if not await database.journal_current(row):
            return
        title = LABELS[lang]["journal"]
        await bot.send_message(
            user_id,
            f"<b>{title}</b>\n\n{escape(name[:180])} · {escape(stamp[:40])}\n/monitor",
        )
        previous.add(key)
        await database.update_journal(row, sorted(previous))


async def journal_loop(bot):
    """Keep the attendance check separate from time-sensitive lesson reminders."""
    while True:
        delay = 60
        try:
            row = await database.next_journal()
            if row:
                delay = 3
                try:
                    await check_journal(bot, row)
                except TelegramForbiddenError as error:
                    await reach.handle_unreachable(bot, row["telegram_id"], error)
                except portal.PortalAuthenticationError:
                    # Login yoki parol noto'g'ri: saytga har soatda xato parol bilan kirmaymiz.
                    await database.postpone_journal(row)
                    logger.info("Jurnal: login xato, tekshiruv 24 soatga qoldirildi.")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - keep the worker alive without logging private payloads.
            logger.warning("Jurnal tekshiruvi: %s", type(exc).__name__)
        await asyncio.sleep(delay)
