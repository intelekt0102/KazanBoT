"""Synthetic portal snapshots. No university credentials or network calls."""
from datetime import datetime
import unittest
from unittest.mock import patch

import changes
import mobile_api as api
import moodle_portal as moodle
import schedule

NOW = datetime(2027, 1, 11, 10, tzinfo=schedule.TZ)
DAY = NOW.date().isoformat()
CARD = """<div class="weekly-schedule"><section class="ws-day">
<span class="ws-day-name">11.01.2027 · Dushanba</span>
<div class="ws-lesson"><span class="ws-time">17:30</span>
<b class="ws-title">Seminar</b><span class="ws-course">Mantiq</span>
<span class="ws-teacher">Ustoz A</span></div></section></div>"""
EMPTY = "BEGIN:VCALENDAR\nEND:VCALENDAR"


class ScheduleTests(unittest.TestCase):
    def test_course_replaced_at_same_time(self):
        first, second = [schedule.parse_schedule(CARD.replace("Mantiq", name)) for name in ("Mantiq", "Balog‘at")]
        old, new = [api._week_days(week, NOW.date(), "uz") for week in (first, second)]
        diff = api.find_changes(old, new, NOW)[0][1]
        self.assertEqual(diff["changed"][0]["title"], "Balog‘at — Seminar")
        self.assertEqual(diff["changed"][0]["from"], "Mantiq — Seminar")
        self.assertFalse(diff["moved"])
        self.assertNotEqual(old[DAY]["lessons"][0]["id"], new[DAY]["lessons"][0]["id"])
        bot = changes.diff_day(changes.day_snapshot(first[0]), changes.day_snapshot(second[0]), NOW.date(), NOW)
        self.assertEqual(bot["changed"][0][1]["title"], "Balog‘at — Seminar")
        self.assertIn("Mantiq", schedule.format_lesson(first[0]["lessons"][0]))

    def test_old_bot_snapshot_does_not_trigger_mass_changes(self):
        new = changes.day_snapshot(schedule.parse_schedule(CARD)[0])
        old = changes.day_snapshot(schedule.parse_schedule(CARD)[0])
        del old["lessons"][0]["course"]
        self.assertIsNone(changes.diff_day(old, new, NOW.date(), NOW))

    def test_missing_title_uses_course_and_day_label_can_move(self):
        html = CARD.replace("Seminar", "").replace("Dushanba", "Понедельник")
        day = schedule.parse_schedule(html)[0]
        self.assertEqual(day["lessons"][0]["title"], "Mantiq")
        self.assertEqual(schedule.day_index(day["day"]), 0)
        self.assertEqual(schedule.course_title("Mantiq amaliy", "Mantiq"), "Mantiq amaliy")

    def test_unreadable_day_or_lesson_is_not_empty(self):
        for key in ["Dushanba", "ws-lesson", "17:30"]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                schedule.parse_schedule(CARD.replace(key, "unknown"))
        self.assertEqual(schedule.parse_schedule('<div class="weekly-schedule"><div class="ws-empty"></div></div>'), [])

    def test_holiday_does_not_hide_other_platform(self):
        uz = {"site": "uz", "days": {DAY: {"holiday": "Ta’til", "marks": [], "lessons": []}}}
        ru = {"site": "ru", "days": api._week_days(schedule.parse_schedule(CARD), NOW.date(), "ru")}
        for accounts in [[uz, ru], [ru, uz]]:
            merged = api._combined_days(accounts, NOW.date(), "uz")[DAY]
            self.assertIsNone(merged["holiday"])
            self.assertEqual(merged["marks"], ["UZ · Ta’til"])
            self.assertEqual(merged["lessons"][0]["title"], "Mantiq — Seminar")
        self.assertEqual(api._combined_days([uz], NOW.date(), "uz")[DAY]["holiday"], "Ta’til")

    def test_platform_coverage_and_notes(self):
        ru = {"site": "ru", "days": api._week_days([], NOW.date(), "ru")}
        ru["days"][DAY]["marks"] = ["Праздник"]
        uz = {"site": "uz", "days": {DAY: {"holiday": None, "marks": [], "lessons": [], "stale": True}}}
        days = api._combined_days([uz, ru], NOW.date(), "uz")
        self.assertEqual(days[DAY]["perSite"], {"ru": {"marks": ["Праздник"], "stale": False},
                                               "uz": {"marks": [], "stale": True}})
        self.assertEqual(days["2027-01-12"]["perSite"], {"ru": {"marks": [], "stale": False}})

    def test_daily_explanations_reach_mobile_and_refresh_without_lesson_changes(self):
        page = """<div class="weekly-schedule">
        <div class="ws-day ws-day-holiday"><span class="ws-day-name">Dushanba</span>
        <span class="ws-holiday-name">Qishki ta’til</span>
        <span class="ws-holiday-note">Onlayn darslar bo‘lmaydi</span></div>
        <div class="ws-day ws-day-empty"><span class="ws-day-name">Seshanba</span>
        <div class="ws-no-lesson">Dars yo‘q</div></div></div>"""
        days = api._week_days(schedule.parse_schedule(page), NOW.date(), "uz")
        merged = api._combined_days([{"site": "uz", "days": days}], NOW.date(), "uz")
        self.assertEqual(merged[DAY]["holiday"], "Qishki ta’til")
        self.assertEqual(merged[DAY]["perSite"]["uz"]["marks"], ["Onlayn darslar bo‘lmaydi"])
        self.assertEqual(merged["2027-01-12"]["perSite"]["uz"]["marks"], ["Dars yo‘q"])
        with patch.object(api, "_now", return_value=NOW):
            plan = api._plan(days)
            days[DAY]["marks"].clear()
            self.assertNotEqual(plan, api._plan(days))

    def test_teacher_and_end_time_refresh_phones(self):
        with patch.object(api, "_now", return_value=NOW):
            for field in ("teacher", "course", "end"):
                days = api._week_days(schedule.parse_schedule(CARD), NOW.date(), "uz")
                plan = api._plan(days)
                days[DAY]["lessons"][0][field] = "changed"
                self.assertNotEqual(plan, api._plan(days))

    def test_group_link_and_short_name(self):
        html = '<a href="/course/view.php?lang=ru&amp;id=416#week">Группа № 2077</a>'
        self.assertEqual(moodle.find_group_courses(html), [{"id": 416, "name": "Группа 2077"}])
        data = [{"data": {"courses": [{"id": 234, "fullname": "New", "shortname": "Guruh 456"}]}}]
        self.assertEqual(moodle.group_courses_from_ajax(data)[0]["id"], 234)

    def test_partial_or_broken_calendar_is_not_a_cancellation(self):
        for broken in ["<html>maintenance</html>", "BEGIN:VCALENDAR", moodle.MoodleError("offline")]:
            with patch.object(moodle, "fetch_ics_sync", side_effect=[EMPTY, broken]), self.assertRaises(moodle.MoodleError):
                moodle.fetch_events_sync(["one@example.org", "two@example.org"], NOW)
        with patch.object(moodle, "fetch_ics_sync", side_effect=[EMPTY, moodle.MoodleError("offline")]):
            self.assertEqual(moodle.fetch_events_sync(["one@example.org", "uz#holiday@example.org"], NOW), [])


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_discovery_timestamp(self):
        old = {"calendar_ids": ["old"], "found_at": "broken"}
        info = {"calendar_ids": ["new"], "groups": [{"name": "Guruh 2"}]}
        with (patch.object(api, "_now", return_value=NOW),
              patch.object(moodle, "discover", return_value=info),
              patch.object(moodle, "fetch_events", return_value=[])):
            _, updated = await api.fetch_ru("u", "p", "uz", old)
            self.assertEqual(updated["calendar_ids"], ["new"])


