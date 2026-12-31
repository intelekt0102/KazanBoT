import os
import asyncio
import logging

from datetime import datetime, timedelta
from html import escape

from portal import (
    get_portal_schedule,
    PortalAuthenticationError
)
from schedule import (
    parse_schedule,
    schedule_blocks, message_pages,
    day_notice,
    marks_text,
    format_lesson,
    get_today_schedule,
    get_tomorrow_schedule,
    find_next_lesson,
    humanize_minutes,
    current_lessons,
    day_with_date,
    lesson_title_and_teacher,
    lesson_state,
    lesson_start,
    MAX_LESSON_MINUTES,
    TZ,
)
from service import (
    get_student_schedule_data,
    fetch_schedule_for_week,
    load_cached_schedule,
)
import portal_http
import moodle_portal
from service import UNI1_LABEL, UNI2_LABEL, failed_sites as service_failed_sites
import concurrency
from concurrency import UserQueue, DROPPED
from portal import get_schedule_url
from scheduler import reminder_loop
from texts_extra import EXTRA_TEXTS, renewal_text
import support
import monitoring
import access
import admin_panel
import app_admin

from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command, StateFilter
from aiogram.types import (
    Message,
    CallbackQuery,
    ChatMemberUpdated,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    FSInputFile
)
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

import database
import reach


# ==========================================
# 1. SOZLAMALAR
# ==========================================

BOT_TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = os.getenv("OWNER_ID")

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN Railway Variables ichida topilmadi!")

if not OWNER_ID:
    raise RuntimeError("OWNER_ID Railway Variables ichida topilmadi!")

OWNER_ID = int(OWNER_ID)

# Ommaviy oferta (foydalanish shartlari) havolasi: Telegraph sahifasi, kanal posti va h.k.
OFFER_URL = (os.getenv("OFFER_URL") or "").strip()

# To'lov kartasi (ixtiyoriy): «kutish» xabarida ko'rsatiladi
PAYMENT_CARD = (os.getenv("PAYMENT_CARD") or "").strip()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger(__name__)


# ==========================================
# 2. BOTNI ISHGA TUSHIRISH
# ==========================================

bot = Bot(
    token=BOT_TOKEN,
    # Havola ko'rinishi (Telegraph va boshqa sahifalar kartochkasi) xabarlar ostida chiqmaydi
    default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True)
)



async def safe_answer(callback, *args, **kwargs):
    """
    callback.answer() xatosi (so'rov eskirgan yoki allaqachon tasdiqlangan) ishni buzmasin.
    Navbat uzun bo'lsa, SerialDispatcher so'rovni oldindan tasdiqlab qo'yishi mumkin.
    """

    try:
        await callback.answer(*args, **kwargs)
    except Exception:
        pass


async def ack_callback(bot_instance, callback_id):
    try:
        await bot_instance.answer_callback_query(callback_id)
    except Exception:
        pass


def describe_update(update):
    """Yangilanishdan: (foydalanuvchi ID, takrorlanishga qarshi kalit, callback ID)."""

    message = getattr(update, "message", None)

    if message is not None and getattr(message, "from_user", None):
        text = getattr(message, "text", None)

        # Faqat menyu tugmalari takror bosilganda tashlab yuboriladi.
        # Oddiy matn (login, parol...) hech qachon tashlanmaydi.
        key = ("m", text) if text in MENU_LABELS else None

        return message.from_user.id, key, None

    callback = getattr(update, "callback_query", None)

    if callback is not None and getattr(callback, "from_user", None):
        return callback.from_user.id, ("c", callback.data), callback.id

    # Botni bloklash / blokdan chiqarish (shaxsiy chat): o'sha foydalanuvchi navbatida ishlanadi
    member = getattr(update, "my_chat_member", None)
    chat = getattr(member, "chat", None)

    if chat is not None and getattr(chat, "type", None) == "private":
        return chat.id, None, None

    return None, None, None


HANDLER_TIMEOUT = 180  # soniya: bitta handler shundan uzoq ishlamasin


class SerialDispatcher(Dispatcher):
    """
    Har bir foydalanuvchining xabarlari KETMA-KET bajariladi:
    oldingi tugmaning javobi tugamaguncha keyingisi navbat kutadi, so'ng ishlaydi.
    Turli foydalanuvchilar bir-biriga xalaqit bermaydi.
    Navbat holat (FSM) o'qilishidan OLDIN turadi, shuning uchun login -> parol
    ketma-ketligi ham to'g'ri ishlaydi.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._user_queue = UserQueue()

    async def feed_update(self, bot, update, **kwargs):
        # Jadval, login va boshqaruv tugmalari faqat shaxsiy suhbatda ishlaydi.
        callback = update.callback_query
        message = update.message or (callback.message if callback else None)
        if message and message.chat.type != "private":
            if callback:
                await ack_callback(bot, callback.id)
            return None

        user_id, dedupe_key, callback_id = describe_update(update)

        parent_feed = super().feed_update

        if user_id is None:
            return await parent_feed(bot, update, **kwargs)

        # Navbat bor bo'lsa, Telegram callback'i eskirib qolmasligi uchun darhol tasdiqlaymiz
        if callback_id and self._user_queue.busy(user_id):
            await ack_callback(bot, callback_id)

        async def guarded():
            # Bloklab/o'chirib ketgan foydalanuvchi qaytdi: xabari oddiy handlerga bormaydi
            if await handle_returning_user(update, user_id):
                return None

            try:
                return await asyncio.wait_for(
                    parent_feed(bot, update, **kwargs), HANDLER_TIMEOUT
                )
            except asyncio.TimeoutError:
                logger.error(
                    "Handler %s soniyadan oshib ketdi va to'xtatildi. Foydalanuvchi: %s",
                    HANDLER_TIMEOUT, user_id
                )
                return None

        result = await self._user_queue.run(user_id, guarded, dedupe_key)

        if result is DROPPED:
            # Takroriy bosish: hech narsa qilinmaydi (callback bo'lsa faqat tasdiqlanadi)
            if callback_id:
                await ack_callback(bot, callback_id)

            return None

        return result


dp = SerialDispatcher(storage=MemoryStorage())


# ==========================================
# PORTAL HISOBINI ULASH HOLATLARI
# ==========================================

class ConnectStates(StatesGroup):
    waiting_for_username = State()
    waiting_for_password = State()


class AdminStates(StatesGroup):
    find = State()              # admin foydalanuvchini qidiryapti (ID / @username / ism)
    broadcast = State()         # admin hammaga yuboriladigan matnni yozyapti
    set_video = State()         # admin /video qo'llanmasini yuklayapti
    find_app = State()          # admin ilova foydalanuvchisini qidiryapti (ism / login / raqam)


class SupportStates(StatesGroup):
    chatting = State()          # foydalanuvchi admin bilan suhbatda
    admin_reply = State()       # admin «↩️ Javob berish» bosgan: keyingi xabar o'sha foydalanuvchiga


def is_state(current, expected):
    """FSM'dan o'qilgan holat (matn) berilgan State'ga tengmi."""

    return current is not None and current == getattr(expected, "state", expected)



# ==========================================
# 3. TILLAR
# ==========================================

LANGUAGES = {
    "uz": {
        "welcome": "Assalomu alaykum, {name}!\n\nUniversitet dars jadvalini ko‘rish botiga xush kelibsiz. Tilni tanlang:",
        "language_selected": "✅ O‘zbek tili tanlandi.",
        "pending": "⏳ So‘rovingiz administratorga yuborildi. Tasdiqlanishini kuting.",
        "rejected": "❌ Afsuski, botdan foydalanish so‘rovingiz rad etilgan.",
        "blocked": "🚫 Botdan foydalanishingiz cheklangan.",
        "approved": "✅ So‘rovingiz tasdiqlandi! Endi botdan foydalanishingiz mumkin.",
        "main_menu": "Asosiy menyu. Kerakli bo‘limni tanlang:",
        "today": "📅 Bugungi darslar",
        "weekly": "📚 Haftalik jadval",
        "refresh": "🔄 Jadvalni yangilash",
        "help": "ℹ️ Yordam",
        "change_language": "🌐 Tilni o‘zgartirish",
        "help_text": "Botdan foydalanish uchun avval universitet saytidagi hisobingizga kiring. Shundan so‘ng bugungi yoki haftalik dars jadvalingizni ko‘rishingiz mumkin.",
        "connect": "🔐 Tizimga kirish/chiqish",
        "enter_username": "📧 Emailingizni kiriting:",
        "enter_password": "🔑 Endi parolingizni kiriting:",
        "credentials_saved": (
            "✅ <b>Tabriklaymiz! Siz shaxsiy profilingizga muvaffaqiyatli ulandingiz!</b>\n\n"
            "Endi bot sizga dars jadvali haqidagi kerakli ma’lumotlarni ko‘rsatib turadi."
        ),
        "credentials_error": (
            "❌ Ma’lumotlarni saqlashda xatolik yuz berdi. "
            "Iltimos, keyinroq qayta urinib ko‘ring."
        ),
        "cancelled": "Jarayon bekor qilindi.",
        "send_text": "Iltimos, ma’lumotni matn ko‘rinishida yuboring."
    },

    "ru": {
        "welcome": "Здравствуйте, {name}!\n\nДобро пожаловать в бот расписания занятий университета. Выберите язык:",
        "language_selected": "✅ Выбран русский язык.",
        "pending": "⏳ Ваша заявка отправлена администратору. Дождитесь подтверждения.",
        "rejected": "❌ К сожалению, ваша заявка на использование бота отклонена.",
        "blocked": "🚫 Ваш доступ к боту ограничен.",
        "approved": "✅ Ваша заявка одобрена! Теперь вы можете пользоваться ботом.",
        "main_menu": "Главное меню. Выберите нужный раздел:",
        "today": "📅 Занятия на сегодня",
        "weekly": "📚 Расписание на неделю",
        "refresh": "🔄 Обновить расписание",
        "help": "ℹ️ Помощь",
        "change_language": "🌐 Изменить язык",
        "help_text": "Чтобы пользоваться ботом, сначала войдите в свой личный профиль на сайте университета. После этого вы сможете просматривать расписание на сегодня или на неделю.",
        "connect": "🔐 Вход/выход",
        "enter_username": "📧 Введите вашу электронную почту:",
        "enter_password": "🔑 Теперь введите ваш пароль:",
        "credentials_saved": (
            "✅ <b>Поздравляем! Вы успешно подключились к своему личному профилю!</b>\n\n"
            "Теперь вы можете получить своё личное расписание занятий."
        ),
        "credentials_error": (
            "❌ Ошибка при сохранении данных. Попробуйте позже."
        ),
        "cancelled": "Процесс отменён.",
        "send_text": "Пожалуйста, отправьте данные в текстовом формате."
    }
}


# ==========================================
# 4. KLAVIATURALAR
# ==========================================

for _lang, _texts in EXTRA_TEXTS.items():
    LANGUAGES[_lang].update(_texts)
    LANGUAGES[_lang]["monitor"] = monitoring.LABELS[_lang]["button"]

def _renew_terms(texts):
    """Obuna xabarlaridagi «foydalanish shartlari (ommaviy oferta)» — havola (OFFER_URL bo'lsa) yoki /oferta."""

    words = texts["terms_renew_link"]

    return f'<a href="{escape(OFFER_URL, quote=True)}">{words}</a>' if OFFER_URL else f"{words} (/oferta)"


for _texts in LANGUAGES.values():
    for _key in ("expired", "access_warning"):
        _texts[_key] = renewal_text(_texts, _key, PAYMENT_CARD, _renew_terms(_texts))

# Foydalanuvchi hali bazada yo'q (tili noma'lum): ikkala tilda
START_FIRST_TEXT = (
    "Iltimos, avval /start buyrug‘ini yuboring.\n"
    "Пожалуйста, сначала отправьте команду /start."
)

# Asosiy menyudagi hamma tugma nomlari (ikkala tilda)
MENU_BUTTON_KEYS = (
    "today", "now", "tomorrow", "weekly", "refresh", "monitor",
    "settings", "connect", "help", "change_language", "support",
)

# «❌ Suhbatni yakunlash» (ikkala tilda)
SUPPORT_END_LABELS = {LANGUAGES[_l]["support_end"] for _l in LANGUAGES}
SUPPORT_LABELS = {LANGUAGES[_l]["support"] for _l in LANGUAGES}
CHANGE_LANGUAGE_LABELS = {LANGUAGES[_l]["change_language"] for _l in LANGUAGES}

MENU_LABELS = {
    LANGUAGES[_l][_k] for _l in LANGUAGES for _k in MENU_BUTTON_KEYS
} | {
    # Eski nomlar: eski klaviaturasi hali yangilanmagan foydalanuvchilar uchun
    "🔐 Portal hisobini ulash",
    "🔐 Подключить аккаунт портала",
    "⏭ Keyingi dars",
    "⏭ Следующее занятие",
    admin_panel.PANEL_LABEL,
}


def language_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="🇺🇿 O‘zbek tili"),
                KeyboardButton(text="🇷🇺 Русский язык")
            ]
        ],
        resize_keyboard=True
    )


def main_keyboard(lang, user_id=None):
    """Asosiy menyu. Adminga (OWNER_ID) qo'shimcha «🛠 Admin panel» qatori."""

    texts = LANGUAGES[lang]

    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=texts["today"]),
                KeyboardButton(text=texts["now"])
            ],
            [
                KeyboardButton(text=texts["tomorrow"]),
                KeyboardButton(text=texts["weekly"])
            ],
            [KeyboardButton(text=texts["monitor"])],
            [
                KeyboardButton(text=texts["settings"]),
                KeyboardButton(text=texts["refresh"])
            ],
            [
                KeyboardButton(text=texts["help"]),
                KeyboardButton(text=texts["connect"])
            ],
            [
                KeyboardButton(text=texts["change_language"]),
                KeyboardButton(text=texts["support"])
            ]
        ] + (
            [[KeyboardButton(text=admin_panel.PANEL_LABEL)]] if user_id == OWNER_ID else []
        ),
        resize_keyboard=True
    )


def support_keyboard(lang):
    """Admin bilan suhbat paytida: faqat «❌ Suhbatni yakunlash»."""

    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=LANGUAGES[lang]["support_end"])]],
        resize_keyboard=True
    )


def approval_keyboard(telegram_id, with_reject=True):
    """Admin: qancha muddatga ruxsat berish (1 hafta / 1 oy / 3 oy / 6 oy / 1 yil / umrbod) yoki rad etish."""

    def button(period, icon="✅"):
        return InlineKeyboardButton(
            text=f"{icon} {access.period_label(period).capitalize()}",
            callback_data=f"grant:{telegram_id}:{period}"
        )

    rows = [
        [button("1w"), button("1m")],
        [button("3m"), button("6m")],
        [button("1y"), button("life", "♾")],
    ]

    if with_reject:
        rows.append([
            InlineKeyboardButton(text="❌ Rad etish", callback_data=f"reject:{telegram_id}")
        ])

    return InlineKeyboardMarkup(inline_keyboard=rows)


def expired_keyboard(lang):
    """Muddati tugagan foydalanuvchi: faqat «💬 Admin bilan aloqa» (chekni yuborish uchun)."""

    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=LANGUAGES[lang]["support"])]],
        resize_keyboard=True
    )


async def keyboard_for(user_id, lang):
    """
    Foydalanuvchi holatiga mos menyu: muddati tugagan — faqat admin bilan aloqa; hali ulanmagan yangi
    foydalanuvchi — menyusiz; aks holda asosiy menyu.
    """

    if user_id != OWNER_ID:
        user = await database.get_user(user_id)
        status = effective_status(user)

        if status in ("pending", "expired") and await may_connect(user):
            return first_menu_keyboard(lang)   # o'zbek platformasi — asosiy

        if status == "expired":
            return expired_keyboard(lang)

        if status == "pending":
            return ReplyKeyboardRemove()

    return main_keyboard(lang, user_id)



# ==========================================
# 5. YORDAMCHI FUNKSIYALAR
# ==========================================

async def send_main_menu(message: Message, lang: str):
    texts = LANGUAGES[lang]

    await message.answer(
        texts["main_menu"],
        reply_markup=main_keyboard(lang, message.from_user.id)
    )


def effective_status(user):
    """Bazadagi holat; tasdiqlangan-u muddati o'tgan bo'lsa — «expired» (fon tekshiruvini kutmasdan)."""

    if not user:
        return None

    status = user["status"]

    if status == "approved" and access.is_expired(user, datetime.now(TZ)):
        return "expired"

    return status


TRIAL_PERIOD = "1w"   # bepul sinov: birinchi ulanganda o'zi boshlanadi (har bir foydalanuvchiga bir marta)


def trial_end():
    return access.compute_until(TRIAL_PERIOD)


async def may_connect(user):
    """
    Saytga ulana oladimi: faol; yangi (hali muddati yo'q) — bepul hafta ulanganda boshlanadi; yoki 1 haftasi
    hech qachon ulanmasdan o'tib ketgan. Admin tasdig'i kerak emas. Bir xil qoida: database._MAY_CONNECT,
    database.save_connection. Bloklangan, rad etilgan va qaytgan (admin kutayotgan) foydalanuvchi — yo'q.
    """

    status = effective_status(user)

    if status == "approved":
        return True

    if status == "pending":
        return not user.get("access_period")

    return (
        status == "expired" and user.get("access_period") == TRIAL_PERIOD and not user.get("connected_at")
        and not user.get("trial_closed")   # admin muddatni ataylab tugatgan bo'lsa — yo'q
        and not await database.has_any_account(user["telegram_id"])
    )


