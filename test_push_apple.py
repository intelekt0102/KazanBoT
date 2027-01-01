"""iPhone push (APNs): kalitsiz va internetsiz sinov."""
import asyncio
import base64
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

import push

KEY = ec.generate_private_key(ec.SECP256R1())
PEM = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
ENV = {"APNS_KEY": PEM, "APNS_KEY_ID": "KID", "APNS_TEAM_ID": "TEAM", "FIREBASE_KEY": "", "APNS_SANDBOX": ""}


class ApplePushTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        with patch.dict(push.os.environ, ENV):
            self.assertTrue(push.load_key())
        self.addCleanup(lambda: (setattr(push, "_apple", None), setattr(push, "_key", None)))

    async def send(self, *answers):
        self.requests, queue, self.db = [], list(answers), AsyncMock()

        def answer(request):
            self.requests.append(request)
            status, reason = queue.pop(0)
            return httpx.Response(status, json={"reason": reason} if reason else None)

        with patch.object(push, "database", pool=self.db), patch.object(push.asyncio, "sleep", AsyncMock()):
            async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
                return await push._send_apple(client, asyncio.Semaphore(1), "ios:abc123")

    async def test_apple_device_address_is_not_logged(self):
        with self.assertLogs(level="INFO") as captured:
            self.assertTrue(await self.send((200, None)))
            self.assertFalse(await self.send((400, "BadDeviceToken")))
        lines = "\n".join(captured.output)
        self.assertIn("400", lines)
        self.assertNotIn("abc123", lines)
        self.assertNotIn("/3/device/", lines)

    async def test_silent_message_and_signature(self):
        self.assertTrue(await self.send((200, None)))
        request = self.requests[0]
        self.assertEqual(str(request.url), "https://api.push.apple.com/3/device/abc123")
        self.assertEqual(json.loads(request.content), {"aps": {"content-available": 1}, "kind": "sync"})
        self.assertEqual([request.headers[f"apns-{name}"] for name in ("topic", "push-type", "priority")], ["uz.kazanschedule.app", "background", "5"])
        head, body, sign = request.headers["authorization"].removeprefix("bearer ").split(".")
        decode = lambda text: base64.urlsafe_b64decode(text + "==")
        self.assertEqual(json.loads(decode(head)), {"alg": "ES256", "kid": "KID"})
        self.assertEqual(json.loads(decode(body))["iss"], "TEAM")
        raw = decode(sign)
        KEY.public_key().verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                                f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))

    async def test_only_removed_app_is_forgotten(self):
        self.assertFalse(await self.send((410, "Unregistered")))
        self.db.execute.assert_awaited_once()
        self.assertEqual(self.db.execute.await_args.args[1], "ios:abc123")
        for answer in ((400, "BadDeviceToken"), (403, "InvalidProviderToken"), (400, "DeviceTokenNotForTopic")):
            self.assertFalse(await self.send(answer))
            self.db.execute.assert_not_awaited()

    async def test_retry(self):
        self.assertTrue(await self.send((403, "ExpiredProviderToken"), (200, None)))
        self.assertTrue(await self.send((503, None), (429, "TooManyRequests"), (200, None)))
        self.assertFalse(await self.send((503, None), (503, None), (503, None)))

    async def test_two_platforms_are_independent(self):
        google, apple = AsyncMock(return_value=1), AsyncMock(return_value=1)
        with patch.object(push, "_deliver_google", google), patch.object(push, "_deliver_apple", apple):
            self.assertEqual(await push.deliver(["fcm:1", "ios:2"], True), 1)          # Firebase kaliti yo'q
            google.assert_not_awaited()
            apple.assert_awaited_once_with(["ios:2"])
            with patch.object(push, "_key", {"project": "x"}), patch.object(push, "_apple", None):
                self.assertEqual(await push.deliver(["fcm:1", "ios:2"], True), 1)
            google.assert_awaited_once_with(["fcm:1"], True)

    async def test_wrong_keys_do_not_break_firebase(self):
        for change in ({"APNS_KEY_ID": ""}, {"APNS_KEY": "xato"}):
            with patch.dict(push.os.environ, {**ENV, **change}), self.assertLogs(push.logger, "ERROR") as logs:
                self.assertFalse(push.load_key())
            self.assertNotIn(PEM[40:80], "".join(logs.output))
            self.assertFalse(push.enabled())


if __name__ == "__main__":
    unittest.main()
