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
        max_size=10,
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
                ADD COLUMN IF NOT EXISTS portal_first_name TEXT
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

    print("PostgreSQL bilan aloqa o'rnatildi!")


async def close_db():
    global pool

    if pool:
        await pool.close()
        pool = None


async def register_user(telegram_id, full_name, username):
    async with pool.acquire() as conn:

        await conn.execute("""
            INSERT INTO users (
                telegram_id, full_name, username
            )
            VALUES ($1, $2, $3)
            ON CONFLICT (telegram_id)
            DO UPDATE SET
                full_name = EXCLUDED.full_name,
                username = EXCLUDED.username,
                updated_at = NOW()
        """, telegram_id, full_name, username)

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
    async with pool.acquire() as conn:
        status = await conn.fetchval("""
            SELECT status FROM users
            WHERE telegram_id = $1
        """, telegram_id)

        return status == "approved"


async def update_user_status(telegram_id, status):
    allowed_statuses = {
        "pending", "approved", "rejected", "blocked"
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


async def save_student_schedule(telegram_id, schedule_data, lang="uz"):
    schedule_json = json.dumps(
        schedule_data,
        ensure_ascii=False
    )

    async with pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO student_schedules (
                telegram_id, schedule_data, lang, fetched_at, updated_at
            )
            VALUES ($1, $2::jsonb, $3, NOW(), NOW())
            ON CONFLICT (telegram_id)
            DO UPDATE SET
                schedule_data = EXCLUDED.schedule_data,
                lang = EXCLUDED.lang,
                fetched_at = NOW(),
                updated_at = NOW()
        """, telegram_id, schedule_json, lang)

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
}

_SETTING_FIELDS = set(DEFAULT_SETTINGS)


async def get_user_settings(telegram_id):
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT reminders_enabled, remind_minutes, morning_digest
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
                   u.remind_minutes, u.morning_digest
            FROM users u
            JOIN student_credentials c ON c.telegram_id = u.telegram_id
            WHERE u.status = 'approved'
              AND (u.reminders_enabled OR u.morning_digest)
        """)


async def claim_notification(telegram_id, kind, key):
    """True qaytarsa — bu xabar hali yuborilmagan va endi bizniki."""

    async with pool.acquire() as conn:
        result = await conn.execute("""
            INSERT INTO sent_notifications (telegram_id, kind, key)
            VALUES ($1, $2, $3)
            ON CONFLICT DO NOTHING
        """, telegram_id, kind, key)

    return result.endswith(" 1")


async def release_notification(telegram_id, kind, key):
    """Yuborish muvaffaqiyatsiz bo'lsa, keyingi urinish uchun belgini olib tashlaydi."""

    async with pool.acquire() as conn:
        await conn.execute("""
            DELETE FROM sent_notifications
            WHERE telegram_id = $1 AND kind = $2 AND key = $3
        """, telegram_id, kind, key)


async def cleanup_notifications(days=7):
    async with pool.acquire() as conn:
        await conn.execute("""
            DELETE FROM sent_notifications
            WHERE sent_at < NOW() - make_interval(days => $1)
        """, days)


# ==========================================
# MA'LUMOTLARNI O'CHIRISH (talaba uchun)
# ==========================================

async def delete_student_data(telegram_id):
    """Login/parol, saqlangan jadval va eslatma tarixini to'liq o'chiradi."""

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                "DELETE FROM student_credentials WHERE telegram_id = $1",
                telegram_id
            )
            await conn.execute(
                "DELETE FROM student_schedules WHERE telegram_id = $1",
                telegram_id
            )
            await conn.execute(
                "DELETE FROM sent_notifications WHERE telegram_id = $1",
                telegram_id
            )
            await conn.execute(
                "UPDATE users SET portal_first_name = NULL WHERE telegram_id = $1",
                telegram_id
            )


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
            DO UPDATE SET status = 'approved', updated_at = NOW()
        """, telegram_id, full_name)


async def get_stats():
    async with pool.acquire() as conn:
        by_status = await conn.fetch(
            "SELECT status, COUNT(*) AS n FROM users GROUP BY status"
        )
        connected = await conn.fetchval(
            "SELECT COUNT(*) FROM student_credentials"
        )
        with_reminders = await conn.fetchval("""
            SELECT COUNT(*)
            FROM users u
            JOIN student_credentials c ON c.telegram_id = u.telegram_id
            WHERE u.status = 'approved' AND u.reminders_enabled
        """)

    return {
        "by_status": {row["status"]: row["n"] for row in by_status},
        "connected": connected,
        "with_reminders": with_reminders,
    }


async def list_users(limit=30):
    async with pool.acquire() as conn:
        return await conn.fetch("""
            SELECT telegram_id, full_name, username, status
            FROM users
            ORDER BY created_at DESC
            LIMIT $1
        """, limit)


async def get_user_ids(status="approved"):
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT telegram_id FROM users WHERE status = $1", status
        )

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

    return len(rows)


print("database.py yuklandi")