async def show_access_status(message: Message, status: str, lang: str):
    texts = LANGUAGES[lang]
    user_id = message.from_user.id

    if status in ("pending", "expired") and await may_connect(await database.get_user(user_id)):
        # Hali ulanmagan: tasdiq kutilmaydi, darhol email so'raladi
        await start_first_login(user_id, lang, restart=True)

    elif status == "approved" and not await has_accepted_terms(user_id) and not await database.has_any_account(user_id):
        await start_first_login(user_id, lang, restart=True)   # shartlar qatori rasm ostida

    elif status in ("pending", "approved") and not await has_accepted_terms(message.from_user.id):
        # Shartlar paydo bo'lishidan oldin ulanganlar: rozilik bermaguncha bot ishlamaydi
        await send_terms_prompt(message, lang)

    elif status == "pending":
        await message.answer(pending_text(lang))

    elif status == "rejected":
        await message.answer(texts["rejected"])

    elif status == "blocked":
        await message.answer(texts["blocked"])

    elif status == "expired":
        await message.answer(texts["expired"], reply_markup=expired_keyboard(lang))

    elif status == "approved":
        await send_main_menu(message, lang)



# ==========================================
# SHAXSIY DARS JADVALINI OLISH
# ==========================================


# ==========================================
# JADVALNI TELEGRAMGA YUBORISH
# ==========================================

async def send_schedule_to_user(
    message,
    telegram_id,
    lang,
    today_only=False,
    force_refresh=False
):


    texts = LANGUAGES[lang]

    status_message = None

    try:
        # Talaba kamida bitta universitet saytiga ulanganmi?
        if not await database.has_any_account(telegram_id):
            await message.answer(texts["connect_first"])
            return

        loading_text = (
            "⏳ Jadval yuklanmoqda..."
            if lang == "uz"
            else "⏳ Загружается расписание..."
        )

        status_message = await message.answer(loading_text)

        # Bugungi jadval: 1-sayt darsi boshlanayotgan yoki davom etayotgan bo'lsa, holat («davom etmoqda»,
        # «kutilmoqda») saytdan qayta olinadi — «Hozirgi darslar» kabi, 10 soniya chegarasi bilan.
        fresh_needed = (
            today_only and not force_refresh and await today_needs_fresh_check(telegram_id, lang)
        )

        schedule, from_cache, stale = await get_student_schedule_data(
            telegram_id=telegram_id,
            lang=lang,
            force_refresh=force_refresh,
            # "Bugun" uchun jadval yangiroq bo'lishi kerak (dars holati o'zgaradi)
            max_age_minutes=(
                NOW_MAX_AGE_MINUTES if fresh_needed else 20 if today_only else 120
            ),
            **({"timeout_seconds": NOW_TIMEOUT_SECONDS} if fresh_needed else {})
        )

        # Bugungi kun bir marta aniqlanadi (kun nomi, «dam olish» va sarlavha bir xil vaqtdan)
        now = datetime.now(TZ)

        if today_only:
            schedule = get_today_schedule(schedule, lang, now=now)

        has_lessons = any(day.get("lessons") for day in schedule or [])

        if not today_only and any(day.get("holiday") or day.get("marks") for day in schedule or []):
            # Masalan, oraliq imtihoni haftasi: dars yo'q, lekin sayt kunlarni belgilagan — jadval ko'rsatiladi
            has_lessons = True

        notice = day_notice(schedule[0], lang, "today") if today_only and schedule else ""

        if today_only and not has_lessons and schedule and schedule[0].get("holiday"):
            # Sayt bugunni «Dam olish kuni» deb belgilagan
            await status_message.edit_text(notice)
            return

        if today_only and not has_lessons and now.weekday() == 6:
            # Yakshanba — dam olish kuni
            await status_message.edit_text(f"{notice}\n\n{texts['day_off_today']}" if notice else texts["day_off_today"])
            return

        if today_only and not has_lessons and notice:
            # Darslar yo'q, lekin 2-sayt kalendarida kun yozuvi bor («📌 Новый Год …»)
            empty_today = "📭 Bugun darslaringiz topilmadi." if lang == "uz" else "📭 На сегодня занятий не найдено."
            await status_message.edit_text(f"{notice}\n\n{empty_today}")
            return

        if not has_lessons:
            result_text = (
                "📭 Bugun darslaringiz topilmadi."
                if lang == "uz" and today_only
                else "📭 На сегодня занятий не найдено."
                if today_only
                else "📭 Bu haftaga onlayn darslar rejalashtirilmagan."
                if lang == "uz"
                else "📭 На этой неделе онлайн-занятий не запланировано."
            )

            await status_message.edit_text(result_text)
            return

        blocks = schedule_blocks(schedule, lang, show_status=today_only, now=now, show_day=not today_only)
        if today_only:
            blocks.insert(0, texts["today_title"].format(date=day_with_date(now, lang)))
        else:
            blocks.insert(0, texts["week_title"])
        chunks = message_pages(blocks)

        keyboard = site_keyboard(schedule, lang)

        for index, chunk in enumerate(chunks):
            await message.answer(
                chunk,
                disable_web_page_preview=True,
                reply_markup=keyboard if index == len(chunks) - 1 else None
            )

        if stale:
            warning = (
                "⚠️ Universitet sayti vaqtincha ishlamayapti. "
                "Oxirgi saqlangan jadval ko‘rsatildi."
                if lang == "uz"
                else "⚠️ Сайт университета временно не работает. "
                     "Показано последнее сохранённое расписание."
            )

            await message.answer(warning)

        elif from_cache:
            logger.info(
                "Jadval keshdan olindi. Telegram ID: %s",
                telegram_id
            )

        try:
            await status_message.delete()
        except Exception:
            logger.warning("Yuklanish xabarini o'chirib bo'lmadi.")

    except Exception:
        logger.exception(
            "Foydalanuvchiga jadval yuborilmadi. Telegram ID: %s",
            telegram_id
        )

        error_text = (
            "❌ Jadvalni olishda xatolik yuz berdi.\n\n"
            "Universitet saytidagi shaxsiy ma'lumotlaringizni tekshiring yoki keyinroq urinib ko‘ring."
            if lang == "uz"
            else "❌ Не удалось получить расписание.\n\n"
                 "Проверьте ваши личные данные на сайте университета или попробуйте позже."
        )

        if status_message:
            await status_message.edit_text(error_text)
        else:
            await message.answer(error_text)


# Dars boshlanishidan shuncha oldin «Bugungi darslar» saytni qayta tekshiradi: ustoz darsni vaqtidan
# oldin ochishi mumkin (masalan 17:30 darsi 17:10 da) — buni ham ko'rsatish uchun
TODAY_FRESH_BEFORE_MINUTES = 30


async def today_needs_fresh_check(telegram_id, lang, now=None):
    """
    «Bugungi darslar» uchun: 1-sayt darsi hozir boshlanayotgan yoki davom etayotgan bo'lsa (saqlangan jadvalga
    ko'ra) — True: dars holati saytdan qayta olinishi kerak. Faqat bazaga qaraydi (saytga bormaydi).
    2-sayt darslari kalendardagi aniq vaqt bo'yicha hisoblanadi — ular uchun qayta tekshiruv shart emas.
    """

    now = now or datetime.now(TZ)

    try:
        cached = await load_cached_schedule(telegram_id, lang)
    except Exception:
        logger.warning("Saqlangan jadvalni o'qib bo'lmadi. ID: %s", telegram_id)
        return False

    if not cached or not cached.get("same_week"):
        return False

    if cached.get("age_minutes", NOW_MAX_AGE_MINUTES) < NOW_MAX_AGE_MINUTES:
        return False

    for day in get_today_schedule(cached.get("data"), now=now):
        for lesson in day.get("lessons", []):
            if lesson.get("source") == "moodle" or lesson.get("status") == "past":
                continue

            start = lesson_start(lesson, now.date())

            if start is None:
                continue

            if (
                start - timedelta(minutes=TODAY_FRESH_BEFORE_MINUTES)
                <= now
                < start + timedelta(minutes=MAX_LESSON_MINUTES)
            ):
                return True

    return False


# ==========================================
# 6. /START — RO‘YXATDAN O‘TISH
# ==========================================

@dp.message(CommandStart())
async def start_handler(message: Message, state: FSMContext):

    # Yarim qolgan login/parol jarayoni bo'lsa, bekor qilinadi
    await state.clear()

    user = message.from_user

    status = await database.register_user(
        telegram_id=user.id,
        full_name=user.full_name,
        username=user.username
    )

    # Administrator uchun alohida imkoniyat
    if user.id == OWNER_ID:
        await message.answer(
            "👋 <b>Administrator paneliga xush kelibsiz!</b>\n\n"
            "Bot ishlashga tayyor."
        )

        await send_main_menu(message, "uz")
        return

    # Foydalanuvchining tilini bazadan olish
    lang = await database.get_user_language(user.id)

    if lang not in LANGUAGES:
        lang = "uz"

    account = await database.get_user(user.id)
    status = effective_status(account) or status

    # Yangi (yoki hali ulanmagan) foydalanuvchi: salom -> rasm + izoh -> email so'rovi
    if status in ("pending", "expired") and await may_connect(account):
        await message.answer(LANGUAGES[lang]["intro"], reply_markup=first_menu_keyboard(lang))
        await start_first_login(user.id, lang, restart=True)
        return

    await show_access_status(message, status, lang)

    if status == "pending" and await has_accepted_terms(user.id):
        await notify_admin_returned(user.id)

    if status == "approved" and await has_accepted_terms(user.id):
        await start_first_login(user.id, lang)


# ==========================================
# OMMAVIY OFERTA (FOYDALANISH SHARTLARI)
# ==========================================

def pending_text(lang):
    """«So'rovingiz adminga yuborildi» + to'lov tartibi (karta raqami sozlangan bo'lsa — u ham)."""

    text = LANGUAGES[lang]["pending"]

    text += "\n" + renewal_text(LANGUAGES[lang], "pay_card", PAYMENT_CARD, "")

    return text


def offer_link(lang, key="terms_link_text"):
    """Oferta havolasi so'z ustida: <a href="…">foydalanish shartlari</a> (havola sozlanmagan bo'lsa — oddiy matn)."""

    if not OFFER_URL:
        return LANGUAGES[lang]["terms_no_link"]

    return f'<a href="{escape(OFFER_URL, quote=True)}">{LANGUAGES[lang][key]}</a>'


# Shartlarning 1.2-bandi: oferta ko'rsatilganda «Ha, roziman» tugmasini bosish bilan qabul qilinadi.
# Tugma oddiy klaviatura tugmasi — bosilganda «Ha, roziman» matni yuboriladi; qo'lda «ha» yozilsa ham qabul.
TERMS_YES_WORDS = {"ha", "xa", "ha roziman", "xa roziman", "да", "да согласен", "да согласна"}


def is_terms_yes(text):
    if not isinstance(text, str):
        return False

    normalized = " ".join(text.replace(",", " ").replace("✅", " ").strip().strip("!.").lower().split())

    return normalized in TERMS_YES_WORDS


def terms_keyboard(lang):
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=LANGUAGES[lang]["terms_btn"])]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


async def has_accepted_terms(telegram_id):
    if telegram_id == OWNER_ID:
        return True

    user = await database.get_user(telegram_id)

    return bool(user and user.get("terms_accepted_at"))


async def send_terms_prompt(message: Message, lang):
    await message.answer(
        LANGUAGES[lang]["terms_prompt"].format(link=offer_link(lang)),
        reply_markup=terms_keyboard(lang),
        disable_web_page_preview=True,
    )


# Kutayotgan foydalanuvchi /start ni qayta-qayta bossa, adminga shundan tez-tez so'rov bormaydi
NEW_USER_NOTIFY_COOLDOWN = 6 * 3600   # soniya
_admin_notified = {}                  # telegram_id -> oxirgi so'rov vaqti


async def notify_admin_returned(telegram_id):
    """
    Adminga so'rov (6 soatda ko'pi bilan 1 marta): faqat botni bloklab ketib QAYTGAN, muddati bor foydalanuvchi
    haqida. Yangi foydalanuvchilar uchun xabar yuborilmaydi — ular tasdiqsiz ulanadi.
    """

    now = datetime.now(TZ)
    last = _admin_notified.get(telegram_id)

    if last and (now - last).total_seconds() < NEW_USER_NOTIFY_COOLDOWN:
        return

    user = await database.get_user(telegram_id)

    if user and user.get("status") == "pending" and user.get("left_reason") and user.get("access_period"):
        await notify_admin_returned_user(user)
        _admin_notified[telegram_id] = now


