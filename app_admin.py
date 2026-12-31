"""
«📱 Ilova» — mobil dastur foydalanuvchilarini Telegram'dagi admin panelidan boshqarish (faqat OWNER_ID).

Ilovadagi talabaning Telegram'i noma'lum bo'lishi mumkin. Admin uni saytdagi ismi, universitet logini va
guruhidan taniydi; shu login botga ham ulangan bo'lsa, Telegram'i ham ko'rsatiladi.

Bu faylda faqat matn va tugmalar; ma'lumot mobile_api.py dan (admin_*), handlerlar main.py da.
Callback'lar: app:menu, app:stats, app:list:<all|paid|trial|free|waiting>:<sahifa>, app:find, app:u:<id>,
app:panel, app:code, app:nodev, app:term:<id>, app:give:<id>:<muddat>, app:endq:<id>, app:end:<id>, app:msg:<id>.
"""

from html import escape

from aiogram.types import InlineKeyboardMarkup

import access
from admin_panel import PAGE_SIZE, _btn

MENU_LABEL = "📱 Ilova"
OFF_TEXT = (
    "📱 <b>Ilova</b>\n\nMobil dastur serveri hali yoqilmagan. "
    "Railway → bot xizmati → Variables: <code>MOBILE_API</code> = <code>1</code>."
)
SITE_NAMES = {"uz": "O'zbek platformasi", "ru": "Rus platformasi"}
LIST_TITLES = {
    "all": "👥 <b>Ilova foydalanuvchilari</b>", "paid": "⭐ <b>Premium'dagilar</b>",
    "trial": "🎁 <b>Bepul haftadagilar</b>", "free": "▫️ <b>Premium'i yo'qlar</b>",
    "waiting": "💬 <b>Javob kutayotganlar</b>",
}
FOREVER_DAYS = 3650           # bundan uzoq muddat «umrbod» deb ko'rsatiladi


def _keyboard(rows):
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_keyboard(data="app:menu"):
    return _keyboard([[_btn("⬅️ Orqaga", data)]])


def _date(value, time=False):
    return f"{value.astimezone(access.TZ):{'%d.%m.%Y %H:%M' if time else '%d.%m.%Y'}}"


def _term(until, now):
    return "umrbod" if (until - now).days > FOREVER_DAYS else f"{_date(until)} gacha"


def menu_view(stats):
    waiting = f" ({stats['waiting']})" if stats["waiting"] else ""

    return (
        f"📱 <b>Ilova</b>\n\n👥 Jami: {stats['total']} · bugun kirgan: {stats['seen_today']}\n"
        f"⭐ Premium: {stats['paid']} · 🎁 bepul haftada: {stats['trial']}",
        _keyboard([
            [_btn(f"💬 Murojaatlar{waiting}", "app:list:waiting:0")],
            [_btn("👥 Foydalanuvchilar", "app:list:all:0"), _btn("⭐ Premium", "app:list:paid:0")],
            [_btn("🎁 Bepul hafta", "app:list:trial:0"), _btn("▫️ Premium'i yo'q", "app:list:free:0")],
            [_btn("🔍 Topish", "app:find"), _btn("📊 Statistika", "app:stats")],
            [_btn("🔑 Ilovadagi admin panel", "app:panel")],
            [_btn("⬅️ Orqaga", "adm:menu")],
        ]),
    )


def devices_view(count, code=None):
    """Ilovaning ichidagi admin panelni telefonda yoqish."""

    text = f"🔑 <b>Ilovadagi admin panel</b>\n\nAdmin telefonlari: {count}\n\n"
    text += (
        f"Kod: <code>{code}</code>\n\n10 daqiqa ichida, bir marta ishlaydi. Uni hech kimga bermang: "
        "kod kiritilgan telefon hamma talabani boshqara oladi.\n\n"
        "Ilovada «Sozlamalar» bo‘limini oching. Yuqoridagi «Sozlamalar» yoki «Настройки» sarlavhasini 5 marta bosing va kodni kiriting. Eski versiyada sahifa oxiridagi yozuvni 5 marta bosing."
        if code else "Yangi telefonni admin qilish uchun kod oling. Telefoningiz yo'qolsa, ruxsatlarni bekor qiling."
    )
    rows = [[_btn("🔑 Kod olish" if not code else "🔄 Yangi kod", "app:code")]]

    if count:
        rows.append([_btn("🚫 Hamma telefondan ruxsatni olish", "app:nodev")])

    return text, _keyboard([*rows, [_btn("⬅️ Orqaga", "app:menu")]])


