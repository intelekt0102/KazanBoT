import asyncio
import unittest
from unittest.mock import patch
from concurrency import Pace


class PaceTests(unittest.IsolatedAsyncioTestCase):
    async def test_already_waiting_respects_hold_and_spacing(self):
        pace = Pace(10)
        clock = 0.0
        times = []
        async def sleep(delay):
            nonlocal clock
            if clock == 0:
                pace.hold(305)
                pace.hold(1)
            clock += delay
        loop = asyncio.get_running_loop()
        with patch.object(loop, 'time', lambda: clock), patch.object(asyncio, 'sleep', sleep):
            for _ in range(3):
                await pace.wait()
                times.append(clock)
        self.assertEqual(times, [0.0, 305.0, 305.1])

    async def test_cancelled_waiter_releases_queue(self):
        pace = Pace(100)
        pace.hold(1)
        task = asyncio.create_task(pace.wait())
        await asyncio.sleep(0)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(pace._lock.locked())
