# Kazan Schedule bilan ishlash

Bot va mobil server shu repozitoriyda. Mobil ilova intelekt0102/dars-jadvali repozitoriysida.

- Har bir taklifni amaldagi kod va sinovlar bilan solishtiring. Xato yoki jiddiy xavf aniqlansa, ta’sirini va muqobil yechimni tushuntiring. Shu o‘zgarish uchun loyiha egasining tasdig‘ini kuting. Mustaqil xavfsiz ishlarni davom ettiring.
- ChatGPT chatgpt-dev, Claude claude-dev branch’ida ishlaydi. Boshqa muallif kodini o‘rganing, uning branch’ini o‘zgartirmang.
- Ikkala o‘zgarish tekshirilgach, testing branch’ida birgalikda sinang. main va ishlab turgan xizmatga chiqarish uchun egasining tasdig‘ini oling.
- Server va ilova o‘rtasidagi so‘rovlar o‘zgarsa, eski ilova bilan moslikni ham tekshiring. Haqiqiy talaba ma’lumotlari va ishlab turgan universitet saytlaridan yuklama sinovida foydalanmang.
- Bot testlari uchun python -m unittest discover -v, mobil ilova uchun npm ci va npm run check ishlating. Sun’iy Firebase javoblari bilan sinovni telefonga haqiqiy xabar kelishidan alohida qayd eting.
- Kalitlar, tokenlar, google-services.json, shaxsiy ma’lumot va qurilmadagi mahalliy sozlamalarni commit qilmang.
- Natijada branch, commit, o‘tgan testlar va hali tekshirilmagan joylarni ko‘rsating.
