import os
import json
import asyncpg

from security import encrypt_text, decrypt_text, rotate_text

DATABASE_URL = os.getenv("DATABASE_URL")

pool = None


async def connect_db():
    global pool

    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL topilmadi!")

    pool = await asyncpg.create_pool(
        dsn=DATABASE_URL,
        min_size=1,
        max_size=16,
        command_timeout=30,
        ssl=os.getenv("DATABASE_SSL", "require")
    )

    async with pool.acquire() as conn:

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                telegram_id BIGINT PRIMARY KEY,
                full_name TEXT,
                username TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                language TEXT NOT NULL DEFAULT 'uz',
                created_at TIMESTAMPTZ DEFAULT NOW(),
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS student_credentials (
                telegram_id BIGINT PRIMARY KEY
                    REFERENCES users(telegram_id) ON DELETE CASCADE,
                encrypted_username TEXT NOT NULL,
                encrypted_password TEXT NOT NULL,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        await conn.execute("""
            ALTER TABLE student_credentials
                ADD COLUMN IF NOT EXISTS journal_passes TEXT[],
                ADD COLUMN IF NOT EXISTS journal_next TIMESTAMPTZ
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS student_schedules (
                telegram_id BIGINT PRIMARY KEY
                    REFERENCES users(telegram_id) ON DELETE CASCADE,
                schedule_data JSONB NOT NULL,
                fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        # --- Yangi imkoniyatlar uchun ustunlar va jadval ---
        await conn.execute("""
            ALTER TABLE users
                ADD COLUMN IF NOT EXISTS reminders_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                ADD COLUMN IF NOT EXISTS remind_minutes INTEGER NOT NULL DEFAULT 10,
                ADD COLUMN IF NOT EXISTS morning_digest BOOLEAN NOT NULL DEFAULT FALSE,
                ADD COLUMN IF NOT EXISTS portal_first_name TEXT,
                ADD COLUMN IF NOT EXISTS start_alerts BOOLEAN NOT NULL DEFAULT TRUE
        """)

        # Jadval keshi qaysi tilda olingan (til almashganda qayta olish uchun)
        await conn.execute("""
            ALTER TABLE student_schedules
                ADD COLUMN IF NOT EXISTS lang TEXT
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS sent_notifications (
                telegram_id BIGINT NOT NULL
                    REFERENCES users(telegram_id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                key TEXT NOT NULL,
                sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (telegram_id, kind, key)
            )
        """)

        # Existing rows are delivered. Only unfinished deliveries have a lease.
        await conn.execute("""
            ALTER TABLE sent_notifications
                ADD COLUMN IF NOT EXISTS delivery_id UUID,
                ADD COLUMN IF NOT EXISTS lease_until TIMESTAMPTZ
        """)

        # --- Ikkinchi universitet (do-kazankiu.ru, Moodle + Google Calendar) ---
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS moodle_accounts (
                telegram_id BIGINT PRIMARY KEY
                    REFERENCES users(telegram_id) ON DELETE CASCADE,
                encrypted_username TEXT NOT NULL,
                encrypted_password TEXT NOT NULL,
                full_name TEXT,
                group_name TEXT,
                schedule_url TEXT,
                calendar_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
                discovered_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS moodle_schedules (
                telegram_id BIGINT PRIMARY KEY
                    REFERENCES users(telegram_id) ON DELETE CASCADE,
                events JSONB NOT NULL,
                fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)

        # Foydalanish muddati: NULL — umrbod (avval tasdiqlanganlar ham umrbod qoladi)
        await conn.execute("""
            ALTER TABLE users
                ADD COLUMN IF NOT EXISTS access_until TIMESTAMPTZ,
                ADD COLUMN IF NOT EXISTS access_period TEXT,
                ADD COLUMN IF NOT EXISTS expiry_warned BOOLEAN NOT NULL DEFAULT FALSE,
                ADD COLUMN IF NOT EXISTS terms_accepted_at TIMESTAMPTZ
        """)

        # Bot yetib bora olmagan foydalanuvchi (botni bloklagan yoki Telegram akkaunti o'chirilgan):
        # qachon va nima sababdan. left_reason qaytgan foydalanuvchi admin tasdiqlaguncha saqlanadi.
        await conn.execute("""
            ALTER TABLE users
                ADD COLUMN IF NOT EXISTS left_at TIMESTAMPTZ,
                ADD COLUMN IF NOT EXISTS left_reason TEXT
        """)

        # Saytga BIRINCHI marta ulangan vaqt (chiqib ketsa ham o'chmaydi): bepul hafta bir marta beriladi,
        # admin ro'yxatida yangi ulanganlar boshida turadi
        await conn.execute("""
            ALTER TABLE users
                ADD COLUMN IF NOT EXISTS connected_at TIMESTAMPTZ,
                ADD COLUMN IF NOT EXISTS trial_closed BOOLEAN NOT NULL DEFAULT FALSE,
                ADD COLUMN IF NOT EXISTS offer_accepted_at TIMESTAMPTZ
        """)

        # Xato login-parol urinishlari (bot qayta ishga tushsa ham saqlanadi)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS login_failures (
                telegram_id BIGINT NOT NULL,
                failed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS login_failures_user ON login_failures (telegram_id, failed_at)
        """)

        # Bu ustun paydo bo'lishidan oldin ulanganlar
        await conn.execute("""
            UPDATE users u
            SET connected_at = COALESCE(
                (SELECT c.updated_at FROM student_credentials c WHERE c.telegram_id = u.telegram_id),
                u.created_at, NOW()
            )
            WHERE u.connected_at IS NULL
              AND (EXISTS (SELECT 1 FROM student_credentials c WHERE c.telegram_id = u.telegram_id)
                   OR EXISTS (SELECT 1 FROM moodle_accounts m WHERE m.telegram_id = u.telegram_id))
        """)

        # Admin bilan suhbat: qaysi chatdagi qaysi xabar qaysi suhbatdoshga tegishli
        # (Telegram'da xabarga «Javob berish» qilinganda kimga yuborishni bilish uchun)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS support_links (
                chat_id BIGINT NOT NULL,
                message_id BIGINT NOT NULL,
                peer_id BIGINT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (chat_id, message_id)
            )
        """)

        # Jadval o'zgarishi haqida xabar berish uchun: shu kunning oxirgi marta ko'rilgan darslari
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS schedule_snapshots (
                telegram_id BIGINT NOT NULL
                    REFERENCES users(telegram_id) ON DELETE CASCADE,
                day DATE NOT NULL,
                lang TEXT,
                sources TEXT,
                data JSONB NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (telegram_id, day)
            )
        """)

        # Bot sozlamalari (masalan, /video qo'llanmasining Telegram file_id si)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS bot_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)

        # Bir martalik: avval botdan foydalanib, botni bloklab ketgan (login-paroli o'chirilgan) muddatli
        # foydalanuvchilar ham «ulangan» deb belgilanadi — qaytib kirganda bepul hafta qayta berilmasin
        if not await conn.fetchval("SELECT 1 FROM bot_settings WHERE key = 'connected_at_backfill_left'"):
            await conn.execute("""
                UPDATE users SET connected_at = COALESCE(left_at, created_at, NOW())
                WHERE connected_at IS NULL AND left_at IS NOT NULL AND access_period IS NOT NULL
            """)
            await conn.execute("""
                INSERT INTO bot_settings (key, value) VALUES ('connected_at_backfill_left', '1')
                ON CONFLICT (key) DO NOTHING
            """)

    print("PostgreSQL bilan aloqa o'rnatildi!")


