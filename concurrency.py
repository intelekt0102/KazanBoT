"""
Foydalanuvchi bo'yicha navbat (aiogram'dan mustaqil, sof asyncio).

Qoidalar:
1. Bitta foydalanuvchining so'rovlari KETMA-KET bajariladi (birinchi kelgan birinchi bajariladi).
   Oldingi tugma javobi tugamaguncha keyingisi kutadi.
2. Turli foydalanuvchilar bir-biriga xalaqit bermaydi (parallel ishlaydi).
3. Bir xil tugma hali bajarilayotgan/navbatda turgan bo'lsa, takroriy bosish qabul qilinmaydi
   (tugmani qayta-qayta bosib yuborishdan himoya, masalan davomatni ikki marta belgilamaslik uchun).
"""

import asyncio

DROPPED = object()


class UserQueue:
    def __init__(self):
        self._state = {}  # kalit -> {"lock", "users", "pending"}

    def busy(self, key):
        """Shu foydalanuvchining so'rovi hozir bajarilyaptimi yoki navbatdami?"""

        state = self._state.get(key)

        return bool(state and state["users"] > 0)

    async def run(self, key, func, dedupe_key=None):
        """
        func() — async funksiya. Natijasini qaytaradi.
        dedupe_key bir xil bo'lgan so'rov allaqachon bajarilayotgan/navbatda bo'lsa,
        func chaqirilmaydi va DROPPED qaytariladi.
        """

        state = self._state.get(key)

        if state is None:
            state = self._state[key] = {
                "lock": asyncio.Lock(),
                "users": 0,
                "pending": set(),
            }

        if dedupe_key is not None and dedupe_key in state["pending"]:
            return DROPPED

        state["users"] += 1

        if dedupe_key is not None:
            state["pending"].add(dedupe_key)

        try:
            async with state["lock"]:
                return await func()

        finally:
            state["users"] -= 1

            if dedupe_key is not None:
                state["pending"].discard(dedupe_key)

            if state["users"] == 0:
                self._state.pop(key, None)
