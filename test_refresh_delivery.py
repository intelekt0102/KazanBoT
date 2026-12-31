"""Only a phone receiving the fresh response may be skipped by FCM."""
import asyncio
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
import mobile_api as api


class RefreshDeliveryTests(IsolatedAsyncioTestCase):
    async def test_timeout_resumes_delivery(self):
        release = asyncio.Event()
        skipped = []

        async def fetch(user, site, age, waiting):
            await release.wait()
            skipped.append(waiting['phone'])

        with patch.object(api, 'refresh_account', fetch), patch.object(api, 'OPEN_WAIT', 0):
            pending = await api.refresh_open(4, 'uz', 'device')
            task, _ = api._opening[(4, 'uz')]
            release.set()
            await asyncio.wait_for(task, 1)
        self.assertTrue(pending)
        self.assertEqual(skipped, [None])

    async def test_fast_response_skips_requesting_device(self):
        skipped = []

        async def fetch(user, site, age, waiting):
            skipped.append(waiting['phone'])

        with patch.object(api, 'refresh_account', fetch):
            self.assertFalse(await api.refresh_open(5, 'ru', 'device'))
        self.assertEqual(skipped, ['device'])

    async def test_concurrent_devices_share_work_and_receive_updates(self):
        started, release = asyncio.Event(), asyncio.Event()
        skipped = []

        async def fetch(user, site, age, waiting):
            started.set()
            await release.wait()
            skipped.append(waiting['phone'])

        with patch.object(api, 'refresh_account', fetch):
            first = asyncio.create_task(api.refresh_open(6, 'ru', 'one'))
            await asyncio.wait_for(started.wait(), 1)
            second = asyncio.create_task(api.refresh_open(6, 'ru', 'two'))
            await asyncio.sleep(0)
            release.set()
            self.assertEqual(await asyncio.gather(first, second), [False, False])
        self.assertEqual(skipped, [None])

    async def test_cancelled_waiter_does_not_suppress_push(self):
        started, release = asyncio.Event(), asyncio.Event()
        skipped = []

        async def fetch(user, site, age, waiting):
            started.set()
            await release.wait()
            skipped.append(waiting['phone'])

        with patch.object(api, 'refresh_account', fetch):
            request = asyncio.create_task(api.refresh_open(7, 'ru', 'device'))
            await asyncio.wait_for(started.wait(), 1)
            task, _ = api._opening[(7, 'ru')]
            request.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await request
            release.set()
            await asyncio.wait_for(task, 1)
        self.assertEqual(skipped, [None])
