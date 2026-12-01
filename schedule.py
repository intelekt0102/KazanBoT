
from bs4 import BeautifulSoup
from html import escape
from urllib.parse import urlparse, urljoin


# ==========================================
# 1. HTML DAN DARS JADVALINI AJRATISH
# ==========================================

BASE_URL = "https://uz.do-kazankiu.ru"


def parse_schedule(page_html):

    soup = BeautifulSoup(page_html, "html.parser")

    schedule_container = soup.select_one(".weekly-schedule")

    if not schedule_container:
        raise ValueError(
            "HTML ichidan .weekly-schedule elementi topilmadi."
        )

    schedule = []

    days = schedule_container.select(".ws-day")

    for day_element in days:

        day_name_element = day_element.select_one(".ws-day-name")

        if not day_name_element:
            continue

        day_name = day_name_element.get_text(
            " ",
            strip=True
        )

        day_data = {
            "day": day_name,
            "lessons": []
        }

        lessons = day_element.select(".ws-lesson")

        for lesson_element in lessons:

            def get_text(selector):
                element = lesson_element.select_one(selector)

                if element:
                    return element.get_text(" ", strip=True)

                return ""

            time = get_text(".ws-time")
            title = get_text(".ws-title")
            course = get_text(".ws-course")
            teacher = get_text(".ws-teacher")

            # ==========================================
            # DARS HAVOLASINI OLISH
            # ==========================================

            meet_link = None

            join_element = lesson_element.select_one(
                ".ws-badge-join"
            )

            if join_element:

                meet_link = (
                    join_element.get("href")
                    or join_element.get("data-href")
                    or join_element.get("data-visit-online-lesson")
                )

                if not meet_link:
                    link_element = join_element.select_one("a")

                    if link_element:
                        meet_link = link_element.get("href")

            # ==========================================
            # HAVOLANI XAVFSIZ TEKSHIRISH
            # ==========================================

            if meet_link:

                meet_link = str(meet_link).strip()

                parsed_url = urlparse(meet_link)

                if parsed_url.scheme:
                    if parsed_url.scheme.lower() not in ("http", "https"):
                        meet_link = None

                elif meet_link.startswith("//"):
                    meet_link = "https:" + meet_link

                else:
                    meet_link = urljoin(BASE_URL, meet_link)

                if meet_link:
                    parsed_url = urlparse(meet_link)

                    if (
                        parsed_url.scheme not in ("http", "https")
                        or not parsed_url.netloc
                    ):
                        meet_link = None

            # ==========================================
            # DARS IDENTIFIKATORI
            # ==========================================

            lesson_id = (
                lesson_element.get("data-lesson-id")
                or lesson_element.get("data-id")
                or lesson_element.get("id")
            )

            # ==========================================
            # DARS HOLATINI ANIQLASH
            # ==========================================

            classes = lesson_element.get("class", [])

            if "ws-lesson-live" in classes:
                status = "live"

            elif "ws-lesson-past" in classes:
                status = "past"

            else:
                status = "upcoming"

            # ==========================================
            # DARS MA'LUMOTLARI
            # ==========================================

            lesson_data = {
                "time": time,
                "title": title,
                "course": course,
                "teacher": teacher,
                "meet_link": meet_link,
                "lesson_id": lesson_id,
                "status": status
            }

            day_data["lessons"].append(lesson_data)

        schedule.append(day_data)

    return schedule


# ==========================================
# 2. DARS JADVALINI TELEGRAM UCHUN FORMATLASH
# ==========================================

def format_schedule(schedule, lang="uz"):

    if lang not in ("uz", "ru"):
        lang = "uz"

    if not schedule:

        if lang == "ru":
            return "📭 На данный момент занятия не найдены."

        return "📭 Hozircha darslar topilmadi."

    if lang == "uz":

        labels = {
            "course": "📚 Fan",
            "teacher": "👨‍🏫 O'qituvchi",
            "live": "🔴 Dars davom etmoqda",
            "past": "✓ Dars yakunlangan",
            "upcoming": "⏳ Oldindagi dars",
            "join": "Darsga qo'shilish"
        }

    else:

        labels = {
            "course": "📚 Предмет",
            "teacher": "👨‍🏫 Преподаватель",
            "live": "🔴 Занятие идёт",
            "past": "✓ Занятие завершено",
            "upcoming": "⏳ Предстоящее занятие",
            "join": "Присоединиться к занятию"
        }

    messages = []

    for day in schedule:

        day_name = escape(str(day.get("day", "")))

        day_lines = [
            f"📅 <b>{day_name}</b>"
        ]

        for lesson in day.get("lessons", []):

            time = escape(str(lesson.get("time") or ""))

            title = escape(
                str(lesson.get("title") or "Noma'lum dars")
            )

            course = escape(str(lesson.get("course") or ""))

            teacher = escape(str(lesson.get("teacher") or ""))

            status = lesson.get("status", "upcoming")

            if status not in labels:
                status = "upcoming"

            day_lines.append("")

            if time:
                day_lines.append(f"🕒 <b>{time}</b>")

            day_lines.append(f"📖 {title}")

            if course:
                day_lines.append(
                    f"{labels['course']}: {course}"
                )

            if teacher:
                day_lines.append(
                    f"{labels['teacher']}: {teacher}"
                )

            day_lines.append(labels[status])

            meet_link = lesson.get("meet_link")

            if meet_link:

                safe_url = escape(
                    str(meet_link),
                    quote=True
                )

                day_lines.append(
                    f'🔗 <a href="{safe_url}">'
                    f'{labels["join"]}</a>'
                )

        messages.append("\n".join(day_lines))

    return "\n\n".join(messages)