async def close_db():
    global pool

    if pool:
        await pool.close()
        pool = None


async def register_user(telegram_id, full_name, username, language="uz"):
    """language — faqat YANGI foydalanuvchi uchun boshlang'ich til (mavjud foydalanuvchining tili o'zgarmaydi)."""

    async with pool.acquire() as conn:

        await conn.execute("""
            INSERT INTO users (
                telegram_id, full_name, username, language
            )
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (telegram_id)
            DO UPDATE SET
                full_name = EXCLUDED.full_name,
                username = EXCLUDED.username,
                updated_at = NOW()
        """, telegram_id, full_name, username, language)

        user = await conn.fetchrow("""
            SELECT status FROM users
            WHERE telegram_id = $1
        """, telegram_id)

        return user["status"]


async def get_user(telegram_id):
    async with pool.acquire() as conn:
        return await conn.fetchrow("""
            SELECT * FROM users
            WHERE telegram_id = $1
        """, telegram_id)


async def get_user_language(telegram_id):
    async with pool.acquire() as conn:
        result = await conn.fetchval("""
            SELECT language FROM users
            WHERE telegram_id = $1
        """, telegram_id)

        return result or "uz"


async def set_user_language(telegram_id, language):
    async with pool.acquire() as conn:
        await conn.execute("""
            UPDATE users
            SET language = $2,
                updated_at = NOW()
            WHERE telegram_id = $1
        """, telegram_id, language)


async def is_approved(telegram_id):
    """Tasdiqlangan va foydalanish muddati tugamagan."""

    async with pool.acquire() as conn:
        return bool(await conn.fetchval("""
            SELECT status = 'approved' AND (access_until IS NULL OR access_until > NOW())
            FROM users
            WHERE telegram_id = $1
        """, telegram_id))


async def accept_terms(telegram_id):
    """Foydalanuvchi ommaviy ofertani qabul qildi (birinchi rozilik vaqti saqlanadi)."""

    async with pool.acquire() as conn:
        await conn.execute("""
            UPDATE users
            SET terms_accepted_at = COALESCE(terms_accepted_at, NOW()), updated_at = NOW()
            WHERE telegram_id = $1
        """, telegram_id)


class SharedSubscriptionError(Exception):
    """Muddat shu Telegram hisobiga boshqa manbadan o‘tgan."""


async def grant_access(telegram_id, until, period, *, replace_lifetime=False):
    """
    Admin tasdiqladi yoki muddatni uzaytirdi: until=None — umrbod.
    Qaytgan foydalanuvchi (left_reason bor) bo'lsa — eslatma sozlamalari standart holatga qaytadi.
    """

    async with pool.acquire() as conn, conn.transaction():
        if replace_lifetime and until is not None:
            # sync_terms ham avval users satrini qulflaydi. Ilovasiz botda
            # app_bot_terms jadvali bo‘lmasligi mumkin.
            await conn.fetchval("SELECT telegram_id FROM users WHERE telegram_id = $1 FOR UPDATE", telegram_id)
            if await conn.fetchval("SELECT to_regclass('app_bot_terms') IS NOT NULL"):
                if await conn.fetchval("""
                    SELECT EXISTS (SELECT 1 FROM app_bot_terms
                        WHERE telegram_id = $1 AND until > GREATEST($2::timestamptz, NOW()))
                """, telegram_id, until):
                    raise SharedSubscriptionError
        return await conn.fetchval("""
            UPDATE users
            SET status = 'approved',
                access_until = $2,
                access_period = $3,
                expiry_warned = FALSE,
                trial_closed = FALSE,
                -- Obunani uzaytirdi (pullik muddat): ofertaga rozilik shu payt (obuna xabarlarida yozilgan)
                offer_accepted_at = CASE WHEN $3 NOT IN ('1w', 'week') THEN NOW() ELSE offer_accepted_at END,
                reminders_enabled = CASE WHEN left_reason IS NOT NULL THEN TRUE ELSE reminders_enabled END,
                remind_minutes = CASE WHEN left_reason IS NOT NULL THEN 10 ELSE remind_minutes END,
                morning_digest = CASE WHEN left_reason IS NOT NULL THEN FALSE ELSE morning_digest END,
                start_alerts = CASE WHEN left_reason IS NOT NULL THEN TRUE ELSE start_alerts END,
                left_at = NULL,
                left_reason = NULL,
                updated_at = NOW()
            WHERE telegram_id = $1 AND (
                CASE WHEN $4::boolean THEN status = 'approved' AND access_until IS NULL
                     ELSE $2::timestamptz IS NULL OR status <> 'approved' OR access_until IS NOT NULL END
            )
            RETURNING TRUE
        """, telegram_id, until, period, replace_lifetime)


class AccessChanged(Exception):
    """Ulanish paytida foydalanuvchining holati o'zgardi (admin bloklagan, muddat tugagan va h.k.): hech narsa saqlanmadi."""


# Saytga ulana oladiganlar (main.may_connect bilan bir xil qoida): faol; yangi (muddati yo'q); yoki 1 haftasi
# hech qachon ulanmasdan o'tib ketgan (admin ataylab tugatmagan bo'lsa)
_MAY_CONNECT = """
    (status = 'approved' AND (access_until IS NULL OR access_until > NOW()))
    OR (status = 'pending' AND access_period IS NULL)
    OR (status IN ('approved', 'expired') AND access_period = '1w' AND connected_at IS NULL AND NOT trial_closed)
"""


