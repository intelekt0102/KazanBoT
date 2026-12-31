"""Universitet saytlari o'zgarganda (fan, guruh, kalendar, ustoz, vaqt, havola, sahifa tuzilishi) nima bo'lishi."""
import asyncio
import copy
import unittest
import urllib.error
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, patch

import changes
import database
import mobile_api as api
import monitoring
import moodle_portal as moodle
import portal_http
import service
from schedule import TZ, day_index, lesson_title_and_teacher, parse_schedule, same_person, split_title_teacher

NOW = datetime(2027, 1, 11, 10, 0, tzinfo=TZ)   # dushanba
DAYS = ("Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba")


def run(coro):
    return asyncio.run(coro)


def ics(*events):
    body = "".join("BEGIN:VEVENT\n" + "\n".join(event) + "\nEND:VEVENT\n" for event in events)
    return f"BEGIN:VCALENDAR\nX-WR-TIMEZONE:Europe/Moscow\n{body}END:VCALENDAR\n"


FIQH = ("UID:1", "SUMMARY:Фикх - Иванов И.И.", "DTSTART;TZID=Europe/Moscow:20270111T153000", "DTEND;TZID=Europe/Moscow:20270111T165000")
CALENDAR = '<iframe src="https://calendar.google.com/calendar/embed?src={}%40group.calendar.google.com"></iframe>'


def week_html(names=DAYS, lesson="", empty='<div class="ws-day ws-day-empty"><div class="ws-day-name">{}</div></div>'):
    days = [f'<div class="ws-day"><div class="ws-day-name">{names[0]}</div>{lesson}</div>']
    return '<div class="weekly-schedule">' + "".join(days + [empty.format(name) for name in names[1:]]) + "</div>"


LESSON = '<div class="ws-lesson"><div class="ws-time">17:30</div><div class="ws-title">Fiqh</div></div>'


class PortalPageTests(unittest.TestCase):
    def test_day_names(self):
        for name in ("Dushanba", "Dushanba, 11-yanvar", "11.01 Dushanba", "Душанба", "Понедельник (11.01)"):
            self.assertEqual(day_index(name), 0, name)
        self.assertEqual(day_index("Yakshanba"), 6)
        self.assertIsNone(day_index("11.01"))

    def test_unknown_day_names_use_position(self):
        page = week_html(("1-kun", *DAYS[1:]), LESSON)
        self.assertEqual(parse_schedule(page)[0]["day"], "Dushanba")
        with self.assertRaises(ValueError):
            parse_schedule('<div class="weekly-schedule"><div class="ws-day"><div class="ws-day-name">X</div>' + LESSON + "</div></div>")

    def test_time_found_without_its_class(self):
        page = week_html(lesson='<div class="ws-lesson"><span class="clock">18:45</span><div class="ws-title">Fiqh</div></div>')
        self.assertEqual(parse_schedule(page)[0]["lessons"][0]["time"], "18:45")

    def test_changed_structure_is_an_error_not_an_empty_week(self):
        for lesson in ('<div class="dars"><b>17:30</b> Fiqh</div>',
                       '<div class="ws-lesson"><div class="ws-time">17:30</div><div class="nomi">Fiqh</div></div>'):
            with self.assertRaises(ValueError):
                parse_schedule(week_html(lesson=lesson))
        # Darssiz hafta va bitta vaqtsiz dars — xato emas
        self.assertEqual(sum(len(day["lessons"]) for day in parse_schedule(week_html())), 0)
        parse_schedule(week_html(lesson=LESSON + '<div class="ws-lesson"><div class="ws-title">Vaqtsiz</div></div>'))

    def test_login_field_names(self):
        old = '<form id="reg-form"><input type="hidden" name="_t" value="1"><input type="email" name="email"><input type="text" name="code"></form>'
        self.assertEqual(portal_http._login_payload(old, "a", "b"), {"submit": "submit", "_t": "1", "email": "a", "code": "b"})
        new = '<form action="/search"><input name="q"></form><form action="/kirish"><input name="login"><input type="password" name="parol"></form>'
        self.assertEqual(portal_http._login_payload(new, "a", "b"), {"submit": "submit", "login": "a", "parol": "b"})
        self.assertTrue(portal_http._candidate_actions(new, "uz")[0].endswith("/kirish"))

    def test_login_page_is_not_empty_results(self):
        page = '<form id="reg-form"><input name="email"></form>'
        self.assertEqual(set(api.build_results(dict.fromkeys(("practical-lessons", "exam-results", "lesson-deadlines"), page), date(2027, 1, 1)).values()), {None})


