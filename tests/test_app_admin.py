import unittest
from datetime import datetime, timedelta

import admin_panel
import app_admin
import mobile_api as api
from schedule import TZ

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=TZ)


def student(**extra):
    row = {
        "id": 7, "name": "Ali <Valiyev>", "paid": False, "trial": True, "waiting": False, "telegram": [],
        "premium_until": None, "bot_until": None, "trial_until": NOW + timedelta(days=5), "created_at": NOW, "last_seen": NOW,
        "sites": [{"site": "uz", "login": "ali@example.test", "name": "Ali <Valiyev>", "group": "", "auth_error": False}],
    }
    return {**row, **extra}


def callbacks(keyboard):
    return [button.callback_data for row in keyboard.inline_keyboard for button in row]


class AppAdminTests(unittest.TestCase):
    def test_card_identifies_student_without_telegram(self):
        text, keyboard = app_admin.user_card(student(), [], NOW)
        self.assertIn("ali@example.test", text)
        self.assertIn("Ali &lt;Valiyev&gt;", text)
        self.assertIn("ulanmagan (ilova orqali", text)
        self.assertIn("app:msg:7", callbacks(keyboard))

    def test_card_shows_telegram_when_login_matches(self):
        person = {"telegram_id": 500, "full_name": "Bek", "username": "bek", "active": False}
        text, keyboard = app_admin.user_card(student(telegram=[person]), [], NOW)
        self.assertIn("@bek", text)
        self.assertIn("adm:u:500", callbacks(keyboard))

    def test_forever_and_end_button(self):
        text, keyboard = app_admin.user_card(student(paid=True, premium_until=NOW + timedelta(days=36500)), [], NOW)
        self.assertIn("umrbod", text)
        self.assertIn("app:endq:7", callbacks(keyboard))
        text, keyboard = app_admin.user_card(student(trial=False), [], NOW)
        self.assertNotIn("app:endq:7", callbacks(keyboard))

    def test_panel_has_app_section(self):
        self.assertIn("app:menu", callbacks(admin_panel.panel_keyboard()))

    def test_bot_term_is_app_term(self):
        person = {"telegram_id": 500, "full_name": "Bek", "username": None, "active": True, "status": "approved",
                  "access_until": NOW + timedelta(days=30)}
        row = student(paid=True, bot_until=NOW + timedelta(days=30), telegram=[person])
        self.assertIn("30.01.2027 gacha (ilovada ham", app_admin.user_card(row, [], NOW)[0])
        self.assertIn("barcha Telegram'larda ham tugatiladi", app_admin.end_confirm(row)[0])
        self.assertIn("Obuna bitta", app_admin.term_view(row)[0])
        self.assertNotIn("barcha Telegram", app_admin.end_confirm(student())[0])

    def test_only_name_is_read_from_profile(self):
        html = "<input id='first_name' value=' Ali '><input id='last_name' value='Valiyev'><input id='passport' value='AA1'>"
        self.assertEqual(api.parse_name(html), "Ali Valiyev")
        self.assertEqual(api.parse_name("<p></p>"), "")


if __name__ == "__main__":
    unittest.main()
