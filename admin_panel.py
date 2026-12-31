"""
Admin panel: buyruq yozmasdan, tugmalar orqali boshqarish (faqat OWNER_ID uchun, o'zbek tilida).

«🛠 Admin panel» (admin menyusida) →
  📊 Statistika · 👥 Foydalanuvchilar · 🔌 Ulanmaganlar · ⌛ Muddati tugayotganlar
  🔍 Foydalanuvchini topish · 📣 Hammaga xabar
Foydalanuvchi kartochkasi: muddat berish/uzaytirish, bloklash/blokdan chiqarish, xabar yozish.

Bu faylda faqat matn va tugmalar quriladi; handlerlar main.py da («ADMIN PANEL» bo'limi).
Callback'lar: adm:menu, adm:stats, adm:list:<all|pending|expiring|connected>:<sahifa>, adm:u:<id>,
adm:block:<id>, adm:term:<id>, adm:endq:<id>, adm:end:<id>, adm:newq:<id>, adm:new:<id>, adm:msg:<id>, adm:find, adm:bc, adm:bc_go, adm:bc_no.
"""

from html import escape

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import access

PANEL_LABEL = "🛠 Admin panel"
PAGE_SIZE = 10

STATUS_ICONS = {
    "approved": "✅", "pending": "⏳", "rejected": "❌", "blocked": "🚫", "expired": "⌛", "left": "📵",
}

STATUS_NAMES = {
    "approved": "faol", "pending": "hali ulanmagan", "rejected": "rad etilgan",
    "blocked": "bloklangan", "expired": "muddati tugagan", "left": "botni tark etgan",
}

# «left» holatidagilar: sababga qarab (database.LEFT_BLOCKED / LEFT_DELETED)
LEFT_ICONS = {"blocked": "📵", "deleted": "🗑"}
LEFT_NAMES = {"blocked": "botni bloklagan", "deleted": "Telegram akkaunti o'chirilgan"}


def _field(row, key):
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return None


def status_icon(row, status=None):
    status = status or row["status"]

    if status == "left":
        return LEFT_ICONS.get(_field(row, "left_reason"), STATUS_ICONS["left"])

    if status == "pending" and _field(row, "left_reason") and _field(row, "access_period"):
        return "🔄"   # qaytgan, tasdiq kutmoqda (muddati bo'lmaganlar — oddiy yangi foydalanuvchi)

    return STATUS_ICONS.get(status, "•")


def status_name(row, status=None):
    status = status or row["status"]

    if status == "left":
        return LEFT_NAMES.get(_field(row, "left_reason"), STATUS_NAMES["left"])

    if status == "pending" and _field(row, "left_reason") and _field(row, "access_period"):
        return "qaytdi, tasdiq kutmoqda"

    return STATUS_NAMES.get(status, status)

LIST_TITLES = {
    "all": "👥 <b>Foydalanuvchilar</b>",
    "pending": "🔌 <b>Hali saytga ulanmaganlar</b>\n🔄 — botga qaytgan, tasdig'ingizni kutmoqda",
    "expiring": "⌛ <b>Muddati 7 kun ichida tugaydiganlar va tugaganlar</b>",
    "connected": "🔐 <b>Saytlarga ulanganlar</b>",
}

# «Saytlarga ulanganlar» ro'yxatida har bir foydalanuvchi yonida qaysi saytga ulangani
SITE_MARKS = (("on_site1", "UZ"), ("on_site2", "RU"))
SITES_LEGEND = "UZ — uz.do-kazankiu.ru (o'zbek platformasi)\nRU — do-kazankiu.ru (rus platformasi)"

LIST_EMPTY = {
    "all": "Foydalanuvchilar yo'q.",
    "pending": "Ulanmagan foydalanuvchi yo'q.",
    "expiring": "Muddati yaqinda tugaydigan foydalanuvchi yo'q.",
    "connected": "Hali hech kim saytga ulanmagan.",
}


def _btn(text, data):
    return InlineKeyboardButton(text=text, callback_data=data)


def panel_text():
    return "🛠 <b>Admin panel</b>\n\nKerakli bo'limni tanlang:"