class GroupTests(unittest.TestCase):
    def test_group_names(self):
        for text, name in (("Группа 3260", "Группа 3260"), ("2026/27 Группа №3260-А", "Группа 3260-А"), ("3260-guruh", "Guruh 3260"),
                           ("Гр. 3260", "Гр. 3260"), ("Группа 3260 - дневная", "Группа 3260"), ("Рабочая программа 12", None), ("Фикх", None)):
            self.assertEqual(moodle._group_name(text), name, text)

    def discover(self, pages):
        def open_page(opener, url, data=None, headers=None):
            page = pages.get(url.replace(moodle.BASE_URL, ""), 404)
            if isinstance(page, int):
                raise urllib.error.HTTPError(url, page, "", {}, None)
            return page

        with patch.object(moodle, "login", lambda *a: pages["home"]), patch.object(moodle, "_open", open_page):
            return moodle.discover_sync("u", "p")

    def test_renamed_group_course_is_found_by_its_calendar(self):
        found = self.discover({
            "home": '<a href="/course/view.php?id=1">Фикх</a><a href="/course/view.php?id=2">Первый поток</a>',
            "/course/view.php?id=1": '<a href="/mod/page/view.php?id=5">Лекция</a>',
            "/mod/page/view.php?id=5": CALENDAR.format("boshqa"),
            "/course/view.php?id=2": '<a href="/mod/book/view.php?id=7">Расписание занятий</a>',
            "/mod/book/view.php?id=7": CALENDAR.format("yangi"),
        })
        self.assertEqual(found["calendar_ids"], ["yangi@group.calendar.google.com"])
        self.assertEqual(found["groups"][0]["name"], "Первый поток")
        with self.assertRaises(moodle.MoodleGroupNotFound):
            self.discover({"home": '<a href="/course/view.php?id=1">Фикх</a>', "/course/view.php?id=1": ""})

    def test_broken_site_is_not_a_missing_calendar(self):
        home = '<a href="/course/view.php?id=1">Группа 1</a><a href="/course/view.php?id=2">Группа 2</a>'
        good = {"home": home, "/course/view.php?id=1": CALENDAR.format("bir")}
        self.assertEqual(len(self.discover(good)["calendar_ids"]), 1)            # ikkinchisi yopiq (404)
        with self.assertRaises(moodle.MoodleError):
            self.discover({**good, "/course/view.php?id=2": 503})


class CalendarTests(unittest.TestCase):
    def fetch(self, answers):
        def answer(opener, url, data=None, headers=None):
            value = next(value for key, value in answers.items() if f"/{key}@" in url)
            if isinstance(value, int):
                raise urllib.error.HTTPError(url, value, "", {}, None)
            return value

        with patch.object(moodle, "_open", answer):
            return moodle.fetch_events_sync([f"{key}@group.calendar.google.com" for key in answers], NOW)

    def test_strange_answer_is_an_error(self):
        self.assertEqual(self.fetch({"a": ics()}), [])
        for answer in ("<html>Sorry...</html>", "", ics(FIQH)[:120]):
            with self.assertRaises(moodle.MoodleError):
                self.fetch({"a": answer})

    def test_one_of_two_calendars(self):
        self.assertEqual(len(self.fetch({"a": ics(FIQH), "b": 404})), 1)         # o'chirilgan
        with self.assertRaises(moodle.MoodleError) as caught:
            self.fetch({"a": ics(FIQH), "b": 503})                               # vaqtinchalik: saqlangani qoladi
        self.assertNotIsInstance(caught.exception, moodle.MoodleCalendarNotFound)

    def test_repeating_all_day_event(self):
        start, end = moodle.window_for(NOW)
        exam = ("UID:9", "SUMMARY:Экзамен", "DTSTART;VALUE=DATE:20261214", "DTEND;VALUE=DATE:20261215",
                "RRULE:FREQ=WEEKLY;UNTIL=20270201T000000Z", "EXDATE;VALUE=DATE:20270118")
        self.assertEqual([f"{e['start']:%d.%m}" for e in moodle.parse_ics(ics(exam), start, end)], ["11.01", "25.01"])