async def notify_admin_returned_user(user):
    """Adminga: botni bloklab ketgan (yoki o'chirilgan) foydalanuvchi qaytdi — muddatini saqlab qaytarish tugmasi bilan."""

    telegram_id = user["telegram_id"]
    reason = user.get("left_reason")
    left_at = user.get("left_at")
    period = user.get("access_period")

    lines = [
        "🔄 <b>Qaytgan foydalanuvchi</b>\n",
        f"👤 Ismi: {escape(str(user.get('full_name') or '-'))}",
        f"🆔 Telegram ID: <code>{telegram_id}</code>",
        f"🔗 Username: @{escape(str(user.get('username') or 'mavjud emas'))}",
        f"{reach.REASON_ICONS.get(reason, '🚫')} Avval: {reach.REASON_NAMES.get(reason, reason)}"
        + (f" ({left_at.astimezone(TZ):%d.%m.%Y %H:%M})" if left_at else ""),
        "Login-parol va jadvali o'chirilgan — tasdiqlasangiz, saytga qayta kiradi.",
    ]

    rows = []

    if period:
        if access.is_expired(user):
            lines.append(
                f"\n⌛ Muddati tugagan ({access.describe(period, user.get('access_until'))}). "
                "«Qaytarish» — uzaytirish so'rash imkoni bilan qaytaradi."
            )
        else:
            lines.append(f"\n🗓 To'langan muddat: <b>{access.describe(period, user.get('access_until'))}</b>")

        rows.append([InlineKeyboardButton(
            text="✅ Qaytarish (muddat saqlanadi)", callback_data=f"restore:{telegram_id}"
        )])
        lines.append("Yoki yangi muddat tanlang. Bepul sinov muddati qayta berilmaydi.")
    else:
        lines.append("\nAvval obunasi bo'lmagan: muddat tanlang yoki rad eting.")

    rows.extend(approval_keyboard(telegram_id).inline_keyboard)

    try:
        await bot.send_message(OWNER_ID, "\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    except Exception:
        logger.exception("Adminga qaytgan foydalanuvchi xabari yuborilmadi")


async def handle_returning_user(update, user_id):
    """
    Bloklab/o'chirib ketgan («left») foydalanuvchidan xabar yoki blokdan chiqarish keldi:
    holati «pending» bo'ladi, unga tushuntirish, adminga tasdiqlash so'rovi yuboriladi.
    Qaytaradi: True — yangilanish shu yerda ishlandi (oddiy handlerga berilmaydi).
    """

    if user_id == OWNER_ID:
        return False

    member = getattr(update, "my_chat_member", None)

    if member is not None and getattr(getattr(member, "new_chat_member", None), "status", None) in ("kicked", "left"):
        return False   # bloklash — chat_member_handler ishlaydi

    try:
        row = await database.mark_user_returned(user_id)
    except Exception:
        logger.exception("Qaytgan foydalanuvchini tekshirib bo'lmadi: %s", user_id)
        return False

    if not row:
        return False

    logger.info("Foydalanuvchi %s qaytdi (avval: %s)", user_id, row["left_reason"])

    if not row["access_period"]:
        # Avval obunasi bo'lmagan: oddiy yangi foydalanuvchi kabi (/start, shartlar, so'rov)
        return False

    lang = row["language"] if row["language"] in LANGUAGES else "uz"
    texts = LANGUAGES[lang]

    if access.is_expired(row):
        line = texts["returned_expired"]
    else:
        line = texts["returned_keep"].format(value=access.describe(row["access_period"], row["access_until"], lang))

    try:
        await bot.send_message(user_id, texts["returned_user"].format(access=line), reply_markup=ReplyKeyboardRemove())
    except TelegramForbiddenError as error:
        await reach.handle_unreachable(bot, user_id, error)
        return True
    except Exception:
        logger.exception("Qaytgan foydalanuvchiga xabar yuborilmadi: %s", user_id)

    _admin_notified.pop(user_id, None)
    await notify_admin_returned(user_id)

    callback = getattr(update, "callback_query", None)

    if callback is not None:
        await ack_callback(bot, callback.id)

    return True


@dp.my_chat_member()
async def chat_member_handler(event: ChatMemberUpdated):
    """Foydalanuvchi botni bloklasa — darhol belgilanadi, login-paroli va jadvali o'chiriladi."""

    if getattr(event.chat, "type", None) != "private":
        return

    if event.new_chat_member.status == "kicked":
        await reach.handle_unreachable(bot, event.chat.id, "bot was blocked by the user")


async def accept_terms_flow(user_id, reply):
    """
    Foydalanuvchi ofertani qabul qildi («ha» yozdi). reply — javob yuborish funksiyasi (message.answer).
    Qaytaradi: True — shu safar qabul qilindi; False — avval qabul qilingan yoki foydalanuvchi yo'q.
    """

    user = await database.get_user(user_id)

    if not user or user.get("terms_accepted_at"):
        return False

    lang = await database.get_user_language(user_id)
    lang = lang if lang in LANGUAGES else "uz"

    await database.accept_terms(user_id)

    status = effective_status(user)

    if status in ("pending", "expired") and await may_connect(user):
        # Eski «Ha, roziman» tugmasi hali ekranida turgan yangi foydalanuvchi: darhol ulanadi
        await reply(LANGUAGES[lang]["terms_accepted"], reply_markup=ReplyKeyboardRemove())
        await start_first_login(user_id, lang)
    elif status == "pending":
        await reply(LANGUAGES[lang]["terms_accepted"], reply_markup=ReplyKeyboardRemove())
        await reply(pending_text(lang))
        await notify_admin_returned(user_id)
    elif status == "approved":
        await reply(LANGUAGES[lang]["terms_accepted"], reply_markup=main_keyboard(lang, user_id))
        await start_first_login(user_id, lang)
    else:
        await reply(LANGUAGES[lang]["terms_accepted"], reply_markup=ReplyKeyboardRemove())
        await reply(
            LANGUAGES[lang].get(status, LANGUAGES[lang]["pending"]),
            **({"reply_markup": expired_keyboard(lang)} if status == "expired" else {}),
        )

    return True


# Faqat hech qanday jarayonda bo'lmaganda (suhbat yoki login paytidagi «ha» o'z joyiga boradi)
@dp.message(StateFilter(None), F.text.func(is_terms_yes))
async def terms_yes_handler(message: Message):
    """«ha» / «Ha» / «да» — ofertani qabul qilish. Avval qabul qilgan bo'lsa — oddiy matn kabi."""

    if message.from_user.id == OWNER_ID or not await accept_terms_flow(message.from_user.id, message.answer):
        lang = await get_approved_lang(message)

        if lang:
            await send_greeting(message, lang)


@dp.callback_query(F.data == "terms:ok")
async def terms_accept_handler(callback: CallbackQuery):
    """Oldingi versiyadagi «✅ Shartlarga roziman» tugmasi (eski xabarlar uchun)."""

    await safe_answer(callback)

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await accept_terms_flow(callback.from_user.id, callback.message.answer)


@dp.message(Command("oferta"))
async def oferta_command(message: Message):
    lang = await database.get_user_language(message.from_user.id)
    lang = lang if lang in LANGUAGES else "uz"

    if OFFER_URL:
        await message.answer(
            LANGUAGES[lang]["oferta"].format(link=offer_link(lang, "oferta_link_text")),
            disable_web_page_preview=True,
        )
    else:
        await message.answer(LANGUAGES[lang]["oferta_missing"])


# ---------- /video — botdan foydalanish bo'yicha video qo'llanma ----------
# Video GitHub'da emas: admin /setvideo bilan botga bir marta yuboradi, Telegram file_id bazada saqlanadi.
GUIDE_VIDEO_KEY = "guide_video"
GUIDE_VIDEO_KINDS = ("video", "animation", "document")


async def send_guide_video(chat_id, lang):
    texts = LANGUAGES[lang if lang in LANGUAGES else "uz"]
    stored = await database.get_setting(GUIDE_VIDEO_KEY)
    kind, _, file_id = (stored or "").partition(":")

    if kind not in GUIDE_VIDEO_KINDS or not file_id:
        await bot.send_message(chat_id, texts["video_missing"])
        return False

    sender = {"video": bot.send_video, "animation": bot.send_animation, "document": bot.send_document}[kind]

    try:
        await sender(chat_id, file_id, caption=texts["video_caption"])
    except TelegramBadRequest:
        logger.exception("Video qo'llanmani yuborib bo'lmadi (file_id eskirgan?)")
        await bot.send_message(chat_id, texts["video_missing"])
        return False

    return True


@dp.message(Command("video"))
async def video_command(message: Message):
    lang = await database.get_user_language(message.from_user.id)
    await send_guide_video(message.chat.id, lang)


@dp.message(Command("setvideo"), F.from_user.id == OWNER_ID)
async def set_video_command(message: Message, state: FSMContext):
    await state.set_state(AdminStates.set_video)
    await message.answer(
        "🎬 /video qo'llanmasi uchun videoni yuboring (video yoki fayl sifatida). "
        "Eskisi bo'lsa, almashtiriladi.\nBekor qilish: /cancel"
    )


async def admin_set_video_handler(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        await state.clear()
        return

    video = getattr(message, "video", None)
    animation = getattr(message, "animation", None)
    document = getattr(message, "document", None)

    if video:
        kind, file_id = "video", video.file_id
    elif animation:
        kind, file_id = "animation", animation.file_id
    elif document and str(getattr(document, "mime_type", "") or "").startswith("video/"):
        kind, file_id = "document", document.file_id
    else:
        await message.answer("Bu video emas. Videoni yuboring yoki /cancel.")
        return

    await database.set_setting(GUIDE_VIDEO_KEY, f"{kind}:{file_id}")
    await state.clear()
    await message.answer("✅ Video saqlandi. Foydalanuvchilar uni /video buyrug'i bilan oladi. Mana u qanday boradi:")
    await send_guide_video(message.chat.id, await _admin_lang())


# ==========================================
# 7. TIL TANLASH
# ==========================================

@dp.message(F.text.in_(["🇺🇿 O‘zbek tili", "🇷🇺 Русский язык"]))
async def language_handler(message: Message):

    user_id = message.from_user.id

    lang = "uz" if message.text == "🇺🇿 O‘zbek tili" else "ru"

    await database.set_user_language(user_id, lang)

    # Administrator uchun
    if user_id == OWNER_ID:
        await message.answer(
            LANGUAGES[lang]["language_selected"]
        )
        await send_main_menu(message, lang)
        return

    # Foydalanuvchi holatini tekshirish
    status = await database.get_user(user_id)

    if not status:
        await message.answer(START_FIRST_TEXT)
        return

    await message.answer(LANGUAGES[lang]["language_selected"])

    await show_access_status(
        message,
        effective_status(status),
        lang
    )


# ==========================================
# 8. ADMINISTRATOR: TASDIQLASH / RAD ETISH
# ==========================================

@dp.callback_query(F.data.startswith("approve:"))
async def approve_user_handler(callback: CallbackQuery):

    if callback.from_user.id != OWNER_ID:
        await safe_answer(callback, 
            "Bu amal faqat administrator uchun!",
            show_alert=True
        )
        return

    # Eski «✅ Tasdiqlash» tugmasi (muddat tanlash qo'shilishidan oldingi xabarlar): muddat so'raladi
    telegram_id = int(callback.data.split(":")[1])

    await safe_answer(callback, "Foydalanish muddatini tanlang.")

    await callback.message.edit_reply_markup(reply_markup=approval_keyboard(telegram_id))


@dp.callback_query(F.data.startswith("grant:"))
async def grant_access_handler(callback: CallbackQuery):
    """Admin foydalanuvchiga muddat berdi: 1 hafta / 1 oy / 3 oy / 6 oy / 1 yil / umrbod."""

    if callback.from_user.id != OWNER_ID:
        await safe_answer(callback, "Bu amal faqat administrator uchun!", show_alert=True)
        return

    parts = callback.data.split(":")

    confirmed = len(parts) == 4 and parts[-1] == "replace-life"
    if confirmed:
        parts.pop()
    if len(parts) != 3 or not parts[1].lstrip("-").isdigit() or not access.is_period(parts[2]):
        await safe_answer(callback)
        return

    telegram_id, period = int(parts[1]), parts[2]

    user = await database.get_user(telegram_id)

    if not user:
        await safe_answer(callback, "Bunday foydalanuvchi topilmadi.", show_alert=True)
        return

    now = datetime.now(TZ)
    active = user.get("status") == "approved" and not access.is_expired(user, now)

    # Muddati hali tugamagan bo'lsa — uzaytiriladi (joriy tugash vaqtidan boshlab)
    until = access.compute_until(period, now, user.get("access_until") if active else None)

    stored = access.WEEK if period == TRIAL_PERIOD and user.get("connected_at") else period
    if active and user.get("access_until") is None and until is not None and not confirmed:
        await safe_answer(callback, "Umrbod obunani qisqartirish uchun alohida tasdiq kerak.", show_alert=True)
        await callback.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"Umrbod o‘rniga {access.period_label(period)} — tasdiqlash",
                                  callback_data=f"grant:{telegram_id}:{period}:replace-life")],
            [InlineKeyboardButton(text="Bekor qilish", callback_data=f"approve:{telegram_id}")],
        ]))
        return
    try:
        granted = await database.grant_access(telegram_id, until, stored, replace_lifetime=confirmed)
    except database.SharedSubscriptionError:
        await safe_answer(callback, "Obuna boshqa hisobdan o‘tgan. Muddatni obuna berilgan Telegram hisobida yoki ilovada o‘zgartiring.", show_alert=True)
        return
    if not granted:
        await safe_answer(callback, "Obuna holati o‘zgardi. Qayta tekshiring.", show_alert=True)
        return
    await share_term(telegram_id)
    await safe_answer(callback, "Saqlandi.")

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    name = escape(str(user.get("full_name") or telegram_id))
    action = "muddati yangilandi" if active else "tasdiqlandi"

    await callback.message.answer(
        f"✅ <b>{name}</b> (<code>{telegram_id}</code>) {action}: {access.describe(period, until, 'uz')}"
    )

    try:
        lang = await database.get_user_language(telegram_id)
        lang = lang if lang in LANGUAGES else "uz"
        key = "access_extended" if active else "access_granted"

        await bot.send_message(
            telegram_id,
            LANGUAGES[lang][key].format(value=access.describe(period, until, lang))
        )

        if user.get("terms_accepted_at"):
            await send_main_menu_for_user(telegram_id, lang)

            if not active:
                await start_first_login(telegram_id, lang)
        elif not await database.has_any_account(telegram_id):
            await start_first_login(telegram_id, lang)   # shartlar qatori rasm ostida
        else:
            # Shartlar paydo bo'lishidan oldin so'rov yuborganlar: menyu o'rniga darhol oferta.
            # «Ha, roziman» bosilgach accept_terms_flow menyuni o'zi ochadi.
            await bot.send_message(
                telegram_id,
                LANGUAGES[lang]["terms_prompt"].format(link=offer_link(lang)),
                reply_markup=terms_keyboard(lang),
                disable_web_page_preview=True,
            )

    except TelegramForbiddenError as error:
        await reach.handle_unreachable(bot, telegram_id, error)
        await callback.message.answer("⚠️ Foydalanuvchiga xabar yetmadi — u botni bloklagan yoki akkaunti o'chirilgan.")
    except Exception:
        logger.exception("Tasdiqlangan foydalanuvchiga xabar yuborilmadi")


@dp.callback_query(F.data.startswith("restore:"))
async def restore_user_handler(callback: CallbackQuery):
    """Admin: qaytgan foydalanuvchini to'langan muddatini saqlab qaytaradi."""

    if callback.from_user.id != OWNER_ID:
        await safe_answer(callback, "Bu amal faqat administrator uchun!", show_alert=True)
        return

    raw = callback.data.split(":", 1)[1]

    if not raw.lstrip("-").isdigit():
        await safe_answer(callback)
        return

    telegram_id = int(raw)
    row = await database.restore_returned_user(telegram_id)

    if not row:
        await safe_answer(callback, "Bu foydalanuvchi allaqachon ko'rib chiqilgan.", show_alert=True)
        return

    await safe_answer(callback, "Saqlandi.")

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    user = await database.get_user(telegram_id)
    name = escape(str((user.get("full_name") if user else None) or telegram_id))
    lang = (user.get("language") if user else None) or "uz"
    lang = lang if lang in LANGUAGES else "uz"
    expired = row["status"] == "expired"

    if expired:
        await callback.message.answer(
            f"⌛ <b>{name}</b> (<code>{telegram_id}</code>) qaytarildi, lekin muddati tugagan. "
            "Uzaytirish uchun muddat tanlang:",
            reply_markup=approval_keyboard(telegram_id, with_reject=False)
        )
    else:
        await callback.message.answer(
            f"✅ <b>{name}</b> (<code>{telegram_id}</code>) qaytarildi: "
            f"{access.describe(row['access_period'], row['access_until'], 'uz')}"
        )

    try:
        if expired:
            await bot.send_message(telegram_id, LANGUAGES[lang]["expired"], reply_markup=expired_keyboard(lang))
        else:
            await bot.send_message(
                telegram_id,
                LANGUAGES[lang]["returned_ok"].format(
                    value=access.describe(row["access_period"], row["access_until"], lang)
                )
            )
            await send_main_menu_for_user(telegram_id, lang)
            await start_first_login(telegram_id, lang)
    except TelegramForbiddenError as error:
        await reach.handle_unreachable(bot, telegram_id, error)
        await callback.message.answer("⚠️ Foydalanuvchiga xabar yetmadi — u botni yana bloklagan yoki akkaunti o'chirilgan.")
    except Exception:
        logger.exception("Qaytarilgan foydalanuvchiga xabar yuborilmadi")


# Muddatni uzaytirish so'rovlari: foydalanuvchi -> oxirgi so'rov vaqti (tugmani qayta-qayta bosmasin)
@dp.callback_query(F.data == "renew:req")
async def renew_request_handler(callback: CallbackQuery):
    """
    Eski xabarlardagi «📨 Uzaytirishni so‘rash» tugmasi: adminga so'rov ENDI YUBORILMAYDI —
    foydalanuvchiga obuna (karta, narxlar) haqidagi xabar va «💬 Admin bilan aloqa» tugmasi.
    """

    user_id = callback.from_user.id
    lang = await database.get_user_language(user_id)
    lang = lang if lang in LANGUAGES else "uz"
    await safe_answer(callback)

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    if effective_status(await database.get_user(user_id)) == "expired":
        await callback.message.answer(LANGUAGES[lang]["expired"], reply_markup=expired_keyboard(lang))


@dp.callback_query(F.data.startswith("reject:"))
async def reject_user_handler(callback: CallbackQuery):

    if callback.from_user.id != OWNER_ID:
        await safe_answer(callback, 
            "Bu amal faqat administrator uchun!",
            show_alert=True
        )
        return

    telegram_id = int(callback.data.split(":")[1])

    await database.update_user_status(
        telegram_id,
        "rejected"
    )

    await safe_answer(callback, "So‘rov rad etildi.")

    await callback.message.edit_reply_markup(reply_markup=None)

    await callback.message.answer(
        f"❌ <code>{telegram_id}</code> rad etildi."
    )

    try:
        lang = await database.get_user_language(telegram_id)

        await bot.send_message(
            telegram_id,
            LANGUAGES[lang]["rejected"]
        )

    except Exception:
        logger.exception("Rad etilgan foydalanuvchiga xabar yuborilmadi")


async def send_main_menu_for_user(telegram_id, lang):
    await bot.send_message(
        telegram_id,
        LANGUAGES[lang]["main_menu"],
        reply_markup=main_keyboard(lang, telegram_id)
    )



# ==========================================
# PORTAL HISOBINI ULASH
# ==========================================

async def delete_sensitive_message(message: Message):
    """
    Foydalanuvchi yuborgan maxfiy xabarni o'chirishga urinadi.
    """

    try:
        await message.delete()
        return True

    except Exception:
        logger.warning(
            "Maxfiy xabarni o'chirib bo'lmadi. "
            "Telegram ID: %s",
            message.from_user.id
        )
        return False


BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# GitHub'ga yuklangan rasm (main.py bilan bir papkada turishi kerak).
# Boshqa joyda bo'lsa, LOGIN_IMAGE_PATH o'zgaruvchisida yo'lini ko'rsating.
LOGIN_IMAGE_NAMES = (
    "reply_images.webp",
    "reply_images.jpg",
    "reply_images.jpeg",
    "reply_images.png",
)

# Ikkinchi sayt (do-kazankiu.ru) uchun alohida rasm. Boshqa joyda bo'lsa: LOGIN_IMAGE2_PATH
LOGIN_IMAGE2_NAMES = (
    "reply_images2.png",
    "reply_images2.jpg",
    "reply_images2.jpeg",
    "reply_images2.webp",
)

# Har bir sayt: (rasm nomlari, yo'l ko'rsatiladigan o'zgaruvchi, izoh matni kaliti)
LOGIN_INTROS = {
    1: (LOGIN_IMAGE_NAMES, "LOGIN_IMAGE_PATH", "login_intro"),
    2: (LOGIN_IMAGE2_NAMES, "LOGIN_IMAGE2_PATH", "login_intro_moodle"),
}

_login_image_cache = {}  # Telegram file_id (har bir sayt uchun alohida): rasm qayta yuklanmasin


def find_login_images(uni=1):
    names, env_name, _ = LOGIN_INTROS[uni]

    candidates = []

    custom = os.getenv(env_name)

    if custom:
        candidates.append(custom)

    for folder in (BASE_DIR, os.path.join(BASE_DIR, "images"), os.path.join(BASE_DIR, "assets")):
        for name in names:
            candidates.append(os.path.join(folder, name))

    return [path for path in candidates if os.path.isfile(path)]


async def send_login_intro(message: Message, lang: str, uni: int = 1, reply_markup=None):
    """
    Tizimga kirishdan oldin: rasm + izoh («... shaxsiy profilingizga ulanishingiz zarur!»).
    Har bir sayt o'z rasmi va matni bilan. Rasm topilmasa yoki yuborib bo'lmasa, faqat matn.
    """

    caption = LANGUAGES[lang][LOGIN_INTROS[uni][2]]

    extra = {"reply_markup": reply_markup} if reply_markup is not None else {}

    cache_key = "file_id" if uni == 1 else f"file_id_{uni}"

    file_id = _login_image_cache.get(cache_key)

    if file_id:
        try:
            await message.answer_photo(file_id, caption=caption, **extra)
            return
        except Exception:
            _login_image_cache.pop(cache_key, None)

    for path in find_login_images(uni):
        try:
            sent = await message.answer_photo(FSInputFile(path), caption=caption, **extra)

            try:
                _login_image_cache[cache_key] = sent.photo[-1].file_id
            except Exception:
                pass

            return

        except Exception as error:
            logger.warning("Kirish rasmini yuborib bo'lmadi (%s): %s", path, error)

    await message.answer(caption, **extra)


async def start_connect_handler(
    message: Message,
    state: FSMContext
):
    user_id = message.from_user.id

    lang = await database.get_user_language(user_id)

    if lang not in LANGUAGES:
        lang = "uz"

    # Administrator yoki tasdiqlangan talaba
    if user_id != OWNER_ID:
        user = await database.get_user(user_id)

        if not user:
            await message.answer(START_FIRST_TEXT)
            return

        status = effective_status(user)

        if status != "approved":
            await show_access_status(message, status, lang)
            return

    # Ikki universitet: har birining holati va «kirish»/«chiqish» tugmalari
    await state.clear()
    await send_connected_view(message, lang)


