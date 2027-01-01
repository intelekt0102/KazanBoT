# Qozon Islom Universiteti — dars eslatmalari boti

Bot talabaning **ikki universitet** saytidagi dars jadvalini o'qiydi va dars boshlanishidan oldin
eslatma yuboradi:

| | Sayt | Jadval qayerdan olinadi |
|---|---|---|
| 1️⃣ | `uz.do-kazankiu.ru` | Portaldagi «Dars jadvali» sahifasi |
| 2️⃣ | `do-kazankiu.ru` (Moodle) | Guruh sahifasidagi Google Calendar (`.ics` lentasi) |

Talaba bittasiga yoki ikkalasiga ulanishi mumkin. Ikkalasi ulangan bo'lsa, darslar bitta jadvalda
(kun va vaqt bo'yicha) ko'rsatiladi, har bir darsda `🏫 sayt` belgisi bo'ladi.

### Ikkinchi sayt (do-kazankiu.ru) qanday o'qiladi
1. `/login/index.php` — yashirin `logintoken` olinadi, login-parol yuboriladi.
2. `/my/` — «Группа 3260» kabi kurs topiladi (topilmasa «Мои курсы» va Moodle AJAX orqali).
3. Guruh sahifasi → «Расписание онлайн занятий...» → Google Calendar `<iframe>`.
   `src=` parametri base64 ko'rinishidagi kalendar ID'si; bayramlar kalendari tashlab yuboriladi.
4. Darslar ochiq kalendar lentasidan olinadi:
   `https://calendar.google.com/calendar/ical/<ID>/public/basic.ics` (login kerak emas).
   Takrorlanuvchi darslar, bekor qilingan va ko'chirilgan darslar hisobga olinadi,
   Moskva vaqti Toshkent vaqtiga o'giriladi. Fan nomi va ustoz ismi sarlavhadan
   («Фан - Иванов И.И.», «Фан (Иванов Иван)») yoki tavsifdagi «Преподаватель: ...» qatoridan ajratiladi.
5. Saytga login bilan faqat ulanishda va kuniga bir marta (guruh/kalendar almashganini bilish uchun)
   kiriladi; kalendar esa har ~60 daqiqada o'qiladi (fon tekshiruvida ham — eslatma yuborilishidan oldin,
   shuning uchun bekor qilingan yoki ko'chirilgan dars eslatilmaydi; kalendar 15 soniyada javob bermasa,
   eslatma saqlangan jadval bo'yicha ketadi, yangilash esa fonda tugaydi).

Ikkala sayt **parallel** so'raladi (`asyncio.gather`): kutish vaqti yig'indi emas, eng sekin saytning
vaqti. Bittasi xato bersa ham ikkinchisining jadvali ko'rsatiladi.

**Darsga kirish.** Bot davomat belgilamaydi va dars havolalarini (Meet, Kontur Talk) bermaydi —
ular saytdan o'qilmaydi ham, bazada saqlanmaydi ham. Jadval, eslatma va ertalabki xabar ostida faqat
«🌐 Saytdagi jadval» tugmasi bo'ladi (har bir universitet uchun o'z sayti). Talaba darsga saytning o'zi
orqali kiradi. Eski xabarlardagi «Darsga kirish» tugmasi bosilsa, bot buni tushuntiradi.

## Imkoniyatlar
- 📅 Bugungi darslar, ⏭ ertangi darslar, 📚 haftalik jadval (`/today`, `/tomorrow`, `/week`)
- ⏰ Dars boshlanishidan 5/10/15/30 daqiqa oldin avtomatik eslatma (saytdagi jadval tugmasi bilan)
- 🌅 Ixtiyoriy ertalabki jadval (07:00, Toshkent vaqti)
- 🔄 Jadval o'zgarishi haqida xabar (`changes.py`): bugundan shu haftaning yakshanbasigacha bo'lgan istalgan kunda dars olib tashlansa, qo'shilsa, vaqti o'zgarsa yoki kun dam olish/imtihon deb belgilansa. Faqat hali boshlanmagan darslar solishtiriladi. Birinchi marta, sayt ulanganda/uzilganda, til almashganda yoki biror saytning saqlangan jadvali 24 soatdan eski bo'lsa xabar yuborilmaydi (yangi holat faqat eslab qolinadi). Eslatmalardan biri yoqilgan talabalarga boradi. 1-sayt eslatmalar tizimida kamida har 6 soatda, 2-sayt har soatda yangilanadi (talaba tugmani bosganda ham).
- 📊 Amaliy darslar monitoringi (`/monitor`) birinchi saytning joriy semestrdagi davomat foizi va
  majburiy darslar me’yorini ko‘rsatadi. Bu ikki ko‘rsatkich alohida hisoblanadi.
  Bot jurnalga belgi qo‘ymaydi. Hisobotda qolgan barcha darslarni topshirish kerak bo‘lgan fanlar,
  me’yorni bajarishga darslar yetmaydigan fanlar va navbatdagi dars sanasi ko‘rsatiladi.