class RediscoveryTests(unittest.TestCase):
    """Guruh yoki kalendar almashganda: ilova (mobile_api) va bot (service)."""

    def app(self, extra, events, discover=None):
        info = {"calendar_ids": ["yangi"], "groups": [{"name": "Группа 2"}], "schedule_url": "https://x/2", "full_name": "A"}
        with patch.object(moodle, "fetch_events", AsyncMock(side_effect=events)) as fetch, \
                patch.object(moodle, "discover", AsyncMock(side_effect=discover, return_value=info)) as found, \
                patch.object(api, "_now", lambda: NOW):
            return run(api.fetch_ru("u", "p", "uz", extra))[1], fetch, found

    def test_app_finds_new_group_daily(self):
        fresh = {"calendar_ids": ["eski"], "group": "Группа 1", "found_at": (NOW - timedelta(hours=3)).isoformat()}
        extra, fetch, found = self.app(fresh, [[]])
        self.assertEqual((extra["calendar_ids"], found.await_count), (["eski"], 0))
        for old in ({**fresh, "found_at": (NOW - timedelta(hours=25)).isoformat()}, {"calendar_ids": ["eski"], "group": "Группа 1"}):
            extra, fetch, found = self.app(old, [[]])
            self.assertEqual((extra["calendar_ids"], extra["group"], extra["link"]), (["yangi"], "Группа 2", "https://x/2"))
            fetch.assert_awaited_once()

    def test_app_keeps_calendar_when_site_is_down(self):
        old = {"calendar_ids": ["eski"], "group": "Группа 1", "found_at": (NOW - timedelta(hours=25)).isoformat()}
        for error, hours in ((moodle.MoodleError("x"), 1), (urllib.error.HTTPError("u", 503, "", {}, None), 1), (TimeoutError(), 1),
                             (moodle.MoodleAuthenticationError("x"), 24)):
            extra, _, _ = self.app(old, [[]], error)
            self.assertEqual(extra["calendar_ids"], ["eski"])
            self.assertEqual(datetime.fromisoformat(extra["found_at"]) + api.REDISCOVER, NOW + timedelta(hours=hours))

    def test_app_replaces_deleted_calendar_only(self):
        fresh = {"calendar_ids": ["eski"], "found_at": NOW.isoformat()}
        extra, _, _ = self.app(fresh, [moodle.MoodleCalendarNotFound("404"), []])
        self.assertEqual(extra["calendar_ids"], ["yangi"])
        with self.assertRaises(moodle.MoodleError):
            self.app(fresh, [moodle.MoodleError("tarmoq")])

    def test_bot_replaces_deleted_calendar_at_once(self):
        service._searched.clear()
        account = {"calendar_ids": ["eski"], "discovered_at": NOW - timedelta(hours=2), "schedule_url": "s"}
        info = {"calendar_ids": ["yangi"], "groups": [{"name": "Группа 2"}], "schedule_url": "n", "full_name": ""}
        lost = moodle.MoodleCalendarNotFound("404")
        with patch.object(moodle, "fetch_events", AsyncMock(side_effect=[lost, [], lost, lost])) as fetch, \
                patch.object(moodle, "discover", AsyncMock(return_value=info)) as found, \
                patch.multiple(database, get_moodle_account=AsyncMock(return_value={"username": "u", "password": "p"}),
                               update_moodle_discovery=AsyncMock(), save_moodle_events=AsyncMock(), touch_moodle_discovery=AsyncMock()):
            run(service._refresh_moodle_events(1, account, NOW))
            self.assertEqual((account["calendar_ids"], fetch.await_count), (["yangi"], 2))
            with self.assertRaises(moodle.MoodleCalendarNotFound):      # bir soatda bir martadan ko'p qidirilmaydi
                run(service._refresh_moodle_events(1, account, NOW + timedelta(minutes=10)))
            self.assertEqual(found.await_count, 1)


