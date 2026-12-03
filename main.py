import os
import json
import asyncio
import logging

from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from html import escape

from portal import (
    get_portal_schedule,
    PortalAuthenticationError
)
from schedule import (
    parse_schedule,
    format_schedule,
    format_lesson,
    get_today_schedule,
    get_tomorrow_schedule,
    find_next_lesson,
    humanize_minutes,
    TZ,
)
from service import (
    get_student_schedule_data,
    load_cached_schedule,
    fetch_schedule_for_week,
)
import portal_http
import moodle_portal
from service import UNI1_LABEL, UNI2_LABEL
from concurrency import UserQueue, DROPPED
from portal import get_schedule_url
from scheduler import reminder_loop
from texts_extra import EXTRA_TEXTS

from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message,
    CallbackQuery,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    FSInputFile
)
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

import database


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
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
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
        user_id, dedupe_key, callback_id = describe_update(update)

        parent_feed = super().feed_update

        if user_id is None:
            return await parent_feed(bot, update, **kwargs)

        # Navbat bor bo'lsa, Telegram callback'i eskirib qolmasligi uchun darhol tasdiqlaymiz
        if callback_id and self._user_queue.busy(user_id):
            await ack_callback(bot, callback_id)

        async def guarded():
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
            "Endi shaxsiy dars jadvalingizni olish imkoniyatiga egasiz."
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

# Foydalanuvchi hali bazada yo'q (tili noma'lum): ikkala tilda
START_FIRST_TEXT = (
    "Iltimos, avval /start buyrug‘ini yuboring.\n"
    "Пожалуйста, сначала отправьте команду /start."
)

# Asosiy menyudagi hamma tugma nomlari (ikkala tilda)
MENU_BUTTON_KEYS = (
    "today", "tomorrow", "weekly", "refresh",
    "settings", "connect", "help", "change_language",
)

MENU_LABELS = {
    LANGUAGES[_l][_k] for _l in LANGUAGES for _k in MENU_BUTTON_KEYS
} | {
    # Eski nomlar: eski klaviaturasi hali yangilanmagan foydalanuvchilar uchun
    "🔐 Portal hisobini ulash",
    "🔐 Подключить аккаунт портала",
    "⏭ Keyingi dars",
    "⏭ Следующее занятие",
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


def main_keyboard(lang):
    texts = LANGUAGES[lang]

    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=texts["today"]),
                KeyboardButton(text=texts["tomorrow"])
            ],
            [
                KeyboardButton(text=texts["weekly"]),
                KeyboardButton(text=texts["refresh"])
            ],
            [
                KeyboardButton(text=texts["settings"]),
                KeyboardButton(text=texts["connect"])
            ],
            [
                KeyboardButton(text=texts["help"]),
                KeyboardButton(text=texts["change_language"])
            ]
        ],
        resize_keyboard=True
    )


def approval_keyboard(telegram_id):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Tasdiqlash",
                    callback_data=f"approve:{telegram_id}"
                ),
                InlineKeyboardButton(
                    text="❌ Rad etish",
                    callback_data=f"reject:{telegram_id}"
                )
            ]
        ]
    )



# ==========================================
# 5. YORDAMCHI FUNKSIYALAR
# ==========================================

async def send_main_menu(message: Message, lang: str):
    texts = LANGUAGES[lang]

    await message.answer(
        texts["main_menu"],
        reply_markup=main_keyboard(lang)
    )


