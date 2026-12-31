"""
JADVAL O'ZGARISHI HAQIDA XABAR

Bot har bir talaba uchun bugundan yakshanbagacha bo'lgan kunlarning darslarini eslab qoladi (schedule_snapshots).
Saytdan yangi jadval olinganda u eslab qolingani bilan solishtiriladi:
  ❌ olib tashlangan dars, 🆕 qo'shilgan dars, 🕒 vaqti o'zgargan dars, ⭐ kun dam olish/imtihon deb belgilangan.
Faqat hali boshlanmagan darslar solishtiriladi (o'tgan darslar e'tiborga olinmaydi).

Noto'g'ri xabar bo'lmasligi uchun xabar YUBORILMAYDI (faqat yangi holat eslab qolinadi), agar:
  - shu kun uchun avval eslab qolingan holat yo'q bo'lsa (birinchi marta, deploydan keyin);
  - talaba sayt ulagan / uzgan yoki tilni almashtirgan bo'lsa;
  - biror ulangan saytning saqlangan jadvali eski bo'lsa (MAX_SITE_AGE_MINUTES) yoki umuman yo'q bo'lsa —
    sayt javob bermayotgan bo'lishi mumkin, uning darslari «yo'qolgan» deb hisoblanmaydi.
"""

import hashlib
import json
import logging
from datetime import timedelta
from html import escape

import database
from schedule import (
    DAY_DISPLAY,
    course_title,
    day_index,
    format_lesson,
    lesson_start,
    lesson_title_and_teacher,
    _plain,
)
from texts_extra import EXTRA_TEXTS

logger = logging.getLogger(__name__)

MAX_MESSAGE = 3500   # bitta xabarga jamlanadigan matn (Telegram chegarasi 4096)
MAX_SITE_AGE_MINUTES = 24 * 60   # saqlangan jadval shundan eski bo'lsa — solishtirilmaydi

# Shu jarayonda oxirgi marta ko'rilgan holat: bazaga har 30 soniyada so'rov yubormaslik uchun
_seen = {}   # (telegram_id, sana) -> barmoq izi


def _texts(lang):
    return EXTRA_TEXTS.get(lang) or EXTRA_TEXTS["uz"]


def _source(lesson):
    return "moodle" if lesson.get("source") == "moodle" else "kiu"


def _identity(item):
    return (item["source"], _plain(item.get("time")), _plain(item.get("title")))


def day_snapshot(day):
    """Kunning solishtirish uchun ko'rinishi: {"holiday": nom yoki None, "lessons": [...]}."""

    lessons = []

    for lesson in (day or {}).get("lessons", []) or []:
        title, teacher = lesson_title_and_teacher(lesson)

        lessons.append({
            "source": _source(lesson),
            "time": str(lesson.get("time") or "").strip(),
            "title": title,
            "course": lesson.get("course") or "",
            "teacher": teacher,
            "uni": lesson.get("uni") or "",
            "portal_url": lesson.get("portal_url") or "",
        })

    holiday = (day or {}).get("holiday") or None

    return {
        "holiday": (holiday.get("name") or "") if isinstance(holiday, dict) else None,
        "lessons": sorted(lessons, key=lambda item: (item["time"], item["title"])),
    }


def _upcoming(lessons, date, now):
    """Hali boshlanmagan darslar (vaqti noma'lumi ham kiradi)."""

    result = []

    for item in lessons:
        start = lesson_start({"time": item.get("time")}, date)

        if start is None or start > now:
            result.append(item)

    return result


