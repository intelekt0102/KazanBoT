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

**Davomatsiz rejim.** Bot davomat belgilamaydi va dars havolalarini (Meet, Kontur Talk) bermaydi —
ular saytdan o'qilmaydi ham, bazada saqlanmaydi ham. Jadval, eslatma va ertalabki xabar ostida faqat
«🌐 Saytdagi jadval» tugmasi bo'ladi (har bir universitet uchun o'z sayti). Talaba darsga saytning o'zi
orqali kiradi. Eski xabarlardagi «Darsga kirish» tugmasi bosilsa, bot buni tushuntiradi.

## Imkoniyatlar
- 📅 Bugungi darslar, ⏭ ertangi darslar, 📚 haftalik jadval (`/today`, `/tomorrow`, `/week`)
- ⏰ Dars boshlanishidan 5/10/15/30 daqiqa oldin avtomatik eslatma (saytdagi jadval tugmasi bilan)
- 🌅 Ixtiyoriy ertalabki jadval (07:00, Toshkent vaqti)
- 🔄 Jadval o'zgarishi haqida xabar (`changes.py`): bugungi yoki ertangi kunda dars olib tashlansa, qo'shilsa, vaqti o'zgarsa yoki kun dam olish/imtihon deb belgilansa. Faqat hali boshlanmagan darslar solishtiriladi. Birinchi marta, sayt ulanganda/uzilganda, til almashganda yoki biror saytning saqlangan jadvali 24 soatdan eski bo'lsa xabar yuborilmaydi (yangi holat faqat eslab qolinadi). Eslatmalardan biri yoqilgan talabalarga boradi. 1-sayt eslatmalar tizimida kamida har 6 soatda, 2-sayt har soatda yangilanadi (talaba tugmani bosganda ham).
- 🚫 Davomat va dars havolalari yo'q: bot faqat jadvalni ko'rsatadi va eslatadi
- 🗂 Dars ko'rinishi — 3 qator, ortiqcha raqamlarsiz:
  ```
  🕒 17:30 — ✓ Tugagan
  📘 Tajvid amaliy
  👤 Sultonbek Ustoz • uz.do-kazankiu.ru
  ```
  Holatlar: `🟢 Davom etmoqda`, `🟢 Davom etmoqda (taxminan)`, `⏳ Boshlanishi kutilmoqda`,
  `⏳ Rejalashtirilgan`, `✓ Tugagan`. Holat qoidasi — `schedule.lesson_state` («Hozirgi darslar» bilan bir xil).
  Ustoz ismi fan sarlavhasidan ajratiladi (1-saytda ham, 2-saytda «Fan, Familiya Ism Otasining ismi» ko'rinishida).
- 💬 «Admin bilan aloqa» (`/support`): foydalanuvchi suhbat rejimiga o'tadi, yozgan matni va rasmlari
  adminga (OWNER_ID) ism, @username va ID bilan keladi. Admin xabarga «Reply» qiladi yoki «↩️ Javob berish»
  tugmasini bosadi — javob foydalanuvchiga uning tilida boradi. Faqat matn va rasm (rasm-fayl ham);
  musiqa, video, ovozli xabar, GIF, stiker va boshqa fayllar qabul qilinmaydi. Bog'lanishlar `support_links`
  jadvalida (60 kundan keyin tozalanadi), shuning uchun bot qayta ishga tushsa ham «Reply» ishlaydi.
  Bir vaqtda ko'p yozilsa: «Reply» har doim tugma bilan tanlangan foydalanuvchidan ustun; Telegram cheklovi (429)
  bo'lsa, bot aytilgan vaqtni kutib qayta yuboradi (4 urinish, har biri ko'pi bilan 30 soniya).