def stats_text(stats):
    sites = stats["sites"]

    return (
        "📊 <b>Ilova statistikasi</b>\n\n"
        f"👥 Jami: {stats['total']}\n🆕 Bugun qo'shilgan: {stats['new_today']}\n"
        f"📲 Bugun kirgan: {stats['seen_today']} · 7 kunda: {stats['seen_week']}\n\n"
        f"⭐ Premium: {stats['paid']}\n🎁 Bepul haftada: {stats['trial']}\n"
        f"▫️ Premium'i yo'q: {stats['total'] - stats['paid'] - stats['trial']}\n\n"
        f"🔐 O'zbek platformasi: {sites.get('uz', 0)}\n🔐 Rus platformasi: {sites.get('ru', 0)}\n"
        f"⚠️ Paroli eskirgan ulanishlar: {stats['broken']}\n💬 Javob kutayotgan: {stats['waiting']}\n"
        + (f"🔔 Push yoqilgan: {stats['phones']} ta telefon" if stats.get("push") else "🔕 Push o'chiq (FIREBASE_KEY yo'q)")
    )


def _icon(row):
    return "🚫" if row.get("blocked") else "⭐" if row["paid"] else "🎁" if row["trial"] else "▫️"


def _button(row):
    name = row["name"] or f"#{row['id']}"
    name = name[:27] + "…" if len(name) > 28 else name
    marks = " + ".join(site["site"].upper() for site in row["sites"])

    return [_btn(f"{_icon(row)} {name}" + (f" · {marks}" if marks else "") + (" · 💬" if row["waiting"] else ""),
                 f"app:u:{row['id']}")]


def list_view(kind, rows, total, page):
    title = LIST_TITLES.get(kind, LIST_TITLES["all"])

    if not rows:
        return f"{title}\n\nHozircha hech kim yo'q.", back_keyboard()

    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    text = f"{title}\n\nJami: {total}" + (f" · sahifa {page + 1}/{pages}" if pages > 1 else "")
    text += "\n⭐ Premium · 🎁 bepul hafta · ▫️ Premium'i yo'q"
    keyboard = [_button(row) for row in rows]
    nav = []

    if page > 0:
        nav.append(_btn("◀️", f"app:list:{kind}:{page - 1}"))
    if page + 1 < pages:
        nav.append(_btn("▶️", f"app:list:{kind}:{page + 1}"))
    if nav:
        keyboard.append(nav)

    return text, _keyboard([*keyboard, [_btn("⬅️ Orqaga", "app:menu")]])


def search_view(query, rows):
    if not rows:
        return (f"🔍 «{escape(query)}» bo'yicha ilovada hech kim topilmadi.\n\n"
                "Yana ism, login yoki raqam yuboring, yoki /cancel.", back_keyboard())

    return f"🔍 «{escape(query)}» bo'yicha topildi: {len(rows)}", _keyboard(
        [*(_button(row) for row in rows), [_btn("⬅️ Orqaga", "app:menu")]]
    )


def identity(row):
    """Talaba kimligi: ism, har bir saytdagi login va guruh."""

    lines = [f"👤 <b>{escape(row['name'] or 'Ismi noma’lum')}</b> · <code>#{row['id']}</code>"]

    for site in row["sites"]:
        details = [f"<code>{escape(site['login'])}</code>"]

        if site["name"] and site["name"] != row["name"]:
            details.append(escape(site["name"]))
        if site["group"]:
            details.append(escape(site["group"]))

        lines.append(f"🔐 {SITE_NAMES[site['site']]}: {' · '.join(details)}"
                     + (" · ⚠️ paroli eskirgan" if site["auth_error"] else ""))

    return lines


