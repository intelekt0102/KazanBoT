"""Offline checks for both languages and the shared per-user queue."""
import asyncio
import unittest

from concurrency import DROPPED, UserQueue
from texts_extra import EXTRA_TEXTS, renewal_text


class RenewalTests(unittest.TestCase):
    def test_payment_messages(self):
        for lang in ('uz', 'ru'):
            texts = EXTRA_TEXTS[lang]
            for key in ('expired', 'access_warning', 'pay_card'):
                for card in (None, '', '  ', ' DEMO<&> '):
                    with self.subTest(lang=lang, key=key, configured=bool(card)):
                        msg = renewal_text(texts, key, card, '/oferta').format(date='DAY')
                        if key != 'pay_card':
                            self.assertIn('/oferta', msg)
                            self.assertIn('119 000', msg)
                        if key == 'access_warning':
                            self.assertIn('DAY', msg)
                        if (card or '').strip():
                            self.assertIn('<code>DEMO&lt;&amp;&gt;</code>', msg)
                        else:
                            self.assertIn('/support', msg)
                            self.assertIn(texts['support'], msg)
                            self.assertNotIn('<code>', msg)


class QueueTests(unittest.TestCase):
    def test_independent_users_and_duplicate_taps(self):
        async def run():
            queue = UserQueue()
            release = asyncio.Event()
            ready = asyncio.Event()
            started = set()

            async def work(uid):
                self.assertNotIn(uid, started)
                started.add(uid)
                if len(started) == 1000:
                    ready.set()
                await release.wait()
                return uid

            pending = [asyncio.create_task(queue.run(i, lambda i=i: work(i), 'today'))
                       for i in range(1000)]
            await ready.wait()
            for i in range(1000):
                self.assertIs(await queue.run(i, lambda: work(i), 'today'), DROPPED)
            release.set()
            self.assertEqual(await asyncio.gather(*pending), list(range(1000)))
            self.assertFalse(any(queue.busy(i) for i in started))

        asyncio.run(asyncio.wait_for(run(), timeout=10))