def panel_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [_btn("📊 Statistika", "adm:stats"), _btn("👥 Foydalanuvchilar", "adm:list:all:0")],
        [_btn("🔌 Ulanmaganlar", "adm:list:pending:0"), _btn("⌛ Muddati tugayotganlar", "adm:list:expiring:0")],
        [_btn("🔍 Foydalanuvchini topish", "adm:find"), _btn("📣 Hammaga xabar", "adm:bc")],
        [_btn("🔐 Saytlarga ulanganlar", "adm:list:connected:0")],
        [_btn("📵 Bloklaganlarni tekshirish", "adm:reach")],
        [_btn("📱 Ilova", "app:menu")],
    ])


def back_keyboard(data="adm:menu"):
    return InlineKeyboardMarkup(inline_keyboard=[[_btn("⬅️ Orqaga", data)]])


def stats_text(stats, uni1_label, uni2_label):
    by_status = stats["by_status"]
    left = stats.get("left") or {}

    return (
        "📊 <b>Statistika</b>\n\n"
        f"👥 Jami: {sum(by_status.values())}\n"
        f"✅ Faol: {by_status.get('approved', 0)}\n"
        f"🔌 Hali saytga ulanmagan: {stats.get('unconnected', 0)}\n"
        + (f"🔄 Qaytgan, tasdig'ingizni kutmoqda: {stats['returned']}\n" if stats.get("returned") else "")
        + f"⌛ Muddati tugagan: {by_status.get('expired', 0)}\n"
        f"🚫 Bloklangan: {by_status.get('blocked', 0)}\n"
        f"❌ Rad etilgan: {by_status.get('rejected', 0)}\n"
        f"📵 Botni bloklagan: {left.get('blocked', 0)}\n"
        f"🗑 Akkaunti o'chirilgan: {left.get('deleted', 0)}\n\n"
        f"🔐 {escape(uni1_label)} ga ulanganlar: {stats['connected']}\n"
        f"🔐 {escape(uni2_label)} ga ulanganlar: {stats.get('connected_moodle', 0)}\n"
        f"🔔 Dars oldidan eslatishni yoqqanlar: {stats['with_reminders']}"
    )


def short_term(row):
    """Ro'yxat uchun qisqa muddat: «♾», «04.01.2027», bo'sh."""

    shown = row["status"] in ("approved", "expired") or (row["status"] == "left" and _field(row, "access_period"))

    if not shown:
        return ""

    until = row["access_until"]

    if until is None:
        return "♾"

    return f"{until.astimezone(access.TZ):%d.%m.%Y}"


def site_marks(row):
    """«UZ + RU» — qaysi saytlarga ulangan (ro'yxat so'rovida on_site1/on_site2 bo'lsa)."""

    return " + ".join(mark for key, mark in SITE_MARKS if _field(row, key))


def user_button_text(row, show_sites=False):
    name = str(row["full_name"] or row["username"] or row["telegram_id"])

    if len(name) > 28:
        name = name[:27] + "…"

    extra = site_marks(row) if show_sites else short_term(row)
    icon = status_icon(row)

    return f"{icon} {name}" + (f" · {extra}" if extra else "")


def list_view(kind, rows, total, page):
    """Ro'yxat sahifasi: har bir foydalanuvchi — tugma (bosilsa kartochka ochiladi)."""

    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    title = LIST_TITLES.get(kind, LIST_TITLES["all"])

    if not rows:
        return f"{title}\n\n{LIST_EMPTY.get(kind, '')}", back_keyboard()

    text = f"{title}\n\nJami: {total}" + (f" · sahifa {page + 1}/{pages}" if pages > 1 else "")
    show_sites = kind == "connected"

    if show_sites:
        text += f"\n\n{SITES_LEGEND}"

    keyboard = [
        [_btn(user_button_text(row, show_sites), f"adm:u:{row['telegram_id']}")] for row in rows
    ]

    nav = []

    if page > 0:
        nav.append(_btn("◀️", f"adm:list:{kind}:{page - 1}"))

    if page + 1 < pages:
        nav.append(_btn("▶️", f"adm:list:{kind}:{page + 1}"))

    if nav:
        keyboard.append(nav)

    keyboard.append([_btn("⬅️ Orqaga", "adm:menu")])

    return text, InlineKeyboardMarkup(inline_keyboard=keyboard)