class DiffTests(unittest.TestCase):
    def diff(self, before, after):
        view = lambda items: {"lessons": [{"source": "kiu", "time": t, "title": n, "teacher": p} for t, n, p in items]}
        return changes.diff_day(view(before), view(after), NOW.date(), NOW)

    def test_replaced_lesson_and_teacher(self):
        found = self.diff([("17:30", "Fiqh", "Karimov A.")], [("17:30", "Hadis", "Karimov A.")])
        self.assertEqual([(a["title"], b["title"]) for a, b in found["changed"]], [("Fiqh", "Hadis")])
        self.assertFalse(found["removed"] or found["added"] or found["moved"])
        found = self.diff([("17:30", "Fiqh", "Karimov Ustoz")], [("17:30", "Fiqh", "Salimov Ustoz")])
        self.assertEqual(found["changed"][0][1]["teacher"], "Salimov Ustoz")
        for lang, word in (("uz", "Avval · Karimov Ustoz"), ("ru", "Было · Karimov Ustoz")):
            self.assertIn(word, changes.format_changes(found, lang, "today", "Juma"))

    def test_same_teacher_written_differently(self):
        for before, after in (("Иванов И.И.", "Иванов Иван"), ("Sulton Ustoz", "Sultonbek Ustoz"), ("Karimov", ""), ("", "Karimov")):
            self.assertIsNone(self.diff([("17:30", "Fiqh", before)], [("17:30", "Fiqh", after)]), (before, after))

    def test_two_lessons_at_one_time_stay_separate(self):
        found = self.diff([("17:30", "A", ""), ("17:30", "B", "")], [("17:30", "C", ""), ("17:30", "D", "")])
        self.assertEqual((len(found["removed"]), len(found["added"]), found["changed"]), (2, 2, []))


def real_week(days, today=None):
    """uz.do-kazankiu.ru sahifasining 2026-12-31 da ko'rilgan tuzilishi (nomlar o'zgartirilgan): darsda ID yo'q."""
    blocks = []
    for index, name in enumerate(DAYS):
        mark = '<span class="ws-today-badge">bugun</span>' if index == today else ""
        lessons = "".join(f'''<div class="ws-lesson ws-lesson-past"> <div class="ws-time">{time}</div> <div class="ws-title">{title}</div>
            <div class="ws-course">Aqiyda</div> <div class="ws-teacher"><i class="bx bx-user"></i> Ustoz A</div>
            <span class="ws-badge ws-badge-past">Dars o'tib ketgan</span> </div>''' for time, title in days.get(index, ()))
        blocks.append(f'''<div class="ws-day{" ws-day-today" if index == today else ""}{"" if lessons else " ws-day-empty"}">
            <div class="ws-day-name"> {name} {mark} </div> {lessons or '<div class="ws-no-lesson">Dars yo\'q</div>'} </div>''')
    return '<div class="weekly-schedule"> <div class="ws-head"></div> <div class="ws-grid">' + "".join(blocks) + "</div> </div>"


EMPTY_WEEK = """<div class="weekly-schedule"> <div class="ws-head"></div> <div class="ws-empty"> <i class="bx bx-calendar-x"></i>
    <p>Bu haftaga rejalashtirilgan onlayn dars yo'q.</p> </div> </div>"""


