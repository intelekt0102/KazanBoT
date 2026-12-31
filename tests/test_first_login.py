import unittest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import access
import database
from tests.test_bot import main

EMAIL_ASK = "📧 Emailingizni kiriting:"


class FirstLoginTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.log = []
        self.connected = False
        main.dp.storage.storage.clear()
        self.user = {"status": "pending", "access_until": None, "language": "uz",
                     "full_name": "Ali", "terms_accepted_at": 1,
                     "telegram_id": 7, "access_period": None, "connected_at": None}

        async def text(chat, body, **kwargs):
            self.log.append((chat, "text", body))

        async def photo(chat, picture, caption=None, **kwargs):
            self.log.append((chat, "photo", caption))
            return AsyncMock()

        async def has_account(user_id):
            return self.connected

        async def get_user(user_id):
            return self.user

        bot_type = type(main.bot)
        for target, name, value in (
            (bot_type, "send_message", AsyncMock(side_effect=text)),
            (bot_type, "send_photo", AsyncMock(side_effect=photo)),
            (database, "has_any_account", has_account), (database, "get_user", get_user),
            (database, "get_user_language", AsyncMock(return_value="uz")),
            (main, "safe_answer", AsyncMock()),
            (main, "delete_sensitive_message", AsyncMock(return_value=True)),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def state(self):
        return main.dp.fsm.get_context(main.bot, chat_id=7, user_id=7)

    def said(self):
        return [body for chat, _, body in self.log if chat == 7]

    async def start(self):
        message = AsyncMock()
        message.from_user.id, message.from_user.language_code = 7, "ru"
        with patch.object(database, "register_user", return_value=self.user["status"]):
            await main.start_handler(message, self.state())
        return [call.args[0] for call in message.answer.await_args_list]

    async def test_start_asks_email_at_once_without_admin(self):
        self.user["terms_accepted_at"] = None
        greeting = await self.start()
        self.assertEqual(len(greeting), 1)
        intro = message_markup = None
        self.assertTrue(greeting[0].startswith("👋 Assalomu alaykum, Qozon Islom universitetining dars jadval"))
        self.assertTrue(self.said()[0].startswith(
            "Botdan foydalanish uchun uz.do-kazankiu.ru saytidagi shaxsiy profilingizga ulanishingiz zarur!"))
        self.assertNotIn("Bot norasmiy", self.said()[0])
        self.assertEqual(self.said()[1], EMAIL_ASK)
        self.assertFalse([1 for chat, _, _ in self.log if chat == main.OWNER_ID])

        # Oddiy gap login deb olinmaydi; email yuborilganda shartlar qabul qilinadi va parol so'raladi
        message = AsyncMock(text="rahmat")
        message.from_user.id = 7
        with patch.object(database, "accept_terms") as accept:
            await main.receive_username_handler(message, self.state())
            message.text = "ali@example.test"
            await main.receive_username_handler(message, self.state())
            accept.assert_not_awaited()   # faqat muvaffaqiyatli ulanishda (save_connection)
        self.assertEqual(await self.state().get_state(), main.ConnectStates.waiting_for_password.state)

    async def test_who_may_connect(self):
        week_ago = datetime.now(access.TZ) - timedelta(days=7)
        for change, expected in (
            ({}, True),
            ({"access_period": "1m"}, False),                                      # qaytgan, admin kutmoqda
            ({"status": "blocked"}, False), ({"status": "rejected"}, False),
            ({"status": "expired", "access_period": "1w"}, True),                  # haftasi ulanmasdan o'tgan
            ({"status": "approved", "access_period": "1w", "access_until": week_ago}, True),
            ({"status": "expired", "access_period": "1w", "connected_at": 1}, False),   # bepul haftasini ishlatgan
            ({"status": "expired", "access_period": "1w", "trial_closed": True}, False),  # admin ataylab tugatgan
            ({"status": "expired", "access_period": "1m"}, False),
        ):
            self.assertEqual(await main.may_connect(dict(self.user, **change)), expected, change)

    async def test_password_guessing_is_limited(self):
        failures = []

        async def count(user_id, seconds):
            return len(failures)

        async def add(user_id):
            failures.append(user_id)

        message = AsyncMock(text="p")
        message.from_user.id = 7
        with (
            patch.object(database, "count_login_failures", count),
            patch.object(database, "add_login_failure", add),
            patch.object(main, "get_portal_schedule", side_effect=main.PortalAuthenticationError("x")) as site,
        ):
            for _ in range(main.LOGIN_FAIL_LIMIT + 2):
                await self.state().set_state(main.ConnectStates.waiting_for_password)
                await self.state().update_data(portal_username="a@b", uni=1)
                await main.receive_password_handler(message, self.state())
        self.assertEqual(site.await_count, main.LOGIN_FAIL_LIMIT)

    async def test_logged_out_user_keeps_main_menu(self):
        self.user = dict(self.user, status="approved", connected_at=1)
        await self.state().clear()
        await main.start_first_login(7, "uz", restart=True)
        self.assertEqual(self.log, [])

    async def test_command_is_never_sent_as_password(self):
        await self.state().set_state(main.ConnectStates.waiting_for_password)
        await self.state().update_data(portal_username="a@b", uni=1, first=True)
        message = AsyncMock(text="/nimadir")
        message.from_user.id = 7
        with patch.object(main, "get_portal_schedule") as site, patch.object(database, "add_login_failure") as fail:
            await main.receive_password_handler(message, self.state())
        site.assert_not_called()
        fail.assert_not_awaited()
        # Yangi foydalanuvchi: parol kutish tugadi, email so'rovi boshidan chiqdi
        self.assertEqual(await self.state().get_state(), main.ConnectStates.waiting_for_username.state)

    async def test_language_change_keeps_chosen_platform(self):
        self.user["terms_accepted_at"] = None
        await self.state().clear()
        await main.start_first_login(7, "uz", uni=2, restart=True)
        self.log.clear()
        await main.start_first_login(7, "ru", restart=True)
        self.assertEqual(self.said()[-1], main.LANGUAGES["ru"]["enter_username_moodle"])

    async def test_admin_chat_is_not_interrupted(self):
        await self.state().set_state(main.SupportStates.chatting)
        await main.start_first_login(7, "uz", restart=True)
        self.assertEqual(self.log, [])
        await self.state().clear()
        self.connected = True
        await main.start_first_login(7, "uz")
        self.assertEqual(self.log, [])