- 🔔 Jurnal xabarlari dastlab o‘chiq. Talaba ularni hisobotning pastidagi tugma orqali yoqadi.
  Bot topshirilgan darslarning kodlarini dastlabki ro‘yxat sifatida oladi. Keyin taxminan har soatda
  O‘zbek platformasini tekshiradi va yangi «O‘tdi» belgilari haqida xabar beradi.
  Jami son va alohida belgilar mos kelmasa, yangi xabarlar to‘liq ma’lumot kelguncha kutiladi.
  Eski yozuvlarning sanasi yoki sarlavhasi o‘zgarsa, ular yangi yozuv sifatida ko‘rinishi mumkin.
  Xabarlar o‘chirilsa, hisob qayta ulansa yoki uzilsa, saqlangan kodlar o‘chadi.
  Muddati tugagan va bloklangan hisoblar tekshirilmaydi.
- PostgreSQL bazasida bot ishga tushganda `student_credentials` jadvaliga avtomatik ravishda
  `journal_passes TEXT[]` va `journal_next TIMESTAMPTZ` qo‘shiladi. Ikkalasi ham avvaliga NULL.
  Jurnal sahifasi, dars baholari matni va semestr foizi bazaga yozilmaydi.
- Jadvalda har bir dars alohida iqtibos blokida chiqadi. Boshlanish vaqtlari teng yoki berilgan
  vaqt oralig‘i boshqa darsning boshlanishini qoplasa, bot vaqtlar kesishishini ko‘rsatadi.
  Darsning tugash vaqti ko‘rsatilmaganida taxminiy davomiylikdan kesishish hisoblanmaydi.
- 💬 «Admin bilan aloqa» (`/support`): foydalanuvchi suhbat rejimiga o'tadi, yozgan matni va rasmlari
  adminga (OWNER_ID) ism, @username va ID bilan keladi. Admin xabarga «Reply» qiladi yoki «↩️ Javob berish»
  tugmasini bosadi — javob foydalanuvchiga uning tilida boradi. Faqat matn va rasm (rasm-fayl ham);
  musiqa, video, ovozli xabar, GIF, stiker va boshqa fayllar qabul qilinmaydi. Bog'lanishlar `support_links`
  jadvalida (60 kundan keyin tozalanadi), shuning uchun bot qayta ishga tushsa ham «Reply» ishlaydi.
  Bir vaqtda ko'p yozilsa: «Reply» har doim tugma bilan tanlangan foydalanuvchidan ustun; Telegram cheklovi (429)
  bo'lsa, bot aytilgan vaqtni kutib qayta yuboradi (4 urinish, har biri ko'pi bilan 30 soniya).
