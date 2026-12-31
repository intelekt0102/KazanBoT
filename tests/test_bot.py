"""Offline checks. Never start polling or contact university sites."""

import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from aiogram.types import Update

with patch.dict(os.environ, BOT_TOKEN="123456:offline", OWNER_ID="1"):
    import main
import access
import database
import moodle_portal
import portal
import schedule
import scheduler
import service

NOW = datetime(2026, 12, 25, 17, 30, tzinfo=schedule.TZ)
LESSON = dict(title="Tajvid", time="17:30", status="live", lesson_id="a")


def friday(*lessons):
    return [{"day": "Juma", "lessons": list(lessons)}]


class ScheduleTests(unittest.TestCase):
    def test_annual_grant_and_renewal(self):
        self.assertTrue(access.is_period("1y"))
        self.assertEqual(access.period_label("1y", "ru"), "1 год")
        leap = NOW.replace(year=2028, month=2, day=29)
        self.assertEqual(
            access.compute_until("1y", NOW, leap), leap.replace(year=2029, day=28)
        )
        self.assertEqual(
            access.compute_until("1y", NOW, NOW - timedelta(days=1)),
            NOW.replace(year=2027),
        )
        self.assertIsNone(access.compute_until("life", NOW))

    def test_admin_button(self):
        buttons = [
            b.callback_data
            for row in main.approval_keyboard(7).inline_keyboard
            for b in row
        ]
        self.assertIn("grant:7:1y", buttons)
        self.assertIn("grant:7:life", buttons)

    def test_next_lesson(self):
        later = dict(LESSON, time="18:45")
        for when in (NOW, NOW + timedelta(seconds=30)):
            result = schedule.find_next_lesson(
                friday(LESSON, dict(LESSON, time="17:31", status="past"), later), when
            )
            self.assertEqual(result[1], later)

    def test_no_start_for_past(self):
        self.assertEqual(
            scheduler.start_candidates(friday(dict(LESSON, status="past")), NOW), []
        )

    def test_early_open_is_not_start(self):
        early = NOW - timedelta(minutes=25)
        self.assertEqual(schedule.lesson_state(LESSON, early)["state"], "open")
        self.assertEqual(scheduler.start_candidates(friday(LESSON), early), [])
        self.assertEqual(len(scheduler.start_candidates(friday(LESSON), NOW)), 1)
        self.assertFalse(
            scheduler.start_candidates(friday(LESSON), NOW + timedelta(minutes=11))
        )

    def test_unknown_markup(self):
        for inner in ("<aside>?</aside>", '<div class="ws-day">?</div>'):
            with self.assertRaises(ValueError):
                schedule.parse_schedule(f'<div class="weekly-schedule">{inner}</div>')

    def test_empty_and_holiday(self):
        self.assertEqual(
            schedule.parse_schedule(
                '<div class="weekly-schedule"><i class="ws-empty"></i></div>'
            ),
            [],
        )
        days = schedule.parse_schedule("""<div class="weekly-schedule"><div class="ws-day ws-day-holiday">
            <span class="ws-day-name">Juma</span><span class="ws-holiday-name">Imtihon</span>
            <div class="ws-lesson"></div></div></div>""")
        self.assertEqual(days[0]["lessons"], [])
        self.assertEqual(days[0]["holiday"]["name"], "Imtihon")

    def test_simultaneous_lessons(self):
        days = friday(LESSON, dict(LESSON, lesson_id="b"))
        due = schedule.lessons_due(days, NOW, 10)
        self.assertEqual(len({x["key"] for x in due}), 2)
        self.assertEqual(
            len({x["key"] for x in scheduler.start_candidates(days, NOW)}), 2
        )

    def test_calendar_in_tashkent(self):
        ics = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:abc
