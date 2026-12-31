"""Announcements are admin-only and private replies never supply previews."""
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import database
import mobile_admin as admin
import mobile_api as api


class AnnouncementTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.pool = self.enterContext(patch.object(database, "pool", AsyncMock()))
        self.notify = self.enterContext(patch.object(api.push, "notify", AsyncMock()))
        self.request = SimpleNamespace(json=AsyncMock(), headers={"Authorization": "Bearer test"})

    async def test_requires_admin(self):
        with patch.object(api, "_user", return_value=7), patch.object(admin, "is_admin", return_value=False):
            with self.assertRaisesRegex(api.ApiError, "not_admin"):
                await admin.broadcast(self.request)
        self.pool.fetch.assert_not_awaited()
        self.notify.assert_not_awaited()

    async def test_preview_requires_explicit_choice_and_targets_only_inserted_users(self):
        self.pool.fetchval.return_value = False
        self.pool.fetch.return_value = [{"user_id": 1}, {"user_id": 3}]
        with patch.object(admin, "_admin", return_value=1):
            for flags in ({}, {"preview": True}, {"preview": False}):
                self.request.json.return_value = dict(kind="all", text="Test", **flags)
                response = await admin.broadcast(self.request)
                self.assertEqual(json.loads(response.text), dict(sent=2, preview=flags.get("preview", False)))
                self.assertIs(self.pool.fetch.await_args.args[-1], flags.get("preview", False))
                self.notify.assert_awaited_with([1, 3])

    async def test_invalid_and_duplicate_requests_do_not_send(self):
        self.pool.fetchval.return_value = True
        with patch.object(admin, "_admin", return_value=1):
            for value, error in (("true", "bad_request"), (True, "duplicate")):
                self.request.json.return_value = dict(kind="all", text="Test", preview=value)
                with self.assertRaisesRegex(api.ApiError, error):
                    await admin.broadcast(self.request)
        self.pool.fetch.assert_not_awaited()
        self.notify.assert_not_awaited()

    async def test_preview_length_and_private_fallback(self):
        self.pool.fetchrow.return_value = dict(count=2, last=9, reply=9, announcement=8, preview="🌙" * 181)
        inbox = await api._inbox(7)
        self.assertEqual(inbox["preview"], "🌙" * 180 + "…")
        self.pool.fetchrow.return_value = dict(count=1, last=9, reply=9, announcement=None, preview=None)
        self.assertEqual(await api._inbox(7), {"unread": 1, "last": 9})