async def show_access_status(message: Message, status: str, lang: str):
    texts = LANGUAGES[lang]

    if status == "pending":
        await message.answer(texts["pending"])

    elif status == "rejected":
        await message.answer(texts["rejected"])

    elif status == "blocked":
        await message.answer(texts["blocked"])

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

        schedule, from_cache, stale = await get_student_schedule_data(
            telegram_id=telegram_id,
            lang=lang,
            force_refresh=force_refresh,
            # "Bugun" uchun jadval yangiroq bo'lishi kerak (dars holati o'zgaradi)
            max_age_minutes=20 if today_only else 120
        )

        if today_only:
            schedule = get_today_schedule(schedule, lang)

        if not schedule:
            result_text = (
                "📭 Bugun darslaringiz topilmadi."
                if lang == "uz" and today_only
                else "📭 На сегодня занятий не найдено."
                if today_only
                else "📭 Haftalik jadvalda darslar topilmadi."
                if lang == "uz"
                else "📭 В расписании занятий не найдено."
            )

            await status_message.edit_text(result_text)
            return

        # Kunlarni Telegram chegarasidan (4096 belgi) oshirmay, birlashtirib yuboramiz
        chunks, current = [], ""

        for day in schedule:
            day_text = format_schedule([day], lang, show_status=today_only)

            if current and len(current) + len(day_text) > 3500:
                chunks.append(current)
                current = ""

            current = f"{current}\n\n{day_text}" if current else day_text

        if current:
            chunks.append(current)

        # Bugungi jadval sarlavhasi sana bilan: «📅 Bugungi darslar (03.12.2026)»
        if today_only and chunks:
            title = texts["today_title"].format(
                date=f"{datetime.now(TZ):%d.%m.%Y}"
            )
            chunks[0] = f"{title}\n\n{chunks[0]}"

        keyboard = join_keyboard(schedule, lang)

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

    # Yangi foydalanuvchi
    if status == "pending":
        await message.answer(
            LANGUAGES[lang]["welcome"].format(
                name=escape(user.full_name)
            ),
            reply_markup=language_keyboard()
        )

        await message.answer(LANGUAGES[lang]["pending"])

        # Administratorga yangi so‘rov haqida xabar
        try:
            await bot.send_message(
                OWNER_ID,
                (
                    "🆕 <b>Yangi foydalanuvchi!</b>\n\n"
                    f"👤 Ismi: {escape(user.full_name)}\n"
                    f"🆔 Telegram ID: <code>{user.id}</code>\n"
                    f"🔗 Username: @{user.username or 'mavjud emas'}"
                ),
                reply_markup=approval_keyboard(user.id)
            )
        except Exception:
            logger.exception("Adminga yangi foydalanuvchi xabari yuborilmadi")

        return

    await show_access_status(message, status, lang)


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
        status["status"],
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

    telegram_id = int(callback.data.split(":")[1])

    await database.update_user_status(
        telegram_id,
        "approved"
    )

    await safe_answer(callback, "Foydalanuvchi tasdiqlandi.")

    await callback.message.edit_reply_markup(reply_markup=None)

    await callback.message.answer(
        f"✅ <code>{telegram_id}</code> tasdiqlandi."
    )

    try:
        lang = await database.get_user_language(telegram_id)

        await bot.send_message(
            telegram_id,
            LANGUAGES[lang]["approved"]
        )

        await send_main_menu_for_user(telegram_id, lang)

    except Exception:
        logger.exception("Tasdiqlangan foydalanuvchiga xabar yuborilmadi")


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
        reply_markup=main_keyboard(lang)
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


async def send_login_intro(message: Message, lang: str, uni: int = 1):
    """
    Tizimga kirishdan oldin: rasm + izoh («... shaxsiy profilingizga ulanishingiz zarur!»).
    Har bir sayt o'z rasmi va matni bilan. Rasm topilmasa yoki yuborib bo'lmasa, faqat matn.
    """

    caption = LANGUAGES[lang][LOGIN_INTROS[uni][2]]

    cache_key = "file_id" if uni == 1 else f"file_id_{uni}"

    file_id = _login_image_cache.get(cache_key)

    if file_id:
        try:
            await message.answer_photo(file_id, caption=caption)
            return
        except Exception:
            _login_image_cache.pop(cache_key, None)

    for path in find_login_images(uni):
        try:
            sent = await message.answer_photo(FSInputFile(path), caption=caption)

            try:
                _login_image_cache[cache_key] = sent.photo[-1].file_id
            except Exception:
                pass

            return

        except Exception as error:
            logger.warning("Kirish rasmini yuborib bo'lmadi (%s): %s", path, error)

    await message.answer(caption)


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

        if not user or user["status"] != "approved":
            await message.answer(LANGUAGES[lang]["need_admin_approval"])
            return

    # Ikki universitet: har birining holati va «kirish»/«chiqish» tugmalari
    await state.clear()
    await send_connected_view(message, lang)