def end_confirm(telegram_id, name):
    """«⏹ Muddatni hozir tugatish» — tasdiqlash (xato bosilmasin)."""

    text = (
        f"⏹ <b>{escape(str(name))}</b> ning foydalanish muddati HOZIR tugatilsinmi?\n\n"
        "Bot unga yopiladi: faqat «💬 Admin bilan aloqa» qoladi, eslatmalar to'xtaydi, "
        "unga obuna (karta, narxlar) xabari boradi. Login-paroli saqlanadi — keyin muddat bersangiz, "
        "hammasi qayta ishlaydi.\n\nObuna loginga tegishli: shu login ulangan boshqa Telegram'larda va ilovada ham tugaydi."
    )

    return text, InlineKeyboardMarkup(inline_keyboard=[
        [_btn("✅ Ha, hozir tugatish", f"adm:end:{telegram_id}")],
        [_btn("⬅️ Yo'q, ortga", f"adm:u:{telegram_id}")],
    ])


def forget_confirm(telegram_id, name):
    """«🆕 Yangi foydalanuvchiga aylantirish» — tasdiqlash."""

    text = (
        f"🆕 <b>{escape(str(name))}</b> yangi foydalanuvchiga aylantirilsinmi?\n\n"
        "Uning login-paroli, jadvali, sozlamalari va <b>qolgan muddati (to'langan bo'lsa ham)</b> o'chiriladi. "
        "Buni qaytarib bo'lmaydi. /start bossa, bot uni birinchi marta ko'rgandek kutib oladi va "
        "saytga ulansa, bepul hafta qaytadan boshlanadi."
    )

    return text, InlineKeyboardMarkup(inline_keyboard=[
        [_btn("✅ Ha, aylantirish", f"adm:new:{telegram_id}")],
        [_btn("⬅️ Yo'q, ortga", f"adm:u:{telegram_id}")],
    ])


def search_view(query, rows):
    if not rows:
        return (
            f"🔍 «{escape(query)}» bo'yicha hech kim topilmadi.\n\nYana ID, @username yoki ism yuboring, "
            "yoki /cancel.",
            back_keyboard(),
        )

    keyboard = [[_btn(user_button_text(row), f"adm:u:{row['telegram_id']}")] for row in rows]
    keyboard.append([_btn("⬅️ Orqaga", "adm:menu")])

    return f"🔍 «{escape(query)}» bo'yicha topildi: {len(rows)}", InlineKeyboardMarkup(inline_keyboard=keyboard)