async def save_connection(telegram_id, trial_until, kiu=None, moodle=None):
    """
    Saytga ulanish natijasini BITTA tranzaksiyada saqlaydi: login-parol, jadval, birinchi ulanish va bepul hafta,
    foydalanish boshlangani (terms_accepted_at). Biror qadam xato bersa — hech narsa saqlanmaydi.
    Foydalanuvchi shu orada bloklangan yoki ruxsati yo'qolgan bo'lsa — AccessChanged.
    kiu=(username, password, schedule, lang); moodle=(username, password, full_name, group_name,
    schedule_url, calendar_ids, events).
    Qaytaradi: (birinchi marta ulandimi, bepul hafta tugash vaqti yoki None).
    """

    async with pool.acquire() as conn:
        async with conn.transaction():
            allowed = await conn.fetchval(f"""
                SELECT ({_MAY_CONNECT}) FROM users WHERE telegram_id = $1 FOR UPDATE
            """, telegram_id)

            if not allowed:
                raise AccessChanged(telegram_id)

            if kiu:
                username, password, schedule, lang = kiu
                await conn.execute("""
                    INSERT INTO student_credentials (telegram_id, encrypted_username, encrypted_password, updated_at)
                    VALUES ($1, $2, $3, NOW())
                    ON CONFLICT (telegram_id) DO UPDATE SET
                        encrypted_username = EXCLUDED.encrypted_username,
                        encrypted_password = EXCLUDED.encrypted_password,
                        journal_passes = NULL, journal_next = NULL,
                        updated_at = NOW()
                """, telegram_id, encrypt_text(username), encrypt_text(password))
                await conn.execute("""
                    INSERT INTO student_schedules (telegram_id, schedule_data, lang, fetched_at, updated_at)
                    VALUES ($1, $2::jsonb, $3, NOW(), NOW())
                    ON CONFLICT (telegram_id) DO UPDATE SET
                        schedule_data = EXCLUDED.schedule_data, lang = EXCLUDED.lang,
                        fetched_at = NOW(), updated_at = NOW()
                """, telegram_id, json.dumps(schedule, ensure_ascii=False), lang)

            if moodle:
                username, password, full_name, group_name, schedule_url, calendar_ids, events = moodle
                await conn.execute("""
                    INSERT INTO moodle_accounts (
                        telegram_id, encrypted_username, encrypted_password, full_name,
                        group_name, schedule_url, calendar_ids, discovered_at, updated_at
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, NOW(), NOW())
                    ON CONFLICT (telegram_id) DO UPDATE SET
                        encrypted_username = EXCLUDED.encrypted_username,
                        encrypted_password = EXCLUDED.encrypted_password,
                        full_name = EXCLUDED.full_name, group_name = EXCLUDED.group_name,
                        schedule_url = EXCLUDED.schedule_url, calendar_ids = EXCLUDED.calendar_ids,
                        discovered_at = NOW(), updated_at = NOW()
                """, telegram_id, encrypt_text(username), encrypt_text(password), full_name, group_name,
                    schedule_url, json.dumps(list(calendar_ids)))
                await conn.execute("""
                    INSERT INTO moodle_schedules (telegram_id, events, fetched_at)
                    VALUES ($1, $2::jsonb, NOW())
                    ON CONFLICT (telegram_id) DO UPDATE SET events = EXCLUDED.events, fetched_at = NOW()
                """, telegram_id, json.dumps(events, ensure_ascii=False))

            # Birinchi ulanish: bepul hafta — yangi foydalanuvchiga va 1 haftasi ulanmasdan o'tganga
            until = await conn.fetchval("""
                UPDATE users
                SET status = 'approved',
                    access_until = GREATEST(access_until, $2),
                    access_period = '1w',
                    expiry_warned = FALSE,
                    connected_at = NOW(),
                    left_at = NULL,
                    left_reason = NULL,
                    updated_at = NOW()
                WHERE telegram_id = $1
                  AND connected_at IS NULL
                  AND NOT trial_closed
                  AND ((status = 'pending' AND access_period IS NULL)
                       OR (status IN ('approved', 'expired') AND access_period = '1w'))
                RETURNING access_until
            """, telegram_id, trial_until)

            first = until is not None or bool(await conn.fetchval("""
                UPDATE users SET connected_at = NOW()
                WHERE telegram_id = $1 AND connected_at IS NULL
                RETURNING TRUE
            """, telegram_id))

            # Foydalanishni boshladi (bot ishlashi uchun belgi; ofertaga rozilik — offer_accepted_at)
            await conn.execute("""
                UPDATE users SET terms_accepted_at = COALESCE(terms_accepted_at, NOW()) WHERE telegram_id = $1
            """, telegram_id)

    return first, until


async def count_login_failures(telegram_id, seconds):
    return await pool.fetchval("""
        SELECT COUNT(*) FROM login_failures
        WHERE telegram_id = $1 AND failed_at > NOW() - make_interval(secs => $2)
    """, telegram_id, float(seconds))


async def add_login_failure(telegram_id):
    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO login_failures (telegram_id) VALUES ($1)", telegram_id)
        await conn.execute("DELETE FROM login_failures WHERE failed_at < NOW() - INTERVAL '1 day'")


async def end_access_allowed(telegram_id):
    async with pool.acquire() as conn:
        return bool(await conn.fetchval("SELECT status = 'approved' FROM users WHERE telegram_id = $1", telegram_id))


async def end_access(telegram_id):
    """
    Admin muddatni HOZIR tugatdi (masalan, xato uzaytirilgan bo'lsa): holat 'expired', tugash vaqti — hozir.
    Faqat faol (approved) foydalanuvchi uchun. Qaytaradi: language — tugatilgan bo'lsa, aks holda None.
    """

    async with pool.acquire() as conn:
        return await conn.fetchval("""
            UPDATE users
            SET status = 'expired',
                access_until = NOW(),
                expiry_warned = TRUE,
                trial_closed = TRUE,   -- admin ataylab tugatdi: ulansa ham bepul hafta qayta boshlanmaydi
                updated_at = NOW()
            WHERE telegram_id = $1 AND status = 'approved'
            RETURNING COALESCE(language, 'uz')
        """, telegram_id)


async def forget_user(telegram_id):
    """
    Foydalanuvchini bazadan butunlay o'chiradi (login-parol, jadval, sozlamalar, muddat — ON DELETE CASCADE):
    /start bossa, yangi foydalanuvchi bo'ladi. Bloklangan va botni tark etganlar o'chirilmaydi.
    """

    async with pool.acquire() as conn:
        async with conn.transaction():
            deleted = bool(await conn.fetchval("""
                DELETE FROM users
                WHERE telegram_id = $1 AND status NOT IN ('blocked', 'left')
                RETURNING TRUE
            """, telegram_id))

            if deleted:
                await conn.execute("DELETE FROM login_failures WHERE telegram_id = $1", telegram_id)

    return deleted


# ---------- Bot yetib bora olmagan / qaytgan foydalanuvchi ----------

LEFT_BLOCKED = "blocked"    # foydalanuvchi botni bloklagan
LEFT_DELETED = "deleted"    # Telegram akkaunti o'chirilgan


