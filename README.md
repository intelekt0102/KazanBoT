# Qozon Islom Universiteti — dars eslatmalari boti

Bot talabaning universitet portalidagi dars jadvalini o'qiydi, dars boshlanishidan oldin
Meet havolasi bilan eslatma yuboradi.

## Imkoniyatlar
- 📅 Bugungi darslar, ⏭ ertangi darslar, 📚 haftalik jadval (`/today`, `/tomorrow`, `/week`)
- ⏰ Dars boshlanishidan 5/10/15/30 daqiqa oldin avtomatik eslatma (havola + portal tugmasi)
- 🌅 Ixtiyoriy ertalabki jadval (07:00, Toshkent vaqti)
- 🎥 Davomatsiz darsga kirish taqiqlangan: Meet havolasi hech qachon matnda ko'rsatilmaydi, faqat «Darsga kirish» tugmasi bosilib davomat belgilangandan keyin beriladi
- ⚡ Brauzersiz tez kirish (HTTP); ishlamasa Chromium (Playwright) zaxira sifatida ishlaydi
- ⚙️ `/settings` — eslatmani yoqish/o'chirish, vaqtini tanlash
- 🗑 `/disconnect` yoki «Tizimdan chiqish» — login-parol, ism va jadvalni bazadan to'liq o'chirish
- 🔐 «Tizimga kirish/chiqish» tugmasi: ulanmagan bo'lsa login-parol so'raydi, ulangan bo'lsa portal ismi bilan holatni va «Tizimdan chiqish» tugmasini ko'rsatadi
- 👋 Tugmalardan boshqa har qanday xabarga salom va tugmalar bilan javob beradi
- 🚦 Tugmalar mutanosibligi: har bir foydalanuvchining tugmalari navbat bilan (oldingisi tugagach keyingisi), takroriy bosish e'tiborga olinmaydi, login/parol kiritish paytida menyu tugmasi bosilsa jarayon bekor qilinadi
- 🇺🇿/🇷🇺 ikki til, administrator tasdig'i
- Admin: `/stats`, `/users`, `/block ID`, `/unblock ID`, `/broadcast matn`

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

## Kalitni almashtirish
1. Yangi kalit yarating: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
2. `FERNET_KEY=YANGI_KALIT,ESKI_KALIT` va `FERNET_ROTATE=1` qilib qayta ishga tushiring.
3. Log'da "qayta shifrlandi" chiqqach, `FERNET_KEY=YANGI_KALIT` va `FERNET_ROTATE` ni olib tashlang.

## Sinov (internetsiz)
```
pip install beautifulsoup4
python tests/test_schedule.py
python tests/test_scheduler.py
python tests/test_portal_http.py
python tests/test_portal_fallback.py
python tests/test_main_handlers.py
python tests/test_concurrency.py
```