def user_card(row, history, now):
    until = max(filter(None, (row["premium_until"], row["bot_until"]))) if row["paid"] else row["trial_until"]
    status = (f"⭐ Premium: {_term(until, now)}" if row["paid"]
              else f"🎁 Bepul hafta: {_term(until, now)}" if row["trial"] else "▫️ Premium yo'q")
    lines = [*identity(row), ""]

    if not row["sites"]:
        lines[1:1] = ["🔐 Hozir hech qaysi saytga ulanmagan"]

    if row["telegram"]:
        for person in row["telegram"]:
            handle = f" · @{escape(person['username'])}" if person["username"] else ""
            lines.append(f"🤖 Botda ham bor: {escape(str(person['full_name'] or '-'))}{handle} · <code>{person['telegram_id']}</code>")

            if person["active"]:
                term = _term(person["access_until"], now) if person["access_until"] else "umrbod"
                lines.append(f"     Botdagi obunasi: {term} (ilovada ham shu ishlaydi)")
    else:
        lines.append("🤖 Botga shu login bilan ulanmagan (ilova orqali yozishingiz mumkin)")

    if row.get("blocked"):
        lines.append("🚫 Ilovaga kirishi yopilgan (ilovadagi admin paneldan ochiladi)")

    lines += [status, f"📅 Qo'shilgan: {_date(row['created_at'])} · oxirgi kirgan: {_date(row['last_seen'], True)}"]

    if history:
        lines += ["", "💬 <b>Suhbat:</b>"]

        for item in history:
            body = item["body"] if len(item["body"]) <= 200 else item["body"][:199] + "…"
            seen = " ✓" if item["from_admin"] and item["seen_at"] else ""
            lines.append(f"{'🛠 Siz' if item['from_admin'] else '👤 Talaba'} {_date(item['created_at'], True)}{seen}\n{escape(body)}")

    user_id = row["id"]
    keyboard = [
        [_btn("💬 Ilovaga xabar yozish", f"app:msg:{user_id}")],
        [_btn("⭐ Premium berish / uzaytirish", f"app:term:{user_id}")],
    ]

    if row["paid"] or row["trial"]:
        keyboard.append([_btn("⏹ Premium'ni tugatish", f"app:endq:{user_id}")])

    keyboard += [
        [_btn("🤖 Botdagi kartochkasi", f"adm:u:{person['telegram_id']}")] for person in row["telegram"][:3]
    ]
    keyboard.append([_btn("⬅️ Orqaga", "app:list:all:0")])

    return "\n".join(lines), _keyboard(keyboard)


def term_view(row):
    user_id = row["id"]

    def button(period, icon="⭐"):
        return _btn(f"{icon} {access.period_label(period).capitalize()}", f"app:give:{user_id}:{period}")

    text = "⭐ Qancha muddatga Premium berilsin?\n\nIlovada yoki botda qolgan kunlari bo'lsa, ustiga qo'shiladi."

    if row["telegram"]:
        text += "\n\nObuna bitta: botda ham shu sanagacha ochiladi."

    return (
        text,
        _keyboard([
            [button("1w"), button("1m")], [button("3m"), button("6m")], [button("1y"), button("life", "♾")],
            [_btn("⬅️ Orqaga", f"app:u:{user_id}")],
        ]),
    )


def end_confirm(row):
    text = (
        f"⏹ <b>{escape(row['name'] or str(row['id']))}</b> ning Premium'i HOZIR tugatilsinmi?\n\n"
        "To'langan yoki bepul kunlari qolgan bo'lsa ham o'chadi. Jadvali va «Dars boshlandi» xabari ishlayveradi."
    )

    if any(person["active"] for person in row["telegram"]):
        text += "\n\n⚠️ Obuna loginga tegishli: shu login ulangan barcha Telegram'larda ham tugatiladi va botda xabar boradi."

    return text, _keyboard([
        [_btn("✅ Ha, tugatish", f"app:end:{row['id']}")], [_btn("⬅️ Yo'q, ortga", f"app:u:{row['id']}")],
    ])


def message_header(row):
    """Talaba ilovadan yozganda adminga boradigan sarlavha."""

    return "📱 <b>Ilovadan xabar</b>\n" + "\n".join(identity(row))


def message_keyboard(user_id):
    return _keyboard([[_btn("↩️ Javob berish", f"app:msg:{user_id}"), _btn("👤 Kartochka", f"app:u:{user_id}")]])