- 🟢 «Dars vaqti boshlandi» xabari (sozlamada o'chirsa bo'ladi, standart — yoqilgan): ostida boshlangan darslar
  ro'yxati (bir vaqtda boshlanganlari — bitta xabarda) va saytdagi jadval tugmalari. Qayerdan biladi:
  do-kazankiu.ru va uz.do-kazankiu.ru — ikkalasida ham jadvaldagi vaqtda.
  Xabar ustozning videodarsga kirganini tasdiqlamaydi. uz.do-kazankiu.ru darsi uchun
  sayt «dars ochilganmi?» (`ws-lesson-live`) deb ikki paytda tekshiriladi: «⏰ N daqiqadan keyin» eslatmasidan
  OLDIN — ochilgan bo'lsa eslatmaga «🔓 Saytda dars ochilgan.», ochilmagan bo'lsa hech narsa yozilmaydi; dars
  vaqtidan 3 daqiqa oldin (`PRECHECK_MINUTES`) — ochilgan bo'lsa «Dars vaqti boshlandi» ga «🔓 Saytda dars allaqachon
  ochilgan.» (bir nechta darsdan faqat biri ochilgan bo'lsa — «Saytda allaqachon ochilgan: <fan>»). Logga: «1-sayt
  darsni ochdi: jadvalda 17:30, ochiq topildi 17:27 — 3 daqiqa oldin». Sayt javob bermasa, eslatma izohsiz yuboriladi.
  Dars hali boshlanmagan bo‘lsa, muvaffaqiyatsiz tekshiruv 60 soniyadan keyin yana bir marta bajarilishi mumkin.
  Qo‘shimcha tekshiruv alohida xabar yubormaydi.
  Dars vaqtidan 10 daqiqa kech bo'lsa (masalan bot qayta ishga tushganda) xabar yuborilmaydi. Oldindan eslatma
  talabaning sozlamasi bo'yicha har doim keladi. Oldindan eslatma yoqilgan bo'lsa, dars vaqti o'tib ketgan
  «🔔 Dars boshlandi» eslatmasi yuborilmaydi (takror bo'lmasin).
- `/now` va `/today` bir xil qoida bilan ishlaydi. Birinchi saytda kirish 30 daqiqa oldin ochilsa,
  bot «Saytda dars ochilgan» deb ko‘rsatadi. Kirish tugmasi ustozning darsda ekanini tasdiqlamaydi.
  Dars vaqti kelganda «Jadval bo‘yicha davom etmoqda» yozuvi chiqadi. Sayt hali yopmagan oddiy
  dars uchun 75 daqiqadan, «2 ta dars ketma-ket» uchun 150 daqiqadan so‘ng «Dars tugagan bo‘lishi mumkin»
  chiqadi. Bu chegaralar faqat yozuvga ta’sir qiladi. 80 daqiqalik taxmin va 165 daqiqalik
  yakuniy chegara saqlangan. Moodle darslari uchun kalendar vaqtlari ishlatiladi.
- ⚡ Brauzersiz tez kirish (HTTP); ishlamasa Chromium (Playwright) zaxira sifatida ishlaydi. HTTP hamma uchun
  30 daqiqaga faqat 10 daqiqa ichida 3 marta «HTTP o'xshamadi, Chromium ishladi» bo'lsa o'chiriladi
  (bitta tasodifiy xato hammani sekin Chromium'ga o'tkazmaydi)
- ⚙️ `/settings` — eslatmani yoqish/o'chirish, vaqtini tanlash
- 🗑 `/disconnect` yoki «Tizimdan chiqish» — login-parol, ism va jadvalni bazadan to'liq o'chirish.
  `/disconnect` har qanday holatda ishlaydi (muddati tugagan, bloklangan ham o'chira oladi)
- 🔐 «Tizimga kirish/chiqish» tugmasi: ikkala sayt holatini ko'rsatadi; har biri uchun alohida «kirish» yoki «chiqish» tugmasi
- 👋 Tugmalardan boshqa har qanday xabarga salom va tugmalar bilan javob beradi
- 🚦 Tugmalar mutanosibligi: har bir foydalanuvchining tugmalari navbat bilan (oldingisi tugagach keyingisi), takroriy bosish e'tiborga olinmaydi, login/parol kiritish paytida menyu tugmasi bosilsa jarayon bekor qilinadi
- 🇺🇿/🇷🇺 ikki til
- 👋 Ilk /start: salom, rasm va email so'rovi — batafsil pastda, «Yangi foydalanuvchi tartibi».
- 📄 Foydalanish shartlari: obuna xabarlarida havola (`OFFER_URL`, `/oferta`) — uzaytirilsa, qabul qilingan. Avval ulangan, lekin rozilik bermaganlardan «Ha, roziman» bir marta so'raladi.
- 🛠 Admin panel (faqat adminning menyusida «🛠 Admin panel» tugmasi yoki `/admin`; `admin_panel.py`):
  📊 Statistika · 👥 Foydalanuvchilar (10 tadan, sahifalab) · 🔌 Ulanmaganlar · ⌛ Muddati tugayotganlar (7 kun ichida
  va tugaganlar) · 🔍 Foydalanuvchini topish (ID / @username / ism) · 📣 Hammaga xabar (matn, video, rasm yoki fayl izohi bilan; oldin ko'rib, kimga yuborishni tanlab: ✅ faollarga, ⌛ muddati tugaganlarga 👥 ikkalasiga yoki 🔌 ulanmaganlarga). `/broadcast` buyrug'i — faqat faollarga matn.
  «🔐 Saytlarga ulanganlar» — kamida bitta saytga ulanganlar ro'yxati, har kim yonida UZ (uz.do-kazankiu.ru) / RU (do-kazankiu.ru).
- ⭐ 1-sayt hafta kunini «Dam olish kuni» deb belgilasa (`ws-day-holiday`; sayt izohi: jadvalda dars bo'lsa ham o'tkazilmaydi) — o'sha kunning darslari olinmaydi, eslatma bormaydi; bugungi/ertangi/hozirgi/haftalik jadvalda «⭐ Dam olish kuni. Onlayn darslar bo'lmaydi.» (`schedule.holiday_text`). 2-sayt darslari shu kuni ham ko'rsatiladi. Kun nomi saytdan olinadi (masalan, «Oraliq imtihoni» haftasi — haftalik jadval «topilmadi» demaydi, har kun belgilangan holda ko'rsatiladi; ruschasi `HOLIDAY_NAMES_RU`).
- 📌 2-sayt (do-kazankiu.ru): guruhning «Расписание онлайн занятий…» sahifasidagi ikkala Google Calendar o'qiladi — darslar kalendari va Rossiya bayramlari kalendari. Kun bo'yi yozuvlar (bayram, kanikul, imtihon) dars emas, kun izohi: «📌 Новый Год (do-kazankiu.ru)», «📌 Bugun: …». Eslatma bormaydi. Bayramlar kalendari ochilmasa, darslar baribir ko'rsatiladi. Kalendar vaqti — Moskva, bot Toshkent vaqtiga o'giradi.
  Kartochkada «⏹ Muddatni hozir tugatish» (faol foydalanuvchi; tasdiq bilan) — xato uzaytirilgan muddatni bekor qiladi: holat `expired`, foydalanuvchiga obuna xabari.
  Foydalanuvchi kartochkasi: holat, muddat, ulangan saytlar, til; tugmalar — muddat berish/uzaytirish, bloklash /
  blokdan chiqarish, rad etish (kutayotganlar uchun), 💬 xabar yozish.
- 📵 Botni bloklagan / 🗑 Telegram akkaunti o'chirilgan foydalanuvchi (`reach.py`): bloklashi bilan (yoki eslatma,
  hammaga xabar, muddat xabari yetmay qolganda) holati `left` bo'ladi, login-paroli, jadvali va eslatma tarixi DARHOL
  o'chiriladi (adminga alohida xabar kelmaydi — admin panel va /stats da ko'rinadi). To'langan muddat saqlanadi. Qaytsa (blokdan chiqarsa yoki yozsa) — holati
  `pending`, adminga «🔄 Qaytgan foydalanuvchi» va «✅ Qaytarish (muddat saqlanadi)» tugmasi; tasdiqlangach saytga qayta
  kiradi. Bu orada muddati tugagan bo'lsa — uzaytirish so'raladi. Bepul sinov qayta berilmaydi. Statistika va
  ro'yxatlarda alohida ko'rinadi. Avvalroq (bu funksiyadan oldin) bloklaganlarni topish: admin panelda «📵 Bloklaganlarni tekshirish» yoki `/checkusers` — har kimga faqat «yozmoqda…» holati yuboriladi (xabar emas). Ustunlar (`users.left_at`, `users.left_reason`) bot ishga tushganda o'zi qo'shiladi.
- 🎬 `/video` — botdan foydalanish bo'yicha video qo'llanma. Admin `/setvideo` buyrug'idan keyin videoni botga yuboradi (video yoki fayl); Telegram file_id `bot_settings` jadvalida saqlanadi, video GitHub'ga yuklanmaydi. Yangisini yuborsa — almashtiriladi.
- Admin: `/stats`, `/users` (muddati bilan), `/block ID`, `/extend ID` yoki `/unblock ID` (yangi muddat tanlash), `/broadcast matn`
- 🗓 Foydalanish muddati: birinchi ulanishda **1 hafta** bepul o'zi boshlanadi; keyin admin tugma bilan **1 oy / 3 oy / 6 oy / 1 yil / umrbod** beradi
  (`access.py`, `users.access_until`, `users.access_period`). Muddat foydalanuvchiga tasdiq xabarida va «⚙️ Sozlamalar»da
  ko'rinadi. Tugashidan 1 kun oldin ogohlantiriladi; tugagach holat `expired` bo'ladi (har daqiqada tekshiriladi,
  `access_loop`), botning hamma funksiyalari yopiladi — faqat «💬 Admin bilan aloqa» (va `/disconnect`) qoladi. Foydalanuvchiga obuna xabari (karta: `PAYMENT_CARD`, bo‘lmasa /support orqali admin bilan aloqa; narxlar) va faqat «💬 Admin bilan aloqa» tugmasi; adminga hech qanday xabar yoki so'rov yuborilmaydi. Eslatmalar, ertalabki jadval va «Dars vaqti boshlandi» bormaydi. Admin muddat bergandagina bot qayta ochiladi. `/expirednotice` — hozir muddati tugagan hammaga obuna xabarini bir marta yuborish.
  Muddati tugamagan foydalanuvchiga uzaytirilsa — joriy tugash vaqtidan qo'shiladi. Avval tasdiqlanganlar — umrbod.

## Muhit o'zgaruvchilari (Railway Variables)
| Nomi | Tavsif |
|---|---|
| `BOT_TOKEN` | @BotFather tokeni |
| `OWNER_ID` | Administratorning Telegram ID si |
| `DATABASE_URL` | PostgreSQL manzili |
| `FERNET_KEY` | Parollarni shifrlash kaliti |
| `DATABASE_SSL` | (ixtiyoriy) `require` (standart) yoki `disable` |
| `BROWSER_SLOTS` | (ixtiyoriy) bir vaqtdagi brauzerlar soni, standart `2` |
| `PORTAL_HTTP` | (ixtiyoriy) `0` — HTTP-kirishni o'chirib, faqat Chromium ishlatadi |
| `LOGIN_IMAGE_PATH` | (ixtiyoriy) kirish rasmi yo'li. Standart: `reply_images.webp` (yoki `.jpg/.png`) — `main.py` bilan bir papkada |
| `FERNET_ROTATE` | (ixtiyoriy) `1` — kalit almashtirilganda parollarni qayta shifrlaydi |
| `PAYMENT_CARD` | Ixtiyoriy. So‘rov va obunani uzaytirish xabarlarida ko‘rsatiladi. Bo‘sh bo‘lsa /support tavsiya qilinadi. |
| `OFFER_URL` | (ixtiyoriy) ommaviy oferta havolasi (Telegraph sahifasi, kanal posti). Bo'lmasa `/oferta` «hali e'lon qilinmagan» deydi |
| `LOGIN_IMAGE2_PATH` | (ixtiyoriy) do-kazankiu.ru ga kirish rasmi yo'li. Standart: `reply_images2.png` (yoki `.jpg/.jpeg/.webp`) — `main.py` bilan bir papkada |
| `MOODLE_BASE_URL` | (ixtiyoriy) ikkinchi sayt manzili, standart `https://do-kazankiu.ru` |
| `UNI1_LABEL` / `UNI2_LABEL` | (ixtiyoriy) darslardagi sayt belgisi, standart `uz.do-kazankiu.ru` / `do-kazankiu.ru` |

## Kalitni almashtirish
1. Yangi kalit yarating: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
2. `FERNET_KEY=YANGI_KALIT,ESKI_KALIT` va `FERNET_ROTATE=1` qilib qayta ishga tushiring.
3. Log'da "qayta shifrlandi" chiqqach, `FERNET_KEY=YANGI_KALIT` va `FERNET_ROTATE` ni olib tashlang.

## Yangilanishni tekshirish

Python 3.12 muhitida kutubxonalarni o‘rnatib, testlarni loyiha ildizidan ishga tushiring.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -v
```

Testlar haqiqiy bot tokeni, universitet hisobi va PostgreSQL bazasini talab qilmaydi.
Jadval, hisobga kirish va admin buyruqlari shaxsiy chat uchun mo‘ljallangan.
Bir yillik obuna kalendar bo‘yicha hisoblanadi. Faol muddat uzaytirilsa, qolgan kunlar saqlanadi.
Yangi eslatmalar uchun sana, sayt, vaqt va dars identifikatori ishlatiladi. Identifikator bo‘lmasa,
fan nomi olinadi. Bot avvalgi versiyada yuborilgan eslatma belgilarini ham tekshiradi.

## Xotira va Railway xarajati

Railway band xotira uchun kunu tun haq oladi. Zaxira brauzer (Chromium; HTTP orqali kirib bo'lmaganda, masalan parol xato
bo'lsa ochiladi) yopilgach, uning fayllari tizim keshida qolib, 200–400 MB ortiqcha xotira bo'lib ko'rinardi. Endi
`portal.release_browser_cache()` har safar brauzer yopilganda bu keshni bo'shatadi. Brauzerning o'zi va natijalar o'zgarmagan.

## Sayt ishlamay qolsa (ko'p talaba bo'lganda)

uz.do-kazankiu.ru ketma-ket 3 marta tarmoq xatosi bersa (yoki 15 soniyadan sekin bo'lsa), bot uni 2 daqiqaga «ishlamayapti» deb
hisoblaydi (`portal.site_is_down()`): eslatmalar saytni kutmay, «saytda ochilgan» izohisiz ketadi, fondagi yangilash
keyinga qoladi. Sayt bir marta javob bersa, hammasi odatdagidek davom etadi. Parol xatosi va 4xx javoblar bunga kirmaydi.

## Yangi foydalanuvchi tartibi (admin tasdig'isiz)

1. /start → salom, rasm va «📧 Emailingizni kiriting:». Boshida shartlar ko'rsatilmaydi.
   Asosiy — o'zbek platformasi. Pastki menyuda: «🇷🇺 Rus platformasiga kirish» (faqat rus platformasida o'qiydiganlar uchun), «🌐 Tilni o'zgartirish», «💬 Admin bilan aloqa». Inline tugma yo'q. Boshlang'ich til — o'zbekcha.
2. Email yuborilganda `terms_accepted_at` belgilanadi (bot ishlashi uchun), keyin parol so'raladi.
   Shartlar obuna xabarlarida (muddat tugashidan 1 kun oldin va tugaganda): «Obunani uzaytirsangiz, foydalanish shartlari (ommaviy oferta)ni qabul qilgan bo'lasiz».
3. Sayt qabul qilsa — `database.mark_connected`: bepul hafta shu paytdan boshlanadi, menyu va haftalik jadval darhol chiqadi.
   Oxirida ikkinchi platformaga ham ulanish taklifi (`offer_other_platform`): «🔐 ... ulanish» yoki «Kerak emas».

- Bepul hafta har bir foydalanuvchiga bir marta (`users.connected_at` — birinchi ulanish vaqti, chiqib ketsa ham o'chmaydi).
  Oldin 1 hafta berilgan, lekin hech qachon ulanmagan foydalanuvchiga ham ulangan kundan boshlanadi.
- Sinash uchun: foydalanuvchi kartochkasida «🆕 Yangi foydalanuvchiga aylantirish» — bazadan o'chiradi, /start da hammasi boshidan.
- Yangi ulanganlar haqida adminga xabar bormaydi; ular admin panel ro'yxatlarida boshida turadi.
- Botni bloklab ketib qaytgan, muddati bor foydalanuvchi avvalgidek admin tasdig'ini kutadi.
- 30 daqiqada 5 marta xato login-parol — vaqtincha to'xtatiladi (`LOGIN_FAIL_LIMIT`). Urinishlar `login_failures` jadvalida (qayta ishga tushsa ham saqlanadi, 1 kundan keyin o'chadi).
- Ulanish `database.save_connection` da BITTA tranzaksiyada saqlanadi: login-parol, jadval, birinchi ulanish va bepul hafta, `terms_accepted_at`. Biror qadam xato bersa yoki shu orada admin bloklagan bo'lsa — hech narsa saqlanmaydi.
- Admin «⏹ Muddatni hozir tugatish» bossa (`users.trial_closed`), ulanmagan foydalanuvchi bepul haftani qayta ololmaydi. Admin yangi muddat bersa — qayta ochiladi.
- Bir martalik (`bot_settings.connected_at_backfill_left`): botni bloklab ketgan, muddatli eski foydalanuvchilar «ulangan» deb belgilanadi — qaytganda bepul hafta qayta berilmaydi.
- `users.offer_accepted_at` — ofertaga rozilik: admin pullik muddat (1 oy va undan ko'p) berganda yoziladi, kartochkada ko'rinadi. `terms_accepted_at` endi «foydalanishni boshladi» belgisi.
- Login/parol kutilayotganda buyruqlar (/support, /admin va h.k.) parol deb olinmaydi: bu holat handlerlari barcha buyruqlardan keyin ro'yxatga olingan, noma'lum «/...» ham saytga yuborilmaydi.
- «📣 Hammaga xabar» da «🔌 Ulanmaganlarga» tanlovi: /start bosib, saytga ulanmaganlar.

## Mobil dastur serveri (`mobile_api.py`)

Railway → bot xizmati → Variables: `MOBILE_API=1`; Settings → Networking → Generate Domain. `MOBILE_API` bo'lmasa, server umuman ishga
tushmaydi. O'z jadvallari bor (`app_*`), bot foydalanuvchilariga yozmaydi; undagi xato botni to'xtatmaydi.
Dastur ochilganda sayt qayta tekshiriladi; Premium'dagilarning jadvali kunduzi har soatda fonda ham tekshiriladi.
Botda pullik muddati bor talaba (bir xil login) dasturda ham Premium bo'ladi. Dasturning kodi alohida repository'da.

### Ko'p talaba (1000+)

- Eslatmalar saytni kutmaydi (`scheduler.py`): saqlangan jadval bilan o'z vaqtida ketadi. Saytni tekshirish fonda, eslatmadan 1–6 daqiqa oldin boshlanadi (`_lead_minutes`), bir vaqtda 8 tadan; kunlik yangilash 2 tadan.
- Telegram'ga sekundiga 25 tagacha xabar (`concurrency.telegram_pace`); «kuting» javobida qayta uriniladi. «Hammaga xabar» ham shu navbatda.
- Ilova (`mobile_api.py`): saytga bir vaqtda 10 ta, soatlik tekshiruv alohida 2 ta. Ilova ochilganda sayt 6 soniyadan ortiq kutilmaydi: saqlangan jadval ko'rinadi, yangisi tayyor bo'lgach almashadi.
- Rus platformasi: bir guruhning kalendari 2 daqiqada bir marta o'qiladi, guruhdoshlarga ham shu yetadi.

### Push (`push.py`)

Variables: `FIREBASE_KEY` — Firebase → Project settings → Service accounts → «Generate new private key» faylining TO'LIQ matni. Maxfiy: GitHub'ga yuklanmaydi.

iPhone uchun: `APNS_KEY` — Apple Developer → Keys → APNs kaliti (.p8 fayli) matni, `APNS_KEY_ID`, `APNS_TEAM_ID`. Ular ham maxfiy. Bo'lmasa, Android push'i ishlayveradi, iPhone esa o'zi vaqti-vaqti bilan tekshiradi.
Jadval o'zgarsa, admin yozsa yoki obuna o'zgarsa, server telefonni matnsiz xabar bilan uyg'otadi; ilova jadvalni o'zi oladi, xabarni ko'rsatadi va
eslatmalarni ko'chiradi. Kalit bo'lmasa, ilova avvalgidek o'zi ~30 daqiqada bir tekshiradi. Holati: «📱 Ilova» → «📊 Statistika».

### Ilovani boshqarish

Botda «🛠 Admin panel» → «📱 Ilova» (`app_admin.py`): foydalanuvchilar, qidirish, Premium berish/tugatish, statistika, murojaatlar.
Talaba ilovada Telegram'ini aytmaydi: uni saytdagi ismi, logini va guruhidan taniysiz; shu login botga ham ulangan bo'lsa, Telegram'i ham chiqadi.
Ilovadan kelgan xabar sizga Telegram'da keladi: unga «Reply» qiling yoki «↩️ Javob berish» ni bosing, javob ilovaga boradi (faqat matn).
Obuna bitta va ikki tomonga ishlaydi: botda yoki ilovada olingan muddat shu universitet logini bilan ikkalasida ham ochiladi, bir joyda tugatilsa, ikkalasida tugaydi. Botda boshqa login ulansa, ilovadan kelgan muddat qaytarib olinadi. Bepul haftalar alohida.

### Ilovaning ichidagi admin panel (`mobile_admin.py`)

1. Botda «🛠 Admin panel» → «📱 Ilova» → «🔑 Ilovadagi admin panel» → «Kod olish».
2. Ilovada Sozlamalar → eng pastdagi «Norasmiy dastur, sinov versiyasi» yozuvini 5 marta bosing → kodni kiriting.

Kod 10 daqiqa, bir marta ishlaydi; faqat o'sha telefon admin bo'ladi. Telefon yo'qolsa, o'sha joyda «🚫 Hamma telefondan ruxsatni olish».
