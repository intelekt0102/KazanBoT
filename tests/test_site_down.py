import os
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, patch
from urllib.error import HTTPError

from tests.test_bot import main  # noqa: F401  (sozlamalar)
import portal
import portal_http
import scheduler
from schedule import TZ


def network_error():
    error = portal_http.HttpLoginFailed("tarmoq")
    error.__cause__ = OSError("timeout")
    return error


def forbidden():
    error = portal_http.HttpLoginFailed("403")
    error.__cause__ = HTTPError("u", 403, "Forbidden", {}, None)
    return error


class SiteDownTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.reset()
        self.addCleanup(self.reset)

    def reset(self):
        portal._note_site(True)
        portal._http_fallbacks.clear()
        portal._http_disabled_until = 0.0

    async def visits(self, http, browser, count):
        """count marta kirish; brauzer necha marta ochilgani."""
        with (
            patch.dict(os.environ, PORTAL_HTTP="1"),
            patch.object(portal_http, "get_schedule_html", side_effect=http),
            patch.object(portal, "_fetch_with_browser", side_effect=browser) as opened,
        ):
            for _ in range(count):
                try:
                    await portal.get_portal_schedule("u", "p")
                except (RuntimeError, portal.PortalAuthenticationError):
                    pass
        return opened.call_count

    async def test_dead_site_stops_opening_browsers_and_recovers(self):
        opened = await self.visits([network_error() for _ in range(8)], RuntimeError("yo'q"), 8)
        self.assertEqual(opened, 3)
        self.assertTrue(portal.site_is_down())
        await self.visits(["<html>"], None, 1)
        self.assertFalse(portal.site_is_down())

    async def test_wrong_passwords_are_not_an_outage(self):
        wrong = [portal_http.HttpLoginFailed("jadval yo'q") for _ in range(6)]
        opened = await self.visits(wrong, portal.PortalAuthenticationError("parol"), 6)
        self.assertEqual(opened, 6)
        self.assertFalse(portal.site_is_down())

    async def test_browser_still_used_when_only_http_is_blocked(self):
        for make in (forbidden, network_error):
            self.reset()
            opened = await self.visits([make() for _ in range(6)], ["<html>"] * 6, 6)
            self.assertEqual(opened, 6)
            self.assertFalse(portal.site_is_down())

    async def test_reminder_does_not_wait_for_a_dead_site(self):
        now = datetime(2026, 12, 29, 17, 20, tzinfo=TZ)
        days = [{"day": "Seshanba", "lessons": [{"time": "17:30", "title": "Tajvid", "source": "kiu"}]}]
        for down in (True, False):
            scheduler._marks_checked.clear()
            scheduler._mark_retries.clear()
            with (
                patch.object(scheduler, "site_is_down", return_value=down),
                patch.object(scheduler, "_fresh_for_start", return_value=(days, True)) as fetch,
            ):
                result = await scheduler.check_site_before_lessons(7, "uz", days, now, {10})
            self.assertEqual(result, days)
            self.assertEqual(fetch.await_count, 0 if down else 1)

    async def test_background_refresh_waits_only_for_the_dead_site(self):
        now = datetime(2026, 12, 29, 12, 0, tzinfo=TZ)
        fetch = AsyncMock(return_value=(["yangi"], False, False))
        for ages, calls in (({"kiu": 400}, 0), ({"moodle": 400}, 1)):
            fetch.reset_mock()
            cached = {"data": ["eski"], "same_week": True, "age_minutes": 400, "lang": "uz", "site_ages": ages}
            with (
                patch.object(scheduler, "site_is_down", return_value=True),
                patch.object(scheduler, "load_cached_schedule", return_value=cached),
                patch.object(scheduler, "get_student_schedule_data", fetch),
            ):
                data = await scheduler.refresh_if_needed(8, "uz", now, 360)
            self.assertEqual(fetch.await_count, calls)
            self.assertEqual(data, ["yangi"] if calls else ["eski"])