async def mark_user_left(telegram_id, reason):
    """
    Botni bloklagan yoki akkaunti o'chirilgan foydalanuvchi: login-parol, jadval va eslatma tarixi
    DARHOL o'chiriladi; holati 'left' (admin bloklagan / rad etilgan bo'lsa — o'zgarmaydi).
    Obuna muddati va «avval foydalangan» belgisi (access_period) saqlanadi.
    Qaytaradi: foydalanuvchi qatori — birinchi marta belgilanganda (admin xabari uchun), aks holda None.
    """

    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow("""
                UPDATE users
                SET status = CASE WHEN status IN ('approved', 'expired', 'pending')
                                  THEN 'left' ELSE status END,
                    left_at = NOW(),
                    left_reason = $2,
                    portal_first_name = NULL,
                    updated_at = NOW()
                WHERE telegram_id = $1
                  AND left_at IS NULL
                RETURNING telegram_id, full_name, username, status, access_until, access_period
            """, telegram_id, reason)

            for table in (
                "student_credentials", "student_schedules",
                "moodle_accounts", "moodle_schedules", "sent_notifications",
                "schedule_snapshots",
            ):
                await conn.execute(f"DELETE FROM {table} WHERE telegram_id = $1", telegram_id)

    return row


async def mark_user_returned(telegram_id):
    """
    Botga qaytgan foydalanuvchi ('left' -> 'pending'): admin tasdig'ini kutadi. left_reason va left_at
    admin qaror qilguncha saqlanadi (adminga «qaytgan» deb ko'rsatish uchun).
    Qaytaradi: qator — 'left' holatidan qaytganda, aks holda None.
    """

    async with pool.acquire() as conn:
        return await conn.fetchrow("""
            UPDATE users
            SET status = 'pending', updated_at = NOW()
            WHERE telegram_id = $1 AND status = 'left'
            RETURNING telegram_id, full_name, username, language, access_until, access_period,
                      left_at, left_reason, terms_accepted_at
        """, telegram_id)


async def restore_returned_user(telegram_id):
    """
    Admin qaytgan foydalanuvchini tasdiqladi — obuna muddati O'ZGARMAYDI. Muddat bu orada tugagan bo'lsa
    holat 'expired' (uzaytirish so'raladi). Eslatma sozlamalari standart holatga qaytadi.
    Qaytaradi: (status, access_until, access_period) yoki None (qaytgan foydalanuvchi emas).
    """

    async with pool.acquire() as conn:
        return await conn.fetchrow("""
            UPDATE users
            SET status = CASE WHEN access_until IS NOT NULL AND access_until <= NOW()
                              THEN 'expired' ELSE 'approved' END,
                expiry_warned = FALSE,
                reminders_enabled = TRUE,
                remind_minutes = 10,
                morning_digest = FALSE,
                start_alerts = TRUE,
                left_at = NULL,
                left_reason = NULL,
                updated_at = NOW()
            WHERE telegram_id = $1
              AND status = 'pending'
              AND left_reason IS NOT NULL
              AND access_period IS NOT NULL
            RETURNING status, access_until, access_period
        """, telegram_id)


async def expire_due_users():
    """Muddati tugaganlarni «expired» qiladi va ularni qaytaradi (xabar yuborish uchun)."""

    async with pool.acquire() as conn:
        return await conn.fetch("""
            UPDATE users
            SET status = 'expired', updated_at = NOW()
            WHERE status = 'approved'
              AND access_until IS NOT NULL
              AND access_until <= NOW()
            RETURNING telegram_id, full_name, username, language, access_period, access_until
        """)


async def users_to_warn(before_seconds):
    """Muddati yaqinda tugaydiganlar (har biri bir marta ogohlantiriladi)."""

    async with pool.acquire() as conn:
        return await conn.fetch("""
            SELECT telegram_id, language, access_period, access_until FROM users
            WHERE status = 'approved'
              AND NOT expiry_warned
              AND access_until IS NOT NULL
              AND access_until > NOW()
              AND access_until <= NOW() + make_interval(secs => $1)
        """, float(before_seconds))


async def mark_expiry_warned(telegram_id, until):
    """Xabar yuborilayotganda uzaytirilgan yangi muddatni belgilamaymiz."""
    async with pool.acquire() as conn:
        await conn.execute("""
            UPDATE users SET expiry_warned = TRUE
            WHERE telegram_id = $1 AND access_until = $2 AND status = 'approved'
        """, telegram_id, until)


async def update_user_status(telegram_id, status):
    allowed_statuses = {
        "pending", "approved", "rejected", "blocked", "expired", "left"
    }

    if status not in allowed_statuses:
        raise ValueError("Noto'g'ri foydalanuvchi holati!")

    async with pool.acquire() as conn:
        await conn.execute("""
            UPDATE users
            SET status = $2,
                updated_at = NOW()
            WHERE telegram_id = $1
        """, telegram_id, status)


async def save_student_schedule(telegram_id, schedule_data, lang="uz", fetched_at=None):
    """
    fetched_at — saytga so'rov BOSHLANGAN vaqt. Bazada undan yangiroq jadval bo'lsa
    (keyinroq boshlangan so'rov oldinroq tugagan), eski javob yozilmaydi.
    fetched_at=None (login / yangi akkaunt) — har doim yoziladi, vaqt — NOW().
    Qaytaradi: True — saqlandi, False — bazadagi yangiroq jadval qoldi.
    """

    schedule_json = json.dumps(
        schedule_data,
        ensure_ascii=False
    )

    async with pool.acquire() as conn:
        status = await conn.execute("""
            INSERT INTO student_schedules (
                telegram_id, schedule_data, lang, fetched_at, updated_at
            )
            VALUES ($1, $2::jsonb, $3, COALESCE($4::timestamptz, NOW()), NOW())
            ON CONFLICT (telegram_id)
            DO UPDATE SET
                schedule_data = EXCLUDED.schedule_data,
                lang = EXCLUDED.lang,
                fetched_at = EXCLUDED.fetched_at,
                updated_at = NOW()
            WHERE $4::timestamptz IS NULL
               OR student_schedules.fetched_at <= EXCLUDED.fetched_at
        """, telegram_id, schedule_json, lang, fetched_at)

    return str(status).endswith(" 1")

async def get_student_schedule(telegram_id):
    async with pool.acquire() as conn:
        return await conn.fetchrow("""
            SELECT schedule_data, fetched_at, lang
            FROM student_schedules
            WHERE telegram_id = $1
        """, telegram_id)


