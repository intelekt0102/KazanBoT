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
from schedule import parse_schedule, format_schedule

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
    InlineKeyboardButton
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

dp = Dispatcher(storage=MemoryStorage())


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
        "help_text": "Botdan foydalanish uchun avval universitet portalidagi hisobingizni ulang. Shundan so‘ng bugungi yoki haftalik dars jadvalingizni ko‘rishingiz mumkin.",
        "connect": "🔐 Portal hisobini ulash",
        "enter_username": (
            "🔑 Universitet portalidagi login yoki emailingizni yuboring.\n\n"
            "Bekor qilish uchun /cancel buyrug‘ini yuboring."
        ),
        "enter_password": (
            "🔒 Endi universitet portalidagi parolingizni yuboring.\n\n"
            "Xavfsizlik uchun yuborgan xabaringiz o‘chiriladi."
        ),
        "credentials_saved": (
            "✅ <b>Portal hisobingiz muvaffaqiyatli saqlandi!</b>\n\n"
            "Endi shaxsiy dars jadvalingizni olish imkoniyatini ulashimiz mumkin."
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
        "help_text": "Чтобы пользоваться ботом, сначала подключите свой аккаунт университетского портала. После этого вы сможете просматривать расписание на сегодня или на неделю.",
        "connect": "🔐 Подключить аккаунт портала",
        "enter_username": (
            "🔑 Отправьте логин или электронную почту "
            "от вашего университетского портала.\n\n"
            "Для отмены отправьте /cancel."
        ),
        "enter_password": (
            "🔒 Теперь отправьте пароль от университетского портала.\n\n"
            "В целях безопасности отправленное сообщение будет удалено."
        ),
        "credentials_saved": (
            "✅ <b>Данные вашего аккаунта успешно сохранены!</b>\n\n"
            "Теперь можно подключить получение вашего расписания."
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
            [KeyboardButton(text=texts["connect"])],
            [KeyboardButton(text=texts["today"])],
            [KeyboardButton(text=texts["weekly"])],
            [KeyboardButton(text=texts["refresh"])],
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
# BUGUNGI KUNNI ANIQLASH
# ==========================================

def get_today_schedule(schedule, lang="uz"):

    today = datetime.now(
        ZoneInfo("Asia/Tashkent")
    ).weekday()

    day_names = {
        0: ["dushanba", "понедельник", "monday"],
        1: ["seshanba", "вторник", "tuesday"],
        2: ["chorshanba", "среда", "wednesday"],
        3: ["payshanba", "четверг", "thursday"],
        4: ["juma", "пятница", "friday"],
        5: ["shanba", "суббота", "saturday"],
        6: ["yakshanba", "воскресенье", "sunday"]
    }

    possible_names = day_names[today]

    for day in schedule:

        day_name = str(day.get("day", "")).strip().lower()

        if any(name in day_name for name in possible_names):
            return [day]

    return []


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


SCHEDULE_CACHE_HOURS = 2


async def get_student_schedule_data(telegram_id, lang="uz", force_refresh=False):

    # 1. Avval bazadagi jadvalni tekshiramiz
    cached_record = await database.get_student_schedule(telegram_id)

    if cached_record:
        cached_data = cached_record["schedule_data"]

        if isinstance(cached_data, str):
            cached_data = json.loads(cached_data)

        fetched_at = cached_record["fetched_at"]

        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=timezone.utc)

        age = datetime.now(timezone.utc) - fetched_at

        # Kesh 2 soatdan yangi bo'lsa, undan foydalanamiz
        if not force_refresh and age.total_seconds() < SCHEDULE_CACHE_HOURS * 3600:
            return cached_data, True, False

    # 2. Kesh yo'q yoki eskirgan bo'lsa, portalga ulanamiz
    try:
        credentials = await database.get_student_credentials(telegram_id)

        if not credentials:
            raise ValueError("Portal hisobi ulanmagan.")

        page_html = await get_portal_schedule(
            username=credentials["username"],
            password=credentials["password"],
            lang=lang
        )

        schedule = parse_schedule(page_html)

        # Olingan jadvalni PostgreSQL'ga saqlaymiz
        await database.save_student_schedule(
            telegram_id,
            schedule
        )

        return schedule, False, False

    except Exception:
        logger.exception(
            "Jadvalni yangilashda xatolik. Telegram ID: %s",
            telegram_id
        )

        # 3. Portal ishlamasa, eski jadvalni qaytaramiz
        if cached_record:
            return cached_data, True, True

        raise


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
        # Talabaning portal hisobini tekshirish
        credentials = await database.get_student_credentials(telegram_id)

        if not credentials:
            await message.answer(
                "🔐 Avval «Portal hisobini ulash» tugmasi orqali "
                "universitet hisobingizni ulang."
            )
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
            force_refresh=force_refresh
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

        # Har bir kunni alohida xabar qilib yuboramiz
        for day in schedule:
            formatted_text = format_schedule([day], lang)

            await message.answer(formatted_text)

        if stale:
            warning = (
                "⚠️ Portal vaqtincha ishlamayapti. "
                "Oxirgi saqlangan jadval ko‘rsatildi."
                if lang == "uz"
                else "⚠️ Портал временно недоступен. "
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
            "Portal hisobingizni tekshiring yoki keyinroq urinib ko‘ring."
            if lang == "uz"
            else "❌ Не удалось получить расписание.\n\n"
                 "Проверьте данные аккаунта или попробуйте позже."
        )

        if status_message:
            await status_message.edit_text(error_text)
        else:
            await message.answer(error_text)


# ==========================================
# 6. /START — RO‘YXATDAN O‘TISH
# ==========================================

@dp.message(CommandStart())
async def start_handler(message: Message):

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
        await message.answer("Iltimos, avval /start buyrug‘ini yuboring.")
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
        await callback.answer(
            "Bu amal faqat administrator uchun!",
            show_alert=True
        )
        return

    telegram_id = int(callback.data.split(":")[1])

    await database.update_user_status(
        telegram_id,
        "approved"
    )

    await callback.answer("Foydalanuvchi tasdiqlandi.")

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
        await callback.answer(
            "Bu amal faqat administrator uchun!",
            show_alert=True
        )
        return

    telegram_id = int(callback.data.split(":")[1])

    await database.update_user_status(
        telegram_id,
        "rejected"
    )

    await callback.answer("So‘rov rad etildi.")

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
            await message.answer(
                "Avval administrator tasdig'idan o'tishingiz kerak."
            )
            return

    await state.clear()

    await state.set_state(
        ConnectStates.waiting_for_username
    )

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

@dp.message(ConnectStates.waiting_for_username)
async def receive_username_handler(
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

    username = message.text.strip()

    if not username or len(username) > 255:
        await delete_sensitive_message(message)

        await message.answer(
            "Login noto'g'ri yoki juda uzun. "
            "Iltimos, qayta yuboring."
        )
        return

    deleted = await delete_sensitive_message(message)

    if not deleted:
        await message.answer(
            "Xavfsizlik sababli xabaringizni avtomatik "
            "o'chira olmadim. Iltimos, yuborgan login xabaringizni "
            "qo'lda o'chiring, keyin qayta urinib ko'ring."
        )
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


@dp.message(ConnectStates.waiting_for_password)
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

        await message.answer(
            "Parol noto'g'ri yoki juda uzun. "
            "Iltimos, qayta yuboring."
        )
        return

    # Foydalanuvchi yuborgan parol xabarini o'chiramiz
    deleted = await delete_sensitive_message(message)

    if not deleted:
        await message.answer(
            "Xavfsizlik sababli parol xabaringizni "
            "avtomatik o'chira olmadim. Iltimos, uni "
            "qo'lda o'chiring va jarayonni qayta boshlang."
        )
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

    checking_text = (
        "⏳ Universitet portaliga ulanmoqda. Iltimos, kuting..."
        if lang == "uz"
        else "⏳ Подключаемся к университетскому порталу. "
             "Пожалуйста, подождите..."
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
                "Portal ochildi, lekin jadval HTML tuzilishi "
                "kutilgan formatda emas. Telegram ID: %s",
                user_id
            )

            await state.clear()

            await status_message.edit_text(
                "⚠️ Portalga kirish amalga oshdi, lekin dars "
                "jadvalini o'qib bo'lmadi. Portal sahifasining "
                "tuzilishi o'zgargan bo'lishi mumkin. "
                "Iltimos, administratorga xabar bering."
                if lang == "uz"
                else "⚠️ Вход на портал выполнен, но не удалось "
                     "прочитать расписание. Возможно, структура "
                     "страницы изменилась. Обратитесь к администратору."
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
            schedule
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

        logger.info(
            "Portal hisobi tekshirildi, hisob ma'lumotlari "
            "va jadval saqlandi. Telegram ID: %s",
            user_id
        )

    except PortalAuthenticationError:
        # Login yoki parol portal tomonidan qabul qilinmadi
        logger.warning(
            "Portal login ma'lumotlarini qabul qilmadi. "
            "Telegram ID: %s",
            user_id
        )

        await status_message.edit_text(
            "❌ Login yoki parol noto‘g‘ri. "
            "Iltimos, parolni qayta yuboring."
            if lang == "uz"
            else "❌ Неверный логин или пароль. "
                 "Пожалуйста, отправьте пароль ещё раз."
        )

        # FSM holati saqlanadi, foydalanuvchi qayta urinishi mumkin

    except Exception:
        logger.exception(
            "Portal hisobini tekshirish yoki bazaga saqlashda "
            "xatolik. Telegram ID: %s",
            user_id
        )

        await status_message.edit_text(
            "⚠️ Universitet portaliga ulanish yoki ma'lumotlarni "
            "saqlash vaqtida xatolik yuz berdi. "
            "Iltimos, keyinroq qayta urinib ko‘ring."
            if lang == "uz"
            else "⚠️ Произошла ошибка при подключении к порталу "
                 "или сохранении данных. Попробуйте позже."
        )

# ==========================================
# 9. ASOSIY MENYU
# ==========================================


@dp.message(F.text)
async def menu_handler(message: Message):

    user_id = message.from_user.id

    # Administrator
    if user_id == OWNER_ID:
        lang = await database.get_user_language(user_id)

        if lang not in LANGUAGES:
            lang = "uz"

    else:
        user = await database.get_user(user_id)

        if not user:
            await message.answer("Iltimos, avval /start buyrug‘ini yuboring.")
            return

        if user["status"] != "approved":
            lang = await database.get_user_language(user_id)

            await show_access_status(
                message,
                user["status"],
                lang
            )
            return

        lang = await database.get_user_language(user_id)

        if lang not in LANGUAGES:
            lang = "uz"

    texts = LANGUAGES[lang]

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

    elif message.text == texts["help"]:
        await message.answer(texts["help_text"])

    elif message.text == texts["change_language"]:
        await message.answer(
            texts["welcome"].format(
                name=escape(message.from_user.full_name)
            ),
            reply_markup=language_keyboard()
        )


# ==========================================
# 10. BOTNI ISHGA TUSHIRISH
# ==========================================

async def main():

    logger.info("Bot ishga tushmoqda...")

    await database.connect_db()

    try:
        logger.info("Telegram bot polling boshlandi.")

        await dp.start_polling(bot)

    finally:
        await database.close_db()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
