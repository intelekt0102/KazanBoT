import unittest
from datetime import timedelta
from unittest.mock import AsyncMock, patch
from xml.etree import ElementTree

import changes
import database
import monitoring as mon
import schedule
from tests.test_bot import LESSON, NOW, friday, main

HTML = """
<div class="pl-mand">
<div class="pl-mand-sub">14.12.2026 – 31.01.2027. Shartlar</div>
<table class="pl-table">
<tr><td class="pl-subject"><b>Fiqh</b></td>
<td>70%</td><td>2</td><td>2</td><td>2</td><td>0</td><td>0</td><td>Bajarildi</td></tr>
<tr><td class="pl-subject"><b>Arab tili &amp; nahv</b><small>Kitob</small><ul class="pl-sessions">
<li><span class="pl-date">26.12.2026 17:30</span><span class="pl-badge-planned">Rejada</span></li>
</ul></td>
<td>80%</td><td>7</td><td>6</td><td><b>4</b><div class="pl-bar"></div></td><td>2</td><td>2</td><td>Jarayonda</td></tr>
</table></div>
<div class="pl-stats">
<div class="pl-stat pl-pct"><b>50%</b></div>
<div class="pl-stat pl-passed"><b>1</b></div>
<div class="pl-stat pl-failed"><b>0</b></div>
<div class="pl-stat pl-nowork"><b>1</b></div>
</div>
<table class="pl-table"><tr><td>1</td><td class="pl-subject"><b>Fiqh</b>
<ul class="pl-sessions"><li><span class="pl-date">25.12.2026 18:45</span>
<span class="resut-badge badge-light-success">✓ O'tdi</span><span class="pl-lesson">Fiqh</span></li>
<li><span class="pl-date">26.12.2026 18:45</span>
<span class="resut-badge pl-badge-planned">Rejalashtirilgan</span></li></ul></td></tr></table>
"""


class FormatTests(unittest.TestCase):
    def test_report(self):
        report = mon.parse_report(HTML)
        self.assertEqual(len(report.passed), 1)
        self.assertEqual(report.period, "14.12.2026 – 31.01.2027")
        for lang, phrase in [("uz", "Yana 2 ta kerak"), ("ru", "Нужно ещё 2")]:
            page = mon.report_pages(report, lang, False)[0]
            ElementTree.fromstring("<root>" + page + "</root>")
            self.assertIn("50%", page)
            self.assertIn("26.12.2026 · 17:30", page)
            self.assertIn(phrase, page)
            self.assertLess(page.index("Arab tili &amp; nahv"), page.index("Fiqh"))
            self.assertNotIn("Kitob", page)
            self.assertIn("⚠️", page)
            self.assertIn(mon.LABELS[lang]["button"], main.MENU_LABELS)
            self.assertIn("/monitor", main.LANGUAGES[lang]["help_text"])

    def test_invalid_html(self):
        with self.assertRaises(ValueError):
            mon.parse_report("<form>Login</form>")

    def test_incomplete_journal_disables_opt_in(self):
        result = mon.parse_report(HTML.replace("badge-light-success", "other"))
        self.assertIsNone(result.passed)
        self.assertEqual(len(mon.keyboard("uz", False, False).inline_keyboard), 1)

    def test_unconfirmed_duration(self):
        def render(minutes, lesson=LESSON):
            return schedule.format_lesson(
                lesson, show_status=True, now=NOW + timedelta(minutes=minutes)
            )

        self.assertIn("Saytda", render(-20))
        self.assertIn("Jadval bo‘yicha", render(30))
        self.assertNotIn("mumkin", render(74))
        self.assertIn("mumkin", render(75))
        self.assertIn("Tugagan", render(165))
        self.assertIn("mumkin", render(85, dict(LESSON, stale=True)))
        self.assertNotIn(
            "mumkin", render(149, dict(LESSON, title="Arab tili 2 ta dars ketma ket"))
        )
        self.assertIn(
            "mumkin", render(150, dict(LESSON, title="Arab tili 2 ta dars ketma ket"))
        )
        moodle = dict(LESSON, source="moodle", time="17:30–18:50", uni="do-kazankiu.ru")
        self.assertIn("do-kazankiu.ru", render(75, moodle))
        self.assertNotIn("Moodle", render(75, moodle))
        self.assertIn("Jadval bo‘yicha", render(75, moodle))
        self.assertIn("Tugagan", render(80, moodle))

    def test_overlap_only_when_known(self):
        self.assertFalse(schedule.overlap_note([LESSON, {"time": "18:00"}]))
        self.assertIn(
            "18:45",
            schedule.overlap_note([{"time": "17:30–18:50"}, {"time": "18:45"}]),
        )
        self.assertFalse(
            schedule.overlap_note([{"time": "17:30–18:45"}, {"time": "18:45"}])
        )
        self.assertIn("17:30", schedule.overlap_note([LESSON, LESSON], "ru"))

    def test_paging(self):
        blocks = schedule.schedule_blocks(
            friday(*[dict(LESSON, title="A & B <C>" * 24)] * 30)
        )
        pages = schedule.message_pages(blocks)
        self.assertGreater(len(pages), 1)
        for page in pages:
            self.assertLessEqual(len(page), 3500)
            ElementTree.fromstring("<root>" + page + "</root>")
        self.assertEqual("".join(pages).count("<blockquote>"), 30)

    def test_moved_lesson_html(self):
        change = {
            "moved": [
                (dict(LESSON, source="kiu"), dict(LESSON, time="18:45", source="kiu"))
            ],
            "added": [],
            "removed": [],
            "holiday": None,
        }
        body = changes.format_changes(change, "uz", "today", "Juma")
        ElementTree.fromstring("<root>" + body + "</root>")
        self.assertIn("17:30", body)
        self.assertIn("18:45", body)
        self.assertIn("Tajvid", body)