def diff_day(old, new, date, now):
    """
    Qaytaradi: {"removed", "added", "moved": [(eski, yangi)], "holiday"} yoki None (o'zgarish yo'q).
    """

    old_items = _upcoming(old.get("lessons", []), date, now)
    new_items = _upcoming(new.get("lessons", []), date, now)

    # Eski bot nusxalarida fan maydoni yo‘q. Birinchi yangilashda
    # faqat fan qo‘shilgani uchun yolg‘on xabar yubormaymiz.
    if all("course" in item for item in old_items + new_items):
        def named(items):
            return [dict(item, title=course_title(item["title"], item["course"])) for item in items]
        old_items, new_items = named(old_items), named(new_items)

    old_keys = {_identity(item) for item in old_items}
    new_keys = {_identity(item) for item in new_items}

    removed = [item for item in old_items if _identity(item) not in new_keys]
    added = [item for item in new_items if _identity(item) not in old_keys]

    # Bir xil fan (o'sha saytda) olib tashlanib, boshqa vaqtda qo'shilgan bo'lsa — «vaqti o'zgardi»
    moved = []

    for before in list(removed):
        for after in added:
            if (
                after["source"] == before["source"]
                and _plain(after["title"]) == _plain(before["title"])
            ):
                moved.append((before, after))
                removed.remove(before)
                added.remove(after)
                break

    holiday = new.get("holiday") if new.get("holiday") is not None and old.get("holiday") is None else None

    if not (removed or added or moved or holiday is not None):
        return None

    return {"removed": removed, "added": added, "moved": moved, "holiday": holiday}


def _lesson_text(item, lang, show_uni):
    lesson = {
        "time": item.get("time"),
        "title": item.get("title"),
        "teacher": item.get("teacher"),
        "uni": item.get("uni") if show_uni else None,
        "source": "moodle",   # sarlavha allaqachon ajratilgan — qayta ajratilmasin
    }

    return format_lesson(lesson, lang)


def format_changes(changes, lang, when, day_title):
    texts = _texts(lang)

    lessons = (
        changes["removed"] + changes["added"]
        + [after for _, after in changes["moved"]]
    )
    show_uni = len({item["source"] for item in lessons}) > 1 or any(item.get("uni") for item in lessons)

    head = texts[f"change_{when}"]
    parts = [f"{head} ({escape(day_title)})" if day_title else head]

    if changes["holiday"] is not None:
        parts.append(texts["change_holiday"].format(
            name=escape(changes["holiday"] or texts["change_holiday_default"])
        ))

    if changes["removed"]:
        parts.append(texts["change_removed"] + "\n\n" + "\n\n".join(
            _lesson_text(item, lang, show_uni) for item in changes["removed"]
        ))

    if changes["added"]:
        parts.append(texts["change_added"] + "\n\n" + "\n\n".join(
            _lesson_text(item, lang, show_uni) for item in changes["added"]
        ))

    if changes["moved"]:
        lines = []

        for before, after in changes["moved"]:
            old_time = escape(before["time"])
            label = "Было" if lang == "ru" else "Avval"
            lines.append(f"{label} · {old_time}\n" + _lesson_text(after, lang, show_uni))

        parts.append(texts["change_moved"] + "\n\n" + "\n\n".join(lines))

    return "\n\n".join(parts)


def _fingerprint(lang, sources, snapshot):
    return json.dumps([lang, sources, snapshot], ensure_ascii=False, sort_keys=True)


def _changes_key(date, changes):
    raw = json.dumps(
        [
            sorted(_identity(item) for item in changes["removed"]),
            sorted(_identity(item) for item in changes["added"]),
            sorted((_identity(a), _identity(b)) for a, b in changes["moved"]),
            changes["holiday"],
        ],
        ensure_ascii=False,
    )

    return f"{date.isoformat()}|{hashlib.sha1(raw.encode()).hexdigest()[:16]}"


def sources_text(on_site1, on_site2):
    return ("1" if on_site1 else "") + ("2" if on_site2 else "")


def sites_fresh(cached, on_site1, on_site2):
    """Har bir ulangan saytning saqlangan jadvali bor va yetarlicha yangimi."""

    ages = cached.get("site_ages") or {}

    for connected, name in ((on_site1, "kiu"), (on_site2, "moodle")):
        if connected and ages.get(name, MAX_SITE_AGE_MINUTES + 1) > MAX_SITE_AGE_MINUTES:
            return False

    return True


def _find_day(schedule, date):
    for day in schedule or []:
        if day_index(day.get("day")) == date.weekday():
            return day

    return None


