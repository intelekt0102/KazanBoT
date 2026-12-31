"""Offline tests for mobile push. No Firebase credentials or real database."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import push


def fcm(code, message=""):
    return json.dumps({"error": {"message": message, "details": [{
        "@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError",
        "errorCode": code,
    }]}})


class PushDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def send(self, *responses):
        session = MagicMock()
        def response(pair):
            status, text = pair
            ctx = MagicMock()
            result = ctx.__aenter__.return_value
            result.status = status
            result.text = AsyncMock(return_value=text)
            return ctx
        session.post.side_effect = [response(pair) for pair in responses]
        self.db = AsyncMock()
        with patch.object(push, "database", pool=self.db), \
             patch.object(push, "_key", {"project": "test"}), \
             patch.object(push, "_bearer", AsyncMock(return_value="fake")), \
             patch.object(push.asyncio, "sleep", AsyncMock()) as self.delay:
            ok = await push._send_one(session, asyncio.Semaphore(1), "device", True)
        self.post = session.post
        return ok

    async def test_preserve_device_on_ambiguous_errors(self):
        for pair in [(404, "Not found"), (404, '{"error":{"details":null}}'),
                     (403, fcm("SENDER_ID_MISMATCH")), (400, fcm("INVALID_ARGUMENT", "Bad payload")),
                     (503, "UNREGISTERED")]:
            with self.subTest(pair=pair):
                self.assertFalse(await self.send(pair, pair, pair))
                self.db.execute.assert_not_awaited()

    async def test_remove_confirmed_invalid_device(self):
        for pair in [(404, fcm("UNREGISTERED")),
                     (400, fcm("INVALID_ARGUMENT", "The registration token is not a valid FCM registration token"))]:
            self.assertFalse(await self.send(pair))
            self.db.execute.assert_awaited_once()
            self.assertEqual(self.db.execute.await_args.args[1:], ("device",))

    async def test_recovery_and_sync_payload(self):
        self.assertTrue(await self.send((503, ""), (200, "")))
        self.db.execute.assert_not_awaited()
        self.assertEqual(self.post.call_count, 2)
        payload = self.post.call_args.kwargs["json"]["message"]
        self.assertEqual(payload["data"], {"kind": "sync"})
        self.assertNotIn("notification", payload)

    async def test_no_wait_after_last_attempt(self):
        self.assertFalse(await self.send(*[(503, "")] * 3))
        self.assertEqual(self.post.call_count, 3)
        self.assertEqual(self.delay.await_count, 2)
        self.db.execute.assert_not_awaited()