def first_menu_keyboard(lang, uni=1):
    """
    Hali saytga ulanmagan foydalanuvchining pastki menyusi: boshqa platformaga o'tish (asosiysi — o'zbek
    platformasi, rus platformasi tanlov sifatida), til tanlash va admin bilan aloqa.
    """

    texts = LANGUAGES[lang]
    other = 1 if uni == 2 else 2

    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=texts[f"first_uni{other}"])],
            [KeyboardButton(text=texts["change_language"]), KeyboardButton(text=texts["support"])],
        ],
        resize_keyboard=True,
    )


# Pastki menyudagi platforma tugmalari (ikkala tilda): matn -> sayt raqami
FIRST_UNI_LABELS = {LANGUAGES[_l][f"first_uni{_u}"]: _u for _l in LANGUAGES for _u in (1, 2)}


# Endi admin tasdig'isiz ham ulanish mumkin: bot orqali parol tanlab ko'rishning oldi olinadi.
# Urinishlar bazada (login_failures) — bot qayta ishga tushsa ham yo'qolmaydi.
LOGIN_FAIL_LIMIT = 5
LOGIN_FAIL_WINDOW = 30 * 60   # soniya


async def recent_login_failures(user_id):
    return await database.count_login_failures(user_id, LOGIN_FAIL_WINDOW)


async def note_login_failure(user_id):
    try:
        await database.add_login_failure(user_id)
    except Exception:
        logger.exception("Xato urinishni saqlab bo'lmadi. ID: %s", user_id)


async def finish_connect(message: Message, user_id, lang, first, trial_until):
    """Ulanish tugadi (hammasi saqlangan): menyu; birinchi marta bo'lsa — bepul hafta, haftalik jadval va taklif."""

    # Loginida obuna bor talabaga bot ham shu muddatga ochiladi: «bepul hafta boshlandi» deb yozilmaydi
    await sync_app_term(user_id)

    try:
        user = await database.get_user(user_id)

        if effective_status(user) == "expired":
            texts = LANGUAGES[lang]
            await message.answer(texts["trial_used"])
            await message.answer(texts["expired"], reply_markup=expired_keyboard(lang))
            return

        if trial_until:
            trial_until = user["access_until"] if user["access_period"] == TRIAL_PERIOD else None

        await _finish_connect(message, user_id, lang, first, trial_until)
    except TelegramForbiddenError:
        raise
    except Exception:
        # Ulanish saqlangan — bu yerdagi xato «ulanib bo'lmadi» deb ko'rsatilmaydi
        logger.exception("Ulanishdan keyingi xabarlarni yuborib bo'lmadi. ID: %s", user_id)



async def _finish_connect(message: Message, user_id, lang, first, trial_until):
    texts = LANGUAGES[lang]
    text = texts["main_menu"]

    if trial_until:
        text = texts["trial_started"].format(date=access.format_until(trial_until, lang))

    await message.answer(text, reply_markup=main_keyboard(lang, user_id))

    if first:
        await send_schedule_to_user(message, user_id, lang)
        await offer_other_platform(message, user_id, lang)


async def offer_other_platform(message: Message, user_id, lang):
    """Birinchi ulanishdan keyin: ikkinchi platformaga ham ulanishni taklif qiladi (ulanmagan bo'lsa)."""

    texts = LANGUAGES[lang]

    if not await database.has_moodle_account(user_id):
        text, button, action = texts["offer_uni2"], texts["offer_uni2_btn"], "acct:in2"
    elif not await database.has_kiu_account(user_id):
        text, button, action = texts["offer_uni1"], texts["offer_uni1_btn"], "acct:in"
    else:
        return

    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=button, callback_data=action)],
        [InlineKeyboardButton(text=texts["offer_skip"], callback_data="acct:skip")],
    ]))


async def ask_login_again(message: Message, state: FSMContext, lang: str, uni: int):
    """Login yoki parol xato: avval login, keyin parol qaytadan so'raladi (rasmsiz)."""


    await state.set_state(ConnectStates.waiting_for_username)
    await state.update_data(uni=uni, portal_username=None)

    key = "enter_username_moodle" if uni == 2 else "enter_username"

    await message.answer(LANGUAGES[lang][key])


class UserChat:
    """Foydalanuvchining o'z xabarisiz (masalan admin tasdiqlaganda) unga yozish: answer / answer_photo."""

    def __init__(self, user_id):
        self.user_id = user_id

    async def answer(self, text, **kwargs):
        return await bot.send_message(self.user_id, text, **kwargs)

    async def answer_photo(self, photo, **kwargs):
        return await bot.send_photo(self.user_id, photo, **kwargs)


async def start_first_login(user_id, lang, uni=None, restart=False):
    """
    Hali hech bir saytga ulanmagan foydalanuvchi: rasm + izoh va email so'rovi o'zi chiqadi («Tizimga kirish»
    tugmasini izlab yurmasin). Admin bilan suhbatga xalaqit bermaydi. restart=True — foydalanuvchining o'zi
    so'radi (/start, tugma): yarim qolgan login kiritish boshidan boshlanadi.
    """

    if user_id == OWNER_ID or await database.has_any_account(user_id):
        return

    user = await database.get_user(user_id)

    # Avval ulangan, keyin o'zi chiqib ketgan: asosiy menyusi qoladi («🔐 Tizimga kirish/chiqish» orqali kiradi)
    if not user or user.get("connected_at"):
        return

    state = dp.fsm.get_context(bot, chat_id=user_id, user_id=user_id)
    current = await state.get_state()

    if current is not None and not (restart and current.startswith("ConnectStates:")):
        return

    if uni is None:
        # Masalan, til almashtirildi: foydalanuvchi tanlagan platforma (rus) saqlanadi
        uni = (await state.get_data()).get("uni") if current else None
        uni = uni if uni in (1, 2) else 1

    await begin_login(
        UserChat(user_id), state, lang, uni, first=True
    )


async def begin_login(message: Message, state: FSMContext, lang: str, uni: int, first=False):
    """
    Tanlangan universitet uchun login -> parol jarayonini boshlaydi: 1) rasm + izoh, 2) email/login so'rovi;
    u kiritilgach 3) parol so'raladi. first=True — o'zi chiqqan so'rov (start_first_login).
    """

    await state.clear()
    await state.set_state(ConnectStates.waiting_for_username)
    await state.update_data(uni=uni, first=first)

    await send_login_intro(
        message, lang, uni=uni,
        reply_markup=first_menu_keyboard(lang, uni) if first else None,
    )

    await message.answer(LANGUAGES[lang]["enter_username_moodle" if uni == 2 else "enter_username"])


@dp.message(F.text.in_(FIRST_UNI_LABELS))
async def first_platform_handler(message: Message, state: FSMContext):
    """Pastki menyu: «🇷🇺 Rus platformasi» / «🇺🇿 O'zbek platformasi» — shu saytga ulanish boshlanadi."""

    user_id = message.from_user.id
    user = await database.get_user(user_id)

    if user and await may_connect(user) and not await database.has_any_account(user_id):
        lang = user["language"] if user["language"] in LANGUAGES else "uz"
        await start_first_login(user_id, lang, uni=FIRST_UNI_LABELS[message.text], restart=True)
        return

    # Eski klaviatura (allaqachon ulangan yoki ruxsati yo'q): odatdagi javob
    lang = await get_approved_lang(message)

    if lang:
        await send_greeting(message, lang)


@dp.callback_query(F.data.startswith("first:"))
async def first_login_callback(callback: CallbackQuery, state: FSMContext):
    """Eski xabarlardagi inline tugmalar (endi bular pastki menyuda): boshqa sayt / admin bilan aloqa / til."""

    await safe_answer(callback)

    user_id = callback.from_user.id
    action = callback.data.split(":", 1)[1]
    user = await database.get_user(user_id)

    if not user or not await may_connect(user) or await database.has_any_account(user_id):
        return   # eski xabardagi tugma: allaqachon ulangan yoki ruxsat yo'q

    lang = user.get("language") if user.get("language") in LANGUAGES else "uz"

    if action == "support":
        await state.clear()
        await state.set_state(SupportStates.chatting)
        await bot.send_message(user_id, LANGUAGES[lang]["support_open"], reply_markup=support_keyboard(lang))
        return

    if action in LANGUAGES:
        lang = action
        await database.set_user_language(user_id, lang)

    uni = 2 if action == "uni2" else 1

    if action in LANGUAGES and (await state.get_data()).get("uni") == 2:
        uni = 2   # til almashtirilganda tanlangan sayt saqlanadi

    await start_first_login(user_id, lang, uni=uni, restart=True)


# Buyruq orqali hisob ulash
@dp.message(Command("connect"))
async def connect_command_handler(
    message: Message,
    state: FSMContext
):
    await start_connect_handler(message, state)


# Menyudagi tugma orqali hisob ulash
@dp.message(
    F.text.in_([
        "🔐 Tizimga kirish/chiqish",
        "🔐 Вход/выход",
        # Eski nomlar: eski klaviaturasi hali yangilanmagan foydalanuvchilar uchun
        "🔐 Portal hisobini ulash",
        "🔐 Подключить аккаунт портала"
    ])
)
async def connect_button_handler(
    message: Message,
    state: FSMContext
):
    await start_connect_handler(message, state)


# ==========================================
# JARAYONNI BEKOR QILISH
# ==========================================


@dp.message(Command("cancel"))
async def cancel_connect_handler(
    message: Message,
    state: FSMContext
):
    current_state = await state.get_state()


    if current_state is None:
        return


    await state.clear()


    lang = await database.get_user_language(
        message.from_user.id
    )


    if lang not in LANGUAGES:
        lang = "uz"


    await message.answer(
        LANGUAGES[lang]["support_closed" if is_state(current_state, SupportStates.chatting) else "cancelled"],
        reply_markup=await keyboard_for(message.from_user.id, lang)
    )


# ==========================================
# LOGINNI QABUL QILISH
# ==========================================

async def receive_username_handler(
    message: Message,
    state: FSMContext
):
    user_id = message.from_user.id

    lang = await database.get_user_language(user_id)

    if lang not in LANGUAGES:
        lang = "uz"

    # "/buyruq" login emas: jarayon bekor qilinadi, tugmalar qayta ochiladi
    if message.text and message.text.startswith("/"):
        await state.clear()
        lang = await get_approved_lang(message)

        if lang:
            await send_greeting(message, lang)

        return

    if not message.text:
        await message.answer(
            LANGUAGES[lang]["send_text"]
        )
        return

    username = message.text.strip()

    # Email so'rovi o'zi chiqqan (start_first_login): foydalanuvchi oddiy gap yozgan bo'lishi mumkin
    if "@" not in username:
        data = await state.get_data()

        if data.get("first") and data.get("uni") != 2:
            await message.answer(LANGUAGES[lang]["not_email"])
            return

    if not username or len(username) > 255:
        await delete_sensitive_message(message)

        await message.answer(LANGUAGES[lang]["bad_login"])
        return

    deleted = await delete_sensitive_message(message)

    if not deleted:
        await message.answer(LANGUAGES[lang]["cannot_delete_login"])
        await state.clear()
        return

    await state.update_data(
        portal_username=username
    )

    await state.set_state(
        ConnectStates.waiting_for_password
    )

    await message.answer(
        LANGUAGES[lang]["enter_password"]
    )


# ==========================================
# PAROLNI QABUL QILISH VA SAQLASH
# ==========================================


async def receive_password_handler(
    message: Message,
    state: FSMContext
):
    user_id = message.from_user.id

    lang = await database.get_user_language(user_id)

    if lang not in LANGUAGES:
        lang = "uz"

    if not message.text:
        await message.answer(
            LANGUAGES[lang]["send_text"]
        )
        return

    # Noma'lum «/buyruq» parol emas: saytga yuborilmaydi, xato urinish ham hisoblanmaydi
    if message.text.startswith("/"):
        await state.clear()
        approved = await get_approved_lang(message)

        if approved:
            await send_greeting(message, approved)

        return

    password = message.text

    if not password or len(password) > 1024:
        await delete_sensitive_message(message)

        await message.answer(LANGUAGES[lang]["bad_password"])
        return

    # Foydalanuvchi yuborgan parol xabarini o'chiramiz
    deleted = await delete_sensitive_message(message)

    if not deleted:
        await message.answer(LANGUAGES[lang]["cannot_delete_password"])
        await state.clear()
        return

    # FSM xotirasidan loginni olamiz
    data = await state.get_data()
    username = data.get("portal_username")

    if not username:
        await state.clear()

        await message.answer(
            "Jarayon muddati tugadi. /connect orqali qayta boshlang."
        )
        return

    if user_id != OWNER_ID:
        user = await database.get_user(user_id)

        # Login kiritayotganda admin bloklagan yoki muddati tugagan bo'lishi mumkin
        if not user or not await may_connect(user):
            await state.clear()

            if user:
                await show_access_status(message, effective_status(user), lang)

            return

    if await recent_login_failures(user_id) >= LOGIN_FAIL_LIMIT:
        await state.clear()
        await message.answer(LANGUAGES[lang]["login_limit"])
        return

    if data.get("uni") == 2:
        await connect_moodle_account(message, state, user_id, lang, username, password)
        return

    checking_text = (
        "⏳ O'zbek platformasidagi (uz.do-kazankiu.ru) shaxsiy profilingizga ulanmoqda. Iltimos, kuting..."
        if lang == "uz"
        else "⏳ Подключение к вашему личному профилю на узбекской платформе (uz.do-kazankiu.ru). Пожалуйста, подождите..."
    )

    status_message = await message.answer(checking_text)

    try:
        # 1. Universitet portaliga kirishni tekshiramiz
        page_html = await get_portal_schedule(
            username=username,
            password=password,
            lang=lang
        )

        # 2. HTML ichidan jadvalni ajratib olamiz
        try:
            # Darssiz haftada (.ws-empty) ro'yxat bo'sh bo'ladi — bu xato emas, hisob baribir ulanadi.
            # Sahifa tuzilishi notanish bo'lsa, parse_schedule o'zi ValueError beradi.
            schedule = parse_schedule(page_html)

        except ValueError:
            logger.exception(
                "Universitet sayti ochildi, lekin jadval HTML tuzilishi "
                "kutilgan formatda emas. Telegram ID: %s",
                user_id
            )

            await state.clear()

            await status_message.edit_text(
                "⚠️ Universitet saytiga ulanish amalga oshdi, lekin dars "
                "jadvalini o'qib bo'lmadi. Universitet saytining "
                "tuzilishi o'zgargan bo'lishi mumkin. "
                "Iltimos, administratorga xabar bering."
                if lang == "uz"
                else "⚠️ Подключение к сайту университета выполнено, но не удалось прочитать расписание занятий. Возможно, изменилась структура сайта университета. "
                     "Обратитесь к администратору."
            )
            return

        # 3. Login-parol (shifrlangan), jadval va birinchi ulanishdagi bepul hafta — bitta tranzaksiyada:
        #    biror qadam xato bersa yoki shu orada admin bloklagan bo'lsa, hech narsa saqlanmaydi
        try:
            first, trial_until = await database.save_connection(
                user_id, trial_end(), kiu=(username, password, schedule, lang)
            )
        except database.AccessChanged:
            await state.clear()

            try:
                await status_message.delete()
            except Exception:
                pass

            await show_access_status(message, effective_status(await database.get_user(user_id)), lang)
            return

        # 4. Jarayonni yakunlaymiz
        await state.clear()

        await status_message.edit_text(
            LANGUAGES[lang]["credentials_saved"]
        )

        # Profildan ismni fonda olamiz (kutdirmaydi, muvaffaqiyatsiz bo'lsa jim)
        start_background(_fetch_name_and_update(user_id, username, password))

        logger.info(
            "Portal hisobi tekshirildi, hisob ma'lumotlari "
            "va jadval saqlandi. Telegram ID: %s",
            user_id
        )

        await finish_connect(message, user_id, lang, first, trial_until)

    except PortalAuthenticationError:
        await note_login_failure(user_id)

        # Login yoki parol portal tomonidan qabul qilinmadi
        logger.warning(
            "Universitet sayti login ma'lumotlarini qabul qilmadi. "
            "Telegram ID: %s",
            user_id
        )

        await status_message.edit_text(LANGUAGES[lang]["wrong_credentials"])

        # Login ham xato bo'lishi mumkin: jarayon login bosqichidan qayta boshlanadi
        await ask_login_again(message, state, lang, uni=1)

    except Exception:
        logger.exception(
            "Portal hisobini tekshirish yoki bazaga saqlashda "
            "xatolik. Telegram ID: %s",
            user_id
        )

        await status_message.edit_text(LANGUAGES[lang]["connect_error"])


# ==========================================
# IKKINCHI UNIVERSITETGA ULANISH (do-kazankiu.ru)
# ==========================================