class AlertTests(unittest.IsolatedAsyncioTestCase):
    async def test_opt_in_uses_baseline(self):
        message = AsyncMock()
        result = mon.parse_report(HTML)
        with (
            patch.object(mon, "read_report", return_value=result),
            patch.object(database, "journal_enabled", return_value=False),
            patch.object(database, "enable_journal", return_value=True) as enable,
        ):
            await mon.show(message, 7, "uz")
            enable.assert_not_awaited()
            await mon.show(message, 7, "uz", "enable")
            enable.assert_awaited_once_with(7, list(result.passed))

    async def test_only_new_marks(self):
        bot = AsyncMock()
        result = mon.parse_report(HTML)
        row = {"telegram_id": 7, "language": "uz", "journal_passes": []}
        with (
            patch.object(mon, "read_report", return_value=result),
            patch.object(database, "journal_current", side_effect=[False, True]),
            patch.object(database, "update_journal") as update,
        ):
            await mon.check_journal(bot, row)
            bot.send_message.assert_not_awaited()
            await mon.check_journal(bot, row)
            update.assert_awaited_once()
            row["journal_passes"] = list(result.passed)
            await mon.check_journal(bot, row)
            bot.send_message.assert_awaited_once()
            self.assertIn("25.12.2026", bot.send_message.await_args.args[1])

    async def test_bad_login_is_postponed(self):
        row = {"telegram_id": 7, "language": "uz", "journal_passes": []}
        with (
            patch.object(database, "next_journal", return_value=row),
            patch.object(database, "postpone_journal") as postpone,
            patch.object(mon, "read_report", side_effect=mon.portal.PortalAuthenticationError),
            patch.object(mon.asyncio, "sleep", side_effect=mon.asyncio.CancelledError),
        ):
            with self.assertRaises(mon.asyncio.CancelledError):
                await mon.journal_loop(AsyncMock())
        postpone.assert_awaited_once_with(row)

    async def test_connect_in_empty_week(self):
        """Darssiz haftada ham hisob ulanadi, notanish sahifada ulanmaydi."""
        for body, saved in (('<div class="ws-empty">Dars yo‘q</div>', 1), ("<p>?</p>", 0)):
            message, state = AsyncMock(), AsyncMock()
            message.from_user.id, message.text = 7, "p"
            state.get_data.return_value = {"portal_username": "u"}
            html = f'<div class="weekly-schedule">{body}</div>'
            with (
                patch.object(main, "get_approved_lang", return_value="uz"),
                patch.object(main, "delete_sensitive_message", return_value=True),
                patch.object(main, "get_portal_schedule", return_value=html),
                patch.object(main, "_fetch_name_and_update"),
                patch.object(main, "start_background"),
                patch.object(database, "get_user_language", return_value="uz"),
                patch.object(database, "is_approved", return_value=True),
                patch.object(database, "get_user", return_value={"status": "approved", "access_until": None, "language": "uz", "terms_accepted_at": 1}),
                patch.object(database, "save_connection", return_value=(False, None)) as save,
                patch.object(database, "count_login_failures", return_value=0),
            ):
                await main.receive_password_handler(message, state)
            self.assertEqual(save.await_count, saved)

    async def test_missing_account(self):
        message = AsyncMock()
        with (
            patch.object(database, "journal_enabled", return_value=False),
            patch.object(database, "get_student_credentials", return_value=None),
            patch.object(mon.portal, "get_monitoring_html") as fetch,
        ):
            await mon.show(message, 7, "uz")
            fetch.assert_not_called()
            self.assertIn(
                "Tizimga kirish/chiqish", message.answer.return_value.edit_text.await_args.args[0]
            )

    async def test_expired_callback(self):
        callback = AsyncMock()
        callback.from_user.id = 7
        callback.data = "journal:enable"
        with (
            patch.object(
                database,
                "get_user",
                return_value={"language": "uz", "status": "expired"},
            ),
            patch.object(mon, "show") as show,
        ):
            await main.monitor_callback(callback)
            show.assert_not_awaited()