class RealSiteTests(unittest.TestCase):
    """2026-12-31 da saytlarning o'zida ko'rilgan holatlar."""

    monday = datetime(2027, 1, 11, 0, 30, tzinfo=TZ)

    def fetch_uz(self, current, following, now):
        with patch.object(api.portal, "site_is_down", lambda: False), patch.object(api, "_now", lambda: now), \
                patch.object(api, "_fetch_kiu_sync", lambda *a: (current, following, None)):
            return run(api.fetch_uz("u", "p", "uz", {"name": "A"}))[0]

    def test_site_still_in_last_week_on_monday_night(self):
        last, new = real_week({6: [("10:00", "Eski")]}, today=6), real_week({0: [("17:30", "Yangi")]})
        days = self.fetch_uz(last, new, self.monday)
        self.assertEqual([lesson["title"] for day in days.values() for lesson in day["lessons"]], ["Yangi"])
        self.assertEqual(days["2027-01-11"]["lessons"][0]["time"], "17:30")
        with self.assertRaises(api.ApiError):
            self.fetch_uz(last, None, self.monday)
        # Sayt ham dushanbada yoki bugun yakshanba: hech narsa surilmaydi
        self.assertIn("Yangi", str(self.fetch_uz(real_week({0: [("17:30", "Yangi")]}, today=0), None, self.monday)))
        self.assertIn("Eski", str(self.fetch_uz(last, None, self.monday - timedelta(hours=3))))

    def test_next_week_published_later_is_not_a_change(self):
        now = datetime(2027, 1, 7, 12, 0, tzinfo=TZ)
        week = real_week({3: [("17:30", "Fiqh")]}, today=3)
        before = self.fetch_uz(week, EMPTY_WEEK, now)
        after = self.fetch_uz(week, real_week({0: [("18:45", "Aqiyda")], 2: [("20:00", "Tafsir")]}), now)
        self.assertEqual(api.find_changes(before, after, now), [])
        # Chiqqan jadvaldagi keyingi o'zgarish va shu haftaga qo'shilgan dars xabar qilinadi
        moved = self.fetch_uz(real_week({3: [("17:30", "Fiqh")], 4: [("17:30", "Hadis")]}, today=3), real_week({0: [("19:00", "Aqiyda")]}), now)
        found = api.find_changes(after, moved, now)
        self.assertEqual([f"{day:%d}" for day, _ in found], ["08", "11", "13"])

    def test_same_lesson_in_two_group_calendars(self):
        answers = [ics(FIQH), ics(("UID:boshqa", *FIQH[1:]), ("UID:2", "SUMMARY:Сира", *FIQH[2:]))]
        with patch.object(moodle, "_open", lambda *a, **k: answers.pop(0)):
            events = moodle.fetch_events_sync(["a@group.calendar.google.com", "b@group.calendar.google.com"], NOW)
        self.assertEqual([event["title"] for event in events], ["Фикх", "Сира"])

    def test_real_titles(self):
        for title, name, teacher in (("Aqiyda amaliy - Falonchi Ustoz", "Aqiyda amaliy", "Falonchi Ustoz"),
                                     ("Tajvid savol javob darsi - Falonchi hazratlari ", "Tajvid savol javob darsi", "Falonchi hazratlari"),
                                     ("Tafsir - savol javob darsi", "Tafsir - savol javob darsi", ""),
                                     ("Русский язык - практический", "Русский язык - практический", ""),
                                     ("Исламское вероучение (акыйда), Иванов  Иван Иванович", "Исламское вероучение (акыйда)", "Иванов Иван Иванович"),
                                     ("История (тарих ат-ташри), Иванов Иван", "История (тарих ат-ташри)", "Иванов Иван")):
            self.assertEqual(split_title_teacher(title), (name, teacher))

    def test_students_own_teacher(self):
        """Bitta potokdagi ikki talaba: sarlavha bir xil, «O'qituvchi» maydoni har kimning o'z ustozi."""
        shown = lambda title, field: lesson_title_and_teacher({"title": title, "teacher": field})
        self.assertEqual(shown("Aqiyda amaliy - Akmal Ustoz", "Botir Ustoz"), ("Aqiyda amaliy", "Botir Ustoz"))
        for title, field in (("Akmal Ustoz", "Akmal Ustoz"), ("Sultonbek Ustoz", "Sulton Ustoz"), ("Anvar Ahmad hazratlari", "Анвар Ахмад"),
                             ("Hasanxon hazratlari", "Хасанхон Яхё Абдулмажид"), ("Najmiddin hazratlari", "Нажмиддин Ҳамидуллоҳ"), ("Akmal Ustoz", "")):
            self.assertEqual(shown(f"Tajvid - {title}", field), ("Tajvid", title))
        self.assertEqual(shown("Tafsir - savol javob darsi", "Мансур Алий"), ("Tafsir - savol javob darsi", "Мансур Алий"))
        self.assertFalse(same_person("Akmal Ustoz", "Botir Ustoz"))

    def test_new_teacher_rule_is_not_reported(self):
        old = {"lessons": [{"source": "kiu", "time": "17:30", "title": "Aqiyda", "teacher": "Akmal Ustoz"}]}
        new = {"lessons": [{**old["lessons"][0], "teacher": "Botir Ustoz", "tv": 2}]}
        self.assertIsNone(changes.diff_day(old, new, NOW.date(), NOW))
        old["lessons"][0]["tv"] = 2
        self.assertEqual(len(changes.diff_day(old, new, NOW.date(), NOW)["changed"]), 1)

    def test_student_without_practical_lessons(self):
        report = monitoring.parse_report('<div class="pl-period"><a>Joriy semestr</a></div><p class="pl-legend">x</p>')
        self.assertEqual((report.subjects, report.stats, report.passed), ([], {}, None))
        self.assertIn(monitoring.LABELS["uz"]["none"], monitoring.report_pages(report, "uz", False)[0])
        with self.assertRaises(ValueError):
            monitoring.parse_report("<p>boshqa sahifa</p>")