async def connect_moodle_account(message, state, user_id, lang, username, password):
    """
    do-kazankiu.ru: kirish -> «Группа ...» -> «Расписание онлайн занятий» -> Google Calendar.
    Hammasi topilsa, login-parol shifrlanib, darslar bilan birga saqlanadi.
    """

    texts = LANGUAGES[lang]

    status_message = await message.answer(texts["moodle_checking"])

    try:
        info, events = await moodle_portal.connect(username, password)

    except moodle_portal.MoodleAuthenticationError:
        await note_login_failure(user_id)
        logger.warning("do-kazankiu.ru login/parolni qabul qilmadi. ID: %s", user_id)
        await status_message.edit_text(texts["wrong_credentials"])

        # Login ham xato bo'lishi mumkin: jarayon login bosqichidan qayta boshlanadi
        await ask_login_again(message, state, lang, uni=2)
        return

    except moodle_portal.MoodleGroupNotFound:
        logger.warning("do-kazankiu.ru: guruh topilmadi. ID: %s", user_id)
        await state.clear()
        await status_message.edit_text(texts["moodle_no_group"])
        return

    except moodle_portal.MoodleCalendarNotFound:
        logger.warning("do-kazankiu.ru: Google kalendar topilmadi yoki yopiq. ID: %s", user_id)
        await state.clear()
        await status_message.edit_text(texts["moodle_no_calendar"])
        return

    except Exception:
        logger.exception("do-kazankiu.ru ga ulanishda xatolik. ID: %s", user_id)
        await status_message.edit_text(texts["connect_error"])
        return

    group_name = ", ".join(group["name"] for group in info["groups"])

    try:
        # Hisob, kalendar va birinchi ulanishdagi bepul hafta — bitta tranzaksiyada (1-saytdagidek)
        first, trial_until = await database.save_connection(
            user_id, trial_end(),
            moodle=(
                username, password, info.get("full_name"), group_name,
                info["schedule_url"], info["calendar_ids"], moodle_portal.serialize_events(events),
            ),
        )

        first_name = moodle_portal.first_name_from_full(info.get("full_name"))

        if first_name and not await database.get_portal_first_name(user_id):
            await database.set_portal_first_name(user_id, first_name)

    except database.AccessChanged:
        await state.clear()

        try:
            await status_message.delete()
        except Exception:
            pass

        await show_access_status(message, effective_status(await database.get_user(user_id)), lang)
        return

    except Exception:
        logger.exception("do-kazankiu.ru hisobini saqlashda xatolik. ID: %s", user_id)
        await status_message.edit_text(texts["credentials_error"])
        return

    await state.clear()

    this_week = sum(
        len(day["lessons"]) for day in moodle_portal.build_week(events, lang=lang)
    )

    await status_message.edit_text(
        texts["moodle_connected"].format(group=escape(group_name), count=this_week)
    )

    logger.info("do-kazankiu.ru hisobi ulandi (%s). Telegram ID: %s", group_name, user_id)

    await finish_connect(message, user_id, lang, first, trial_until)


# ==========================================
# YANGI IMKONIYATLAR: KEYINGI DARS, SOZLAMALAR, BUYRUQLAR, ADMIN
# ==========================================

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter

REMIND_OPTIONS = (5, 10, 15, 30)


async def get_support_lang(message: Message):
    """
    «💬 Admin bilan aloqa» uchun: faollar, muddati tugaganlar (obuna chekini yuborish uchun) VA hali
    ulanmagan yangi foydalanuvchilar (kira olmayotgan bo'lsa, so'rashi uchun).
    Boshqalarga — odatdagi holat xabari, None.
    """

    user_id = message.from_user.id

    if user_id != OWNER_ID:
        user = await database.get_user(user_id)

        if effective_status(user) == "expired" or (
            effective_status(user) == "pending" and await may_connect(user)
        ):
            lang = await database.get_user_language(user_id)
            return lang if lang in LANGUAGES else "uz"

    return await get_approved_lang(message)


async def get_approved_lang(message: Message):
    """
    Tasdiqlangan foydalanuvchi tilini qaytaradi.
    Tasdiqlanmagan bo'lsa, holat haqida xabar berib None qaytaradi.
    """

    user_id = message.from_user.id

    lang = await database.get_user_language(user_id)

    if lang not in LANGUAGES:
        lang = "uz"

    if user_id == OWNER_ID:
        return lang

    user = await database.get_user(user_id)

    if not user:
        await message.answer(START_FIRST_TEXT)
        return None

    # Muddati o'tgan (fon tekshiruvi hali «expired» qilmagan bo'lsa ham) — foydalanib bo'lmaydi
    status = effective_status(user)

    if status != "approved":
        await show_access_status(message, status, lang)
        return None

    if not user.get("terms_accepted_at"):
        await send_terms_prompt(message, lang)
        return None

    return lang


# ---------- Keyingi dars ----------

async def send_tomorrow_lessons(message: Message, lang: str):
    """Ertangi darslar ro'yxati."""

    from datetime import timedelta

    texts = LANGUAGES[lang]
    user_id = message.from_user.id

    if not await database.has_any_account(user_id):
        await message.answer(texts["connect_first"])
        return

    loading = await message.answer(texts["loading"])

    now = datetime.now(TZ)

    next_week = now.weekday() == 6

    try:
        if next_week:
            # Yakshanba: ertaga — keyingi haftaning dushanbasi (saqlanmaydi: javob bermagan
            # saytning darslari ro'yxatda bo'lmaydi)
            schedule = await fetch_schedule_for_week(user_id, lang, week=1)
            stale = False
        else:
            schedule, _, stale = await get_student_schedule_data(
                user_id, lang, max_age_minutes=120
            )

    except Exception:
        logger.exception("Ertangi darslarni olishda xatolik. ID: %s", user_id)
        await loading.edit_text(texts["fetch_error"])
        return

    # Sayt javob bermagan bo'lsa — qaysi sayt ekani aytiladi (bugungi/hozirgi darslardagidek)
    failed = service_failed_sites(user_id) if (stale or next_week) else []
    warning = ""

    if failed:
        key = "tomorrow_missing" if next_week else "tomorrow_stale"
        warning = "\n\n" + texts[key].format(sites=", ".join(failed))

    days = get_tomorrow_schedule(schedule, now)

    tomorrow = now + timedelta(days=1)

    if not days or not days[0].get("lessons"):
        notice = day_notice(days[0], lang, "tomorrow") if days else ""
        empty = (
            notice
            if days and days[0].get("holiday")
            else texts["day_off_tomorrow"] if tomorrow.weekday() == 6
            else texts["no_tomorrow_lessons"]
        )

        if notice and not (days and days[0].get("holiday")):
            empty = f"{notice}\n\n{empty}"
        await loading.edit_text(empty + warning)
        return

    title = texts["tomorrow_title"].format(date=day_with_date(tomorrow, lang))

    # Har bir sayt uchun «Saytdagi jadval» tugmasi (bugungi/haftalik jadvaldagidek).
    # Yakshanba kuni ertangi dars keyingi haftada — 1-sayt tugmasi keyingi hafta sahifasini ochadi.
    pages = message_pages([title, *schedule_blocks(days, lang, show_day=False), warning.strip()])
    keyboard = site_keyboard(days, lang, week=1 if now.weekday() == 6 else 0)
    for index, page in enumerate(pages):
        send = message.answer if index else loading.edit_text
        await send(page, reply_markup=keyboard if index == len(pages)-1 else None,
                   disable_web_page_preview=True)


# Ikkala sayt shundan yangiroq olingan bo'lsa, qayta tekshirilmaydi (tugma ketma-ket bosilsa
# saytga ortiqcha yuk tushmasin). Ikkinchi sayt holati baribir vaqt bo'yicha hisoblanadi.
NOW_MAX_AGE_MINUTES = 1

# «Hozirgi darslar»: sayt shuncha soniyada javob bermasa, kutmasdan saqlangan jadval ko'rsatiladi
NOW_TIMEOUT_SECONDS = 10

# «Hozirgi darslar»: vaqti kelgan, lekin sayt hali ochmagan dars shuncha daqiqagacha «kutilmoqda» bo'lib ko'rinadi
NOW_WAITING_MINUTES = 60


async def send_current_lessons(message: Message, lang: str):
    """
    «🟢 Hozirgi darslar»: ikkala saytni DARHOL tekshiradi va hozir davom etayotgan darslarni ko'rsatadi.
    1-sayt: saytning o'z «davom etmoqda» belgisi. 2-sayt: Google Calendar'dagi dars vaqti.
    Sayt javob bermasa — oxirgi saqlangan jadval, holat dars vaqti bo'yicha taxminiy.
    """

    user_id = message.from_user.id
    texts = LANGUAGES[lang]

    if not await database.has_any_account(user_id):
        await message.answer(texts["connect_first"])
        return

    status_message = await message.answer(texts["now_checking"])

    try:
        schedule, _, stale = await get_student_schedule_data(
            telegram_id=user_id,
            lang=lang,
            max_age_minutes=NOW_MAX_AGE_MINUTES,
            timeout_seconds=NOW_TIMEOUT_SECONDS,
        )

    except Exception:
        logger.exception("Hozirgi darslarni tekshirib bo'lmadi. ID: %s", user_id)
        await status_message.edit_text(texts["now_error"])
        return

    now = datetime.now(TZ)
    items = current_lessons(schedule, now)
    today = get_today_schedule(schedule, lang, now=now)

    # Vaqti kelgan, lekin sayt hali ochmagan 1-sayt darslari (ustoz kechikmoqda) — ular ham ko'rsatiladi,
    # aks holda bot «dars yo'q» deb keyingi darsga sakrab ketadi
    waiting = []
    opened_early = 0

    for day in today:
        for lesson in day.get("lessons", []):
            info = lesson_state(lesson, now)

            if info and (
                (info["state"] == "waiting" and now - info["start"] <= timedelta(minutes=NOW_WAITING_MINUTES))
                # sayt darsni vaqtidan oldin ochgan — «🟢 Saytda dars ochilgan» (dars hali boshlanmagan)
                or info["state"] == "open"
            ):
                waiting.append((info["start"], lesson))
                opened_early += info["state"] == "open"

    shown = sorted(
        [(item["start"], item["lesson"]) for item in items] + waiting,
        key=lambda pair: pair[0],
    )

    # Hozir davom etayotgan dars yo'q, faqat sayt vaqtidan oldin ochgan dars(lar) — «Tez orada boshlanadi»
    only_opened = not items and waiting and opened_early == len(waiting)
    title_key = "now_title_soon" if only_opened else "now_title"
    parts = [texts[title_key].format(time=f"{now:%H:%M}")]

    # 2-sayt kalendaridagi bugungi kun yozuvi («📌 Bugun: Новый Год …»); 1-sayt belgisi bo'lsa — pastda
    today_marks = "\n".join(filter(None, (marks_text(day, lang, "today") for day in today)))

    if today_marks and not any(day.get("holiday") for day in today):
        parts.append(today_marks)

    if shown:
        for _, lesson in shown:
            # Holat birinchi qatorda: «🟢 Davom etmoqda», «🟢 … (taxminan)», «⏳ Boshlanishi kutilmoqda»
            parts.append(format_lesson(lesson, lang, show_status=True, now=now))
    elif any(day.get("holiday") for day in today) and not any(day.get("lessons") for day in today):
        # Sayt bugunni «Dam olish kuni» deb belgilagan
        parts.append(day_notice(next(day for day in today if day.get("holiday")), lang, "today"))
    elif now.weekday() == 6 and not any(day.get("lessons") for day in today):
        # Yakshanba, bugun dars yo'q — dam olish kuni
        parts.append(texts["day_off_today"])
    else:
        parts.append(texts["now_none"])

        upcoming = find_next_lesson(schedule, now)

        if upcoming and upcoming[2].date() == now.date():
            _, lesson, start = upcoming
            parts.append(texts["now_next"].format(
                time=escape(str(lesson.get("time") or "")),
                title=escape(lesson_title_and_teacher(lesson)[0] or ""),
                left=humanize_minutes((start - now).total_seconds() / 60, lang),
            ))

    if stale:
        sites = service_failed_sites(user_id) or [UNI1_LABEL]
        parts.append(texts["now_stale"].format(sites=", ".join(sites)))

    pages = message_pages(parts)
    for index, page in enumerate(pages):
        await message.answer(page, reply_markup=site_keyboard(today, lang) if index == len(pages)-1 else None,
                             disable_web_page_preview=True)

    try:
        await status_message.delete()
    except Exception:
        pass


def site_keyboard(days, lang, week=0):
    """
    Davomatsiz rejim: jadval ostida FAQAT saytdagi jadval tugmalari (dars havolasi yo'q).
    Har bir universitet uchun o'z saytining jadval sahifasi — jadvalda darsi bor saytlar uchun.
    week: 1-sayt jadval sahifasining haftasi (0 — joriy, 1 — keyingi hafta).
    """

    moodle_urls = []
    has_kiu_lessons = False

    for day in days or []:
        for lesson in day.get("lessons", []):
            if lesson.get("source") == "moodle":
                url = lesson.get("portal_url")

                if url and url not in moodle_urls:
                    moodle_urls.append(url)
            else:
                has_kiu_lessons = True

    site_buttons = []

    if has_kiu_lessons:
        site_buttons.append((UNI1_LABEL, get_schedule_url(lang, week)))

    site_buttons.extend((UNI2_LABEL, url) for url in moodle_urls)

    both = len({label for label, _ in site_buttons}) > 1
    text = LANGUAGES[lang]["btn_portal"]

    rows = [
        [InlineKeyboardButton(text=f"{text} ({label})" if both else text, url=url)]
        for label, url in site_buttons
    ]

    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


# ---------- Sozlamalar ----------

def settings_text(settings, lang):
    texts = LANGUAGES[lang]

    text = texts["settings_text"].format(
        rem=texts["on"] if settings["reminders_enabled"] else texts["off"],
        min=settings["remind_minutes"],
        dig=texts["on"] if settings["morning_digest"] else texts["off"],
        start=texts["on"] if settings.get("start_alerts", True) else texts["off"],
    )

    # Foydalanish muddati (admin bergan): «1 oy — 04.01.2027 01:25 gacha» yoki «umrbod»
    period = settings.get("access_period")
    until = settings.get("access_until")
    value = access.describe(period or "life", until, lang)

    return f"{text}\n\n" + texts["access_line"].format(value=value)


def settings_keyboard(settings, lang):
    texts = LANGUAGES[lang]

    rem_mark = "✅" if settings["reminders_enabled"] else "❌"
    dig_mark = "✅" if settings["morning_digest"] else "❌"

    minute_buttons = [
        InlineKeyboardButton(
            text=(
                f"{'✅ ' if minutes == settings['remind_minutes'] else ''}"
                f"{minutes} {texts['min_short']}"
            ),
            callback_data=f"set:min:{minutes}"
        )
        for minutes in REMIND_OPTIONS
    ]

    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=f"{texts['set_reminders']}: {rem_mark}",
            callback_data="set:rem"
        )],
        minute_buttons,
        [InlineKeyboardButton(
            text=f"{texts['set_digest']}: {dig_mark}",
            callback_data="set:dig"
        )],
        [InlineKeyboardButton(
            text=f"{texts['set_start']}: {'✅' if settings.get('start_alerts', True) else '❌'}",
            callback_data="set:start"
        )],
    ])


def delete_confirm_keyboard(lang):
    texts = LANGUAGES[lang]

    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=texts["delete_yes"], callback_data="set:delyes"),
        InlineKeyboardButton(text=texts["delete_no"], callback_data="set:back"),
    ]])


async def send_settings(message: Message, lang: str):
    settings = await database.get_user_settings(message.from_user.id)

    await message.answer(
        settings_text(settings, lang),
        reply_markup=settings_keyboard(settings, lang)
    )


@dp.callback_query(F.data.startswith("set:"))
async def settings_callback(callback: CallbackQuery):
    user_id = callback.from_user.id

    parts = callback.data.split(":")
    action = parts[1] if len(parts) > 1 else ""

    approved = user_id == OWNER_ID or await database.is_approved(user_id)

    # Ma'lumotlarni o'chirish har qanday holatda mumkin (muddati tugagan, bloklangan ham
    # o'z login-parolini o'chira olsin). Qolgan sozlamalar — faqat faol foydalanuvchiga.
    if not approved and (
        action not in ("del", "delyes", "back") or not await database.get_user(user_id)
    ):
        await safe_answer(callback)
        return

    lang = await database.get_user_language(user_id)

    if lang not in LANGUAGES:
        lang = "uz"

    texts = LANGUAGES[lang]

    async def show(text, keyboard):
        await edit_or_send(callback, text, keyboard)

    if not approved and action == "back":
        # Faol bo'lmagan foydalanuvchi o'chirishdan voz kechdi: sozlamalar o'rniga — «bekor qilindi»
        await show(texts["cancelled"], None)
        await safe_answer(callback)
        return

    if action == "del":
        await show(texts["delete_confirm"], delete_confirm_keyboard(lang))
        await safe_answer(callback)
        return

    if action == "delyes":
        await database.delete_student_data(user_id)
        await show(texts["deleted"], None)
        await safe_answer(callback)
        return

    settings = await database.get_user_settings(user_id)

    if action == "rem":
        await database.update_user_settings(
            user_id, reminders_enabled=not settings["reminders_enabled"]
        )

    elif action == "dig":
        await database.update_user_settings(
            user_id, morning_digest=not settings["morning_digest"]
        )

    elif action == "start":
        await database.update_user_settings(
            user_id, start_alerts=not settings.get("start_alerts", True)
        )

    elif action == "min" and len(parts) == 3 and parts[2].isdigit():
        minutes = int(parts[2])

        if minutes in REMIND_OPTIONS:
            await database.update_user_settings(
                user_id, remind_minutes=minutes
            )

    settings = await database.get_user_settings(user_id)

    await show(
        settings_text(settings, lang),
        settings_keyboard(settings, lang)
    )

    await safe_answer(callback)


# ---------- Buyruqlar (menyudagi tugmalarning o'rniga ham ishlaydi) ----------

@dp.message(Command("monitor"))
async def monitor_command(message: Message, state: FSMContext):
    lang = await get_approved_lang(message)
    if lang:
        await leave_flow(message, state, lang)
        await monitoring.show(message, message.from_user.id, lang)


@dp.callback_query(F.data.in_({"journal:enable", "journal:disable", "journal:refresh"}))
async def monitor_callback(callback: CallbackQuery):
    uid = callback.from_user.id
    user = await database.get_user(uid)
    lang = "ru" if user and user.get("language") == "ru" else "uz"
    labels = monitoring.LABELS[lang]
    action = callback.data.split(":")[1]
    if action == "disable":
        await database.disable_journal(uid)
        await safe_answer(callback, labels["off"], show_alert=True)
        await callback.message.edit_text(labels["off"], reply_markup=monitoring.keyboard(lang, False, False))
        return
    if uid != OWNER_ID and (effective_status(user) != "approved" or not user.get("terms_accepted_at")):
        await safe_answer(callback, labels["denied"], show_alert=True)
        return
    await safe_answer(callback)
    await monitoring.show(callback.message, uid, lang, "reload" if action == "refresh" else action)


