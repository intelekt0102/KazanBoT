import copy
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from xml.etree import ElementTree

import changes
import database
from schedule import TZ

MONDAY = datetime(2026, 12, 28, 9, 0, tzinfo=TZ)
DAYS = ("Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba")


def lesson(time="17:30", title="Tajvid amaliy"):
    return {"time": time, "title": title, "source": "kiu", "uni": "uz.do-kazankiu.ru"}


def week(holidays=(), **lessons):
    result = []
    for name in DAYS:
        day = {"day": name, "lessons": lessons.get(name, [])}
        if name in holidays:
            day["holiday"] = {"name": "Qishki dam olish", "note": ""}
        result.append(day)
    return result


class ChangeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.snaps, self.claims, self.sent, self.fail = {}, set(), [], False
        changes._seen.clear()

        async def get(tid, day):
            return copy.deepcopy(self.snaps.get(day))

        async def save(tid, day, lang, sources, data):
            self.snaps[day] = {"lang": lang, "sources": sources, "data": copy.deepcopy(data)}

        async def claim(tid, kind, key):
            fresh = key not in self.claims
            self.claims.add(key)
            return fresh

        async def release(tid, kind, key):
            self.claims.discard(key)

        for name, fake in (("get_schedule_snapshot", get), ("save_schedule_snapshot", save),
                           ("claim_notification", claim), ("release_notification", release)):
            patcher = patch.object(database, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def check(self, data, now=MONDAY, lang="uz"):
        async def send(text, lessons):
            if self.fail:
                raise RuntimeError("tarmoq")
            self.sent.append((text, lessons))

        self.sent.clear()
        cached = {"data": data, "lang": "uz", "site_ages": {"kiu": 5}}
        return await changes.check_changes(7, lang, cached, now, True, False, send)

    async def test_lesson_added_later_this_week(self):
        """2026-12-28: dushanba kuni chorshanbaga (avval «Qishki dam olish») dars qo'shildi."""
        self.assertEqual(await self.check(week(["Chorshanba"], Seshanba=[lesson()])), 0)
        new = week(Seshanba=[lesson()], Chorshanba=[lesson("18:45", "Aqiyda amaliy")])
        self.assertEqual(await self.check(new), 1)
        text, lessons = self.sent[0]
        self.assertTrue(text.startswith("🔄 <b>Jadval o‘zgardi</b> (Chorshanba: 30.12.2026)"), text)
        self.assertIn("Aqiyda amaliy", text)
        self.assertNotIn("Tajvid", text)
        self.assertEqual(len(lessons), 1)
        ElementTree.fromstring("<r>" + text + "</r>")
        # Qayta tekshiruvda, qayta ishga tushganda va ertasi kuni takrorlanmaydi
        self.assertEqual(await self.check(new), 0)
        changes._seen.clear()
        self.assertEqual(await self.check(new), 0)
        self.assertEqual(await self.check(new, MONDAY + timedelta(days=1)), 0)

    async def test_several_days_make_one_message(self):
        await self.check(week(Dushanba=[lesson()]))
        full = week(**{name: [lesson("20:00", "Fiqh")] for name in DAYS[1:]}, Dushanba=[lesson()])
        self.assertEqual(await self.check(full), 1)
        text = self.sent[0][0]
        self.assertEqual(text.count("🔄"), 6)
        self.assertEqual(text.count("Saytdagi jadval o‘zgargani"), 1)
        self.assertIn("Ertangi jadval", text)
        self.assertIn("Yakshanba: 03.01.2027", text)

    async def test_long_change_is_split(self):
        await self.check(week())
        many = {name: [lesson(f"{h}:00", f"Fan {h} " + "x" * 150) for h in range(12, 18)] for name in DAYS}
        self.assertGreater(await self.check(week(**many)), 1)
        self.assertTrue(all(len(text) <= 4096 for text, _ in self.sent))
        self.assertEqual(sum(text.count("🔄") for text, _ in self.sent), 7)

    async def test_lesson_returning_on_another_day_is_reported(self):
        with_lesson = week(Payshanba=[lesson()])
        await self.check(week())
        self.assertEqual(await self.check(with_lesson), 1)
        self.assertEqual(await self.check(week(), MONDAY + timedelta(days=1)), 1)
        self.assertEqual(await self.check(with_lesson, MONDAY + timedelta(days=2)), 1)

    async def test_failed_message_is_retried(self):
        await self.check(week())
        new = week(Payshanba=[lesson()])
        self.fail = True
        with self.assertRaises(RuntimeError):
            await self.check(new)
        self.fail = False
        self.assertEqual(await self.check(new), 1)

    async def test_database_error_on_later_day_keeps_earlier_change(self):
        """Seshanba va chorshanba o'zgardi; chorshanbani o'qishda baza uzildi — keyingi safar ikkalasi ham keladi."""
        await self.check(week())
        new = week(Seshanba=[lesson()], Chorshanba=[lesson("18:45", "Fiqh")])
        real_get = database.get_schedule_snapshot

        async def broken(tid, day):
            if day == MONDAY.date() + timedelta(days=2):
                raise ConnectionError("baza uzildi")
            return await real_get(tid, day)

        with patch.object(database, "get_schedule_snapshot", broken):
            with self.assertRaises(ConnectionError):
                await self.check(new)
        self.assertEqual(self.sent, [])
        self.assertEqual(await self.check(new), 1)
        self.assertIn("Seshanba", self.sent[0][0])
        self.assertIn("Chorshanba", self.sent[0][0])

    async def test_past_days_and_new_week_are_silent(self):
        thursday = MONDAY + timedelta(days=3)
        await self.check(week(Dushanba=[lesson()]), thursday)
        self.assertEqual(await self.check(week(), thursday), 0)
        next_monday = MONDAY + timedelta(days=7)
        self.assertEqual(await self.check(week(Dushanba=[lesson()]), next_monday), 0)

    async def test_missing_day_and_russian(self):
        await self.check(week(Juma=[lesson()]), lang="ru")
        self.assertEqual(await self.check([], lang="ru"), 1)
        self.assertIn("Расписание изменилось</b> (Пятница: 01.01.2027)", self.sent[0][0])
