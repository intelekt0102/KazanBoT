# Yangi imkoniyatlar uchun matnlar (uz / ru). main.py ularni LANGUAGES ga qo'shadi.

EXTRA_TEXTS = {
    "uz": {
        "tomorrow": "⏭ Ertangi dars",
        "settings": "⚙️ Sozlamalar",
        "loading": "⏳ Yuklanmoqda...",
        "connect_first": "🔐 Avval «🔐 Tizimga kirish/chiqish» tugmasi orqali universitet hisobingizga kiring.",
        "fetch_error": "❌ Jadvalni olishda xatolik yuz berdi.\n\nUniversitet saytidagi shaxsiy ma'lumotlaringizni tekshiring yoki keyinroq urinib ko‘ring.",
        "login_intro": "Darslar haqidagi ma’lumotlarni olish uchun uz.do-kazankiu.ru saytidagi shaxsiy profilingizga ulanishingiz zarur!",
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
        "btn_open_lesson": "🎥 Darsga kirish",
        "join2_ok": "🎥 <b>{title}</b>\n🕒 {time}\n\nDarsga kirish uchun tugmani bosing:",
        "join2_past": "Bu dars allaqachon tugagan.",
        "auth_failed": (
            "⚠️ Universitet sayti login yoki parolingizni qabul qilmadi, "
            "shuning uchun eslatmalar to‘xtadi.\n\n"
            "«🔐 Tizimga kirish/chiqish» tugmasi orqali tizimdan chiqib, qayta kiring."
        ),
        "choose_uni": "🔐 Qaysi universitet saytiga kirasiz?",
        "uni_on": "✅ ulangan",
        "uni_off": "❌ ulanmagan",
        "btn_login_uni": "🔐 {uni} — kirish",
        "btn_logout_uni": "🚪 {uni} — chiqish",
        "logout_confirm_uni": (
            "🚪 <b>{uni}</b> saytidan chiqsangiz, shu saytning login-paroli va jadvali "
            "bazadan o‘chiriladi.\n\nDavom etamizmi?"
        ),
        "logged_out_uni": "✅ <b>{uni}</b> saytidan chiqdingiz.",
        "login_intro_moodle": (
            "Darslar haqidagi ma’lumotlarni olish uchun do-kazankiu.ru saytidagi "
            "shaxsiy profilingizga ulanishingiz zarur!"
        ),
        "enter_username_moodle": "📧 Loginingizni kiriting:",
        "moodle_checking": "⏳ do-kazankiu.ru saytiga ulanmoqda, guruhingiz va kalendaringiz qidirilmoqda...",
        "moodle_connected": (
            "✅ <b>do-kazankiu.ru saytiga muvaffaqiyatli ulandingiz!</b>\n\n"
            "👥 Guruh: <b>{group}</b>\n"
            "📅 Shu haftada topilgan darslar: <b>{count}</b>\n\n"
            "Endi bu saytdagi darslaringiz ham jadvalda ko‘rinadi va eslatmalar keladi."
        ),
        "moodle_no_group": (
            "⚠️ Saytga kirildi, lekin profilingizda «Группа ...» bo‘limi topilmadi. "
            "Saytda guruhingiz ko‘rinishini tekshiring yoki administratorga xabar bering."
        ),
        "moodle_no_calendar": (
            "⚠️ Guruhingiz topildi, lekin «Расписание онлайн занятий» sahifasida Google kalendar "
            "topilmadi yoki u yopiq. Iltimos, administratorga xabar bering."
        ),
        "wrong_credentials": "❌ Login yoki parol noto‘g‘ri. Iltimos, parolni qayta yuboring.",
        "connect_error": (
            "⚠️ Universitet saytiga ulanish yoki ma'lumotlarni saqlash vaqtida xatolik yuz berdi. "
            "Iltimos, keyinroq qayta urinib ko‘ring."
        ),
        "auth_failed_uni1": (
            "⚠️ <b>uz.do-kazankiu.ru</b> sayti login yoki parolingizni qabul qilmadi, shu saytdagi "
            "darslar yangilanmayapti (do-kazankiu.ru darslari ishlashda davom etadi).\n\n"
            "«🔐 Tizimga kirish/chiqish» orqali uz.do-kazankiu.ru dan chiqib, qayta kiring."
        ),
        "help_text": (
            "ℹ️ <b>Bot nima qiladi?</b>\n"
            "Ikki universitet saytidagi dars jadvalingizni o‘qiydi va dars boshlanishidan oldin "
            "eslatma yuboradi:\n"
            "1️⃣ <b>uz.do-kazankiu.ru</b> — portal jadvali\n"
            "2️⃣ <b>do-kazankiu.ru</b> — guruhingizning Google kalendari\n"
            "Ikkala saytga ham ulansangiz, darslar bitta jadvalda ko‘rsatiladi.\n\n"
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
        "login_intro": "Чтобы получать информацию о занятиях, необходимо подключиться к вашему личному профилю на сайте uz.do-kazankiu.ru!",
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
        "btn_open_lesson": "🎥 Войти на занятие",
        "join2_ok": "🎥 <b>{title}</b>\n🕒 {time}\n\nНажмите кнопку, чтобы войти на занятие:",
        "join2_past": "Это занятие уже закончилось.",
        "auth_failed": (
            "⚠️ Портал не принял ваш логин или пароль, поэтому напоминания остановлены.\n\n"
            "Нажмите «🔐 Вход/выход», выйдите из системы и войдите заново."
        ),
        "choose_uni": "🔐 На какой сайт университета вы хотите войти?",
        "uni_on": "✅ подключён",
        "uni_off": "❌ не подключён",
        "btn_login_uni": "🔐 {uni} — вход",
        "btn_logout_uni": "🚪 {uni} — выход",
        "logout_confirm_uni": (
            "🚪 Если выйти с сайта <b>{uni}</b>, логин, пароль и расписание этого сайта "
            "будут удалены из базы.\n\nПродолжить?"
        ),
        "logged_out_uni": "✅ Вы вышли с сайта <b>{uni}</b>.",
        "login_intro_moodle": (
            "Чтобы получать информацию о занятиях, необходимо подключиться к вашему "
            "личному профилю на сайте do-kazankiu.ru!"
        ),
        "enter_username_moodle": "📧 Введите ваш логин:",
        "moodle_checking": "⏳ Подключение к do-kazankiu.ru, ищем вашу группу и календарь...",
        "moodle_connected": (
            "✅ <b>Вы успешно подключились к do-kazankiu.ru!</b>\n\n"
            "👥 Группа: <b>{group}</b>\n"
            "📅 Занятий на этой неделе: <b>{count}</b>\n\n"
            "Теперь занятия с этого сайта тоже будут в расписании и в напоминаниях."
        ),
        "moodle_no_group": (
            "⚠️ Вход выполнен, но в профиле не найден раздел «Группа ...». "
            "Проверьте, видна ли ваша группа на сайте, или обратитесь к администратору."
        ),
        "moodle_no_calendar": (
            "⚠️ Группа найдена, но на странице «Расписание онлайн занятий» нет Google-календаря "
            "или он закрыт. Пожалуйста, обратитесь к администратору."
        ),
        "wrong_credentials": "❌ Неверный логин или пароль. Пожалуйста, отправьте пароль ещё раз.",
        "connect_error": (
            "⚠️ Произошла ошибка при подключении к сайту университета или сохранении данных. "
            "Попробуйте позже."
        ),
        "auth_failed_uni1": (
            "⚠️ Сайт <b>uz.do-kazankiu.ru</b> не принял ваш логин или пароль, занятия с этого сайта "
            "не обновляются (занятия do-kazankiu.ru продолжают работать).\n\n"
            "Через «🔐 Вход/выход» выйдите с uz.do-kazankiu.ru и войдите снова."
        ),
        "help_text": (
            "ℹ️ <b>Что умеет бот?</b>\n"
            "Читает ваше расписание на сайтах двух университетов и присылает напоминание "
            "перед началом занятия:\n"
            "1️⃣ <b>uz.do-kazankiu.ru</b> — расписание портала\n"
            "2️⃣ <b>do-kazankiu.ru</b> — Google-календарь вашей группы\n"
            "Если подключить оба сайта, занятия показываются в одном расписании.\n\n"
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
