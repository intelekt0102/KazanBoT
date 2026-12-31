from html import escape

# Yangi imkoniyatlar uchun matnlar (uz / ru). main.py ularni LANGUAGES ga qo'shadi.

EXTRA_TEXTS = {
    "uz": {
        "tomorrow": "⏭ Ertangi dars",
        "settings": "⚙️ Sozlamalar",
        "loading": "⏳ Yuklanmoqda...",
        "connect_first": "Avval «🔐 Tizimga kirish/chiqish» tugmasi orqali universitet hisobingizga kiring.",
        "fetch_error": "❌ Jadvalni olishda xatolik yuz berdi.\n\nUniversitet saytidagi shaxsiy ma'lumotlaringizni tekshiring yoki keyinroq urinib ko‘ring.",
        "login_intro": "Botdan foydalanish uchun uz.do-kazankiu.ru saytidagi shaxsiy profilingizga ulanishingiz zarur!",
        "not_email": "Bu emailga o‘xshamaydi. uz.do-kazankiu.ru saytidagi emailingizni kiriting.",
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
        "week_title": "📚 <b>Haftalik jadval</b> · Toshkent vaqti",
        "today_title": "📅 <b>Bugungi darslar</b>\n{date} · Toshkent vaqti",
        "tomorrow_title": "📅 <b>Ertangi darslar</b>\n{date} · Toshkent vaqti",
        "no_tomorrow_lessons": "📭 Ertaga dars yo‘q.",
        "day_off_today": "🌿 Bugun yakshanba. Darslar yo‘q — dam olish kuni.",
        "day_off_tomorrow": "🌿 Ertaga yakshanba. Darslar yo‘q — dam olish kuni.",
        "tomorrow_stale": (
            "⚠️ <b>{sites}</b> hozir javob bermadi. Shu sayt uchun oxirgi saqlangan jadval ko‘rsatildi — "
            "keyingi o‘zgarishlar unda bo‘lmasligi mumkin."
        ),
        "tomorrow_missing": (
            "⚠️ <b>{sites}</b> hozir javob bermadi — shu saytdagi ertangi darslar ko‘rsatilmadi. "
            "Birozdan keyin qayta urinib ko‘ring."
        ),
        "settings_title": "⚙️ <b>Sozlamalar</b>",
        "settings_text": (
            "⚙️ <b>Sozlamalar</b>\n\n"
            "🔔 Dars oldidan eslatish: <b>{rem}</b>\n"
            "⏱ Dars boshlanishidan <b>{min} daqiqa</b> oldin eslataman\n"
            "🌅 Ertalabki jadval (07:00): <b>{dig}</b>\n"
            "🟢 Dars boshlanganda xabar: <b>{start}</b>"
        ),
        "set_reminders": "🔔 Dars oldidan eslatish",
        "set_digest": "🌅 Ertalabki jadval",
        "set_start": "🟢 Dars boshlanganda",
        "started_title": "🔔 <b>Dars vaqti boshlandi</b>",
        "started_site_open": "🟢 <i>Saytda dars allaqachon ochilgan.</i>",
        "started_site_open_some": "🟢 <i>Saytda allaqachon ochilgan: {titles}</i>",
        "started_estimated": "<i>≈ Sayt javob bermadi — dars jadvaldagi vaqt bo‘yicha boshlangan deb hisoblandi.</i>",
        "started_early": "<i>Sayt darsni jadvaldagi vaqtdan oldin ochdi.</i>",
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
        "remind_in": "⏰ <b>Darsga {n} daqiqa qoldi</b>",
        "remind_started": "🔔 <b>Dars vaqti boshlandi</b>",
        "remind_site_open": "🟢 <i>Saytda dars ochilgan.</i>",
        "btn_portal": "🌐 Saytdagi jadval",
        "digest_title": "🌅 <b>Bugungi darslaringiz</b> · Toshkent vaqti",
        "change_today": "🔄 <b>Bugungi jadval o‘zgardi</b>",
        "change_tomorrow": "🔄 <b>Ertangi jadval o‘zgardi</b>",
        "change_later": "🔄 <b>Jadval o‘zgardi</b>",
        "change_removed": "❌ <b>Quyidagi dars(lar) olib tashlandi:</b>",
        "change_added": "🆕 <b>Quyidagi dars(lar) qo‘shildi:</b>",
        "change_moved": "🕒 <b>Quyidagi dars(lar) vaqti o‘zgardi:</b>",
        "change_changed": "✏️ <b>Shu vaqtdagi dars o‘zgardi:</b>",
        "change_holiday": "⭐ Saytda bu kun «{name}» deb belgilandi.",
        "change_holiday_default": "Dam olish kuni",
        "change_footer": "<i>Saytdagi jadval o‘zgargani uchun xabar berildi. Aniqlik uchun saytni ham ko‘rib qo‘ying.</i>",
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
        "auth_failed": (
            "⚠️ Universitet sayti login yoki parolingizni qabul qilmadi, "
            "shuning uchun jadvalingiz yangilanmayapti. Eslatmalar oxirgi saqlangan jadval "
            "bo‘yicha keladi — u eskirgan bo‘lishi mumkin.\n\n"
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
        "moodle_checking": "⏳ Rus platformasidagi (do-kazankiu.ru) shaxsiy profilingizga ulanmoqda. Iltimos, kuting...",
        "moodle_connected": (
            "✅ <b>Tabriklaymiz! Siz shaxsiy profilingizga muvaffaqiyatli ulandingiz!</b>\n\n"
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
        "wrong_credentials": "❌ Login yoki parol noto‘g‘ri. Iltimos, qaytadan urinib ko‘ring.",
        "connect_error": (
            "⚠️ Universitet saytiga ulanish yoki ma'lumotlarni saqlash vaqtida xatolik yuz berdi. "
            "Iltimos, keyinroq qayta urinib ko‘ring."
        ),
        "auth_failed_uni1": (
            "⚠️ <b>uz.do-kazankiu.ru</b> sayti login yoki parolingizni qabul qilmadi, shu saytdagi "
            "darslar yangilanmayapti (do-kazankiu.ru darslari ishlashda davom etadi).\n\n"
            "«🔐 Tizimga kirish/chiqish» orqali uz.do-kazankiu.ru dan chiqib, qayta kiring."
        ),
        "join_removed": "Bu tugma endi ishlamaydi: bot dars havolasini bermaydi. Darsga universitet saytidagi jadval orqali kiring.",
        "now": "🟢 Hozirgi darslar",
        "now_checking": "⏳ Universitetlar saytlari tekshirilmoqda...",
        "now_title": "🕒 <b>Hozirgi darslar</b> · {time}",
        "now_title_soon": "⏳ <b>Tez orada boshlanadigan darslar</b> ({time})",
        "now_none": "Hozir davom etayotgan dars yo‘q.",
        "now_next": "⏭ Dars {left}dan keyin boshlanadi: <b>{time}</b> — {title}",
        "now_stale": (
            "⚠️ <b>{sites}</b> hozir javob bermadi. Shu sayt uchun oxirgi saqlangan jadval ishlatildi, "
            "holat dars vaqti bo‘yicha taxminiy."
        ),
        "now_error": "❌ Darslarni tekshirib bo‘lmadi. Iltimos, birozdan keyin qayta urinib ko‘ring.",
        "support": "💬 Admin bilan aloqa",
        "support_end": "❌ Suhbatni yakunlash",
        "support_open": (
            "💬 <b>Admin bilan suhbat</b>\n\n"
            "Savolingizni yozing yoki rasm yuboring — xabaringiz adminga yetkaziladi, "
            "javob shu yerga keladi.\n\n"
            "<i>Faqat matn va rasm qabul qilinadi.</i>\n"
            "Suhbatdan chiqish uchun «❌ Suhbatni yakunlash» tugmasini bosing."
        ),
        "support_closed": "✅ Suhbat yakunlandi. Kerak bo‘lsa, «💬 Admin bilan aloqa» tugmasini qayta bosing.",
        "support_sent": "✅ Adminga yuborildi.",
        "support_only_text_photo": "⚠️ Faqat matn yoki rasm yuborish mumkin. Musiqa, video, ovozli xabar va boshqa fayllar qabul qilinmaydi.",
        "support_failed": "❌ Xabarni yuborib bo‘lmadi. Birozdan keyin qayta urinib ko‘ring.",
        "support_from_admin": "👨‍💼 <b>Admin javobi:</b>",
        "support_reply_btn": "↩️ Javob yozish",
        # Yangi foydalanuvchi /start bosganda (til tanlashdan oldin)
        "intro": (
            "👋 Assalomu alaykum, Qozon Islom universitetining dars jadvallari bo‘yicha ma’lumot beruvchi botga xush kelibsiz."
        ),
        "terms_renew_link": "foydalanish shartlarini",
        "first_uni1": "🇺🇿 O‘zbek platformasiga kirish",
        "first_uni2": "🇷🇺 Rus platformasiga kirish",
        "offer_uni2": (
            "🇷🇺 <b>Rus platformasida (do-kazankiu.ru) ham darslaringiz bormi?</b>\n\n"
            "Ulansangiz, ikkala platformadagi darslar bitta jadvalda ko‘rinadi va ular haqida ham eslatma keladi."
        ),
        "offer_uni2_btn": "🔐 Rus platformasiga ulanish",
        "offer_uni1": (
            "🇺🇿 <b>O‘zbek platformasida (uz.do-kazankiu.ru) ham darslaringiz bormi?</b>\n\n"
            "Ulansangiz, ikkala platformadagi darslar bitta jadvalda ko‘rinadi va ular haqida ham eslatma keladi."
        ),
        "offer_uni1_btn": "🔐 O‘zbek platformasiga ulanish",
        "offer_skip": "Kerak emas",
        "offer_later": "Yaxshi. Keyinroq kerak bo‘lsa, «🔐 Tizimga kirish/chiqish» tugmasi orqali ulanasiz.",
        "login_limit": "⚠️ Login yoki parol bir necha marta noto‘g‘ri kiritildi. Yarim soatdan keyin /start ni bosib, qayta urinib ko‘ring.",
        "app_term": "⭐ Shu universitet logini bilan olingan obuna bu yerda ham ishlaydi: <b>{date}</b> gacha.\n\nObuna bitta, alohida to‘lash shart emas.",
        "app_term_life": "⭐ Shu universitet logini bilan olingan obuna bu yerda ham ishlaydi. Muddati: <b>umrbod</b>.",
        "trial_used": "✅ Universitet saytiga ulandingiz, lekin shu login bilan bepul hafta avval ishlatilgan.",
        "trial_started": (
            "🎁 <b>1 haftalik bepul foydalanish boshlandi!</b>\n"
            "🗓 {date} gacha\n\n"
            "Bepul muddat tugagach, pullik obuna sotib olishingiz mumkin."
        ),
        "pending": "⏳ So‘rovingiz adminga yuborildi. Admin tasdiqlagach, bot yana ishlaydi.",
        "pay_card": "💳 Karta: <code>{card}</code>",
        "terms_prompt": (
            "📄 <b>Foydalanish shartlari</b>\n\n"
            "Botdan foydalanishdan oldin {link} bilan tanishing.\n\n"
            "<i>Kazan Schedule boti Qozon Islom universitetiga tegishli emas va uning nomidan ish yuritmaydi.</i>\n\n"
            "Shartlarga rozi bo‘lsangiz, pastdagi <b>«Ha, roziman»</b> tugmasini bosing. "
            "Shu bilan siz shartlarni qabul qilasiz va universitet ma’lumotlaringiz (login va parolingiz) "
            "faqat xizmat ko‘rsatish uchun ishlatilishiga rozilik bildirasiz."
        ),
        "terms_btn": "Ha, roziman",
        "terms_accepted": "✅ Rahmat! Shartlar qabul qilindi.",
        # {link} o'rnida — shu so'zlar bosiladigan havola bo'lib chiqadi
        "terms_link_text": "foydalanish shartlari (ommaviy oferta)",
        "terms_no_link": "foydalanish shartlari (/oferta, havola tez orada e’lon qilinadi)",
        "oferta": "📄 <b>{link}</b> — o‘qish uchun ustiga bosing.",
        "oferta_link_text": "Foydalanish shartlari (ommaviy oferta)",
        "oferta_missing": "📄 Foydalanish shartlari hali e’lon qilinmagan. Savollar bo‘yicha administratorga murojaat qiling.",
        "support_admin_help": (
            "💬 <b>Foydalanuvchilar bilan suhbat</b>\n\n"
            "Foydalanuvchilar yozgan xabar va rasmlar shu yerga keladi.\n"
            "Javob berish uchun: xabarga Telegram'da «Reply» qiling yoki xabar ostidagi "
            "«↩️ Javob berish» tugmasini bosing. Matn va rasm yuborish mumkin."
        ),
        "support_admin_reply_btn": "↩️ Javob berish",
        "support_admin_prompt": "✍️ <b>{name}</b> uchun javob yozing (matn yoki rasm).\nBekor qilish: /cancel",
        "support_admin_sent": "✅ Javob yuborildi.",
        "support_admin_blocked": "❌ Yetkazilmadi: foydalanuvchi botni to‘xtatgan yoki bloklagan.",
        "access_line": "🗓 Foydalanish muddati: <b>{value}</b>",
        "access_granted": "✅ So‘rovingiz tasdiqlandi! Endi botdan foydalanishingiz mumkin.\n\n🗓 Foydalanish muddati: <b>{value}</b>",
        "access_extended": "🔄 Foydalanish muddatingiz yangilandi.\n\n🗓 Foydalanish muddati: <b>{value}</b>",
        "payment_help": "To‘lov ma’lumotlarini «💬 Admin bilan aloqa» orqali so‘rang. /support",
        "access_warning_payment": (
            "Uzaytirish uchun to‘lovni <code>{card}</code> kartaga o‘tkazib, chekni "
            "«💬 Admin bilan aloqa» orqali yuboring.\n\n"
        ),
        "expired_payment": (
            "<b>Qanday uzaytiriladi:</b>\n"
            "1️⃣ Narxni <code>{card}</code> kartaga o‘tkazing\n"
            "2️⃣ Chekni «💬 Admin bilan aloqa» orqali yuboring\n"
            "3️⃣ Admin muddatingizni uzaytiradi va bot yana ishlay boshlaydi\n\n"
        ),
        "access_warning": (
            "⏳ Botdan foydalanish muddatingiz <b>{date}</b> da tugaydi.\n\n"
            "💳 <b>Obuna narxlari:</b>\n"
            "• 1 oy — 15 000 so‘m\n"
            "• 3 oy — 39 000 so‘m <i>(tejamli)</i>\n"
            "• 6 oy — 69 000 so‘m\n"
            "• 1 yil — 119 000 so‘m <i>(eng foydali)</i>\n\n"
            "{payment}"
            "📄 <i>Obunani uzaytirishdan oldin {terms} (ommaviy ofertani) o‘qib chiqish tavsiya etiladi. Obuna uzaytirilganda ommaviy ofertaga rozilik berilgan bo‘ladi!</i>"
        ),
        "expired": (
            "🙏 Botdan foydalanganingiz uchun rahmat!\n\n"
            "Foydalanish muddatingiz tugadi. Shu vaqt ichida bot sizga dars jadvalini ko‘rsatib, "
            "darslar oldidan eslatib turdi. Bundan keyin ham foydalanmoqchi bo‘lsangiz, "
            "obunani uzaytirishingiz mumkin:\n\n"
            "💳 <b>Obuna narxlari:</b>\n"
            "• 1 oy — 15 000 so‘m\n"
            "• 3 oy — 39 000 so‘m <i>(tejamli)</i>\n"
            "• 6 oy — 69 000 so‘m\n"
            "• 1 yil — 119 000 so‘m <i>(eng foydali)</i>\n\n"
            "{payment}"
            "📄 <i>Obunani uzaytirishdan oldin {terms} (ommaviy ofertani) o‘qib chiqish tavsiya etiladi. Obuna uzaytirilganda ommaviy ofertaga rozilik berilgan bo‘ladi!</i>\n\n"
            "Savollaringiz bo‘lsa, bemalol yozing 😊"
        ),
        "renew_btn": "📨 Uzaytirishni so‘rash",
        "returned_user": (
            "👋 Qaytganingizdan xursandmiz!\n\n"
            "Xavfsizlik uchun login-parolingiz va jadvalingiz botdan o‘chirilgan edi.\n"
            "{access}\n\n"
            "⏳ Admin tasdiqlagach, universitet saytiga qayta kirasiz."
        ),
        "video_caption": "🎬 Botdan foydalanish bo‘yicha qo‘llanma.\nSavollaringiz bo‘lsa — /support",
        "video_missing": "🎬 Video qo‘llanma hali yuklanmagan. Savollaringiz bo‘lsa — /support",
        "returned_keep": "🗓 To‘langan muddatingiz saqlangan: <b>{value}</b>",
        "returned_expired": "⌛ Foydalanish muddatingiz tugagan — admin tasdiqlagach, uzaytirishni so‘rashingiz mumkin.",
        "returned_ok": (
            "✅ Admin tasdiqladi — botdan yana foydalanishingiz mumkin.\n\n"
            "🗓 Foydalanish muddati: <b>{value}</b>\n\n"
            "Jadvalni ko‘rish uchun «🔐 Tizimga kirish/chiqish» tugmasi orqali universitet saytiga qayta kiring."
        ),
        "renew_sent": "✅ So‘rovingiz adminga yuborildi. Javobni kuting.",
        "renew_wait": "⏳ So‘rovingiz allaqachon yuborilgan. Admin javobini kuting.",
        "help_text": (
            "ℹ️ <b>Bot nima qiladi?</b>\n"
            "Ikki sayt — rus platformasi (do-kazankiu.ru) va o'zbek platformasi (uz.do-kazankiu.ru) dagi doimiy yangilanib turuvchi dars jadvallari bitta bot orqali olinadi. "
            "Darslar haqida eslatmalar yuboradi:\n"
            "1️⃣ <b>uz.do-kazankiu.ru</b> — asosiy dars platforma\n"
            "2️⃣ <b>do-kazankiu.ru</b> — rus platforma\n\n"

            "ℹ️ <b>Botdan foydalanishdan oldin VIDEO qo‘llanmani ko‘ring! </b> /video ni bosing!\n\n"
            "<b>Buyruqlar</b>\n"
            "/now — hozir davom etayotgan darslar\n"
            "/today — bugungi darslar\n"
            "/tomorrow — ertangi darslar\n"
            "/week — haftalik jadval\n"
            "/monitor — amaliy darslar va davomat\n"
            "/settings — eslatma sozlamalari\n"
            "/connect — tizimga kirish/chiqish\n"
            "/support — admin bilan aloqa (matn va rasm)\n"
            "/disconnect — ma’lumotlarni o‘chirish\n"
            "/oferta — foydalanish shartlari (ommaviy oferta)\n\n"
            "Parolingiz shifrlangan holda saqlanadi va jadvalni olish uchun ishlatiladi. Siz so‘rasangiz, bot amaliy darslar jurnalini ham tekshiradi.\n\n"
            "<i>Ushbu bot Qozon universiteti talabalari tomonidan ishlab chiqilgan.</i>"
        ),
    },
    "ru": {
        "tomorrow": "⏭ Занятия на завтра",
        "settings": "⚙️ Настройки",
        "loading": "⏳ Загрузка...",
        "connect_first": "🔐 Сначала войдите в личный профиль на сайте университета кнопкой «🔐 Вход/выход».",
        "fetch_error": "❌ Не удалось получить расписание.\n\nПроверьте данные аккаунта или попробуйте позже.",
        "login_intro": "Чтобы пользоваться ботом, необходимо подключиться к вашему личному профилю на сайте uz.do-kazankiu.ru!",
        "not_email": "Это не похоже на email. Введите email, как на сайте uz.do-kazankiu.ru.",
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
        "week_title": "📚 <b>Расписание на неделю</b> · Время Ташкента",
        "today_title": "📅 <b>Занятия на сегодня</b>\n{date} · Время Ташкента",
        "tomorrow_title": "📅 <b>Занятия на завтра</b>\n{date} · Время Ташкента",
        "no_tomorrow_lessons": "📭 Завтра занятий нет.",
        "day_off_today": "🌿 Сегодня воскресенье. Занятий нет — выходной день.",
        "day_off_tomorrow": "🌿 Завтра воскресенье. Занятий нет — выходной день.",
        "tomorrow_stale": (
            "⚠️ <b>{sites}</b> сейчас не ответил. Для этого сайта показано последнее сохранённое расписание — "
            "последних изменений в нём может не быть."
        ),
        "tomorrow_missing": (
            "⚠️ <b>{sites}</b> сейчас не ответил — занятия с этого сайта на завтра не показаны. "
            "Попробуйте чуть позже."
        ),
        "settings_title": "⚙️ <b>Настройки</b>",
        "settings_text": (
            "⚙️ <b>Настройки</b>\n\n"
            "🔔 Напоминания: <b>{rem}</b>\n"
            "⏱ Напоминаю за <b>{min} мин</b> до начала занятия\n"
            "🌅 Утреннее расписание (07:00): <b>{dig}</b>\n"
            "🟢 Сообщение о начале занятия: <b>{start}</b>"
        ),
        "set_reminders": "🔔 Напоминания",
        "set_digest": "🌅 Утреннее расписание",
        "set_start": "🟢 При начале занятия",
        "started_title": "🔔 <b>Начало занятия по расписанию</b>",
        "started_site_open": "🔓 <i>Занятие на сайте уже открыто.</i>",
        "started_site_open_some": "🔓 <i>На сайте уже открыты: {titles}</i>",
        "started_estimated": "<i>≈ Сайт не ответил — начало определено по времени в расписании.</i>",
        "started_early": "<i>Сайт открыл занятие раньше времени по расписанию.</i>",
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
        "remind_started": "🔔 <b>Начало занятия по расписанию</b>",
        "remind_site_open": "🔓 <i>Занятие на сайте открыто.</i>",
        "btn_portal": "🌐 Расписание на сайте",
        "digest_title": "🌅 <b>Занятия на сегодня</b> · Время Ташкента",
        "change_today": "🔄 <b>Расписание на сегодня изменилось</b>",
        "change_tomorrow": "🔄 <b>Расписание на завтра изменилось</b>",
        "change_later": "🔄 <b>Расписание изменилось</b>",
        "change_removed": "❌ <b>Убрано:</b>",
        "change_added": "🆕 <b>Добавлено:</b>",
        "change_moved": "🕒 <b>Изменилось время:</b>",
        "change_changed": "✏️ <b>Изменилось занятие в это время:</b>",
        "change_holiday": "⭐ На сайте этот день отмечен как «{name}».",
        "change_holiday_default": "Выходной день",
        "change_footer": "<i>Сообщаем, потому что расписание на сайте изменилось. Для точности проверьте и сайт.</i>",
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
        "auth_failed": (
            "⚠️ Портал не принял ваш логин или пароль, поэтому расписание не обновляется. "
            "Напоминания приходят по последнему сохранённому расписанию — оно может быть устаревшим.\n\n"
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
        "wrong_credentials": "❌ Неверный логин или пароль. Пожалуйста, попробуйте ещё раз.",
        "connect_error": (
            "⚠️ Произошла ошибка при подключении к сайту университета или сохранении данных. "
            "Попробуйте позже."
        ),
        "auth_failed_uni1": (
            "⚠️ Сайт <b>uz.do-kazankiu.ru</b> не принял ваш логин или пароль, занятия с этого сайта "
            "не обновляются (занятия do-kazankiu.ru продолжают работать).\n\n"
            "Через «🔐 Вход/выход» выйдите с uz.do-kazankiu.ru и войдите снова."
        ),
        "join_removed": "Эта кнопка больше не работает: бот не выдаёт ссылки на занятия. Заходите на занятие через расписание на сайте университета.",
        "now": "🟢 Текущие занятия",
        "now_checking": "⏳ Идёт проверка сайтов университетов...",
        "now_title": "🕒 <b>Текущие занятия</b> · {time}",
        "now_title_soon": "⏳ <b>Скоро начнутся</b> ({time})",
        "now_none": "Сейчас занятий нет.",
        "now_next": "⏭ Занятие начнётся через {left}: <b>{time}</b> — {title}",
        "now_stale": (
            "⚠️ <b>{sites}</b> сейчас не ответил. Для этого сайта использовано последнее сохранённое расписание, "
            "статус приблизительный (по времени занятия)."
        ),
        "now_error": "❌ Не удалось проверить занятия. Пожалуйста, попробуйте чуть позже.",
        "support": "💬 Связь с админом",
        "support_end": "❌ Завершить чат",
        "support_open": (
            "💬 <b>Чат с администратором</b>\n\n"
            "Напишите вопрос или отправьте фото — сообщение получит администратор, "
            "ответ придёт сюда.\n\n"
            "<i>Принимаются только текст и фото.</i>\n"
            "Чтобы выйти из чата, нажмите «❌ Завершить чат»."
        ),
        "support_closed": "✅ Чат завершён. Если понадобится, снова нажмите «💬 Связь с админом».",
        "support_sent": "✅ Отправлено администратору.",
        "support_only_text_photo": "⚠️ Можно отправить только текст или фото. Музыка, видео, голосовые и другие файлы не принимаются.",
        "support_failed": "❌ Не удалось отправить сообщение. Попробуйте чуть позже.",
        "support_from_admin": "👨‍💼 <b>Ответ администратора:</b>",
        "support_reply_btn": "↩️ Ответить",
        "intro": (
            "👋 Ассаляму алейкум! Добро пожаловать в бот с информацией о расписании занятий Казанского исламского университета."
        ),
        "terms_renew_link": "условия использования (публичную оферту)",
        "first_uni1": "🇺🇿 Войти на узбекскую платформу",
        "first_uni2": "🇷🇺 Войти на русскую платформу",
        "offer_uni2": (
            "🇷🇺 <b>У вас есть занятия и на русской платформе (do-kazankiu.ru)?</b>\n\n"
            "Если подключиться, занятия с обеих платформ будут в одном расписании, и по ним тоже будут напоминания."
        ),
        "offer_uni2_btn": "🔐 Подключить русскую платформу",
        "offer_uni1": (
            "🇺🇿 <b>У вас есть занятия и на узбекской платформе (uz.do-kazankiu.ru)?</b>\n\n"
            "Если подключиться, занятия с обеих платформ будут в одном расписании, и по ним тоже будут напоминания."
        ),
        "offer_uni1_btn": "🔐 Подключить узбекскую платформу",
        "offer_skip": "Не нужно",
        "offer_later": "Хорошо. Если понадобится, подключитесь позже кнопкой «🔐 Вход/выход».",
        "login_limit": "⚠️ Логин или пароль несколько раз введены неверно. Попробуйте снова через полчаса: нажмите /start.",
        "app_term": "⭐ Подписка, оформленная на этот логин университета, работает и здесь: до <b>{date}</b>.\n\nПодписка одна: оплачивать отдельно не нужно.",
        "app_term_life": "⭐ Подписка, оформленная на этот логин университета, работает и здесь. Срок: <b>бессрочно</b>.",
        "trial_used": "✅ Вы подключились к сайту университета, но бесплатная неделя с этим логином уже использована.",
        "trial_started": (
            "🎁 <b>Началась бесплатная неделя!</b>\n"
            "🗓 До {date}\n\n"
            "💳 Далее подписка: 1 месяц — 15 000 сум."
        ),
        "pending": "⏳ Ваша заявка отправлена администратору. После подтверждения бот снова заработает.",
        "pay_card": "💳 Карта: <code>{card}</code>",
        "terms_prompt": (
            "📄 <b>Условия использования</b>\n\n"
            "Перед началом ознакомьтесь с {link}.\n\n"
            "<i>Бот Kazan Schedule не принадлежит Казанскому исламскому университету и не действует от его имени.</i>\n\n"
            "Если вы согласны с условиями, нажмите кнопку <b>«Да, согласен»</b> внизу. "
            "Тем самым вы принимаете условия и соглашаетесь, что ваши университетские данные "
            "(логин и пароль) используются только для оказания услуги."
        ),
        "terms_btn": "Да, согласен",
        "terms_accepted": "✅ Спасибо! Условия приняты.",
        "terms_link_text": "условиями использования (публичной офертой)",
        "terms_no_link": "условиями использования (/oferta, ссылка скоро будет опубликована)",
        "oferta": "📄 <b>{link}</b> — нажмите, чтобы прочитать.",
        "oferta_link_text": "Условия использования (публичная оферта)",
        "oferta_missing": "📄 Условия использования ещё не опубликованы. По вопросам обратитесь к администратору.",
        "support_admin_help": (
            "💬 <b>Чат с пользователями</b>\n\n"
            "Сюда приходят сообщения и фото пользователей.\n"
            "Чтобы ответить: сделайте «Ответить» (Reply) на сообщение в Telegram или нажмите "
            "кнопку «↩️ Ответить пользователю» под ним. Можно отправлять текст и фото."
        ),
        "support_admin_reply_btn": "↩️ Ответить пользователю",
        "support_admin_prompt": "✍️ Напишите ответ для <b>{name}</b> (текст или фото).\nОтмена: /cancel",
        "support_admin_sent": "✅ Ответ отправлен.",
        "support_admin_blocked": "❌ Не доставлено: пользователь остановил или заблокировал бота.",
        "access_line": "🗓 Срок доступа: <b>{value}</b>",
        "access_granted": "✅ Ваша заявка одобрена! Теперь вы можете пользоваться ботом.\n\n🗓 Срок доступа: <b>{value}</b>",
        "access_extended": "🔄 Срок вашего доступа обновлён.\n\n🗓 Срок доступа: <b>{value}</b>",
        "payment_help": "Запросите реквизиты через «💬 Связь с админом». /support",
        "access_warning_payment": (
            "Чтобы продлить, переведите оплату на карту <code>{card}</code> и отправьте чек через "
            "«💬 Связь с админом».\n\n"
        ),
        "expired_payment": (
            "<b>Как продлить:</b>\n"
            "1️⃣ Переведите оплату на карту <code>{card}</code>\n"
            "2️⃣ Отправьте чек через «💬 Связь с админом»\n"
            "3️⃣ Администратор продлит доступ, и бот снова заработает\n\n"
        ),
        "access_warning": (
            "⏳ Срок вашего доступа к боту закончится <b>{date}</b>.\n\n"
            "💳 <b>Стоимость подписки:</b>\n"
            "• 1 месяц — 15 000 сум\n"
            "• 3 месяца — 39 000 сум <i>(выгодно)</i>\n"
            "• 6 месяцев — 69 000 сум\n"
            "• 1 год — 119 000 сум <i>(выгоднее всего)</i>\n\n"
            "{payment}"
            "📄 <i>Продлевая подписку, вы принимаете {terms}.</i>"
        ),
        "expired": (
            "🙏 Спасибо, что пользуетесь ботом!\n\n"
            "Срок вашего доступа закончился. Всё это время бот показывал вам расписание "
            "и напоминал о занятиях. Если хотите пользоваться им и дальше, подписку можно продлить:\n\n"
            "💳 <b>Стоимость подписки:</b>\n"
            "• 1 месяц — 15 000 сум\n"
            "• 3 месяца — 39 000 сум <i>(выгодно)</i>\n"
            "• 6 месяцев — 69 000 сум\n"
            "• 1 год — 119 000 сум <i>(выгоднее всего)</i>\n\n"
            "{payment}"
            "📄 <i>Продлевая подписку, вы принимаете {terms}.</i>\n\n"
            "Если есть вопросы — пишите, будем рады помочь 😊"
        ),
        "renew_btn": "📨 Запросить продление",
        "returned_user": (
            "👋 Рады, что вы вернулись!\n\n"
            "В целях безопасности ваш логин, пароль и расписание были удалены из бота.\n"
            "{access}\n\n"
            "⏳ После подтверждения администратором вы снова войдёте на сайт университета."
        ),
        "video_caption": "🎬 Видеоинструкция по использованию бота.\nЕсли есть вопросы — /support",
        "video_missing": "🎬 Видеоинструкция пока не загружена. Если есть вопросы — /support",
        "returned_keep": "🗓 Оплаченный срок сохранён: <b>{value}</b>",
        "returned_expired": "⌛ Срок доступа истёк — после подтверждения администратором можно запросить продление.",
        "returned_ok": (
            "✅ Администратор подтвердил — вы снова можете пользоваться ботом.\n\n"
            "🗓 Срок доступа: <b>{value}</b>\n\n"
            "Чтобы видеть расписание, снова войдите на сайт университета кнопкой «🔐 Вход/выход»."
        ),
        "renew_sent": "✅ Запрос отправлен администратору. Ожидайте ответа.",
        "renew_wait": "⏳ Запрос уже отправлен. Ожидайте ответа администратора.",
        "help_text": (
            "ℹ️ <b>Что умеет бот?</b>\n"
            "Читает ваше расписание с двух сайтов университета и отправляет напоминание "
            "до начала занятия:\n"
            "1️⃣ <b>uz.do-kazankiu.ru</b> — расписание портала\n"
            "2️⃣ <b>do-kazankiu.ru</b> — Google-календарь вашей группы\n"
            "Если подключиться к обоим сайтам, занятия будут отображаться в одном расписании.\n\n"
            "ℹ️ <b>Руководство по использованию бота:</b> нажмите /video!\n\n"
            "<b>Команды</b>\n"
            "/now — текущие занятия\n"
            "/today — расписание на сегодня\n"
            "/tomorrow — расписание на завтра\n"
            "/week — расписание на неделю\n"
            "/monitor — практические занятия и посещаемость\n"
            "/settings — настройки напоминаний\n"
            "/connect — вход/выход из аккаунта\n"
            "/support — связь с администратором (текст и фото)\n"
            "/disconnect — удаление данных\n"
            "/oferta — условия использования (публичная оферта)\n\n"
            "Ваш пароль хранится в зашифрованном виде и используется для получения расписания и по вашему запросу для проверки журнала.\n\n"
            "<i>Этот бот разработан студентами Казанского университета.</i>"
        ),
    },
}


def renewal_text(texts, key, card, terms):
    """Keep {date} intact for the scheduled reminder."""
    card = (card or "").strip()
    help_text = texts["payment_help"]
    if key == "pay_card":
        return texts[key].format(card=escape(card)) if card else help_text
    payment = texts[key + "_payment"].format(card=escape(card)) if card else help_text + "\n\n"
    return texts[key].replace("{payment}", payment).replace("{terms}", terms)
