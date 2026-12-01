import os
import json
import asyncpg

from security import encrypt_text, decrypt_text

DATABASE_URL = os.getenv("DATABASE_URL")

pool = None


async def connect_db():
    global pool

    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL topilmadi!")

    pool = await asyncpg.create_pool(
        dsn=DATABASE_URL,
        min_size=1,
        max_size=5,
        command_timeout=30,
        ssl="require"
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


async def save_student_schedule(telegram_id, schedule_data):
    schedule_json = json.dumps(
        schedule_data,
        ensure_ascii=False
    )

    async with pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO student_schedules (
                telegram_id, schedule_data, fetched_at, updated_at
            )
            VALUES ($1, $2::jsonb, NOW(), NOW())
            ON CONFLICT (telegram_id)
            DO UPDATE SET
                schedule_data = EXCLUDED.schedule_data,
                fetched_at = NOW(),
                updated_at = NOW()
        """, telegram_id, schedule_json)

async def get_student_schedule(telegram_id):
    async with pool.acquire() as conn:
        return await conn.fetchrow("""
            SELECT schedule_data, fetched_at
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


print("database.py yuklandi")