async def save_student_credentials(
    telegram_id,
    username,
    password
):
    encrypted_username = encrypt_text(username)
    encrypted_password = encrypt_text(password)

    async with pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO student_credentials (
                telegram_id,
                encrypted_username,
                encrypted_password,
                updated_at
            )
            VALUES ($1, $2, $3, NOW())
            ON CONFLICT (telegram_id)
            DO UPDATE SET
                encrypted_username = EXCLUDED.encrypted_username,
                encrypted_password = EXCLUDED.encrypted_password,
                journal_passes = NULL, journal_next = NULL,
                updated_at = NOW()
        """,
        telegram_id,
        encrypted_username,
        encrypted_password
        )


async def get_student_credentials(telegram_id):
    async with pool.acquire() as conn:
        result = await conn.fetchrow("""
            SELECT encrypted_username, encrypted_password
            FROM student_credentials
            WHERE telegram_id = $1
        """, telegram_id)

    if not result:
        return None

    return {
        "username": decrypt_text(result["encrypted_username"]),
        "password": decrypt_text(result["encrypted_password"])
    }



# ==========================================
# FOYDALANUVCHI SOZLAMALARI
# ==========================================

DEFAULT_SETTINGS = {
    "reminders_enabled": True,
    "remind_minutes": 10,
    "morning_digest": False,
    "start_alerts": True,
}

_SETTING_FIELDS = set(DEFAULT_SETTINGS)


async def get_user_settings(telegram_id):
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT reminders_enabled, remind_minutes, morning_digest, start_alerts,
                   access_until, access_period
            FROM users
            WHERE telegram_id = $1
        """, telegram_id)

    return dict(row) if row else dict(DEFAULT_SETTINGS)


async def update_user_settings(telegram_id, **fields):
    fields = {k: v for k, v in fields.items() if k in _SETTING_FIELDS}

    if not fields:
        return

    assignments = ", ".join(
        f"{name} = ${index}"
        for index, name in enumerate(fields, start=2)
    )

    async with pool.acquire() as conn:
        await conn.execute(
            f"UPDATE users SET {assignments}, updated_at = NOW() "
            f"WHERE telegram_id = $1",
            telegram_id,
            *fields.values()
        )


# ==========================================
# ESLATMALAR
# ==========================================

async def get_portal_first_name(telegram_id):
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "SELECT portal_first_name FROM users WHERE telegram_id = $1",
            telegram_id
        )


async def set_portal_first_name(telegram_id, first_name):
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE users SET portal_first_name = $2, updated_at = NOW() "
            "WHERE telegram_id = $1",
            telegram_id,
            first_name
        )


async def get_notification_targets():
    """Eslatma yoki ertalabki xabar olishi kerak bo'lgan foydalanuvchilar."""

    async with pool.acquire() as conn:
        return await conn.fetch("""
            SELECT u.telegram_id, u.language, u.reminders_enabled,
                   u.remind_minutes, u.morning_digest, u.start_alerts,
                   EXISTS (SELECT 1 FROM student_credentials c WHERE c.telegram_id = u.telegram_id)
                       AS on_site1,
                   EXISTS (SELECT 1 FROM moodle_accounts m WHERE m.telegram_id = u.telegram_id)
                       AS on_site2
            FROM users u
            WHERE u.status = 'approved'
              AND (u.access_until IS NULL OR u.access_until > NOW())
              AND (u.reminders_enabled OR u.morning_digest OR u.start_alerts)
              AND (
                  EXISTS (SELECT 1 FROM student_credentials c WHERE c.telegram_id = u.telegram_id)
                  OR EXISTS (SELECT 1 FROM moodle_accounts m WHERE m.telegram_id = u.telegram_id)
              )
        """)


async def claim_lesson_batch(telegram_id, kind, keys, delivery_id):
    """Yangi va eski kalit juftliklari. Bitta xabardagi darslarni atomar band qilamiz."""
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            INSERT INTO sent_notifications (telegram_id, kind, key, delivery_id, lease_until)
            SELECT $1, $2, item.new_key, $5, NOW() + INTERVAL '3 minutes'
            FROM unnest($3::text[], $4::text[]) AS item(new_key, old_key)
            WHERE NOT EXISTS (
                SELECT 1 FROM sent_notifications old
                WHERE old.telegram_id = $1 AND old.kind = $2 AND old.key = item.old_key
                    AND (old.lease_until IS NULL OR old.lease_until > NOW())
            )
            ON CONFLICT (telegram_id, kind, key) DO UPDATE
            SET delivery_id = EXCLUDED.delivery_id, lease_until = EXCLUDED.lease_until, sent_at = NOW()
            WHERE sent_notifications.lease_until <= NOW()
            RETURNING key
        """, telegram_id, kind, list(keys), list(keys.values()), delivery_id)
    return {row["key"] for row in rows}


async def finish_delivery(telegram_id, kind, keys, delivery_id):
    await pool.execute("""
        UPDATE sent_notifications SET delivery_id = NULL, lease_until = NULL, sent_at = NOW()
        WHERE telegram_id = $1 AND kind = $2 AND key = ANY($3::text[]) AND delivery_id = $4
    """, telegram_id, kind, list(keys), delivery_id)


async def claim_notification(telegram_id, kind, key, delivery_id=None):
    """True qaytarsa — bu xabar hali yuborilmagan va endi bizniki."""

    if delivery_id is not None:
        return bool(await claim_lesson_batch(telegram_id, kind, {key: key}, delivery_id))

    async with pool.acquire() as conn:
        result = await conn.execute("""
            INSERT INTO sent_notifications (telegram_id, kind, key)
            VALUES ($1, $2, $3)
            ON CONFLICT DO NOTHING
        """, telegram_id, kind, key)

    return result.endswith(" 1")


async def release_notification(telegram_id, kind, key, delivery_id=None):
    """Yuborish muvaffaqiyatsiz bo'lsa, keyingi urinish uchun belgini olib tashlaydi."""

    async with pool.acquire() as conn:
        await conn.execute("""
            DELETE FROM sent_notifications
            WHERE telegram_id = $1 AND kind = $2 AND key = $3
                AND delivery_id IS NOT DISTINCT FROM $4::uuid
        """, telegram_id, kind, key, delivery_id)