DTSTART;TZID=Europe/Moscow:20261223T153000
DTEND;TZID=Europe/Moscow:20261223T165000
SUMMARY:Fiqh
RRULE:FREQ=DAILY;COUNT=3
EXDATE;TZID=Europe/Moscow:20261224T153000
END:VEVENT
END:VCALENDAR"""
        events = moodle_portal.parse_ics(
            ics, NOW - timedelta(days=5), NOW + timedelta(days=1)
        )
        self.assertEqual([e["start"].day for e in events], [23, 25])
        self.assertEqual(events[-1]["start"], NOW)
        self.assertEqual(events[-1]["end"], NOW + timedelta(minutes=80))

    def test_schedule_links_only(self):
        url = "https://do-kazankiu.ru/mod/page/view.php?id=1712"
        for lesson, expected in [
            (LESSON, "https://uz.do-kazankiu.ru/uz/profile/lesson-schedule"),
            (dict(LESSON, source="moodle", portal_url=url), url),
        ]:
            keys = scheduler._lesson_keyboard(lesson, "uz").inline_keyboard
            self.assertEqual([b.url for row in keys for b in row], [expected])

    def test_next_week_after_login(self):
        with (
            patch.object(portal, "sync_playwright") as playwright,
            patch.object(portal, "wait_for_schedule", side_effect=[False, True]),
        ):
            chromium = playwright.return_value.__enter__.return_value.chromium
            page = chromium.launch.return_value.new_context.return_value.new_page.return_value
            portal.get_portal_schedule_sync("demo", "dummy", week=1)
            self.assertEqual(
                page.goto.call_args.args[0], portal.get_schedule_url("uz", 1)
            )

    def test_both_portals_in_one_day(self):
        moodle = dict(
            LESSON,
            source="moodle",
            time="17:00–18:20",
            portal_url="https://do-kazankiu.ru/mod/page/view.php?id=1712",
        )
        merged = service.merge_schedules(
            friday(LESSON), friday(moodle), label_sources=True
        )
        self.assertEqual(
            [x["time"] for x in merged[0]["lessons"]], ["17:00–18:20", "17:30"]
        )
        buttons = main.site_keyboard(merged, "uz").inline_keyboard
        self.assertEqual(
            [row[0].url for row in buttons],
            [portal.get_schedule_url(), moodle["portal_url"]],
        )

    def test_languages_and_digest(self):
        self.assertEqual(main.LANGUAGES["uz"].keys(), main.LANGUAGES["ru"].keys())
        self.assertEqual(scheduler.DIGEST_FROM_HOUR, 7)


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.finish = self.enterContext(patch.object(database, "finish_delivery"))
        for name in (
            "_done",
            "_marks_checked",
            "_site_open",
            "_mark_retries",
            "_backoff",
            "_start_checked",
        ):
            if hasattr(scheduler, name):
                getattr(scheduler, name).clear()

    async def test_group_ignored(self):
        update = Update.model_validate(
            {
                "update_id": 99,
                "message": {
                    "message_id": 12,
                    "date": int(NOW.timestamp()),
                    "chat": {"id": -123, "type": "group"},
                    "from": {"id": 555, "is_bot": False, "first_name": "Test"},
                    "text": "/today",
                },
            },
            context={"bot": main.bot},
        )
        with (
            patch.object(main, "handle_returning_user", return_value=False),
            patch.object(main, "get_approved_lang", return_value="uz"),
            patch.object(main, "leave_flow"),
            patch.object(main, "send_schedule_to_user") as send,
        ):
            await main.dp.feed_update(main.bot, update)
            send.assert_not_awaited()
            private = update.message.chat.model_copy(
                update={"id": 555, "type": "private"}
            )
            message = update.message.model_copy(update={"chat": private})
            await main.dp.feed_update(
                main.bot, update.model_copy(update={"message": message})
            )
            send.assert_awaited_once()

    async def test_retry_database_then_deduplicate(self):
        async def send():
            await scheduler.send_due_reminders(
                None, 7, "uz", friday(LESSON), NOW - timedelta(minutes=5), 10
            )

        with (
            patch.object(
                database,
                "claim_lesson_batch",
                side_effect=[TimeoutError(), {"claimed"}],
            ),
            patch.object(scheduler, "send_reminder") as deliver,
        ):
            with self.assertRaises(TimeoutError):
                await send()
            await send()
            await send()
            deliver.assert_awaited_once()

    async def test_retry_precheck_once(self):
        days = friday(LESSON)
        with patch.object(
            scheduler, "_fresh_for_start", return_value=(days, False)
        ) as refresh:
            for seconds in (180, 150, 120, 90, 60, 30):
                await scheduler.check_site_before_lessons(
                    7, "uz", days, NOW - timedelta(seconds=seconds), {3}
                )
            self.assertEqual(refresh.await_count, 2)

    async def test_keep_cache(self):
        cached = dict(data=friday(LESSON), same_week=True, lang="uz", age_minutes=2)
        with (
            patch.object(service, "_load_kiu_cached", return_value=cached),
            patch.object(
                database,
                "get_student_credentials",
                return_value=dict(username="x", password="x"),
            ),
            patch.object(
                service,
                "get_portal_schedule",
                return_value='<div class="weekly-schedule">?</div>',
            ),
            patch.object(database, "save_student_schedule") as save,
            patch.object(service.logger, "exception"),
        ):
            self.assertEqual(
                await service._kiu_schedule(7, "uz", True, 5),
                (cached["data"], True, True),
            )
            save.assert_not_awaited()

    async def test_batch_retry_then_only_one_start_message(self):
        days = friday(LESSON, dict(LESSON, lesson_id="b", title="Fiqh"))
        keys = {item["key"] for item in scheduler.start_candidates(days, NOW)}
        with (
            patch.object(
                database, "claim_lesson_batch", side_effect=[TimeoutError(), keys]
            ),
            patch.object(scheduler, "_send") as deliver,
        ):
            with self.assertRaises(TimeoutError):
                await scheduler.send_started_lessons(None, 7, "uz", days, NOW)
            for _ in range(2):
                await scheduler.send_started_lessons(None, 7, "uz", days, NOW)
            deliver.assert_awaited_once()
            for title in ("Tajvid", "Fiqh"):
                self.assertIn(title, deliver.await_args.args[2])

    async def test_telegram_retry(self):
        days = friday(LESSON)
        with (
            patch.object(database, "claim_lesson_batch", return_value={"claimed"}),
            patch.object(database, "release_notification") as release,
            patch.object(
                scheduler, "_send", side_effect=[TimeoutError(), None]
            ) as deliver,
            patch.object(scheduler.logger, "exception"),
        ):
            for _ in range(3):
                await scheduler.send_due_reminders(
                    None, 7, "uz", days, NOW - timedelta(minutes=3), 10
                )
            self.assertEqual(deliver.await_count, 2)
            release.assert_awaited_once()

    async def test_digest_retry(self):
        target = dict(
            telegram_id=7,
            language="uz",
            reminders_enabled=False,
            morning_digest=True,
            start_alerts=False,
        )
        with (
            patch.object(scheduler, "refresh_moodle_calendar"),
            patch.object(scheduler, "load_cached_schedule", return_value=dict(
                data=friday(LESSON), same_week=True, lang="uz", age_minutes=2)),
            patch.object(
                database, "claim_notification", side_effect=[TimeoutError(), True]
            ),
            patch.object(scheduler, "send_digest") as digest,
        ):
            morning = NOW.replace(hour=7, minute=0)
            with self.assertRaises(TimeoutError):
                await scheduler.process_user(None, target, morning)
            for _ in range(2):
                await scheduler.process_user(None, target, morning)
            digest.assert_awaited_once()

    async def test_no_stale_open_note(self):
        days = friday(LESSON)
        with (
            patch.object(
                scheduler, "get_student_schedule_data", return_value=(days, True, True)
            ),
            patch.object(scheduler, "failed_sites", return_value=[service.UNI1_LABEL]),
        ):
            await scheduler.check_site_before_lessons(
                7, "uz", days, NOW - timedelta(minutes=3), {3}
            )
            self.assertFalse(scheduler._site_open)
            self.assertFalse(scheduler._marks_checked)

    async def test_separate_checks_when_enabled(self):
        days = friday(LESSON)
        with patch.object(
            scheduler, "_fresh_for_start", return_value=(days, True)
        ) as refresh:
            for minutes in (10, 9, 3, 2):
                await scheduler.check_site_before_lessons(
                    7, "uz", days, NOW - timedelta(minutes=minutes), {3, 10}
                )
            self.assertEqual(refresh.await_count, 2)
            self.assertTrue(all(scheduler._site_open.values()))

    async def test_expiry_marked_only_after_send(self):
        row = dict(telegram_id=7, language="uz", access_until=NOW)
        with (
            patch.object(database, "users_to_warn", return_value=[row]),
            patch.object(database, "mark_expiry_warned") as mark,
            patch.object(database, "expire_due_users", return_value=[]),
            patch.object(main.bot, "send_message", side_effect=[TimeoutError(), None]),
            patch.object(main.logger, "warning"),
        ):
            await main.check_access_expiry()
            mark.assert_not_awaited()
            await main.check_access_expiry()
            mark.assert_awaited_once_with(7, NOW)