async def begin_login(message: Message, state: FSMContext, lang: str, uni: int):
    """Tanlangan universitet uchun login -> parol jarayonini boshlaydi."""

    await state.clear()
    await state.set_state(ConnectStates.waiting_for_username)
    await state.update_data(uni=uni)

    if uni == 2:
        # 1) rasm + izoh, 2) login so'rovi; login kiritilgach 3) parol so'raladi
        await send_login_intro(message, lang, uni=2)
        await message.answer(LANGUAGES[lang]["enter_username_moodle"])
        return

    # Avval rasm va tushuntirish, keyin email so'raladi
    await send_login_intro(message, lang)

    await message.answer(
        LANGUAGES[lang]["enter_username"]
    )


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
        LANGUAGES[lang]["cancelled"],
        reply_markup=main_keyboard(lang)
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
        await send_greeting(message, lang)
        return

    if not message.text:
        await message.answer(
            LANGUAGES[lang]["send_text"]
        )
        return

    username = message.text.strip()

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

    if data.get("uni") == 2:
        await connect_moodle_account(message, state, user_id, lang, username, password)
        return

    checking_text = (
        "⏳ Universitet saytidagi shaxsiy profilingizga ulanmoqda. Iltimos, kuting..."
        if lang == "uz"
        else "⏳ Подключение к вашему личному профилю на сайте университета. Пожалуйста, подождите..."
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
            schedule = parse_schedule(page_html)

            if not schedule:
                raise ValueError(
                    "Jadval HTML ichida kunlar topilmadi."
                )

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

        # 3. Login va parolni shifrlab bazaga saqlaymiz
        await database.save_student_credentials(
            telegram_id=user_id,
            username=username,
            password=password
        )

        # 4. Olingan jadvalni ham bazaga saqlaymiz
        await database.save_student_schedule(
            user_id,
            schedule,
            lang
        )

        # 5. Jarayonni yakunlaymiz
        await state.clear()

        await status_message.edit_text(
            LANGUAGES[lang]["credentials_saved"]
        )

        await message.answer(
            LANGUAGES[lang]["main_menu"],
            reply_markup=main_keyboard(lang)
        )

        # Profildan ismni fonda olamiz (kutdirmaydi, muvaffaqiyatsiz bo'lsa jim)
        start_background(_fetch_name_and_update(user_id, username, password))

        logger.info(
            "Portal hisobi tekshirildi, hisob ma'lumotlari "
            "va jadval saqlandi. Telegram ID: %s",
            user_id
        )

    except PortalAuthenticationError:
        # Login yoki parol portal tomonidan qabul qilinmadi
        logger.warning(
            "Universitet sayti login ma'lumotlarini qabul qilmadi. "
            "Telegram ID: %s",
            user_id
        )

        await status_message.edit_text(LANGUAGES[lang]["wrong_credentials"])

        # FSM holati saqlanadi, foydalanuvchi qayta urinishi mumkin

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
        logger.warning("do-kazankiu.ru login/parolni qabul qilmadi. ID: %s", user_id)
        # Holat saqlanadi: foydalanuvchi parolni qayta yuborishi mumkin
        await status_message.edit_text(texts["wrong_credentials"])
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
        await database.save_moodle_account(
            user_id, username, password,
            info.get("full_name"), group_name,
            info["schedule_url"], info["calendar_ids"],
        )
        await database.save_moodle_events(user_id, moodle_portal.serialize_events(events))

        first_name = moodle_portal.first_name_from_full(info.get("full_name"))

        if first_name and not await database.get_portal_first_name(user_id):
            await database.set_portal_first_name(user_id, first_name)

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

    await message.answer(texts["main_menu"], reply_markup=main_keyboard(lang))

    logger.info("do-kazankiu.ru hisobi ulandi (%s). Telegram ID: %s", group_name, user_id)

# ==========================================
# YANGI IMKONIYATLAR: KEYINGI DARS, SOZLAMALAR, BUYRUQLAR, ADMIN
# ==========================================

from aiogram.exceptions import TelegramBadRequest

REMIND_OPTIONS = (5, 10, 15, 30)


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

    if user["status"] != "approved":
        await show_access_status(message, user["status"], lang)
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

    try:
        if now.weekday() == 6:
            # Yakshanba: ertaga — keyingi haftaning dushanbasi
            schedule = await fetch_schedule_for_week(user_id, lang, week=1)
        else:
            schedule, _, _ = await get_student_schedule_data(
                user_id, lang, max_age_minutes=120
            )

    except Exception:
        logger.exception("Ertangi darslarni olishda xatolik. ID: %s", user_id)
        await loading.edit_text(texts["fetch_error"])
        return

    days = get_tomorrow_schedule(schedule, now)

    if not days or not days[0].get("lessons"):
        await loading.edit_text(texts["no_tomorrow_lessons"])
        return

    tomorrow = now + timedelta(days=1)

    title = texts["tomorrow_title"].format(date=f"{tomorrow:%d.%m.%Y}")

    await loading.edit_text(
        f"{title}\n\n{format_schedule(days, lang)}",
        disable_web_page_preview=True
    )


def join_keyboard(days, lang):
    """
    «Darsga kirish» tugmalari. Meet havolasi matnda KO'RSATILMAYDI: u faqat tugma bosilib,
    davomat belgilangandan keyin beriladi (davomatsiz darsga kirish taqiqlangan).
    """

    rows = []
    moodle_urls = []
    has_kiu_lessons = False

    for day in days or []:
        for lesson in day.get("lessons", []):
            if lesson.get("source") != "moodle":
                has_kiu_lessons = True

            if lesson.get("source") == "moodle":
                # do-kazankiu.ru: davomat saytda — tugma saytdagi jadval sahifasini ochadi
                url = lesson.get("portal_url")

                # Birinchi saytdagidek: «🎥 vaqt · fan» tugmasi (havola matnda ko'rsatilmaydi)
                if lesson.get("meet_link") and lesson.get("lesson_id") and lesson.get("status") != "past":
                    title = str(lesson.get("title") or "")[:28]
                    rows.append([InlineKeyboardButton(
                        text=f"🎥 {lesson.get('time', '')} · {title}".strip(),
                        callback_data=f"join2:{lesson['lesson_id']}",
                    )])

                if url and url not in moodle_urls:
                    moodle_urls.append(url)

                continue

            visit_id = lesson.get("visit_id") or lesson.get("lesson_id")

            if not (lesson.get("meet_link") and visit_id):
                continue

            title = str(lesson.get("title") or "")[:28]

            rows.append([
                InlineKeyboardButton(
                    text=f"🎥 {lesson.get('time', '')} · {title}".strip(),
                    callback_data=f"join:{visit_id}"
                )
            ])

    # Har bir universitet uchun o'z saytidagi jadval tugmasi (darsi bor saytlar uchun)
    site_buttons = []

    if has_kiu_lessons:
        site_buttons.append((UNI1_LABEL, get_schedule_url(lang)))

    site_buttons.extend((UNI2_LABEL, url) for url in moodle_urls)

    both = len({label for label, _ in site_buttons}) > 1

    for label, url in site_buttons:
        text = LANGUAGES[lang]["btn_portal"]
        rows.append([InlineKeyboardButton(text=f"{text} ({label})" if both else text, url=url)])

    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


# ---------- Sozlamalar ----------

def settings_text(settings, lang):
    texts = LANGUAGES[lang]

    return texts["settings_text"].format(
        rem=texts["on"] if settings["reminders_enabled"] else texts["off"],
        min=settings["remind_minutes"],
        dig=texts["on"] if settings["morning_digest"] else texts["off"]
    )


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

    if user_id != OWNER_ID and not await database.is_approved(user_id):
        await safe_answer(callback)
        return

    lang = await database.get_user_language(user_id)

    if lang not in LANGUAGES:
        lang = "uz"

    texts = LANGUAGES[lang]

    parts = callback.data.split(":")
    action = parts[1]

    settings = await database.get_user_settings(user_id)

    async def show(text, keyboard):
        await edit_or_send(callback, text, keyboard)

    if action == "del":
        await show(texts["delete_confirm"], delete_confirm_keyboard(lang))
        await safe_answer(callback)
        return

    if action == "delyes":
        await database.delete_student_data(user_id)
        await show(texts["deleted"], None)
        await safe_answer(callback)
        return

    if action == "rem":
        await database.update_user_settings(
            user_id, reminders_enabled=not settings["reminders_enabled"]
        )

    elif action == "dig":
        await database.update_user_settings(
            user_id, morning_digest=not settings["morning_digest"]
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

@dp.message(Command("today"))
async def today_command(message: Message, state: FSMContext):
    lang = await get_approved_lang(message)

    if lang:
        await leave_flow(message, state, lang)

        await send_schedule_to_user(
            message, message.from_user.id, lang, today_only=True
        )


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
    lang = await get_approved_lang(message)

    if lang:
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
        reply_markup=main_keyboard(lang)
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

    if await state.get_state() is not None:
        await state.clear()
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

    except Exception:
        logger.exception("Tizimdan chiqish tugmasida xatolik. Foydalanuvchi: %s, amal: %s", user_id, action)

        try:
            await bot.send_message(user_id, texts["generic_error"])
        except Exception:
            pass

    await safe_answer(callback)


# ---------- Darsga kirish (davomat belgilash) ----------

@dp.callback_query(F.data.startswith("join:"))
async def join_callback(callback: CallbackQuery):
    """
    Portaldagi "Darsga kirish" tugmasi avval /api/visitOnlineLesson ni chaqiradi
    (davomat), keyin Meet'ga o'tkazadi. Bot ham FAQAT foydalanuvchi tugmani bosganda
    xuddi shuni qiladi.
    """

    user_id = callback.from_user.id

    if user_id != OWNER_ID and not await database.is_approved(user_id):
        await safe_answer(callback)
        return

    lang = await database.get_user_language(user_id)

    if lang not in LANGUAGES:
        lang = "uz"

    texts = LANGUAGES[lang]

    visit_id = callback.data.split(":", 1)[1]

    # Darsni callback'dan emas, foydalanuvchining O'Z jadvalidan topamiz
    cached = await load_cached_schedule(user_id)

    lesson = None

    for day in (cached["data"] if cached else []):
        for item in day.get("lessons", []):
            if (
                item.get("source") != "moodle"
                and str(item.get("visit_id") or item.get("lesson_id")) == visit_id
                and item.get("meet_link")
            ):
                lesson = item

    credentials = await database.get_student_credentials(user_id)

    if not lesson or not credentials:
        await safe_answer(callback, texts["join_not_found"], show_alert=True)
        return

    await safe_answer(callback, texts["join_marking"])

    ok, error = False, None

    try:
        ok, error = await portal_http.visit_online_lesson(
            credentials["username"], credentials["password"], visit_id, lang
        )
    except Exception:
        logger.exception("Davomatni belgilashda xatolik. ID: %s", user_id)

    if ok:
        text = texts["join_ok"]
    else:
        text = texts["join_failed"].format(
            err=f" ({escape(error)})" if error else ""
        )

    rows = []

    # Meet havolasi FAQAT davomat muvaffaqiyatli belgilangandan keyin beriladi
    if ok:
        rows.append([
            InlineKeyboardButton(text=texts["btn_open_meet"], url=lesson["meet_link"])
        ])

    rows.append([
        InlineKeyboardButton(text=texts["btn_portal"], url=get_schedule_url(lang))
    ])

    await callback.message.answer(
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


@dp.callback_query(F.data.startswith("join2:"))
async def join_moodle_callback(callback: CallbackQuery):
    """
    do-kazankiu.ru darsiga kirish. Dars callback'dagi ma'lumotdan emas, talabaning O'Z
    saqlangan kalendaridan topiladi (boshqa birovning darsini ochib bo'lmaydi).
    """

    user_id = callback.from_user.id

    if user_id != OWNER_ID and not await database.is_approved(user_id):
        await safe_answer(callback)
        return

    lang = await database.get_user_language(user_id)

    if lang not in LANGUAGES:
        lang = "uz"

    texts = LANGUAGES[lang]

    lesson_id = callback.data.split(":", 1)[1]

    account = await database.get_moodle_account(user_id)
    cached = await database.get_moodle_events(user_id) if account else None

    event = moodle_portal.find_event(
        moodle_portal.deserialize_events(cached["events"]) if cached else [], lesson_id
    )

    if not event or not event.get("meet_link"):
        await safe_answer(callback, texts["join_not_found"], show_alert=True)
        return

    if event["end"] <= datetime.now(TZ):
        await safe_answer(callback, texts["join2_past"], show_alert=True)
        return

    await safe_answer(callback)

    start, end = event["start"].astimezone(TZ), event["end"].astimezone(TZ)

    rows = [
        [InlineKeyboardButton(text=texts["btn_open_lesson"], url=event["meet_link"])],
        [InlineKeyboardButton(
            text=texts["btn_portal"],
            url=account.get("schedule_url") or f"{moodle_portal.BASE_URL}/my/",
        )],
    ]

    await callback.message.answer(
        texts["join2_ok"].format(
            title=escape(str(event.get("title") or "")),
            time=f"{start:%H:%M}–{end:%H:%M}",
        ),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        disable_web_page_preview=True,
    )


# ---------- Administrator buyruqlari ----------

@dp.message(Command("stats"), F.from_user.id == OWNER_ID)
async def stats_command(message: Message):
    stats = await database.get_stats()
    by_status = stats["by_status"]

    await message.answer(
        "📊 <b>Statistika</b>\n\n"
        f"👥 Jami: {sum(by_status.values())}\n"
        f"✅ Tasdiqlanganlar: {by_status.get('approved', 0)}\n"
        f"⏳ Kutilmoqda: {by_status.get('pending', 0)}\n"
        f"❌ Rad etilganlar: {by_status.get('rejected', 0)}\n"
        f"🚫 Bloklanganlar: {by_status.get('blocked', 0)}\n\n"
        f"🔐 {UNI1_LABEL} ga ulanganlar: {stats['connected']}\n"
        f"🔐 {UNI2_LABEL} ga ulanganlar: {stats.get('connected_moodle', 0)}\n"
        f"🔔 Eslatma yoqqanlar: {stats['with_reminders']}"
    )


@dp.message(Command("users"), F.from_user.id == OWNER_ID)
async def users_command(message: Message):
    icons = {
        "approved": "✅", "pending": "⏳",
        "rejected": "❌", "blocked": "🚫"
    }

    rows = await database.list_users(30)

    if not rows:
        await message.answer("Foydalanuvchilar yo'q.")
        return

    lines = [
        f"{icons.get(row['status'], '•')} {escape(row['full_name'] or '-')} "
        f"— <code>{row['telegram_id']}</code>"
        for row in rows
    ]

    await message.answer(
        "👥 <b>Oxirgi foydalanuvchilar</b>\n\n" + "\n".join(lines)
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


@dp.message(Command("unblock"), F.from_user.id == OWNER_ID)
async def unblock_command(message: Message):
    telegram_id = await _change_status(message, "approved")

    if not telegram_id:
        return

    await message.answer(f"✅ <code>{telegram_id}</code> blokdan chiqarildi.")

    try:
        lang = await database.get_user_language(telegram_id)
        await send_main_menu_for_user(telegram_id, lang)
    except Exception:
        logger.warning("Blokdan chiqarilgan foydalanuvchiga xabar yuborilmadi")


async def _run_broadcast(ids, text, report_to):
    sent = failed = 0

    for telegram_id in ids:
        try:
            await bot.send_message(telegram_id, escape(text))
            sent += 1
        except Exception:
            failed += 1

        await asyncio.sleep(0.05)  # Telegram chegarasidan oshmaslik uchun

    await report_to.answer(f"📣 Yuborildi: {sent}\nYuborilmadi: {failed}")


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

    elif message.text == texts["tomorrow"]:
        await send_tomorrow_lessons(message, lang)

    elif message.text == texts["settings"]:
        await send_settings(message, lang)

    elif message.text == texts["help"]:
        await message.answer(texts["help_text"])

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


dp.message.register(receive_username_handler, ConnectStates.waiting_for_username)
dp.message.register(receive_password_handler, ConnectStates.waiting_for_password)


@dp.message(F.text)
async def menu_handler(message: Message):
    """Tugmalardan boshqa har qanday matn: salom + tugmalarni qayta ochish."""

    lang = await get_approved_lang(message)

    if lang:
        await send_greeting(message, lang)


# Matn bo'lmagan xabarlar (rasm, stiker, ovozli xabar, fayl va h.k.)
@dp.message()
async def other_content_handler(message: Message):
    lang = await get_approved_lang(message)

    if lang:
        await send_greeting(message, lang)


# ==========================================
# 10. BOTNI ISHGA TUSHIRISH
# ==========================================

async def main():

    logger.info("Bot ishga tushmoqda...")

    await database.connect_db()

    # Administrator doim tasdiqlangan bo'lsin
    await database.ensure_owner(OWNER_ID)

    # FERNET_KEY almashtirilgan bo'lsa (FERNET_ROTATE=1) parollar qayta shifrlanadi
    if os.getenv("FERNET_ROTATE") == "1":
        count = await database.rotate_all_credentials()
        logger.info("%s ta hisob yangi kalit bilan qayta shifrlandi.", count)

    from aiogram.types import BotCommand

    await bot.set_my_commands([
        BotCommand(command="today", description="Bugungi darslar"),
        BotCommand(command="tomorrow", description="Ertangi darslar"),
        BotCommand(command="week", description="Haftalik jadval"),
        BotCommand(command="settings", description="Eslatma sozlamalari"),
        BotCommand(command="connect", description="Tizimga kirish/chiqish"),
        BotCommand(command="disconnect", description="Ma'lumotlarimni o'chirish"),
        BotCommand(command="help", description="Yordam"),
    ])

    reminder_task = asyncio.create_task(reminder_loop(bot))

    try:
        logger.info("Telegram bot polling boshlandi.")

        await dp.start_polling(bot)

    finally:
        reminder_task.cancel()

        try:
            await reminder_task
        except asyncio.CancelledError:
            pass

        await database.close_db()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