async def save_support_link(chat_id, message_id, peer_id):
    async with pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO support_links (chat_id, message_id, peer_id)
            VALUES ($1, $2, $3)
            ON CONFLICT (chat_id, message_id) DO UPDATE SET peer_id = EXCLUDED.peer_id
        """, chat_id, message_id, peer_id)


async def get_support_peer(chat_id, message_id):
    async with pool.acquire() as conn:
        return await conn.fetchval("""
            SELECT peer_id FROM support_links WHERE chat_id = $1 AND message_id = $2
        """, chat_id, message_id)


async def cleanup_support_links(days=60):
    async with pool.acquire() as conn:
        await conn.execute("""
            DELETE FROM support_links
            WHERE created_at < NOW() - make_interval(days => $1)
        """, days)


async def cleanup_notifications(days=7):
    async with pool.acquire() as conn:
        await conn.execute("""
            DELETE FROM sent_notifications
            WHERE sent_at < NOW() - make_interval(days => $1)
        """, days)
        await conn.execute("""
            DELETE FROM schedule_snapshots WHERE day < CURRENT_DATE - 2
        """)


async def get_schedule_snapshot(telegram_id, day):
    """Shu kunning oxirgi marta ko'rilgan darslari: {"lang", "sources", "data"} yoki None."""

    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT lang, sources, data FROM schedule_snapshots
            WHERE telegram_id = $1 AND day = $2
        """, telegram_id, day)

    if not row:
        return None

    data = row["data"]

    if isinstance(data, str):
        data = json.loads(data)

    return {"lang": row["lang"], "sources": row["sources"], "data": data}


async def save_schedule_snapshot(telegram_id, day, lang, sources, data):
    async with pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO schedule_snapshots (telegram_id, day, lang, sources, data)
            VALUES ($1, $2, $3, $4, $5::jsonb)
            ON CONFLICT (telegram_id, day) DO UPDATE SET
                lang = EXCLUDED.lang, sources = EXCLUDED.sources,
                data = EXCLUDED.data, updated_at = NOW()
        """, telegram_id, day, lang, sources, json.dumps(data, ensure_ascii=False))


# ==========================================
# MA'LUMOTLARNI O'CHIRISH (talaba uchun)
# ==========================================

async def delete_student_data(telegram_id):
    """IKKALA universitet: login/parol, saqlangan jadval va eslatma tarixini to'liq o'chiradi."""

    async with pool.acquire() as conn:
        async with conn.transaction():
            for table in (
                "student_credentials", "student_schedules",
                "moodle_accounts", "moodle_schedules", "sent_notifications",
                "schedule_snapshots",
            ):
                await conn.execute(
                    f"DELETE FROM {table} WHERE telegram_id = $1", telegram_id
                )
            await conn.execute(
                "UPDATE users SET portal_first_name = NULL WHERE telegram_id = $1",
                telegram_id
            )


async def delete_kiu_data(telegram_id):
    """Faqat birinchi universitet (uz.do-kazankiu.ru): login/parol va jadval."""

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                "DELETE FROM student_credentials WHERE telegram_id = $1", telegram_id
            )
            await conn.execute(
                "DELETE FROM student_schedules WHERE telegram_id = $1", telegram_id
            )

            # Ikkinchi universitet ulangan bo'lsa, ism o'shandan qoladi
            has_moodle = await conn.fetchval(
                "SELECT 1 FROM moodle_accounts WHERE telegram_id = $1", telegram_id
            )

            if not has_moodle:
                await conn.execute(
                    "UPDATE users SET portal_first_name = NULL WHERE telegram_id = $1",
                    telegram_id
                )


async def delete_moodle_data(telegram_id):
    """Faqat ikkinchi universitet (do-kazankiu.ru): login/parol va jadval."""

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                "DELETE FROM moodle_accounts WHERE telegram_id = $1", telegram_id
            )
            await conn.execute(
                "DELETE FROM moodle_schedules WHERE telegram_id = $1", telegram_id
            )


# ==========================================
# IKKINCHI UNIVERSITET (Moodle + Google Calendar)
# ==========================================

async def save_moodle_account(
    telegram_id, username, password, full_name, group_name, schedule_url, calendar_ids
):
    async with pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO moodle_accounts (
                telegram_id, encrypted_username, encrypted_password, full_name,
                group_name, schedule_url, calendar_ids, discovered_at, updated_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, NOW(), NOW())
            ON CONFLICT (telegram_id)
            DO UPDATE SET
                encrypted_username = EXCLUDED.encrypted_username,
                encrypted_password = EXCLUDED.encrypted_password,
                full_name = EXCLUDED.full_name,
                group_name = EXCLUDED.group_name,
                schedule_url = EXCLUDED.schedule_url,
                calendar_ids = EXCLUDED.calendar_ids,
                discovered_at = NOW(),
                updated_at = NOW()
        """,
            telegram_id,
            encrypt_text(username),
            encrypt_text(password),
            full_name,
            group_name,
            schedule_url,
            json.dumps(list(calendar_ids)),
        )


async def update_moodle_discovery(telegram_id, group_name, schedule_url, calendar_ids):
    async with pool.acquire() as conn:
        await conn.execute("""
            UPDATE moodle_accounts
            SET group_name = $2, schedule_url = $3, calendar_ids = $4::jsonb,
                discovered_at = NOW(), updated_at = NOW()
            WHERE telegram_id = $1
        """, telegram_id, group_name, schedule_url, json.dumps(list(calendar_ids)))


async def touch_moodle_discovery(telegram_id):
    """Qayta tekshirish muvaffaqiyatsiz bo'lsa ham, keyingi urinish ertaga bo'lsin."""

    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE moodle_accounts SET discovered_at = NOW() WHERE telegram_id = $1",
            telegram_id
        )


def _json_list(value):
    if isinstance(value, str):
        value = json.loads(value)

    return list(value or [])


async def get_moodle_account(telegram_id, with_credentials=False):
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT encrypted_username, encrypted_password, full_name, group_name,
                   schedule_url, calendar_ids, discovered_at
            FROM moodle_accounts
            WHERE telegram_id = $1
        """, telegram_id)

    if not row:
        return None

    account = {
        "full_name": row["full_name"],
        "group_name": row["group_name"],
        "schedule_url": row["schedule_url"],
        "calendar_ids": _json_list(row["calendar_ids"]),
        "discovered_at": row["discovered_at"],
    }

    if with_credentials:
        account["username"] = decrypt_text(row["encrypted_username"])
        account["password"] = decrypt_text(row["encrypted_password"])

    return account


async def save_moodle_events(telegram_id, events, fetched_at=None):
    """fetched_at — so'rov boshlangan vaqt; bazada yangiroq kalendar bo'lsa, eski javob yozilmaydi."""

    async with pool.acquire() as conn:
        status = await conn.execute("""
            INSERT INTO moodle_schedules (telegram_id, events, fetched_at)
            VALUES ($1, $2::jsonb, COALESCE($3::timestamptz, NOW()))
            ON CONFLICT (telegram_id)
            DO UPDATE SET events = EXCLUDED.events, fetched_at = EXCLUDED.fetched_at
            WHERE $3::timestamptz IS NULL
               OR moodle_schedules.fetched_at <= EXCLUDED.fetched_at
        """, telegram_id, json.dumps(events, ensure_ascii=False), fetched_at)

    return str(status).endswith(" 1")