@dp.message(Command("today"))
async def today_command(message: Message, state: FSMContext):
    lang = await get_approved_lang(message)

    if lang:
        await leave_flow(message, state, lang)

        await send_schedule_to_user(
            message, message.from_user.id, lang, today_only=True
        )


@dp.message(Command("now"))
async def now_command(message: Message, state: FSMContext):
    lang = await get_approved_lang(message)

    if lang:
        await leave_flow(message, state, lang)

        await send_current_lessons(message, lang)


@dp.message(Command("week"))
async def week_command(message: Message, state: FSMContext):
    lang = await get_approved_lang(message)

    if lang:
        await leave_flow(message, state, lang)

        await send_schedule_to_user(
            message, message.from_user.id, lang, today_only=False
        )


@dp.message(Command("tomorrow", "next"))
async def tomorrow_command(message: Message, state: FSMContext):
    lang = await get_approved_lang(message)

    if lang:
        await leave_flow(message, state, lang)

        await send_tomorrow_lessons(message, lang)


@dp.message(Command("settings"))
async def settings_command(message: Message, state: FSMContext):
    lang = await get_approved_lang(message)

    if lang:
        await leave_flow(message, state, lang)

        await send_settings(message, lang)


@dp.message(Command("help"))
async def help_command(message: Message, state: FSMContext):
    lang = await get_approved_lang(message)

    if lang:
        await leave_flow(message, state, lang)

        await message.answer(LANGUAGES[lang]["help_text"])


@dp.message(Command("disconnect"))
async def disconnect_command(message: Message, state: FSMContext):
    """
    Login-parol va jadvalni o'chirish. Har qanday holatda ishlaydi: muddati tugagan, bloklangan yoki
    rad etilgan foydalanuvchi ham o'z ma'lumotlarini o'chira oladi (shartlarga rozilik ham talab qilinmaydi).
    """

    user_id = message.from_user.id

    lang = await database.get_user_language(user_id)
    lang = lang if lang in LANGUAGES else "uz"

    if user_id != OWNER_ID and not await database.get_user(user_id):
        await message.answer(START_FIRST_TEXT)
        return

    await leave_flow(message, state, lang)

    await message.answer(
        LANGUAGES[lang]["delete_confirm"],
        reply_markup=delete_confirm_keyboard(lang)
    )


# ---------- Salomlashish va hisob holati ----------

async def send_greeting(message: Message, lang: str):
    """Tugmalardan boshqa narsa yuborilganda: salom + tugmalarni qayta ochish."""

    await message.answer(
        LANGUAGES[lang]["greeting_unknown"].format(
            name=escape(message.from_user.full_name)
        ),
        reply_markup=main_keyboard(lang, message.from_user.id)
    )


_background_tasks = set()


def start_background(coro):
    """Fon vazifasini ishga tushiradi (navbatni to'smaydi)."""

    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return task


async def edit_or_send(callback, text, keyboard=None):
    """
    Xabarni tahrirlaydi. Tahrirlab bo'lmasa (xabar eskirgan/o'chirilgan/yetib bo'lmaydi),
    tugma jim qotib qolmasin deb, yangi xabar yuboradi.
    """

    try:
        await callback.message.edit_text(text, reply_markup=keyboard)

    except TelegramBadRequest as error:
        if "not modified" not in str(error).lower():
            await bot.send_message(
                callback.from_user.id, text, reply_markup=keyboard
            )

    except AttributeError:
        # callback.message yo'q yoki "InaccessibleMessage" (48 soatdan eski xabar)
        await bot.send_message(
            callback.from_user.id, text, reply_markup=keyboard
        )


async def leave_flow(message: Message, state: FSMContext, lang: str):
    """Login/parol kiritish jarayonida boshqa tugma yoki buyruq bosilsa, jarayon bekor qilinadi."""

    current = await state.get_state()

    if current is None:
        return

    # O'zi chiqqan email so'rovi (yangi foydalanuvchi): «Jarayon bekor qilindi» deb chalg'itilmaydi
    quiet = bool((await state.get_data()).get("first"))

    await state.clear()

    if quiet and not is_state(current, SupportStates.chatting):
        return

    if is_state(current, SupportStates.chatting):
        # Suhbatdan chiqildi: oddiy menyu qaytadi
        await message.answer(
            LANGUAGES[lang]["support_closed"], reply_markup=await keyboard_for(message.from_user.id, lang)
        )
    else:
        await message.answer(LANGUAGES[lang]["cancelled"])


NAME_FETCH_TIMEOUT = 15  # soniya


async def _fetch_name_and_update(user_id, username, password, sent_message=None, lang="uz"):
    """Saytdagi ismni fonda olib saqlaydi (muvaffaqiyatsiz bo'lsa — jim)."""

    try:
        name = await asyncio.wait_for(
            portal_http.get_first_name(username, password), NAME_FETCH_TIMEOUT
        )
    except Exception:
        logger.info("Saytdagi ismini olib bo'lmadi. ID: %s", user_id)
        return

    if not name:
        return

    # Ayni paytda foydalanuvchi tizimdan chiqib ketgan bo'lsa, ism saqlanmaydi
    if not await database.get_student_credentials(user_id):
        return

    await database.set_portal_first_name(user_id, name)

    if sent_message is not None:
        try:
            text, keyboard = await accounts_view(user_id, lang)
            await sent_message.edit_text(text, reply_markup=keyboard)
        except Exception:
            pass


UNI_LABELS = {1: UNI1_LABEL, 2: UNI2_LABEL}


def logout_confirm_keyboard(lang, uni=1):
    texts = LANGUAGES[lang]
    suffix = "" if uni == 1 else "2"

    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=texts["delete_yes"], callback_data=f"acct:out{suffix}yes"),
        InlineKeyboardButton(text=texts["delete_no"], callback_data="acct:outno"),
    ]])


async def accounts_view(user_id, lang):
    """
    Ikki universitet holati (faqat bazadan — saytga bormaydi, kutdirmaydi):
    ulangan bo'lsa «chiqish», ulanmagan bo'lsa «kirish» tugmasi.
    """

    texts = LANGUAGES[lang]

    kiu = await database.has_kiu_account(user_id)
    moodle = await database.get_moodle_account(user_id)
    name = await database.get_portal_first_name(user_id)

    if kiu or moodle:
        head = (
            texts["connected_named"].format(name=escape(name))
            if name else texts["connected_noname"]
        )
    else:
        head = texts["choose_uni"]

    moodle_status = texts["uni_on"] if moodle else texts["uni_off"]

    if moodle and moodle.get("group_name"):
        moodle_status += f" ({escape(moodle['group_name'])})"

    lines = [
        head,
        "",
        f"1️⃣ <b>{UNI1_LABEL}</b> — {texts['uni_on'] if kiu else texts['uni_off']}",
        f"2️⃣ <b>{UNI2_LABEL}</b> — {moodle_status}",
    ]

    def button(uni, connected):
        key = "btn_logout_uni" if connected else "btn_login_uni"
        action = ("out" if connected else "in") + ("" if uni == 1 else "2")

        return [InlineKeyboardButton(
            text=texts[key].format(uni=UNI_LABELS[uni]), callback_data=f"acct:{action}"
        )]

    keyboard = InlineKeyboardMarkup(inline_keyboard=[button(1, kiu), button(2, bool(moodle))])

    return "\n".join(lines), keyboard


async def connected_text(user_id, lang):
    return (await accounts_view(user_id, lang))[0]


async def send_connected_view(message: Message, lang: str):
    """Ikki universitet holati + har biri uchun «kirish»/«chiqish» tugmasi."""

    user_id = message.from_user.id

    name = await database.get_portal_first_name(user_id)

    text, keyboard = await accounts_view(user_id, lang)

    sent = await message.answer(text, reply_markup=keyboard)

    # Ism hali saqlanmagan bo'lsa, javobni kutdirmasdan fonda olamiz va xabarni yangilaymiz
    if not name:
        credentials = await database.get_student_credentials(user_id)

        if credentials:
            start_background(_fetch_name_and_update(
                user_id, credentials["username"], credentials["password"],
                sent, lang
            ))


@dp.callback_query(F.data.startswith("acct:"))
async def account_callback(callback: CallbackQuery, state: FSMContext = None):
    user_id = callback.from_user.id

    if user_id != OWNER_ID and not await database.is_approved(user_id):
        await safe_answer(callback)
        return

    lang = await database.get_user_language(user_id)

    if lang not in LANGUAGES:
        lang = "uz"

    texts = LANGUAGES[lang]

    action = callback.data.split(":")[1]

    async def show_view(prefix=""):
        text, keyboard = await accounts_view(user_id, lang)
        await edit_or_send(callback, f"{prefix}\n\n{text}" if prefix else text, keyboard)

    try:
        if action in ("in", "in2"):
            uni = 2 if action == "in2" else 1
            target = callback.message if getattr(callback, "message", None) else None

            if state is None or target is None or not hasattr(target, "answer"):
                await bot.send_message(user_id, texts["generic_error"])
            else:
                await begin_login(target, state, lang, uni)

        elif action in ("out", "out2"):
            uni = 2 if action == "out2" else 1
            await edit_or_send(
                callback,
                texts["logout_confirm_uni"].format(uni=UNI_LABELS[uni]),
                logout_confirm_keyboard(lang, uni)
            )

        elif action == "outyes":
            await database.delete_kiu_data(user_id)
            await show_view(texts["logged_out_uni"].format(uni=UNI1_LABEL))

        elif action == "out2yes":
            await database.delete_moodle_data(user_id)
            await show_view(texts["logged_out_uni"].format(uni=UNI2_LABEL))

        elif action == "outno":
            await show_view()

        elif action == "skip":
            # «Kerak emas»: taklif tugmalari olib tashlanadi (keyin «🔐 Tizimga kirish/chiqish» orqali ulansa bo'ladi)
            await edit_or_send(callback, LANGUAGES[lang]["offer_later"])

    except Exception:
        logger.exception("Tizimdan chiqish tugmasida xatolik. Foydalanuvchi: %s, amal: %s", user_id, action)

        try:
            await bot.send_message(user_id, texts["generic_error"])
        except Exception:
            pass

    await safe_answer(callback)


# ---------- Eski «Darsga kirish» tugmalari (davomatsiz rejimgacha yuborilgan xabarlarda) ----------

@dp.callback_query(F.data.startswith("join:") | F.data.startswith("join2:"))
async def old_join_callback(callback: CallbackQuery):
    """Davomat va dars havolalari olib tashlangan: eski tugma bosilsa — tushuntirish."""

    lang = await database.get_user_language(callback.from_user.id)

    if lang not in LANGUAGES:
        lang = "uz"

    await safe_answer(callback, LANGUAGES[lang]["join_removed"], show_alert=True)


# ---------- Administrator buyruqlari ----------

@dp.message(Command("stats"), F.from_user.id == OWNER_ID)
async def stats_command(message: Message):
    stats = await database.get_stats()
    by_status = stats["by_status"]

    await message.answer(
        "📊 <b>Statistika</b>\n\n"
        f"👥 Jami: {sum(by_status.values())}\n"
        f"✅ Tasdiqlanganlar: {by_status.get('approved', 0)}\n"
        f"🔌 Hali saytga ulanmagan: {stats.get('unconnected', 0)}\n"
        f"🔄 Qaytgan, tasdiq kutmoqda: {stats.get('returned', 0)}\n"
        f"❌ Rad etilganlar: {by_status.get('rejected', 0)}\n"
        f"🚫 Bloklanganlar: {by_status.get('blocked', 0)}\n"
        f"⌛ Muddati tugaganlar: {by_status.get('expired', 0)}\n"
        f"📵 Botni bloklaganlar: {(stats.get('left') or {}).get('blocked', 0)}\n"
        f"🗑 Akkaunti o'chirilganlar: {(stats.get('left') or {}).get('deleted', 0)}\n\n"
        f"🔐 {UNI1_LABEL} ga ulanganlar: {stats['connected']}\n"
        f"🔐 {UNI2_LABEL} ga ulanganlar: {stats.get('connected_moodle', 0)}\n"
        f"🔔 Dars oldidan eslatishni yoqqanlar: {stats['with_reminders']}"
    )


@dp.message(Command("users"), F.from_user.id == OWNER_ID)
async def users_command(message: Message):
    rows = await database.list_users(30)

    if not rows:
        await message.answer("Foydalanuvchilar yo'q.")
        return

    def term(row):
        if row["status"] != "approved" and not row["access_until"]:
            return ""

        if row["access_until"] is None:
            return " · ♾"

        return f" · {access.format_until(row['access_until'])} gacha"

    lines = [
        f"{admin_panel.status_icon(row)} {escape(row['full_name'] or '-')} "
        f"— <code>{row['telegram_id']}</code>{term(row)}"
        for row in rows
    ]

    await message.answer(
        "👥 <b>Oxirgi foydalanuvchilar</b>\n\n" + "\n".join(lines) +
        "\n\nMuddatni o‘zgartirish: /extend ID"
    )


async def _change_status(message: Message, status: str):
    parts = (message.text or "").split()

    if len(parts) != 2 or not parts[1].lstrip("-").isdigit():
        await message.answer("Foydalanish: /block 123456789 yoki /unblock 123456789")
        return None

    telegram_id = int(parts[1])

    if not await database.get_user(telegram_id):
        await message.answer("Bunday foydalanuvchi topilmadi.")
        return None

    await database.update_user_status(telegram_id, status)

    return telegram_id


@dp.message(Command("block"), F.from_user.id == OWNER_ID)
async def block_command(message: Message):
    telegram_id = await _change_status(message, "blocked")

    if telegram_id:
        await message.answer(f"🚫 <code>{telegram_id}</code> bloklandi.")


@dp.message(Command("unblock", "extend"), F.from_user.id == OWNER_ID)
async def unblock_command(message: Message):
    """
    /unblock ID yoki /extend ID — foydalanuvchiga yangi muddat berish (blokdan chiqarish ham shu).
    Muddat tugmalar orqali tanlanadi; muddati hali tugamagan bo'lsa, joriy tugash vaqtidan qo'shiladi.
    """

    parts = (message.text or "").split()

    if len(parts) != 2 or not parts[1].lstrip("-").isdigit():
        await message.answer("Foydalanish: /extend 123456789 yoki /unblock 123456789")
        return

    telegram_id = int(parts[1])
    user = await database.get_user(telegram_id)

    if not user:
        await message.answer("Bunday foydalanuvchi topilmadi.")
        return

    current = (
        access.describe(user.get("access_period") or "life", user.get("access_until"), "uz")
        if user["status"] == "approved" else user["status"]
    )

    await message.answer(
        f"👤 <b>{escape(str(user.get('full_name') or telegram_id))}</b> (<code>{telegram_id}</code>)\n"
        f"🗓 Hozirgi holat: {current}\n\n"
        "Yangi muddatni tanlang:",
        reply_markup=approval_keyboard(telegram_id, with_reject=False)
    )


# Hammaga xabarda yuborish mumkin bo'lgan turlar -> admin uchun nomi
BROADCAST_MEDIA = {
    "video": "🎬 Video", "animation": "🎞 GIF", "photo": "🖼 Rasm", "document": "📎 Fayl",
    "video_note": "⏺ Dumaloq video", "voice": "🎤 Ovozli xabar", "audio": "🎵 Audio",
}


async def _run_broadcast(ids, text, report_to, copy_from=None):
    """copy_from=(chat_id, message_id) — admin yuborgan video/rasm/fayl izohi bilan nusxalanadi."""

    sent = failed = 0
    left = {database.LEFT_BLOCKED: [], database.LEFT_DELETED: []}

    async def deliver(telegram_id):
        if copy_from:
            await bot.copy_message(telegram_id, copy_from[0], copy_from[1])
        else:
            await bot.send_message(telegram_id, escape(text))

    for telegram_id in ids:
        await concurrency.telegram_pace.wait()

        try:
            try:
                await deliver(telegram_id)
            except TelegramRetryAfter as error:
                concurrency.telegram_pace.hold(error.retry_after + 1)
                await concurrency.telegram_pace.wait()
                await deliver(telegram_id)
            sent += 1
        except TelegramForbiddenError as error:
            # Botni bloklagan / akkaunti o'chirilgan — belgilanadi va ma'lumotlari o'chiriladi
            reason = await reach.handle_unreachable(bot, telegram_id, error)
            left.setdefault(reason, []).append(telegram_id)
        except Exception:
            failed += 1

        await asyncio.sleep(0.05)  # shu payt dars eslatmalari ham ketayotgan bo'lsa, ularga joy qoladi

    lines = [f"📣 Yuborildi: {sent}"]

    for reason, who in left.items():
        if who:
            names = await _short_names(who)
            lines.append(f"{reach.REASON_ICONS[reason]} {reach.REASON_NAMES[reason].capitalize()}: {len(who)} — {names}")

    lines.append(f"Boshqa sabab bilan yuborilmadi: {failed}")

    await report_to.answer("\n".join(lines))


_reach_check_running = False