class ResultChanges(unittest.TestCase):
    def test_reordered_exam_columns_and_optional_fields(self):
        html = """<section class="exam-results-section"><h3>Yangi semestr</h3>
        <table class="exam-results-table"><tr><th>Ball</th><th>Guruh</th><th>Fan nomi</th><th>Holat</th></tr>
        <tr><td>87</td><td>23</td><td>Yangi fan</td><td>O‘tdi</td></tr></table></section>"""
        row = api.parse_exams(html)[0]["items"][0]
        self.assertEqual(row, dict(name="Yangi fan", score="87", state="O‘tdi", date="", need=""))

    def test_unknown_page_cannot_be_mistaken_for_no_exams(self):
        data = api.build_results({"exam-results": "<form>login</form>", "lesson-deadlines": "<h1>Oops</h1>"}, NOW.date())
        self.assertIsNone(data["exams"])
        self.assertIsNone(data["deadlines"])

    def test_deadlines_with_new_numbering_and_inline_markup(self):
        html = "<p>3–oraliq nazorat</p><b>10) Onlayn test</b>: 2–5 fevral<br>Jonli imtihon 7 fevral"
        rows = api.parse_deadlines(html, NOW.date())
        self.assertEqual([(r["control"], r["kind"], r["to"]) for r in rows],
                         [("3", "test", "2027-02-05"), ("3", "oral", "2027-02-07")])


class Compatibility(unittest.TestCase):
    def test_legacy_phone_receives_course_change_without_changed_field(self):
        change = dict(removed=[], added=[], moved=[], holiday=None,
                      changed=[{"title": "Tarix", "time": "17:30", "from": "Mantiq"}])
        result = api._legacy_changes([change])[0]
        self.assertNotIn("changed", result)
        self.assertEqual(result["added"], [{"title": "Tarix", "time": "17:30"}])
        self.assertEqual(result["removed"], [{"title": "Mantiq", "time": "17:30"}])

    def test_login_form_stays_on_configured_portal(self):
        html = '<form id="login" action="https://other.example/"><input type="password"></form>'
        with self.assertRaises(moodle.MoodleError):
            moodle.parse_login_form(html)
        self.assertNotIn("https://other.example/", api.portal_http._candidate_actions(html, "uz"))
        same = html.replace("https://other.example/", "/signin")
        self.assertEqual(moodle.parse_login_form(same)[0], moodle.BASE_URL + "/signin")

    def test_partial_day_with_unrecognized_lesson_card_is_rejected(self):
        extra = '<div class="ws-day"><b class="ws-day-name">Seshanba</b><i>15:30 Tarix</i></div>'
        with self.assertRaises(ValueError):
            schedule.parse_schedule(CARD.replace("</section>", "</section>" + extra))