def user_card(user, has_kiu, has_moodle, uni1_label, uni2_label):
    """Foydalanuvchi kartochkasi: ma'lumotlar va amallar."""

    telegram_id = user["telegram_id"]
    status = user["status"]
    username = user["username"]

    if status == "approved" and access.is_expired(user):
        status = "expired"

    if status in ("approved", "expired") or (status in ("left", "pending") and _field(user, "access_period")):
        term = access.describe(user["access_period"] or "life", user["access_until"], "uz")
    else:
        term = "—"

    sites = [label for label, ok in ((uni1_label, has_kiu), (uni2_label, has_moodle)) if ok]
    created = user["created_at"]

    lines = [
        f"👤 <b>{escape(str(user['full_name'] or '-'))}</b>",
        f"🆔 <code>{telegram_id}</code>" + (f" · @{escape(str(username))}" if username else ""),
        f"{status_icon(user, status)} Holat: {status_name(user, status)}",
        f"🗓 Muddat: {term}",
        f"🔐 Saytlar: {escape(', '.join(sites)) if sites else 'ulanmagan'}",
        f"🌐 Til: {user['language']}",
    ]

    if created:
        lines.append(f"📅 Ro'yxatdan o'tgan: {created.astimezone(access.TZ):%d.%m.%Y}")

    offer = _field(user, "offer_accepted_at")

    if offer:
        lines.append(f"📄 Ofertaga rozi (obuna uzaytirilgan): {offer.astimezone(access.TZ):%d.%m.%Y}")

    left_at = _field(user, "left_at")

    if left_at and _field(user, "left_reason"):
        lines.append(
            f"{LEFT_ICONS.get(user['left_reason'], '📵')} Tark etgan: {left_at.astimezone(access.TZ):%d.%m.%Y %H:%M} "
            "(login-parol va jadval o'chirilgan)"
        )

    keyboard = []

    if status == "left":
        lines.append("\nQaytsa — tasdiqlashingiz so'raladi; to'langan muddat saqlangan.")
        keyboard.append([_btn("🚫 Bloklash (qaytsa ham kira olmaydi)", f"adm:block:{telegram_id}")])
        keyboard.append([_btn("⬅️ Orqaga", "adm:menu")])
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=keyboard)

    if status == "pending" and _field(user, "left_reason") and _field(user, "access_period"):
        keyboard.append([_btn("✅ Qaytarish (muddat saqlanadi)", f"restore:{telegram_id}")])

    if status == "pending":
        keyboard.append([_btn("✅ Tasdiqlash (muddat tanlash)", f"adm:term:{telegram_id}")])
        keyboard.append([_btn("❌ Rad etish", f"reject:{telegram_id}")])
    elif status == "blocked":
        keyboard.append([_btn("✅ Blokdan chiqarish (muddat tanlash)", f"adm:term:{telegram_id}")])
    else:
        keyboard.append([_btn("🗓 Muddat berish / uzaytirish", f"adm:term:{telegram_id}")])

        if status == "approved":
            keyboard.append([_btn("⏹ Muddatni hozir tugatish", f"adm:endq:{telegram_id}")])

        if status != "rejected":
            keyboard.append([_btn("🚫 Bloklash", f"adm:block:{telegram_id}")])

    if status in ("approved", "expired", "rejected"):
        keyboard.append([_btn("🆕 Yangi foydalanuvchiga aylantirish", f"adm:newq:{telegram_id}")])

    keyboard.append([_btn("💬 Xabar yozish", f"adm:msg:{telegram_id}")])
    keyboard.append([_btn("⬅️ Orqaga", "adm:menu")])

    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=keyboard)


def broadcast_confirm(text, counts, media=None):
    """
    counts — {"active": N, "expired": M} (eski chaqiruvlar uchun son ham bo'lishi mumkin — faollar).
    media — «🎬 Video» kabi nom (video/rasm/fayl yuborilganda, yuqoridagi xabarning o'zi ketadi).
    """

    if not isinstance(counts, dict):
        counts = {"active": counts, "expired": 0}

    active, expired = counts.get("active", 0), counts.get("expired", 0)
    unconnected = counts.get("unconnected", 0)
    preview = escape(text if len(text) <= 1500 else text[:1500] + "…")

    if media:
        preview = f"{media} (yuqoridagi xabaringiz)" + (f", izohi:\n{preview}" if preview else ", izohsiz")

    rows = [[_btn(f"✅ Faollarga ({active})", "adm:bc_go:active")]]

    if expired:
        rows.append([_btn(f"⌛ Muddati tugaganlarga ({expired})", "adm:bc_go:expired")])
        rows.append([_btn(f"👥 Ikkalasiga ({active + expired})", "adm:bc_go:both")])

    if unconnected:
        rows.append([_btn(f"🔌 Ulanmaganlarga ({unconnected})", "adm:bc_go:unconnected")])

    rows.append([_btn("❌ Bekor qilish", "adm:bc_no")])

    return (
        f"📣 <b>Hammaga xabar</b>\n\n{preview}\n\n"
        f"Kimga yuborilsin?\n✅ Faol: {active}\n⌛ Muddati tugagan: {expired}"
        + (f"\n🔌 Hali saytga ulanmagan: {unconnected}" if unconnected else ""),
        InlineKeyboardMarkup(inline_keyboard=rows),
    )
