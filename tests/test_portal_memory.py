import os
import unittest
from unittest.mock import patch

from tests.test_bot import main  # noqa: F401  (sozlamalar)
import portal


class BrowserCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_cache_is_released_after_success_and_error(self):
        for outcome in ("<html>", portal.PortalAuthenticationError("parol")):
            with (
                patch.dict(os.environ, PORTAL_HTTP="0"),
                patch.object(portal, "get_portal_schedule_sync", side_effect=[outcome]) as fetch,
                patch.object(portal, "release_browser_cache") as release,
            ):
                if isinstance(outcome, str):
                    self.assertEqual(await portal.get_portal_schedule("u", "p", "ru", 1), outcome)
                else:
                    with self.assertRaises(portal.PortalAuthenticationError):
                        await portal.get_portal_schedule("u", "p", "ru", 1)
            fetch.assert_called_once_with("u", "p", "ru", 1)
            release.assert_called_once()

    async def test_cleanup_failure_never_hides_the_schedule(self):
        with (
            patch.dict(os.environ, PORTAL_HTTP="0"),
            patch.object(portal, "get_portal_schedule_sync", return_value="<html>") as fetch,
            patch.object(portal, "release_browser_cache", side_effect=RuntimeError),
            self.assertLogs(portal.logger, "WARNING"),
        ):
            self.assertEqual(await portal.get_monitoring_html("u", "p"), "<html>")
        fetch.assert_called_once_with("u", "p", monitoring=True)

    def test_missing_browser_folder_is_fine(self):
        with patch.dict(os.environ, PLAYWRIGHT_BROWSERS_PATH="/yoq/papka"):
            portal.release_browser_cache()
