# Yangi imkoniyatlar uchun matnlar (uz / ru). main.py ularni LANGUAGES ga qo'shadi.

EXTRA_TEXTS = {
    "uz": {
        "tomorrow": "⏭ Ertangi dars",
        "settings": "⚙️ Sozlamalar",
        "loading": "⏳ Yuklanmoqda...",
        "connect_first": "🔐 Avval «🔐 Tizimga kirish/chiqish» tugmasi orqali universitet hisobingizga kiring.",
        "fetch_error": "❌ Jadvalni olishda xatolik yuz berdi.\n\nUniversitet saytidagi shaxsiy ma'lumotlaringizni tekshiring yoki keyinroq urinib ko‘ring.",
        "login_intro": "Ushbu botdan foydalanish uchun universitet saytidagi shaxsiy profilingizga ulanishingiz zarur!",
        "need_admin_approval": "Avval administrator tasdig‘idan o‘tishingiz kerak.",
        "bad_login": "Login noto‘g‘ri yoki juda uzun. Iltimos, qayta yuboring.",
        "cannot_delete_login": (
            "Xavfsizlik sababli xabaringizni avtomatik o‘chira olmadim. Iltimos, yuborgan "
            "login xabaringizni qo‘lda o‘chiring, keyin qayta urinib ko‘ring."
        ),
        "bad_password": "Parol noto‘g‘ri yoki juda uzun. Iltimos, qayta yuboring.",
        "cannot_delete_password": (
            "Xavfsizlik sababli parol xabaringizni avtomatik o‘chira olmadim. Iltimos, uni "
            "qo‘lda o‘chiring va jarayonni qayta boshlang."
        ),
        "today_title": "📅 <b>Bugungi darslar</b> ({date})",
        "tomorrow_title": "⏭ <b>Ertangi darslar</b> ({date})",
        "no_tomorrow_lessons": "📭 Ertaga dars yo‘q.",
        "join_via_site": "ℹ️ Davomatdan o‘tish va darsga kirish uchun saytga kiring.",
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
            "🗑 Saytdagi login-parolingiz va saqlangan jadvalingiz bazadan "
            "to‘liq o‘chiriladi, eslatmalar to‘xtaydi.\n\nDavom etamizmi?"
        ),
        "delete_yes": "✅ Ha, o‘chirish",
        "delete_no": "↩️ Bekor qilish",
        "deleted": "✅ Ma’lumotlaringiz o‘chirildi. Qayta kirish uchun «🔐 Tizimga kirish/chiqish» tugmasini bosing.",
        "remind_in": "⏰ <b>Dars {n} daqiqadan keyin boshlanadi!</b>",
        "remind_started": "🔔 <b>Dars boshlandi!</b>",
        "btn_meet": "🎥 Darsga kirish",
        "btn_portal": "🌐 Saytdagi jadval",
        "no_link_hint": "ℹ️ Dars havolasi saytda hali ko‘rinmayapti. Pastdagi tugma orqali saytga kiring.",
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
            "Davomatsiz darsga kirish mumkin emas. Davomatdan o‘tish va darsga kirish uchun "
            "brauzer orqali saytga kiring."
        ),
        "btn_open_meet": "🎥 Meet'ni ochish",
        "auth_failed": (
            "⚠️ Universitet sayti login yoki parolingizni qabul qilmadi, "
            "shuning uchun eslatmalar to‘xtadi.\n\n"
            "«🔐 Tizimga kirish/chiqish» tugmasi orqali tizimdan chiqib, qayta kiring."
        ),
        "help_text": (
            "ℹ️ <b>Bot nima qiladi?</b>\n"
            "Universitet saytidagi dars jadvalingizni o‘qiydi va dars boshlanishidan oldin "
            "havola bilan eslatma yuboradi.\n\n"
            "<b>Buyruqlar</b>\n"
            "/today — bugungi darslar\n"
            "/tomorrow — ertangi darslar\n"
            "/week — haftalik jadval\n"
            "/settings — eslatma sozlamalari\n"
            "/connect — tizimga kirish/chiqish\n"
            "/disconnect — ma’lumotlarni o‘chirish\n\n"
            "Parolingiz shifrlangan holda saqlanadi va faqat jadvalni olish uchun ishlatiladi."
        ),
    },
    "ru": {
        "tomorrow": "⏭ Занятия на завтра",
        "settings": "⚙️ Настройки",
        "loading": "⏳ Загрузка...",
        "connect_first": "🔐 Сначала войдите в личный профиль на сайте университета кнопкой «🔐 Вход/выход».",
        "fetch_error": "❌ Не удалось получить расписание.\n\nПроверьте данные аккаунта или попробуйте позже.",
        "login_intro": "Для использования этого бота необходимо подключиться к личному профилю на сайте университета!",
        "need_admin_approval": "Сначала необходимо дождаться одобрения администратора.",
        "bad_login": "Логин неверный или слишком длинный. Пожалуйста, отправьте ещё раз.",
        "cannot_delete_login": (
            "Из соображений безопасности я не смог автоматически удалить ваше сообщение. "
            "Пожалуйста, удалите сообщение с логином вручную и попробуйте снова."
        ),
        "bad_password": "Пароль неверный или слишком длинный. Пожалуйста, отправьте ещё раз.",
        "cannot_delete_password": (
            "Из соображений безопасности я не смог автоматически удалить сообщение с паролем. "
            "Пожалуйста, удалите его вручную и начните процесс заново."
        ),
        "today_title": "📅 <b>Занятия на сегодня</b> ({date})",
        "tomorrow_title": "⏭ <b>Занятия на завтра</b> ({date})",
        "no_tomorrow_lessons": "📭 Завтра занятий нет.",
        "join_via_site": "ℹ️ Чтобы отметить посещение и войти на занятие, зайдите на сайт.",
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
            "🗑 Логин и пароль от сайта и сохранённое расписание будут полностью "
            "удалены из базы, напоминания прекратятся.\n\nПродолжить?"
        ),
        "delete_yes": "✅ Да, удалить",
        "delete_no": "↩️ Отмена",
        "deleted": "✅ Ваши данные удалены. Чтобы войти снова, нажмите «🔐 Вход/выход».",
        "remind_in": "⏰ <b>Занятие начнётся через {n} мин.!</b>",
        "remind_started": "🔔 <b>Занятие началось!</b>",
        "btn_meet": "🎥 Войти на занятие",
        "btn_portal": "🌐 Расписание на сайте",
        "no_link_hint": "ℹ️ Ссылка на занятие пока не появилась на сайте. Зайдите на сайт кнопкой ниже.",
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
            "Вход на занятие без отметки посещения запрещён. Чтобы отметить посещение "
            "и войти на занятие, зайдите на сайт через браузер."
        ),
        "btn_open_meet": "🎥 Открыть Meet",
        "auth_failed": (
            "⚠️ Портал не принял ваш логин или пароль, поэтому напоминания остановлены.\n\n"
            "Нажмите «🔐 Вход/выход», выйдите из системы и войдите заново."
        ),
        "help_text": (
            "ℹ️ <b>Что умеет бот?</b>\n"
            "Читает ваше расписание на сайте университета и присылает напоминание "
            "со ссылкой перед началом занятия.\n\n"
            "<b>Команды</b>\n"
            "/today — занятия на сегодня\n"
            "/tomorrow — занятия на завтра\n"
            "/week — расписание на неделю\n"
            "/settings — настройки напоминаний\n"
            "/connect — вход/выход\n"
            "/disconnect — удалить мои данные\n\n"
            "Пароль хранится в зашифрованном виде и используется только для получения расписания."
        ),
    },
}