async def get_moodle_events(telegram_id):
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT events, fetched_at FROM moodle_schedules WHERE telegram_id = $1",
            telegram_id
        )

    if not row:
        return None

    return {"events": _json_list(row["events"]), "fetched_at": row["fetched_at"]}


async def has_kiu_account(telegram_id):
    async with pool.acquire() as conn:
        return bool(await conn.fetchval(
            "SELECT 1 FROM student_credentials WHERE telegram_id = $1", telegram_id
        ))


async def has_moodle_account(telegram_id):
    async with pool.acquire() as conn:
        return bool(await conn.fetchval(
            "SELECT 1 FROM moodle_accounts WHERE telegram_id = $1", telegram_id
        ))


async def has_any_account(telegram_id):
    async with pool.acquire() as conn:
        return bool(await conn.fetchval("""
            SELECT EXISTS (SELECT 1 FROM student_credentials WHERE telegram_id = $1)
                OR EXISTS (SELECT 1 FROM moodle_accounts WHERE telegram_id = $1)
        """, telegram_id))


# ==========================================
# ADMINISTRATOR UCHUN
# ==========================================

async def ensure_owner(telegram_id, full_name="Administrator"):
    """Administrator har doim tasdiqlangan holatda bo'ladi."""

    async with pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO users (telegram_id, full_name, status)
            VALUES ($1, $2, 'approved')
            ON CONFLICT (telegram_id)
            DO UPDATE SET status = 'approved', access_until = NULL, access_period = 'life',
                          updated_at = NOW()
        """, telegram_id, full_name)


async def get_stats():
    async with pool.acquire() as conn:
        by_status = await conn.fetch(
            "SELECT status, COUNT(*) AS n FROM users GROUP BY status"
        )
        connected = await conn.fetchval(
            "SELECT COUNT(*) FROM student_credentials"
        )
        connected_moodle = await conn.fetchval(
            "SELECT COUNT(*) FROM moodle_accounts"
        )
        with_reminders = await conn.fetchval("""
            SELECT COUNT(*)
            FROM users u
            WHERE u.status = 'approved' AND u.reminders_enabled
              AND (u.access_until IS NULL OR u.access_until > NOW())
              AND (
                  EXISTS (SELECT 1 FROM student_credentials c WHERE c.telegram_id = u.telegram_id)
                  OR EXISTS (SELECT 1 FROM moodle_accounts m WHERE m.telegram_id = u.telegram_id)
              )
        """)

        unconnected = await conn.fetchval(f"SELECT COUNT(*) FROM users WHERE {_unconnected()}")
        returned = await conn.fetchval(
            "SELECT COUNT(*) FROM users WHERE status = 'pending' AND access_period IS NOT NULL"
        )

        left_by_reason = await conn.fetch(
            "SELECT left_reason, COUNT(*) AS n FROM users WHERE status = 'left' GROUP BY left_reason"
        )

    return {
        "left": {row["left_reason"]: row["n"] for row in left_by_reason},
        "by_status": {row["status"]: row["n"] for row in by_status},
        "connected": connected,
        "connected_moodle": connected_moodle,
        "with_reminders": with_reminders,
        "unconnected": unconnected,
        "returned": returned,
    }


async def list_users(limit=30):
    async with pool.acquire() as conn:
        return await conn.fetch("""
            SELECT telegram_id, full_name, username, status, access_until, access_period, left_reason
            FROM users
            ORDER BY connected_at DESC NULLS LAST, created_at DESC
            LIMIT $1
        """, limit)


# ---------- Admin panel ----------

_NO_ACCOUNT = (
    "NOT EXISTS (SELECT 1 FROM student_credentials c WHERE c.telegram_id = users.telegram_id) "
    "AND NOT EXISTS (SELECT 1 FROM moodle_accounts m WHERE m.telegram_id = users.telegram_id)"
)

def _unconnected():
    """Hozir ulana oladigan, lekin hech bir saytga ulanmaganlar (_MAY_CONNECT), administratorsiz."""

    owner = int(os.getenv("OWNER_ID") or 0)

    return f"({_NO_ACCOUNT}) AND ({_MAY_CONNECT}) AND telegram_id <> {owner}"


_USER_FILTERS = {
    # nomi: (WHERE sharti, tartib). Yangi ulanganlar — boshida
    "all": ("TRUE", "connected_at DESC NULLS LAST, created_at DESC"),
    # hali ulanmaganlar + qaytgan, admin tasdig'ini kutayotganlar
    "pending": (None, "(status = 'pending' AND access_period IS NOT NULL) DESC, created_at DESC"),
    # muddati 7 kun ichida tugaydiganlar va allaqachon tugaganlar
    "expiring": (
        "(status = 'expired') OR (status = 'approved' AND access_until IS NOT NULL "
        "AND access_until <= NOW() + INTERVAL '7 days')",
        "access_until ASC NULLS LAST",
    ),
    # kamida bitta saytga (login-parol bilan) ulanganlar
    "connected": (
        "EXISTS (SELECT 1 FROM student_credentials c WHERE c.telegram_id = users.telegram_id) "
        "OR EXISTS (SELECT 1 FROM moodle_accounts m WHERE m.telegram_id = users.telegram_id)",
        "connected_at DESC NULLS LAST",
    ),
}


async def list_users_page(kind="all", offset=0, limit=10):
    """Admin panel ro'yxati: (qatorlar, jami soni)."""

    where, order = _USER_FILTERS.get(kind, _USER_FILTERS["all"])

    if kind == "pending":
        where = f"status = 'pending' OR ({_unconnected()})"

    async with pool.acquire() as conn:
        total = await conn.fetchval(f"SELECT COUNT(*) FROM users WHERE {where}")
        rows = await conn.fetch(f"""
            SELECT telegram_id, full_name, username, status, access_until, access_period, left_reason,
                   EXISTS (SELECT 1 FROM student_credentials c WHERE c.telegram_id = users.telegram_id) AS on_site1,
                   EXISTS (SELECT 1 FROM moodle_accounts m WHERE m.telegram_id = users.telegram_id) AS on_site2
            FROM users
            WHERE {where}
            ORDER BY {order}, telegram_id
            OFFSET $1 LIMIT $2
        """, offset, limit)

    return rows, total


async def find_users(query, limit=10):
    """ID, @username yoki ism bo'yicha qidirish."""

    query = (query or "").strip().lstrip("@")

    if not query:
        return []

    async with pool.acquire() as conn:
        if query.lstrip("-").isdigit():
            return await conn.fetch("""
                SELECT telegram_id, full_name, username, status, access_until, access_period, left_reason
                FROM users WHERE telegram_id = $1
            """, int(query))

        pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

        return await conn.fetch("""
            SELECT telegram_id, full_name, username, status, access_until, access_period, left_reason
            FROM users
            WHERE username ILIKE $1 OR full_name ILIKE $1
            ORDER BY created_at DESC
            LIMIT $2
        """, pattern, limit)