async def _run_reach_check(report_to):
    """
    Botni avvalroq bloklagan / akkaunti o'chirilganlarni topish: har bir foydalanuvchiga «yozmoqda…» holati
    yuboriladi (xabar EMAS — chatda hech narsa qolmaydi). Telegram «Forbidden» qaytarsa — belgilanadi,
    login-paroli va jadvali o'chiriladi. Oxirida adminga bitta umumiy hisobot.
    """

    global _reach_check_running

    if _reach_check_running:
        await report_to.answer("⏳ Tekshiruv allaqachon ketmoqda. Tugagach hisobot beraman.")
        return

    _reach_check_running = True

    try:
        ids = [i for i in await database.get_reachable_ids() if i != OWNER_ID]
        await report_to.answer(f"🔎 {len(ids)} ta foydalanuvchi tekshirilmoqda… (taxminan {len(ids) // 10 + 1} soniya)")

        ok = failed = 0
        left = {database.LEFT_BLOCKED: [], database.LEFT_DELETED: []}

        for telegram_id in ids:
            for attempt in range(2):
                try:
                    await bot.send_chat_action(telegram_id, "typing")
                    ok += 1
                except TelegramRetryAfter as error:
                    if attempt == 0:
                        await asyncio.sleep(getattr(error, "retry_after", 1) + 1)
                        continue
                    failed += 1
                except TelegramForbiddenError as error:
                    reason = await reach.handle_unreachable(bot, telegram_id, error, notify=False)
                    left.setdefault(reason, []).append(telegram_id)
                except Exception:
                    failed += 1
                break

            await asyncio.sleep(0.05)

        lines = [f"🔎 <b>Tekshiruv tugadi</b>\n\n✅ Bot yetib boradi: {ok}"]

        for reason, who in left.items():
            lines.append(
                f"{reach.REASON_ICONS[reason]} {reach.REASON_NAMES[reason].capitalize()}: {len(who)}"
                + (f" — {await _short_names(who)}" if who else "")
            )

        if failed:
            lines.append(f"❔ Tekshirib bo'lmadi: {failed}")

        if any(left.values()):
            lines.append("\nUlarning login-paroli va jadvali o'chirildi, to'langan muddati saqlandi. "
                         "Qaytsa — tasdiqlashingiz so'raladi.")

        await report_to.answer("\n".join(lines))
    except Exception:
        logger.exception("Bloklaganlarni tekshirishda xato")
        await report_to.answer("⚠️ Tekshiruv xato bilan to'xtadi. Loglarni ko'ring.")
    finally:
        _reach_check_running = False


@dp.message(Command("expirednotice"), F.from_user.id == OWNER_ID)
async def expired_notice_command(message: Message):
    """Admin: hozir muddati tugagan HAMMAGA yangi «obuna» xabarini (karta, narxlar) bir marta yuborish."""

    ids = await database.get_user_ids("expired")

    if not ids:
        await message.answer("Muddati tugagan foydalanuvchi yo'q.")
        return

    await message.answer(f"⏳ {len(ids)} ta muddati tugagan foydalanuvchiga yuborilmoqda…")
    sent = failed = 0

    for telegram_id in ids:
        lang = await database.get_user_language(telegram_id)
        lang = lang if lang in LANGUAGES else "uz"

        try:
            await bot.send_message(telegram_id, LANGUAGES[lang]["expired"], reply_markup=expired_keyboard(lang))
            sent += 1
        except TelegramForbiddenError as error:
            await reach.handle_unreachable(bot, telegram_id, error)
            failed += 1
        except Exception:
            logger.warning("Obuna xabari yuborilmadi: %s", telegram_id)
            failed += 1

        await asyncio.sleep(0.05)

    await message.answer(f"✅ Yuborildi: {sent}" + (f"\nYuborilmadi: {failed}" if failed else ""))


@dp.message(Command("checkusers"), F.from_user.id == OWNER_ID)
async def check_users_command(message: Message):
    start_background(_run_reach_check(message))


async def _short_names(telegram_ids, limit=15):
    """Hisobot uchun: «Ali, Vali (+3)»."""

    names = []

    for telegram_id in telegram_ids[:limit]:
        user = await database.get_user(telegram_id)
        names.append(escape(str((user and (user["full_name"] or user["username"])) or telegram_id)))

    more = len(telegram_ids) - limit

    return ", ".join(names) + (f" (+{more})" if more > 0 else "")


@dp.message(Command("broadcast"), F.from_user.id == OWNER_ID)
async def broadcast_command(message: Message):
    text = (message.text or "").partition(" ")[2].strip()

    if not text:
        await message.answer("Foydalanish: /broadcast Xabar matni")
        return

    ids = await database.get_user_ids("approved")

    # Fonda yuboriladi: administrator boshqa tugmalarni bemalol ishlata oladi
    task = asyncio.create_task(_run_broadcast(ids, text, message))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    await message.answer(
        f"📣 {len(ids)} ta foydalanuvchiga yuborish boshlandi. Tugagach hisobot beraman."
    )


# ==========================================
# 9. ASOSIY MENYU
# ==========================================


# Tartib muhim: avval aniq menyu tugmalari, keyin login/parol holatlari, eng oxirida boshqa matn.
# Shunda login/parol so'ralayotganda menyu tugmasi bosilsa, u login/parol sifatida qabul qilinmaydi.

@dp.message(F.text.in_(MENU_LABELS))
async def menu_button_handler(message: Message, state: FSMContext):

    user_id = message.from_user.id

    if message.text in SUPPORT_LABELS:
        # «💬 Admin bilan aloqa» — muddati tugaganlarga ham ochiq (obuna chekini yuborish uchun)
        lang = await get_support_lang(message)

        if lang:
            await leave_flow(message, state, lang)
            await open_support_chat(message, state, lang)

        return

    if message.text in CHANGE_LANGUAGE_LABELS and user_id != OWNER_ID:
        # Hali ulanmagan foydalanuvchi ham tilni almashtira oladi (admin tasdig'i kerak emas)
        user = await database.get_user(user_id)

        if (
            user and not user.get("connected_at") and await may_connect(user)
            and not await database.has_any_account(user_id)
        ):
            if is_state(await state.get_state(), SupportStates.chatting):
                await leave_flow(message, state, user["language"] if user["language"] in LANGUAGES else "uz")

            # Login kiritish holati (tanlangan platforma) saqlanadi: til tanlangach shu platformadan davom etadi
            await message.answer("Tilni tanlang / Выберите язык:", reply_markup=language_keyboard())
            return

    lang = await get_approved_lang(message)

    if not lang:
        return

    texts = LANGUAGES[lang]

    await leave_flow(message, state, lang)

    if message.text == texts["today"]:
        await send_schedule_to_user(
            message,
            user_id,
            lang,
            today_only=True
        )

    elif message.text == texts["monitor"]:
        await monitoring.show(message, user_id, lang)

    elif message.text == texts["weekly"]:
        await send_schedule_to_user(
            message,
            user_id,
            lang,
            today_only=False
        )

    elif message.text == texts["refresh"]:
        await send_schedule_to_user(
            message,
            user_id,
            lang,
            today_only=False,
            force_refresh=True
        )

    elif message.text == texts["now"]:
        await send_current_lessons(message, lang)

    elif message.text == texts["tomorrow"]:
        await send_tomorrow_lessons(message, lang)

    elif message.text == texts["settings"]:
        await send_settings(message, lang)

    elif message.text == texts["help"]:
        await message.answer(texts["help_text"])

    elif message.text == texts["support"]:
        await open_support_chat(message, state, lang)

    elif message.text == admin_panel.PANEL_LABEL:
        if user_id == OWNER_ID:
            await message.answer(admin_panel.panel_text(), reply_markup=admin_panel.panel_keyboard())
        else:
            await send_greeting(message, lang)

    elif message.text == texts["change_language"]:
        await message.answer(
            texts["welcome"].format(
                name=escape(message.from_user.full_name)
            ),
            reply_markup=language_keyboard()
        )

    else:
        # Boshqa tildagi (eski) tugma nomi
        await send_greeting(message, lang)




# ==========================================
# ADMIN BILAN SUHBAT (faqat matn va rasm)
# ==========================================

_albums = support.AlbumTracker()


async def open_support_chat(message: Message, state: FSMContext, lang: str):
    """«💬 Admin bilan aloqa»: foydalanuvchi suhbat rejimiga o'tadi; admin uchun — qo'llanma."""

    texts = LANGUAGES[lang]

    if message.from_user.id == OWNER_ID:
        await message.answer(texts["support_admin_help"])
        return

    await state.set_state(SupportStates.chatting)
    await message.answer(texts["support_open"], reply_markup=support_keyboard(lang))


def admin_reply_keyboard(user_id, lang):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text=LANGUAGES[lang]["support_admin_reply_btn"], callback_data=f"sup:to:{user_id}"
        )
    ]])


def user_reply_keyboard(lang):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=LANGUAGES[lang]["support_reply_btn"], callback_data="sup:open")
    ]])


async def _admin_lang():
    lang = await database.get_user_language(OWNER_ID)
    return lang if lang in LANGUAGES else "uz"


async def _save_links(chat_id, sent_messages, peer_id):
    for sent in sent_messages:
        try:
            await database.save_support_link(chat_id, sent.message_id, peer_id)
        except Exception:
            logger.exception("Suhbat bog'lanishini saqlab bo'lmadi")


async def forward_to_admin(message: Message, lang: str):
    """Foydalanuvchi xabarini (matn/rasm) adminga yetkazadi."""

    texts = LANGUAGES[lang]
    user_id = message.from_user.id

    if support.content_kind(message) is None:
        await message.answer(texts["support_only_text_photo"])
        return

    continuation = _albums.is_continuation(user_id, message)
    header = None if continuation else support.sender_header(message.from_user)
    admin_lang = await _admin_lang()

    try:
        sent = await support.deliver(
            bot, message, OWNER_ID, header=header,
            reply_markup=admin_reply_keyboard(user_id, admin_lang),
        )
    except Exception:
        logger.exception("Xabarni adminga yetkazib bo'lmadi. ID: %s", user_id)
        await message.answer(texts["support_failed"])
        return

    await _save_links(OWNER_ID, sent, user_id)

    if not continuation:
        await message.answer(texts["support_sent"])


async def send_to_user(message: Message, target_id: int) -> bool:
    """Admin javobini (matn/rasm) foydalanuvchiga yetkazadi. Natija haqida adminga xabar beradi."""

    admin_texts = LANGUAGES[await _admin_lang()]

    if target_id < 0:
        return await send_to_app(message, -target_id)

    if support.content_kind(message) is None:
        await message.answer(admin_texts["support_only_text_photo"])
        return False

    user_lang = await database.get_user_language(target_id)
    user_lang = user_lang if user_lang in LANGUAGES else "uz"

    continuation = _albums.is_continuation(OWNER_ID, message)
    header = None if continuation else LANGUAGES[user_lang]["support_from_admin"]

    try:
        sent = await support.deliver(
            bot, message, target_id, header=header, reply_markup=user_reply_keyboard(user_lang)
        )
    except TelegramForbiddenError as error:
        await reach.handle_unreachable(bot, target_id, error)
        await message.answer(admin_texts["support_admin_blocked"])
        return False
    except Exception:
        logger.exception("Admin javobini yetkazib bo'lmadi. ID: %s", target_id)
        await message.answer(admin_texts["support_failed"])
        return False

    await _save_links(target_id, sent, OWNER_ID)

    if not continuation:
        await message.answer(admin_texts["support_admin_sent"])

    return True


# Ilova foydalanuvchisi suhbat bog'lanishlarida manfiy raqam bilan turadi (Telegram ID'lari doim musbat)
async def notify_app_message(user_id, text):
    """Talaba ilovadan yozdi → adminga. Unga «Reply» qilinsa ham, javob ilovaga boradi."""

    import mobile_api

    row = await mobile_api.admin_user(user_id)

    if not row:
        return

    sent = await support._send(
        OWNER_ID, bot.send_message, f"{app_admin.message_header(row)}\n\n{escape(text)}",
        reply_markup=app_admin.message_keyboard(user_id), disable_web_page_preview=True,
    )
    await _save_links(OWNER_ID, [sent], -user_id)


async def send_to_app(message: Message, user_id: int) -> bool:
    """Admin javobi → ilovadagi suhbatga (faqat matn)."""

    import mobile_api

    text = (message.text or "").strip()

    if not text:
        await message.answer("Ilovaga hozircha faqat matn yuboriladi. Javobni matn bilan yozing yoki /cancel.")
        return False

    try:
        sent = await mobile_api.admin_reply(user_id, text)
    except Exception:
        logger.exception("Javob ilovaga yozilmadi. ID: %s", user_id)
        await message.answer("❌ Javob saqlanmadi. Qayta urinib ko'ring.")
        return False

    await message.answer(
        "✅ Javob ilovaga yuborildi. Talaba ilovani ochganda ko'radi; yopiq bo'lsa, bildirishnoma odatda yarim soatcha ichida keladi."
        if sent else "❌ Talaba ilovadagi hisobini o'chirgan, javob yuborilmadi."
    )

    return True


async def try_support_reply(message: Message) -> bool:
    """
    Suhbat rejimidan tashqarida ham: bot yetkazgan suhbat xabariga Telegram'da «Reply» qilinsa,
    javob suhbatdoshga boradi (admin → foydalanuvchiga, foydalanuvchi → adminga).
    """

    replied = getattr(message, "reply_to_message", None)

    if replied is None:
        return False

    try:
        peer_id = await database.get_support_peer(message.chat.id, replied.message_id)
    except Exception:
        logger.exception("Suhbat bog'lanishini o'qib bo'lmadi")
        return False

    if not peer_id:
        return False

    if message.from_user.id == OWNER_ID:
        await send_to_user(message, peer_id)
        return True

    lang = await get_support_lang(message)

    if lang:
        await forward_to_admin(message, lang)

    return True


@dp.message(Command("support"))
async def support_command(message: Message, state: FSMContext):
    lang = await get_support_lang(message)

    if lang:
        await leave_flow(message, state, lang)
        await open_support_chat(message, state, lang)


@dp.message(F.text.in_(SUPPORT_END_LABELS))
async def support_end_handler(message: Message, state: FSMContext):
    lang = await database.get_user_language(message.from_user.id)
    lang = lang if lang in LANGUAGES else "uz"

    await state.clear()
    await message.answer(
        LANGUAGES[lang]["support_closed"], reply_markup=await keyboard_for(message.from_user.id, lang)
    )

    # Hali ulanmagan foydalanuvchi savolidan keyin yana email so'roviga qaytadi
    if await may_connect(await database.get_user(message.from_user.id)):
        await start_first_login(message.from_user.id, lang)


async def support_chat_handler(message: Message, state: FSMContext):
    """Suhbat rejimidagi foydalanuvchi xabari → adminga."""

    lang = await get_support_lang(message)

    if not lang:
        await state.clear()
        return

    await forward_to_admin(message, lang)


async def admin_reply_handler(message: Message, state: FSMContext):
    """Admin «↩️ Javob berish» bosgandan keyingi xabar → tanlangan foydalanuvchiga."""

    if message.from_user.id != OWNER_ID:
        await state.clear()
        return

    # Admin boshqa foydalanuvchi xabariga «Reply» qilgan bo'lsa — «Reply» ustun:
    # javob o'sha xabar egasiga ketadi, tugma bilan tanlangan foydalanuvchi esa kutishda qoladi.
    if await try_support_reply(message):
        return

    target_id = (await state.get_data()).get("support_target")

    if not target_id:
        await state.clear()
        return

    if await send_to_user(message, int(target_id)):
        await state.clear()


dp.message.register(support_chat_handler, SupportStates.chatting)
dp.message.register(admin_reply_handler, SupportStates.admin_reply)


# ==========================================
# ADMIN PANEL (tugmalar orqali boshqarish)
# ==========================================

@dp.message(Command("admin"), F.from_user.id == OWNER_ID)
async def admin_command(message: Message, state: FSMContext):
    await leave_flow(message, state, await _admin_lang())
    await message.answer(admin_panel.panel_text(), reply_markup=admin_panel.panel_keyboard())


async def show_user_card(callback, telegram_id):
    user = await database.get_user(telegram_id)

    if not user:
        await edit_or_send(callback, "Bunday foydalanuvchi topilmadi.", admin_panel.back_keyboard())
        return

    text, keyboard = admin_panel.user_card(
        user,
        await database.has_kiu_account(telegram_id),
        await database.has_moodle_account(telegram_id),
        UNI1_LABEL, UNI2_LABEL,
    )

    await edit_or_send(callback, text, keyboard)


