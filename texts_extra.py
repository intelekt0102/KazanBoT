# Yangi imkoniyatlar uchun matnlar (uz / ru). main.py ularni LANGUAGES ga qo'shadi.

EXTRA_TEXTS = {
    "uz": {
        "next": "⏭ Keyingi dars",
        "settings": "⚙️ Sozlamalar",
        "loading": "⏳ Yuklanmoqda...",
        "connect_first": "🔐 Avval «🔐 Tizimga kirish/chiqish» tugmasi orqali universitet hisobingizga kiring.",
        "fetch_error": "❌ Jadvalni olishda xatolik yuz berdi.\n\nPortal hisobingizni tekshiring yoki keyinroq urinib ko‘ring.",
        "no_next_lesson": "📭 Bu hafta boshqa dars qolmadi.",
        "next_title": "⏭ <b>Keyingi dars</b>\n📅 {day} • {delta} qoldi",
        "settings_title": "⚙️ <b>Sozlamalar</b>",
        "settings_text": (
            "⚙️ <b>Sozlamalar</b>\n\n"
            "🔔 Eslatmalar: <b>{rem}</b>\n"
            "⏱ Dars boshlanishidan <b>{min} daqiqa</b> oldin eslataman\n"
            "🌅 Ertalabki jadval (07:00): <b>{dig}</b>"
        ),
        "set_reminders": "🔔 Eslatmalar",
        "set_digest": "🌅 Ertalabki jadval",
        "set_delete": "🗑 Ma’lumotlarimni o‘chirish",
        "min_short": "daq",
        "on": "yoqilgan",
        "off": "o‘chirilgan",
        "delete_confirm": (
            "🗑 Portal login-parolingiz va saqlangan jadvalingiz bazadan "
            "to‘liq o‘chiriladi, eslatmalar to‘xtaydi.\n\nDavom etamizmi?"
        ),
        "delete_yes": "✅ Ha, o‘chirish",
        "delete_no": "↩️ Bekor qilish",
        "deleted": "✅ Ma’lumotlaringiz o‘chirildi. Qayta kirish uchun «🔐 Tizimga kirish/chiqish» tugmasini bosing.",
        "remind_in": "⏰ <b>Dars {n} daqiqadan keyin boshlanadi!</b>",
        "remind_started": "🔔 <b>Dars boshlandi!</b>",
        "btn_meet": "🎥 Darsga kirish",
        "btn_portal": "🌐 Portal jadvali",
        "no_link_hint": "ℹ️ Dars havolasi portalda hali ko‘rinmayapti. Pastdagi tugma orqali portalga kiring.",
        "digest_title": "🌅 <b>Xayrli tong! Bugungi darslaringiz:</b>",
        "generic_error": "⚠️ Xatolik yuz berdi. Iltimos, birozdan keyin qayta urinib ko‘ring.",
        "greeting_unknown": "👋 Assalomu alaykum, {name}!\n\nBotga xush kelibsiz! Quyidagi tugmalardan birini tanlang:",
        "connected_named": "Hurmatli, <b>{name}</b>! Siz shaxsiy profilingizga ulangansiz.",
        "connected_noname": "Hurmatli foydalanuvchi! Siz shaxsiy profilingizga ulangansiz.",
        "btn_logout": "🚪 Tizimdan chiqish",
        "logout_confirm": (
            "🚪 Tizimdan chiqsangiz, saqlangan login-parol va jadval bazadan o‘chiriladi, "
            "eslatmalar to‘xtaydi.\n\nDavom etamizmi?"
        ),
        "logged_out": (
            "✅ Tizimdan chiqdingiz. Qayta kirish uchun "
            "«🔐 Tizimga kirish/chiqish» tugmasini bosing."
        ),
        "join_not_found": "Bu dars jadvalingizda topilmadi. /today orqali jadvalni yangilang.",
        "join_marking": "⏳ Davomat belgilanmoqda...",
        "join_ok": "✅ Davomat belgilandi. Darsga kirish uchun tugmani bosing:",
        "join_failed": (
            "⚠️ Davomatni avtomatik belgilab bo‘lmadi{err}.\n\n"
            "Davomat hisoblanishi uchun portal jadvalidagi «Darsga kirish» tugmasidan foydalaning. "
            "Meet havolasi ham quyida:"
        ),
        "btn_open_meet": "🎥 Meet'ni ochish",
        "auth_failed": (
            "⚠️ Universitet portali login yoki parolingizni qabul qilmadi, "
            "shuning uchun eslatmalar to‘xtadi.\n\n"
            "«🔐 Tizimga kirish/chiqish» tugmasi orqali tizimdan chiqib, qayta kiring."
        ),
        "help_text": (
            "ℹ️ <b>Bot nima qiladi?</b>\n"
            "Universitet portalidagi dars jadvalingizni o‘qiydi va dars boshlanishidan oldin "
            "havola bilan eslatma yuboradi.\n\n"
            "<b>Buyruqlar</b>\n"
            "/today — bugungi darslar\n"
            "/next — keyingi dars\n"
            "/week — haftalik jadval\n"
            "/settings — eslatma sozlamalari\n"
            "/connect — tizimga kirish/chiqish\n"
            "/disconnect — ma’lumotlarni o‘chirish\n\n"
            "Parolingiz shifrlangan holda saqlanadi va faqat jadvalni olish uchun ishlatiladi."
        ),
    },
    "ru": {
        "next": "⏭ Следующее занятие",
        "settings": "⚙️ Настройки",
        "loading": "⏳ Загрузка...",
        "connect_first": "🔐 Сначала войдите в аккаунт портала кнопкой «🔐 Вход/выход».",
        "fetch_error": "❌ Не удалось получить расписание.\n\nПроверьте данные аккаунта или попробуйте позже.",
        "no_next_lesson": "📭 На этой неделе занятий больше нет.",
        "next_title": "⏭ <b>Следующее занятие</b>\n📅 {day} • осталось {delta}",
        "settings_title": "⚙️ <b>Настройки</b>",
        "settings_text": (
            "⚙️ <b>Настройки</b>\n\n"
            "🔔 Напоминания: <b>{rem}</b>\n"
            "⏱ Напоминаю за <b>{min} мин</b> до начала занятия\n"
            "🌅 Утреннее расписание (07:00): <b>{dig}</b>"
        ),
        "set_reminders": "🔔 Напоминания",
        "set_digest": "🌅 Утреннее расписание",
        "set_delete": "🗑 Удалить мои данные",
        "min_short": "мин",
        "on": "включены",
        "off": "выключены",
        "delete_confirm": (
            "🗑 Логин и пароль от портала и сохранённое расписание будут полностью "
            "удалены из базы, напоминания прекратятся.\n\nПродолжить?"
        ),
        "delete_yes": "✅ Да, удалить",
        "delete_no": "↩️ Отмена",
        "deleted": "✅ Ваши данные удалены. Чтобы войти снова, нажмите «🔐 Вход/выход».",
        "remind_in": "⏰ <b>Занятие начнётся через {n} мин.!</b>",
        "remind_started": "🔔 <b>Занятие началось!</b>",
        "btn_meet": "🎥 Войти на занятие",
        "btn_portal": "🌐 Расписание на портале",
        "no_link_hint": "ℹ️ Ссылка на занятие пока не появилась на портале. Зайдите на портал кнопкой ниже.",
        "digest_title": "🌅 <b>Доброе утро! Ваши занятия на сегодня:</b>",
        "generic_error": "⚠️ Произошла ошибка. Пожалуйста, попробуйте ещё раз немного позже.",
        "greeting_unknown": "👋 Здравствуйте, {name}!\n\nДобро пожаловать в бот! Выберите одну из кнопок ниже:",
        "connected_named": "Уважаемый(ая), <b>{name}</b>! Вы подключены к личному профилю.",
        "connected_noname": "Уважаемый пользователь! Вы подключены к личному профилю.",
        "btn_logout": "🚪 Выйти из системы",
        "logout_confirm": (
            "🚪 Если вы выйдете, сохранённые логин, пароль и расписание будут удалены из базы, "
            "напоминания прекратятся.\n\nПродолжить?"
        ),
        "logged_out": (
            "✅ Вы вышли из системы. Чтобы войти снова, нажмите "
            "«🔐 Вход/выход»."
        ),
        "join_not_found": "Это занятие не найдено в вашем расписании. Обновите расписание через /today.",
        "join_marking": "⏳ Отмечаю посещение...",
        "join_ok": "✅ Посещение отмечено. Нажмите кнопку, чтобы войти на занятие:",
        "join_failed": (
            "⚠️ Не удалось автоматически отметить посещение{err}.\n\n"
            "Чтобы посещение засчиталось, войдите через кнопку «Войти на занятие» в расписании на портале. "
            "Ссылка на Meet ниже:"
        ),
        "btn_open_meet": "🎥 Открыть Meet",
        "auth_failed": (
            "⚠️ Портал не принял ваш логин или пароль, поэтому напоминания остановлены.\n\n"
            "Нажмите «🔐 Вход/выход», выйдите из системы и войдите заново."
        ),
        "help_text": (
            "ℹ️ <b>Что умеет бот?</b>\n"
            "Читает ваше расписание на университетском портале и присылает напоминание "
            "со ссылкой перед началом занятия.\n\n"
            "<b>Команды</b>\n"
            "/today — занятия на сегодня\n"
            "/next — следующее занятие\n"
            "/week — расписание на неделю\n"
            "/settings — настройки напоминаний\n"
            "/connect — вход/выход\n"
            "/disconnect — удалить мои данные\n\n"
            "Пароль хранится в зашифрованном виде и используется только для получения расписания."
        ),
    },
}