async def get_user_ids(status="approved"):
    """Shu holatdagi foydalanuvchilar (tasdiqlanganlardan — muddati tugamaganlari)."""

    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT telegram_id FROM users
            WHERE status = $1
              AND ($1 <> 'approved' OR access_until IS NULL OR access_until > NOW())
        """, status)

    return [row["telegram_id"] for row in rows]


async def get_broadcast_ids(audience="active"):
    """
    Hammaga xabar qabul qiluvchilari:
    active — faollar (tasdiqlangan, muddati tugamagan); expired — muddati tugaganlar
    (holati 'expired' yoki muddati o'tib, fon tekshiruvi hali belgilamagan); both — ikkalasi.
    unconnected — hali hech bir saytga ulanmaganlar (/start bosib, to'xtab qolganlar ham).
    Botni tark etgan, bloklangan va rad etilganlar kirmaydi.
    """

    conditions = {
        "active": "status = 'approved' AND (access_until IS NULL OR access_until > NOW())",
        "expired": "status = 'expired' OR (status = 'approved' AND access_until <= NOW())",
    }
    conditions["unconnected"] = _unconnected()
    conditions["both"] = f"({conditions['active']}) OR ({conditions['expired']})"

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"SELECT telegram_id FROM users WHERE {conditions.get(audience, conditions['active'])} "
            "ORDER BY telegram_id"
        )

    return [row["telegram_id"] for row in rows]


async def get_setting(key):
    async with pool.acquire() as conn:
        return await conn.fetchval("SELECT value FROM bot_settings WHERE key = $1", key)


async def set_setting(key, value):
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO bot_settings (key, value) VALUES ($1, $2)
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
            """,
            key, value
        )


async def get_reachable_ids():
    """Bot yetib bora oladi deb hisoblanayotgan barcha foydalanuvchilar (botni tark etganlar belgilanmagan)."""

    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT telegram_id FROM users WHERE left_at IS NULL ORDER BY telegram_id")

    return [row["telegram_id"] for row in rows]


async def rotate_all_credentials():
    """FERNET_KEY almashtirilganda barcha parollarni yangi kalit bilan qayta shifrlaydi."""

    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT telegram_id, encrypted_username, encrypted_password
            FROM student_credentials
        """)

        for row in rows:
            await conn.execute("""
                UPDATE student_credentials
                SET encrypted_username = $2, encrypted_password = $3
                WHERE telegram_id = $1
            """,
                row["telegram_id"],
                rotate_text(row["encrypted_username"]),
                rotate_text(row["encrypted_password"])
            )

        moodle_rows = await conn.fetch("""
            SELECT telegram_id, encrypted_username, encrypted_password
            FROM moodle_accounts
        """)

        for row in moodle_rows:
            await conn.execute("""
                UPDATE moodle_accounts
                SET encrypted_username = $2, encrypted_password = $3
                WHERE telegram_id = $1
            """,
                row["telegram_id"],
                rotate_text(row["encrypted_username"]),
                rotate_text(row["encrypted_password"])
            )

        app_rows = []

        # Mobil dastur hisoblari (jadval faqat MOBILE_API yoqilgan bo'lsa bor)
        if await conn.fetchval("SELECT to_regclass('app_accounts') IS NOT NULL"):
            app_rows = await conn.fetch("SELECT user_id, site, encrypted_username, encrypted_password FROM app_accounts")

        for row in app_rows:
            await conn.execute("""
                UPDATE app_accounts SET encrypted_username = $3, encrypted_password = $4 WHERE user_id = $1 AND site = $2
            """, row["user_id"], row["site"], rotate_text(row["encrypted_username"]), rotate_text(row["encrypted_password"]))

    return len(rows) + len(moodle_rows) + len(app_rows)


print("database.py yuklandi")

async def journal_enabled(user_id):
    return bool(await pool.fetchval(
        "SELECT journal_passes IS NOT NULL FROM student_credentials WHERE telegram_id=$1", user_id
    ))


async def enable_journal(user_id, baseline):
    return await pool.fetchval("""
        UPDATE student_credentials SET journal_passes=$2, journal_next=NOW()+interval '1 hour'
        WHERE telegram_id=$1 RETURNING TRUE
    """, user_id, baseline)


async def disable_journal(user_id):
    await pool.execute("""
        UPDATE student_credentials SET journal_passes=NULL, journal_next=NULL WHERE telegram_id=$1
    """, user_id)


async def next_journal():
    """Only opt-in accounts. Claim one check at a time, even across multiple workers."""
    return await pool.fetchrow("""
        WITH due AS (
            SELECT c.telegram_id, u.language
            FROM student_credentials c JOIN users u USING (telegram_id)
            WHERE c.journal_next <= NOW() AND c.journal_passes IS NOT NULL
              AND u.status='approved' AND (u.access_until IS NULL OR u.access_until>NOW())
              AND (u.terms_accepted_at IS NOT NULL OR u.telegram_id=$1)
            ORDER BY c.journal_next LIMIT 1 FOR UPDATE OF c SKIP LOCKED
        )
        UPDATE student_credentials c SET journal_next=NOW()+interval '1 hour'
        FROM due WHERE c.telegram_id=due.telegram_id
        RETURNING c.telegram_id, due.language, c.journal_passes, c.journal_next
    """, int(os.getenv("OWNER_ID") or 0))


async def journal_current(row):
    return await pool.fetchval("""
        SELECT EXISTS (
            SELECT 1 FROM student_credentials c JOIN users u USING (telegram_id)
            WHERE c.telegram_id=$1 AND c.journal_next=$2 AND u.status='approved'
              AND (u.access_until IS NULL OR u.access_until>NOW())
              AND (u.terms_accepted_at IS NOT NULL OR u.telegram_id=$3)
        )
    """, row["telegram_id"], row["journal_next"], int(os.getenv("OWNER_ID") or 0))


async def update_journal(row, passes):
    await pool.execute("""
        UPDATE student_credentials SET journal_passes=$3
        WHERE telegram_id=$1 AND journal_next=$2
    """, row["telegram_id"], row["journal_next"], passes)


async def postpone_journal(row):
    """Login xato bo'lsa, keyingi jurnal tekshiruvini 24 soatga qoldiradi."""
    await pool.execute("""
        UPDATE student_credentials SET journal_next=NOW()+interval '24 hours'
        WHERE telegram_id=$1 AND journal_next=$2
    """, row["telegram_id"], row["journal_next"])
