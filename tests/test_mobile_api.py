import unittest
from datetime import date, datetime, timedelta

import mobile_api as api
from schedule import TZ

DEADLINES = """<div><p>1-oraliq nazorati:</p>1.Onlayn Test: 30-noyabr, 1- dekabr<br>2.Jonli imtihon: 2-7-dekabr<br>
3.Qayta topshirish 8-12 dekabr.<br>2-oraliq nazorati:<br>1.Onlayn Test: 14-15-fevral<br>3.Qayta topshirish 23-27 fevral
<br>Yakuniy Nazorat:<br>1.Onlayn Test 30-31-may<br>2. Jonli Imtihon: 1-14-iyun<br>7.Arab tili 1- noyabrdan may oyigacha</div>"""
EXAMS = """<div class="exam-results-section"><h4>Oraliq nazorat</h4><table class="exam-results-table"><tr><th>#</th></tr>
<tr><td>1</td><td>Aqiyda</td><td>1-kurs</td><td>88 / 100</td><td>80</td><td>24.11.2026 14:17</td><td>O'tdi</td></tr></table></div>
<div class="exam-results-section"><h4>Yakuniy imtihon</h4>Hozircha natija yo'q</div>"""


def lesson(time, title, site="uz"):
    return {"site": site, "time": time, "title": title, "teacher": ""}


def day(*lessons, holiday=None):
    return {"lessons": list(lessons), "holiday": holiday, "marks": []}


class ParserTests(unittest.TestCase):
    def test_deadlines(self):
        rows = api.parse_deadlines(DEADLINES, date(2026, 12, 30))
        self.assertEqual([(r["control"], r["kind"], r["from"], r["to"]) for r in rows], [
            ("1", "test", "2026-11-30", "2026-12-01"), ("1", "oral", "2026-12-02", "2026-12-07"),
            ("1", "retake", "2026-12-08", "2026-12-12"), ("2", "test", "2027-02-14", "2027-02-15"),
            ("2", "retake", "2027-02-23", "2027-02-27"), ("final", "test", "2027-05-30", "2027-05-31"),
            ("final", "oral", "2027-06-01", "2027-06-14"),
        ])
        self.assertEqual(api.parse_deadlines(DEADLINES, date(2027, 2, 1))[3]["from"], "2027-02-14")

    def test_exams(self):
        sections = api.parse_exams(EXAMS)
        self.assertEqual(sections[0]["items"][0]["score"], "88 / 100")
        self.assertEqual(sections[1]["items"], [])

    def test_broken_page_keeps_others(self):
        data = api.build_results({"practical-lessons": "<p>x</p>", "exam-results": EXAMS, "lesson-deadlines": None}, date(2027, 1, 1))
        self.assertIsNone(data["practical"])
        self.assertIsNone(data["deadlines"])
        self.assertEqual(len(data["exams"]), 2)


class ChangeTests(unittest.TestCase):
    now = datetime(2027, 1, 11, 16, 0, tzinfo=TZ)

    def test_moved_added_removed_holiday(self):
        old = {"2027-01-10": day(lesson("10:00", "O'tgan")), "2027-01-11": day(lesson("20:00", "Tafsir")),
               "2027-01-13": day(lesson("18:45", "Fiqh")), "2027-01-14": day()}
        new = {"2027-01-11": day(lesson("20:30", "Tafsir")), "2027-01-13": day(lesson("18:45", "Hadis")),
               "2027-01-14": day(holiday="Ta'til"), "2027-01-20": day(lesson("17:30", "Yangi hafta"))}
        found = dict(api.find_changes(old, new, self.now))
        self.assertEqual(found[date(2027, 1, 11)]["moved"], [{"time": "20:30", "title": "Tafsir", "from": "20:00"}])
        self.assertEqual(found[date(2027, 1, 13)]["changed"], [{"time": "18:45", "title": "Hadis", "from": "Fiqh"}])
        self.assertEqual(found[date(2027, 1, 13)]["removed"], [])
        self.assertEqual(found[date(2027, 1, 13)]["added"], [])
        self.assertEqual(found[date(2027, 1, 14)]["holiday"], "Ta'til")
        self.assertNotIn(date(2027, 1, 20), found)   # birinchi marta ko'rilgan hafta — o'zgarish emas
        self.assertEqual(len(found), 3)

    def test_nothing_changed(self):
        same = {"2027-01-11": day(lesson("20:00", "Tafsir"))}
        self.assertEqual(api.find_changes(same, same, self.now), [])

    def test_week_covers_all_days(self):
        days = api._week_days([{"day": "Dushanba", "lessons": [
            {"time": "17:30", "title": "Aqiyda amaliy - Karimov A.", "course": "Aqiyda", "teacher": "", "status": "upcoming"}
        ]}], date(2027, 1, 11), "uz")
        self.assertEqual(len(days), 7)
        item = days["2027-01-11"]["lessons"][0]
        self.assertEqual((item["time"], item["end"]), ("17:30", None))
        self.assertTrue(item["start"].startswith("2027-01-11T17:30:00+05:00"))


if __name__ == "__main__":
    unittest.main()