- 🟢 «DARS BOSHLANDI!» xabari (sozlamada o'chirsa bo'ladi, standart — yoqilgan): ostida boshlangan darslar
  ro'yxati (bir vaqtda boshlanganlari — bitta xabarda) va saytdagi jadval tugmalari. Qayerdan biladi:
  do-kazankiu.ru va uz.do-kazankiu.ru — ikkalasida ham jadvaldagi vaqtda.
  Xabar ustozning videodarsga kirganini tasdiqlamaydi. uz.do-kazankiu.ru darsi uchun
  sayt «dars ochilganmi?» (`ws-lesson-live`) deb ikki paytda tekshiriladi: «⏰ N daqiqadan keyin» eslatmasidan
  OLDIN — ochilgan bo'lsa eslatmaga «🔓 Saytda dars ochilgan.», ochilmagan bo'lsa hech narsa yozilmaydi; dars
  vaqtidan 3 daqiqa oldin (`PRECHECK_MINUTES`) — ochilgan bo'lsa «DARS BOSHLANDI» ga «🔓 Saytda dars allaqachon
  ochilgan.» (bir nechta darsdan faqat biri ochilgan bo'lsa — «Saytda allaqachon ochilgan: <fan>»). Logga: «1-sayt
  darsni ochdi: jadvalda 17:30, ochiq topildi 17:27 — 3 daqiqa oldin». Sayt javob bermasa, eslatma izohsiz yuboriladi.
  Dars hali boshlanmagan bo‘lsa, muvaffaqiyatsiz tekshiruv 60 soniyadan keyin yana bir marta bajarilishi mumkin.
  Qo‘shimcha tekshiruv alohida xabar yubormaydi.
  Dars vaqtidan 10 daqiqa kech bo'lsa (masalan bot qayta ishga tushganda) xabar yuborilmaydi. Oldindan eslatma
  talabaning sozlamasi bo'yicha har doim keladi. Oldindan eslatma yoqilgan bo'lsa, dars vaqti o'tib ketgan
  «🔔 Dars boshlandi» eslatmasi yuborilmaydi (takror bo'lmasin).
  «Bugungi darslar» / «Hozirgi darslar»: sayt darsni jadval vaqtidan oldin ochgan bo'lsa — «🟢 Saytda dars ochilgan»
  (dars hali boshlanmagan; faqat shunday darslar bo'lsa sarlavha «⏳ Tez orada boshlanadigan darslar»), vaqt kelgach —
  «🟢 Davom etmoqda».
- 🟢 «Hozirgi darslar» (`/now`): ikkala saytni darhol tekshiradi va hozir davom etayotgan darslarni ko'rsatadi.
  Darslar ustma-ust tushishi mumkin (oldingisi tugamay keyingisi boshlanadi), shuning uchun bir vaqtda bir nechta
  dars ko'rsatilishi mumkin. 2-saytda kalendardagi aniq boshlanish-tugash vaqti ishlatiladi. 1-saytda (yangi
  ma'lumot) saytning `ws-lesson-live` belgisi hal qiladi: boshlanish vaqti kelgan va sayt «davom etmoqda» desa —
  davom etmoqda (80 daqiqadan oshsa izoh bilan), lekin boshlanganidan ko'pi bilan 2 soat 45 daqiqa
  (`MAX_LESSON_MINUTES`; sayt «o'tib ketgan»ni kechikib qo'yadi); «o'tib ketgan» yoki hali ochilmagan dars
  ko'rsatilmaydi.
  Sayt 10 soniyada (`NOW_TIMEOUT_SECONDS`) javob bermasa, kutmasdan oxirgi saqlangan jadval olinadi (so'rov
  fonda davom etib, keshni yangilaydi): har bir dars boshlanganidan 80 daqiqa ichida «taxminiy», 80 daqiqadan
  2 soat 45 daqiqagacha «ehtimol davom etmoqda». Vaqti kelgan, lekin sayt hali ochmagan dars (1 soatgacha) «⏳ Boshlanishi kutilmoqda» bo'lib
  ko'rsatiladi (bot keyingi darsga sakrab ketmaydi). «Bugungi darslar» ham 1-sayt darsi boshlanayotgan / davom
  etayotgan paytda saytni 10 soniya chegarasi bilan qayta tekshiradi. Ogohlantirishda qaysi sayt javob bermagani yoziladi. Hozir dars bo'lmasa —
  bugungi keyingi dars va unga qancha qolgani.
- ⚡ Brauzersiz tez kirish (HTTP); ishlamasa Chromium (Playwright) zaxira sifatida ishlaydi. HTTP hamma uchun
  30 daqiqaga faqat 10 daqiqa ichida 3 marta «HTTP o'xshamadi, Chromium ishladi» bo'lsa o'chiriladi
  (bitta tasodifiy xato hammani sekin Chromium'ga o'tkazmaydi)
- ⚙️ `/settings` — eslatmani yoqish/o'chirish, vaqtini tanlash
- 🗑 `/disconnect` yoki «Tizimdan chiqish» — login-parol, ism va jadvalni bazadan to'liq o'chirish.
  `/disconnect` har qanday holatda ishlaydi (muddati tugagan, bloklangan ham o'chira oladi)
- 🔐 «Tizimga kirish/chiqish» tugmasi: ikkala sayt holatini ko'rsatadi; har biri uchun alohida «kirish» yoki «chiqish» tugmasi
- 👋 Tugmalardan boshqa har qanday xabarga salom va tugmalar bilan javob beradi
- 🚦 Tugmalar mutanosibligi: har bir foydalanuvchining tugmalari navbat bilan (oldingisi tugagach keyingisi), takroriy bosish e'tiborga olinmaydi, login/parol kiritish paytida menyu tugmasi bosilsa jarayon bekor qilinadi
- 🇺🇿/🇷🇺 ikki til, administrator tasdig'i
- 👋 Ilk /start: bot imkoniyatlari, 1 hafta bepul va obuna narxlari (`intro` matni, texts_extra.py) + til tanlash
  (faqat til tugmalari; shartlar til tanlangandan keyin chiqadi, til tugmalarini yopib qo'ymaydi).
  Kutayotgan talaba /start ni qayta-qayta bossa, adminga 6 soatda ko'pi bilan bitta so'rov boradi.
- 📄 Foydalanish shartlari (1.2-band): til tanlangandan keyin talaba «Ha, roziman» tugmasini bosmaguncha (qo'lda «ha» ham bo'ladi; ruscha «Да, согласен») so'rovi adminga
  bormaydi va bot ishlamaydi (avvaldan tasdiqlanganlar ham bir marta rozilik beradi; vaqti `users.terms_accepted_at`).
  Havola — `OFFER_URL` muhit o'zgaruvchisi; `/oferta` buyrug'i, «Yordam»da havola va «Bot norasmiy» izohi.
  Tasdiqlash qo'lda: adminga xabarda «birinchi marta — sinov uchun ✅ 1 hafta» yoki «avval foydalangan» ogohlantirishi.
- 🛠 Admin panel (faqat adminning menyusida «🛠 Admin panel» tugmasi yoki `/admin`; `admin_panel.py`):
  📊 Statistika · 👥 Foydalanuvchilar (10 tadan, sahifalab) · ⏳ Kutayotganlar · ⌛ Muddati tugayotganlar (7 kun ichida
  va tugaganlar) · 🔍 Foydalanuvchini topish (ID / @username / ism) · 📣 Hammaga xabar (matn, video, rasm yoki fayl izohi bilan; oldin ko'rib, kimga yuborishni tanlab: ✅ faollarga, ⌛ muddati tugaganlarga yoki 👥 ikkalasiga). `/broadcast` buyrug'i — faqat faollarga matn.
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
- 🗓 Foydalanish muddati: admin yangi foydalanuvchini tugma bilan **1 hafta / 1 oy / 3 oy / 6 oy / 1 yil / umrbod** ga tasdiqlaydi
  (`access.py`, `users.access_until`, `users.access_period`). Muddat foydalanuvchiga tasdiq xabarida va «⚙️ Sozlamalar»da
  ko'rinadi. Tugashidan 1 kun oldin ogohlantiriladi; tugagach holat `expired` bo'ladi (har daqiqada tekshiriladi,
  `access_loop`), botning hamma funksiyalari yopiladi — faqat «💬 Admin bilan aloqa» (va `/disconnect`) qoladi. Foydalanuvchiga obuna xabari (karta: `PAYMENT_CARD`, bo'lmasa 5614682103752384; narxlar) va faqat «💬 Admin bilan aloqa» tugmasi; adminga hech qanday xabar yoki so'rov yuborilmaydi. Eslatmalar, ertalabki jadval va «DARS BOSHLANDI!» bormaydi. Admin muddat bergandagina bot qayta ochiladi. `/expirednotice` — hozir muddati tugagan hammaga obuna xabarini bir marta yuborish.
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
| `PAYMENT_CARD` | (ixtiyoriy) to'lov kartasi raqami — «so'rovingiz yuborildi» xabarida ko'rsatiladi |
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