async def check_changes(telegram_id, lang, cached, now, on_site1, on_site2, send):
    """
    cached — load_cached_schedule natijasi (shu haftaniki, tili mos). send(text, lessons) — xabar yuboradi.
    Yuborilgan xabarlar soni qaytariladi.
    """

    if not (on_site1 or on_site2) or not sites_fresh(cached, on_site1, on_site2):
        return 0

    schedule = cached["data"]
    cache_lang = cached.get("lang") or lang
    sources = sources_text(on_site1, on_site2)
    today = now.date()
    found = []   # o'zgargan kunlar: (date, key, matn, darslar, snapshot, fingerprint)

    async def remember(date, snapshot, fingerprint):
        await database.save_schedule_snapshot(telegram_id, date, cache_lang, sources, snapshot)
        _seen[(telegram_id, date)] = fingerprint

    try:
        await _collect_changes(telegram_id, lang, schedule, cache_lang, sources, today, now, found, remember)
    except Exception:
        # Masalan, keyingi kunni tekshirayotganda baza uzildi: oldingi kunlar uchun olingan belgilar bo'shatiladi,
        # aks holda ular yuborilmagan bo'lsa ham keyingi tekshiruvda «yuborilgan» deb o'tkazib yuboriladi
        for item in found:
            try:
                await database.release_notification(telegram_id, "change", item[1])
            except Exception:
                logger.warning("Jadval o'zgarishi belgisini bo'shatib bo'lmadi (ID: %s)", telegram_id)
        raise

    # Bir necha kun birdan o'zgarsa — bitta xabar (juda uzun bo'lsa bo'linadi)
    groups = []

    for item in found:
        if groups and sum(len(other[2]) + 2 for other in groups[-1]) + len(item[2]) <= MAX_MESSAGE:
            groups[-1].append(item)
        else:
            groups.append([item])

    footer = "\n\n" + _texts(lang)["change_footer"]

    sent = 0   # shuncha guruh yuborildi

    try:
        for group in groups:
            await send(
                "\n\n".join(item[2] for item in group) + footer,
                [lesson for item in group for lesson in item[3]],
            )
            sent += 1

            for date, _, _, _, snapshot, fingerprint in group:
                await remember(date, snapshot, fingerprint)

    except Exception:
        # Yuborilmaganlar keyingi tekshiruvda qayta yuborilsin (yuborilgani takrorlanmaydi)
        for item in (item for rest in groups[sent:] for item in rest):
            try:
                await database.release_notification(telegram_id, "change", item[1])
            except Exception:
                logger.warning("Jadval o'zgarishi belgisini bo'shatib bo'lmadi (ID: %s)", telegram_id)
        raise

    return len(groups)


async def _collect_changes(telegram_id, lang, schedule, cache_lang, sources, today, now, found, remember):
    """Bugundan shu haftaning yakshanbasigacha (keyingi hafta saqlangan jadvalda yo'q) o'zgargan kunlar -> found."""

    for offset in range(7 - today.weekday()):
        date = today + timedelta(days=offset)
        day = _find_day(schedule, date)
        snapshot = day_snapshot(day)
        fingerprint = _fingerprint(cache_lang, sources, snapshot)

        if _seen.get((telegram_id, date)) == fingerprint:
            continue

        old = await database.get_schedule_snapshot(telegram_id, date)
        changes = None

        if old and old["lang"] == cache_lang and old["sources"] == sources:
            changes = diff_day(old["data"], snapshot, date, now)

        # Kalitda bugungi sana ham bor: dars olinib, boshqa kuni yana qo'shilsa, bu yangi xabar.
        # Bir kun ichida aynan bir xil o'zgarish takrorlanmaydi.
        key = f"{today.isoformat()}|{_changes_key(date, changes)}" if changes else None

        if not changes or not await database.claim_notification(telegram_id, "change", key):
            await remember(date, snapshot, fingerprint)
            continue

        lessons = changes["removed"] + changes["added"] + [after for _, after in changes["moved"]]
        title = (day or {}).get("day") or DAY_DISPLAY["ru" if lang == "ru" else "uz"][date.weekday()]
        when = {0: "today", 1: "tomorrow"}.get(offset, "later")
        text = format_changes(changes, lang, when, f"{title}: {date:%d.%m.%Y}")
        found.append((date, key, text, lessons, snapshot, fingerprint))

        logger.info(
            "Jadval o'zgardi (ID: %s, %s): -%s +%s ~%s",
            telegram_id, date, len(changes["removed"]), len(changes["added"]), len(changes["moved"]),
        )


def forget_old(today):
    """Kuniga bir marta: o'tgan kunlarning xotiradagi belgilarini tozalaydi."""

    for key in [key for key in _seen if key[1] < today]:
        _seen.pop(key, None)