@dp.callback_query(F.data.startswith("adm:"))
async def admin_panel_callback(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != OWNER_ID:
        await safe_answer(callback, "Bu amal faqat administrator uchun!", show_alert=True)
        return

    parts = callback.data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    target = int(parts[2]) if len(parts) == 3 and parts[2].lstrip("-").isdigit() else None

    await safe_answer(callback)

    if action == "menu":
        await state.clear()
        await edit_or_send(callback, admin_panel.panel_text(), admin_panel.panel_keyboard())

    elif action == "stats":
        stats = await database.get_stats()
        await edit_or_send(
            callback, admin_panel.stats_text(stats, UNI1_LABEL, UNI2_LABEL), admin_panel.back_keyboard()
        )

    elif action == "list" and len(parts) == 4 and parts[3].isdigit():
        kind, page = parts[2], int(parts[3])
        rows, total = await database.list_users_page(
            kind, page * admin_panel.PAGE_SIZE, admin_panel.PAGE_SIZE
        )
        text, keyboard = admin_panel.list_view(kind, rows, total, page)
        await edit_or_send(callback, text, keyboard)

    elif action == "u" and target is not None:
        await show_user_card(callback, target)

    elif action == "term" and target is not None:
        # Muddat tugmalari (grant:<id>:<muddat>) — tanlangach grant_access_handler ishlaydi
        user = await database.get_user(target)
        pending = bool(user) and user["status"] == "pending"
        keyboard = approval_keyboard(target, with_reject=pending)
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(text="⬅️ Orqaga", callback_data=f"adm:u:{target}")
        ])
        await edit_or_send(callback, "🗓 Foydalanish muddatini tanlang:", keyboard)

    elif action == "endq" and target is not None:
        user = await database.get_user(target)
        name = (dict(user) if user else {}).get("full_name") or target
        text, keyboard = admin_panel.end_confirm(target, name)
        await edit_or_send(callback, text, keyboard)

    elif action == "end" and target is not None:
        if target == OWNER_ID:
            return

        await end_bot_access(target)
        await show_user_card(callback, target)

    elif action == "newq" and target is not None and target != OWNER_ID:
        user = await database.get_user(target)
        text, keyboard = admin_panel.forget_confirm(target, (dict(user) if user else {}).get("full_name") or target)
        await edit_or_send(callback, text, keyboard)

    elif action == "new" and target is not None and target != OWNER_ID:
        if await database.forget_user(target):
            # Xotiradagi izlari ham: yarim qolgan login, xato urinishlar, admin so'rovi vaqti
            await dp.fsm.get_context(bot, chat_id=target, user_id=target).clear()
            _admin_notified.pop(target, None)
            text = f"✅ <code>{target}</code> endi yangi foydalanuvchi. O'sha akkauntdan /start bosing."
        else:
            text = "O'chirilmadi: foydalanuvchi topilmadi, bloklangan yoki botni tark etgan."

        await edit_or_send(callback, text, admin_panel.back_keyboard())

    elif action == "block" and target is not None:
        if target == OWNER_ID:
            return

        await database.update_user_status(target, "blocked")
        await show_user_card(callback, target)

    elif action == "msg" and target is not None:
        # Admin javobi rejimi (admin bilan suhbatdagidek): keyingi matn yoki rasm shu foydalanuvchiga
        user = await database.get_user(target)
        name = escape(str((dict(user) if user else {}).get("full_name") or target))

        await state.set_state(SupportStates.admin_reply)
        await state.update_data(support_target=target)
        await callback.message.answer(
            LANGUAGES[await _admin_lang()]["support_admin_prompt"].format(name=name)
        )

    elif action == "find":
        await state.set_state(AdminStates.find)
        await callback.message.answer(
            "🔍 Foydalanuvchining Telegram ID'si, @username'i yoki ismini yuboring.\nBekor qilish: /cancel"
        )

    elif action == "bc":
        await state.set_state(AdminStates.broadcast)
        await state.update_data(broadcast_text=None)
        await callback.message.answer(
            "📣 Yuboriladigan xabarni yuboring: matn, video, rasm yoki fayl "
            "(tushuntirishni videoning izohiga yozsangiz bo'ladi). Kimga yuborishni keyin tanlaysiz.\nBekor qilish: /cancel"
        )

    elif action == "bc_go":
        data = await state.get_data()
        text, copy_from = data.get("broadcast_text"), data.get("broadcast_copy")
        await state.clear()

        if not text and not copy_from:
            await edit_or_send(callback, "Xabar topilmadi. Qaytadan boshlang.", admin_panel.back_keyboard())
            return

        audience = parts[2] if len(parts) > 2 and parts[2] in BROADCAST_AUDIENCE else "active"
        ids = await _broadcast_ids(audience)
        start_background(_run_broadcast(ids, text, callback.message, copy_from=copy_from))
        await edit_or_send(
            callback,
            f"📣 {len(ids)} ta {BROADCAST_AUDIENCE[audience]} foydalanuvchiga yuborish boshlandi. "
            "Tugagach hisobot beraman."
        )

    elif action == "reach":
        start_background(_run_reach_check(callback.message))

    elif action == "bc_no":
        await state.clear()
        await edit_or_send(callback, "❌ Xabar yuborish bekor qilindi.", admin_panel.back_keyboard())


async def notify_app_term(target, lang, until):
    """Ilovadagi Premium botda ham ochildi (until) yoki botda boshqa login ulangani uchun yopildi (None)."""

    lang = lang if lang in LANGUAGES else "uz"

    try:
        if until is None:
            await bot.send_message(target, LANGUAGES[lang]["expired"], reply_markup=expired_keyboard(lang))
        else:
            forever = until > datetime.now(TZ) + timedelta(days=3650)
            text = LANGUAGES[lang]["app_term_life"] if forever else LANGUAGES[lang]["app_term"].format(
                date=access.format_until(until, lang))
            await bot.send_message(target, text, reply_markup=main_keyboard(lang, target))
    except TelegramForbiddenError as error:
        await reach.handle_unreachable(bot, target, error)


async def share_term(telegram_id):
    """Admin botda muddat berdi: shu login ulangan boshqa Telegram'larda ham darhol ochiladi."""

    import mobile_api

    try:
        if await mobile_api.admin_ready():
            await mobile_api.sync_terms()
            await mobile_api.wake_app(telegram_id)
    except Exception:
        logger.exception("Muddat boshqa Telegram'larga o'tkazilmadi")     # 2 daqiqada fonda qayta urinadi


async def sync_app_term(user_id):
    """
    Talaba botga ulandi: shu loginda obuna bo'lsa (ilovada yoki boshqa Telegram'da olingan), darhol ochiladi.
    Bepul hafta loginga bir marta: avval ishlatilgan bo'lsa, o'sha sana bilan davom etadi yoki tugaydi.
    """

    import mobile_api

    try:
        if await mobile_api.admin_ready():
            await mobile_api.claim_bot_trial(user_id)      # avval: keyin obuna ochilsa, uning ostida yangi hafta qolmasin
            await mobile_api.sync_terms()
            await mobile_api.claim_bot_trial(user_id)      # login almashdi, eski obuna ketdi: ostidagi bepul hafta shu loginniki
    except Exception:
        logger.exception("Ilovadagi obuna bilan solishtirib bo'lmadi")     # 2 daqiqada fonda qayta urinadi


async def end_bot_access(target):
    """Muddatni hozir tugatadi: shu login ulangan boshqa Telegram'lar va ilovada ham. Hammasiga xabar boradi."""

    import mobile_admin
    import mobile_api

    if await mobile_api.admin_ready():
        await mobile_admin.end_everywhere(telegram_id=target)
        return

    lang = await database.end_access(target)

    if lang:
        await notify_app_term(target, lang, None)


@dp.callback_query(F.data.startswith("app:"))
async def app_admin_callback(callback: CallbackQuery, state: FSMContext):
    """«📱 Ilova»: mobil dastur foydalanuvchilari."""

    if callback.from_user.id != OWNER_ID:
        await safe_answer(callback, "Bu amal faqat administrator uchun!", show_alert=True)
        return

    import mobile_api

    parts = callback.data.split(":")
    action = parts[1]
    target = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None

    await safe_answer(callback)

    if not await mobile_api.admin_ready():
        await edit_or_send(callback, app_admin.OFF_TEXT, app_admin.back_keyboard("adm:menu"))
        return

    if action == "menu":
        await state.clear()
        await edit_or_send(callback, *app_admin.menu_view(await mobile_api.admin_stats()))
        return

    if action == "stats":
        await edit_or_send(callback, app_admin.stats_text(await mobile_api.admin_stats()), app_admin.back_keyboard())
        return

    if action == "list" and len(parts) == 4 and parts[3].isdigit():
        kind, page = parts[2], int(parts[3])
        rows, total = await mobile_api.admin_list(kind, page * app_admin.PAGE_SIZE, app_admin.PAGE_SIZE)
        await edit_or_send(callback, *app_admin.list_view(kind, rows, total, page))
        return

    if action in ("panel", "code", "nodev"):
        import mobile_admin

        code = await mobile_admin.new_code() if action == "code" else None

        if action == "nodev":
            await mobile_admin.remove_devices()

        await edit_or_send(callback, *app_admin.devices_view(await mobile_admin.devices(), code))
        return

    if action == "find":
        await state.set_state(AdminStates.find_app)
        await bot.send_message(
            OWNER_ID, "🔍 Talabaning ismi, universitet logini yoki ilovadagi raqamini yuboring.\nBekor qilish: /cancel"
        )
        return

    row = await mobile_api.admin_user(target) if target is not None else None

    if not row:
        await edit_or_send(callback, "Bunday foydalanuvchi topilmadi (hisobini o'chirgan bo'lishi mumkin).", app_admin.back_keyboard())
        return

    if action == "term":
        await edit_or_send(callback, *app_admin.term_view(row))
        return

    if action == "endq":
        await edit_or_send(callback, *app_admin.end_confirm(row))
        return

    if action == "msg":
        await state.set_state(SupportStates.admin_reply)
        await state.update_data(support_target=-target)
        await bot.send_message(
            OWNER_ID, f"✍️ <b>{escape(row['name'] or str(target))}</b> ga ilovada ko'rinadigan javobni yozing.\nBekor qilish: /cancel"
        )
        return

    if action == "give" and len(parts) == 4 and access.is_period(parts[3]):
        await mobile_api.admin_grant(target, parts[3])
    elif action == "end":
        import mobile_admin

        await mobile_admin.end_everywhere(user_id=target)
    elif action != "u":
        return

    row = await mobile_api.admin_user(target)

    if row:
        await edit_or_send(callback, *app_admin.user_card(row, await mobile_api.admin_messages(target), datetime.now(access.TZ)))


async def app_find_handler(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        await state.clear()
        return

    import mobile_api

    query = (message.text or "").strip()

    if not query:
        await message.answer("Iltimos, ism, login yoki raqamni matn ko‘rinishida yuboring.")
        return

    rows = await mobile_api.admin_find(query)
    text, keyboard = app_admin.search_view(query, rows)

    if rows:
        await state.clear()

    await message.answer(text, reply_markup=keyboard)


async def admin_find_handler(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        await state.clear()
        return

    query = (message.text or "").strip()

    if not query:
        await message.answer("Iltimos, ID, @username yoki ismni matn ko‘rinishida yuboring.")
        return

    rows = await database.find_users(query)
    text, keyboard = admin_panel.search_view(query, rows)

    if rows:
        await state.clear()

    await message.answer(text, reply_markup=keyboard)


async def admin_broadcast_handler(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        await state.clear()
        return

    text = (message.text or "").strip()
    media = next((name for name in BROADCAST_MEDIA if getattr(message, name, None)), None)

    if getattr(message, "media_group_id", None):
        await message.answer(
            "Bir nechta video/rasm (albom) yuborib bo'lmaydi — bittadan yuboring "
            "(tushuntirish matnini videoning izohiga yozing) yoki /cancel."
        )
        return

    if media:
        # Video/rasm/fayl izohi bilan birga nusxa ko'chirib yuboriladi (qayta yuklanmaydi, «forward» belgisisiz)
        await state.update_data(broadcast_text=None, broadcast_copy=[message.chat.id, message.message_id])
        preview, keyboard = admin_panel.broadcast_confirm(
            (getattr(message, "caption", None) or "").strip(), await _broadcast_counts(),
            media=BROADCAST_MEDIA[media]
        )
        await message.answer(preview, reply_markup=keyboard)
        return

    if not text:
        await message.answer("Matn, video, rasm yoki fayl yuboring, yoki /cancel.")
        return

    await state.update_data(broadcast_text=text, broadcast_copy=None)
    preview, keyboard = admin_panel.broadcast_confirm(text, await _broadcast_counts())

    await message.answer(preview, reply_markup=keyboard)


async def _broadcast_counts():
    return {
        "active": len(await database.get_broadcast_ids("active")),
        "expired": len(await database.get_broadcast_ids("expired")),
        "unconnected": len(await _broadcast_ids("unconnected")),
    }


async def _broadcast_ids(audience):
    """Qabul qiluvchilar; «ulanmaganlar» ga adminning o'zi kirmaydi."""

    ids = await database.get_broadcast_ids(audience)

    return [uid for uid in ids if uid != OWNER_ID] if audience == "unconnected" else ids


BROADCAST_AUDIENCE = {"active": "faol", "expired": "muddati tugagan", "both": "faol va muddati tugagan",
                      "unconnected": "hali ulanmagan"}


dp.message.register(admin_find_handler, AdminStates.find)
dp.message.register(app_find_handler, AdminStates.find_app)
dp.message.register(admin_broadcast_handler, AdminStates.broadcast)
dp.message.register(admin_set_video_handler, AdminStates.set_video)


@dp.callback_query(F.data.startswith("sup:"))
async def support_callback(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    parts = callback.data.split(":")

    if parts[1:2] == ["to"] and len(parts) == 3 and user_id == OWNER_ID:
        # Admin: «↩️ Javob berish»
        target_id = int(parts[2])
        texts = LANGUAGES[await _admin_lang()]
        user = await database.get_user(target_id)
        name = escape(str((dict(user) if user else {}).get("full_name") or target_id))

        await state.set_state(SupportStates.admin_reply)
        await state.update_data(support_target=target_id)
        await safe_answer(callback)
        await callback.message.answer(texts["support_admin_prompt"].format(name=name))
        return

    if parts[1:2] == ["open"]:
        # Foydalanuvchi: «↩️ Javob yozish» — suhbat rejimini ochadi
        lang = await database.get_user_language(user_id)
        lang = lang if lang in LANGUAGES else "uz"

        user = await database.get_user(user_id) if user_id != OWNER_ID else None

        if user_id != OWNER_ID and effective_status(user) != "expired" and not await may_connect(user):
            await safe_answer(callback)
            return

        await safe_answer(callback)
        await state.set_state(SupportStates.chatting)
        await callback.message.answer(
            LANGUAGES[lang]["support_open"], reply_markup=support_keyboard(lang)
        )
        return

    await safe_answer(callback)


# Login/parol kutilayotgan holat: barcha buyruq va tugma handlerlaridan KEYIN ro'yxatga olinadi —
# /support, /admin kabi buyruq parol deb universitet saytiga yuborilmasin
dp.message.register(receive_username_handler, ConnectStates.waiting_for_username)
dp.message.register(receive_password_handler, ConnectStates.waiting_for_password)


@dp.message(F.text)
async def menu_handler(message: Message):
    """Tugmalardan boshqa har qanday matn: salom + tugmalarni qayta ochish."""

    if await try_support_reply(message):
        return

    lang = await get_approved_lang(message)

    if lang:
        await send_greeting(message, lang)


# Matn bo'lmagan xabarlar (rasm, stiker, ovozli xabar, fayl va h.k.)
@dp.message()
async def other_content_handler(message: Message):
    if await try_support_reply(message):
        return

    lang = await get_approved_lang(message)

    if lang:
        await send_greeting(message, lang)


# ==========================================
# FOYDALANISH MUDDATI: ogohlantirish va tugash
# ==========================================

ACCESS_CHECK_SECONDS = 60


async def check_access_expiry():
    """Muddati 1 kundan kam qolganlarni ogohlantiradi; tugaganlarni bloklaydi (expired) va o'ziga xabar beradi."""

    for row in await database.users_to_warn(access.WARN_BEFORE.total_seconds()):
        lang = row["language"] if row["language"] in LANGUAGES else "uz"

        try:
            await bot.send_message(
                row["telegram_id"],
                LANGUAGES[lang]["access_warning"].format(date=access.format_until(row["access_until"], lang))
            )
        except TelegramForbiddenError as error:
            await reach.handle_unreachable(bot, row["telegram_id"], error)
        except Exception:
            logger.warning("Muddat ogohlantirishi yuborilmadi: %s", row["telegram_id"])
        else:
            await database.mark_expiry_warned(row["telegram_id"], row["access_until"])

        await asyncio.sleep(0.05)

    for row in await database.expire_due_users():
        # Foydalanuvchiga — obuna xabari va faqat «💬 Admin bilan aloqa». Adminga xabar YUBORILMAYDI.
        lang = row["language"] if row["language"] in LANGUAGES else "uz"

        try:
            await bot.send_message(
                row["telegram_id"], LANGUAGES[lang]["expired"], reply_markup=expired_keyboard(lang)
            )
        except TelegramForbiddenError as error:
            await reach.handle_unreachable(bot, row["telegram_id"], error)
        except Exception:
            logger.warning("Muddat tugagani haqida xabar yuborilmadi: %s", row["telegram_id"])

        await asyncio.sleep(0.05)


async def access_loop():
    await asyncio.sleep(10)

    while True:
        try:
            await check_access_expiry()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Foydalanish muddatini tekshirishda xatolik")

        await asyncio.sleep(ACCESS_CHECK_SECONDS)


# ==========================================
# 10. BOTNI ISHGA TUSHIRISH
# ==========================================

async def main():

    logger.info("Bot ishga tushmoqda...")
    concurrency.use_threads()

    await database.connect_db()

    # Administrator doim tasdiqlangan bo'lsin
    await database.ensure_owner(OWNER_ID)

    # FERNET_KEY almashtirilgan bo'lsa (FERNET_ROTATE=1) parollar qayta shifrlanadi
    if os.getenv("FERNET_ROTATE") == "1":
        count = await database.rotate_all_credentials()
        logger.info("%s ta hisob yangi kalit bilan qayta shifrlandi.", count)

    from aiogram.types import BotCommand

    await bot.set_my_commands([
        BotCommand(command="now", description="Hozir davom etayotgan darslar"),
        BotCommand(command="today", description="Bugungi darslar"),
        BotCommand(command="tomorrow", description="Ertangi darslar"),
        BotCommand(command="monitor", description="Amaliy darslar monitoringi"),
        BotCommand(command="week", description="Haftalik jadval"),
        BotCommand(command="settings", description="Eslatma sozlamalari"),
        BotCommand(command="connect", description="Tizimga kirish/chiqish"),
        BotCommand(command="disconnect", description="Ma'lumotlarimni o'chirish"),
        BotCommand(command="support", description="Admin bilan aloqa"),
        BotCommand(command="oferta", description="Foydalanish shartlari"),
        BotCommand(command="video", description="Video qo'llanma"),
        BotCommand(command="help", description="Yordam"),
    ])
    # /admin buyrug'i menyuda ko'rinmaydi (faqat admin uchun): u «🛠 Admin panel» tugmasi bilan ham ochiladi

    reminder_task = asyncio.create_task(reminder_loop(bot))
    access_task = asyncio.create_task(access_loop())
    journal_task = asyncio.create_task(monitoring.journal_loop(bot))
    tasks = [reminder_task, access_task, journal_task]

    # Mobil dastur serveri: faqat Railway Variables'da MOBILE_API=1 bo'lsa. Undagi xato botga ta'sir qilmaydi.
    if os.getenv("MOBILE_API") == "1":
        import mobile_api

        mobile_api.notify_admin = notify_app_message
        mobile_api.notify_bot = notify_app_term
        tasks.append(asyncio.create_task(mobile_api.run()))

    try:
        logger.info("Telegram bot polling boshlandi.")

        await dp.start_polling(bot)

    finally:
        for task in tasks:
            task.cancel()

        await asyncio.gather(*tasks, return_exceptions=True)

        await database.close_db()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
