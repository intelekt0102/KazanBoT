"""Regression checks for interrupted sends, lifetime grants and delayed refreshes."""
import asyncio
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import mobile_api
from tests.test_bot import LESSON, NOW, database, friday, main, scheduler


class ReminderGuards(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(scheduler, "_done", set()))
        self.claim = self.enterContext(patch.object(database, "claim_lesson_batch", return_value={"key"}))
        self.finish = self.enterContext(patch.object(database, "finish_delivery"))
        self.release = self.enterContext(patch.object(database, "release_notification"))
        self.send = self.enterContext(patch.object(scheduler, "send_reminder"))
        self.enterContext(patch.object(scheduler.logger, "exception"))

    async def due(self):
        await scheduler.send_due_reminders(None, 7, "uz", friday(LESSON), NOW - timedelta(minutes=3), 10)

    async def test_cancel_releases_own_lease_and_propagates(self):
        self.send.side_effect = [asyncio.CancelledError(), None]
        with self.assertRaises(asyncio.CancelledError):
            await self.due()
        self.assertEqual(self.release.await_args.args[-1], self.claim.await_args.args[-1])
        self.finish.assert_not_awaited()
        await self.due()
        await self.due()
        self.assertEqual(self.send.await_count, 2)
        self.finish.assert_awaited_once()

    async def test_failed_cleanup_and_active_lease_do_not_block_later_recovery(self):
        self.send.side_effect = [TimeoutError(), None]
        self.release.side_effect = TimeoutError()
        self.claim.side_effect = [{"key"}, set(), {"key"}]
        await self.due()
        await self.due()
        self.assertFalse(scheduler._done)
        await self.due()
        self.assertEqual(self.send.await_count, 2)
        self.finish.assert_awaited_once()

    async def test_retry_confirmation_without_resending(self):
        self.finish.side_effect = [TimeoutError(), None]
        with patch.object(asyncio, "sleep"):
            await self.due()
            await self.due()
        self.send.assert_awaited_once()
        self.assertEqual(self.finish.await_count, 2)
        self.release.assert_not_awaited()


class AccessGuards(unittest.IsolatedAsyncioTestCase):
    async def test_shortening_lifetime_requires_second_admin_action(self):
        callback = SimpleNamespace(from_user=SimpleNamespace(id=main.OWNER_ID),
                                   data="grant:7:1m", message=AsyncMock())
        user = dict(status="approved", access_until=None, access_period="life", terms_accepted_at=True)
        with (
            patch.object(database, "get_user", return_value=user),
            patch.object(database, "grant_access", return_value=True) as grant,
            patch.object(database, "get_user_language", return_value="uz"),
            patch.object(main, "share_term"), patch.object(main, "safe_answer"),
            patch.object(main, "bot", AsyncMock()), patch.object(main, "send_main_menu_for_user"),
        ):
            await main.grant_access_handler(callback)
            grant.assert_not_awaited()
            keyboard = callback.message.edit_reply_markup.await_args.kwargs["reply_markup"]
            callback.data = keyboard.inline_keyboard[0][0].callback_data
            await main.grant_access_handler(callback)
            grant.assert_awaited_once()
            self.assertTrue(grant.await_args.kwargs["replace_lifetime"])

    async def test_delayed_errors_target_original_login_and_version(self):
        for error in [mobile_api.WrongPassword(), mobile_api.ApiError(503, "server")]:
            with self.subTest(error=type(error).__name__):
                pool = AsyncMock()
                pool.fetchrow.return_value = dict(auth_error=False, fetched_at=None, encrypted_username="a",
                    encrypted_password="b", lang="uz", extra="{}", login_hash="old", row_version="42")
                with (
                    patch.object(database, "pool", pool),
                    patch.object(mobile_api, "decrypt_text", str),
                    patch.object(mobile_api, "fetch_site", side_effect=error),
                ):
                    await mobile_api.refresh_account(7, "uz", 0)
                sql, *args = pool.execute.await_args.args
                self.assertIn("login_hash = $3", sql)
                self.assertIn("xmin::text = $4", sql)
                self.assertEqual(args, [7, "uz", "old", "42"])

    async def test_inherited_lifetime_cannot_report_false_success(self):
        callback = SimpleNamespace(from_user=SimpleNamespace(id=main.OWNER_ID),
                                   data="grant:7:1m:replace-life", message=AsyncMock())
        user = dict(status="approved", access_until=None, access_period="life")
        with (
            patch.object(database, "get_user", return_value=user),
            patch.object(database, "grant_access", side_effect=database.SharedSubscriptionError),
            patch.object(main, "share_term") as share,
            patch.object(main, "safe_answer") as answer,
        ):
            await main.grant_access_handler(callback)
            share.assert_not_awaited()
            answer.assert_awaited_once()
            self.assertIn("boshqa hisobdan", answer.await_args.args[1])
            callback.message.answer.assert_not_awaited()