class IndependentSitesTests(unittest.IsolatedAsyncioTestCase):
    """Bir sayt o'qilmasa ham ikkinchisidagi o'zgarish xabar qilinadi; tiklanganda yolg'on xabar chiqmaydi."""

    def setUp(self):
        self.snaps, self.sent = {}, []
        changes._seen.clear()

        async def get(tid, day):
            return copy.deepcopy(self.snaps.get(day))

        async def save(tid, day, lang, sources, data):
            self.snaps[day] = {"lang": lang, "sources": sources, "data": copy.deepcopy(data)}

        for name, fake in (("get_schedule_snapshot", get), ("save_schedule_snapshot", save),
                           ("claim_notification", AsyncMock(return_value=True)), ("release_notification", AsyncMock())):
            patcher = patch.object(database, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def check(self, uz, ru, ages=(5, 5)):
        async def send(text, lessons):
            self.sent.append(text)

        self.sent.clear()
        lessons = [{"time": t, "title": n, "source": "kiu"} for t, n in uz] + [{"time": t, "title": n, "source": "moodle"} for t, n in ru]
        cached = {"data": [{"day": "Seshanba", "lessons": lessons}], "lang": "uz", "site_ages": dict(zip(("kiu", "moodle"), ages))}
        await changes.check_changes(7, "uz", cached, NOW, True, True, send)
        return "".join(self.sent)

    async def test_uz_down_ru_changes(self):
        dead = service.NO_CACHE_AGE
        self.assertEqual(await self.check([("17:30", "Fiqh")], [("18:00", "Tafsir")]), "")
        text = await self.check([], [("19:00", "Tafsir")], (dead, 5))      # yangi hafta: uz jadvali umuman yo'q
        self.assertIn("Tafsir", text)
        self.assertNotIn("Fiqh", text)
        self.assertEqual(await self.check([("17:30", "Fiqh")], [("19:00", "Tafsir")]), "")
        self.assertIn("Fiqh", await self.check([], [("19:00", "Tafsir")]))  # endi haqiqatan olib tashlandi

    async def test_first_look_while_one_site_is_down(self):
        dead = service.NO_CACHE_AGE
        self.assertEqual(await self.check([], [("18:00", "Tafsir")], (dead, 5)), "")
        self.assertIn("Hadis", await self.check([], [("18:00", "Tafsir"), ("20:00", "Hadis")], (dead, 5)))
        self.assertEqual(await self.check([("17:30", "Fiqh")], [("18:00", "Tafsir"), ("20:00", "Hadis")]), "")
        self.assertIn("Fiqh", await self.check([("16:30", "Fiqh")], [("18:00", "Tafsir"), ("20:00", "Hadis")]))

    async def test_both_down(self):
        dead = service.NO_CACHE_AGE
        await self.check([("17:30", "Fiqh")], [("18:00", "Tafsir")])
        self.assertEqual(await self.check([], [], (dead, dead)), "")

    async def test_ru_lessons_survive_when_uz_week_is_missing(self):
        real = datetime.now(TZ)
        events = [{"uid": "1", "start": real.isoformat(), "end": (real + timedelta(minutes=80)).isoformat(), "title": "Tafsir", "teacher": ""}]
        for weeks, expected in ((0, True), (7, True), (15, False)):
            stored = {"events": events, "fetched_at": real - timedelta(days=weeks)}
            for kiu in (None, {"data": [], "same_week": False, "age_minutes": 60, "lang": "uz"}):
                with patch.multiple(database, has_kiu_account=AsyncMock(return_value=True),
                                    get_moodle_account=AsyncMock(return_value={"schedule_url": None}),
                                    get_moodle_events=AsyncMock(return_value=stored)), \
                        patch.object(service, "_load_kiu_cached", AsyncMock(return_value=kiu)):
                    cached = await service.load_cached_schedule(1, "uz")
                self.assertEqual(bool(cached and cached["same_week"]), expected, (weeks, kiu))
                if expected:
                    self.assertEqual(sum(len(day["lessons"]) for day in cached["data"]), 1)
                    self.assertGreater(cached["site_ages"]["kiu"], changes.MAX_SITE_AGE_MINUTES)


if __name__ == "__main__":
    unittest.main()
