"""
Ilovaning ICHIDAGI admin panel uchun so'rovlar (/app/admin/...).

Kim admin: botda «🛠 Admin panel → 📱 Ilova → 🔑 Ilovadagi admin panel» bosilganda 10 daqiqalik bir martalik kod
beriladi. Kod ilovaga kiritilsa, FAQAT O'SHA TELEFON (token) admin bo'ladi. Ilovadagi tugma yashirilgani himoya emas:
har bir so'rovda ruxsatni server tekshiradi. Talaba paroli hech bir javobda qaytarilmaydi.
"""

import hmac
import json
import secrets
from datetime import timedelta

from aiohttp import web

import access
import database
import mobile_api as api
import portal
from mobile_api import ApiError

CODE_MINUTES = 10
CODE_ATTEMPTS = 5
PAGE = 30
HISTORY = 100
PLANS = ("1m", "3m", "6m", "1y")
AUDIENCES = ("all", "paid", "trial", "free")


# ---------- Ruxsat ----------

def _token_hash(request):
    header = request.headers.get("Authorization", "")

    return api._digest(header[7:].strip()) if header.startswith("Bearer ") else ""


async def is_admin(token_hash):
    return bool(await database.pool.fetchval("SELECT TRUE FROM app_admins WHERE token_hash = $1", token_hash))


async def _admin(request):
    user_id = await api._user(request)

    if not await is_admin(_token_hash(request)):
        raise ApiError(403, "not_admin")

    return user_id


async def new_code():
    """Bot chaqiradi (faqat OWNER_ID uchun). Eskisi bekor bo'ladi."""

    code = f"{secrets.randbelow(10 ** 8):08d}"

    await database.pool.execute("""
        INSERT INTO app_admin_code (id, code_hash, expires_at, attempts) VALUES (1, $1, $2, 0)
        ON CONFLICT (id) DO UPDATE SET code_hash = EXCLUDED.code_hash, expires_at = EXCLUDED.expires_at, attempts = 0
    """, api._digest(code), api._now() + timedelta(minutes=CODE_MINUTES))

    return code


async def devices():
    return await database.pool.fetchval("SELECT COUNT(*) FROM app_admins")


async def remove_devices():
    await database.pool.execute("DELETE FROM app_admin_code")
    await database.pool.execute("DELETE FROM app_admins")


async def activate(request):
    await api._user(request)
    code = await _text(request, "code", 20)

    async with database.pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                "UPDATE app_admin_code SET attempts = attempts + 1 WHERE id = 1 AND expires_at > NOW() RETURNING *"
            )
            good = bool(row) and row["attempts"] <= CODE_ATTEMPTS and hmac.compare_digest(
                row["code_hash"], api._digest(code.replace(" ", ""))
            )

            if good:
                await conn.execute("DELETE FROM app_admin_code")
                await conn.execute(
                    "INSERT INTO app_admins (token_hash) VALUES ($1) ON CONFLICT DO NOTHING", _token_hash(request)
                )

    if not good:
        raise ApiError(403, "bad_code")

    api.logger.warning("Dastur: yangi admin qurilmasi qo'shildi")

    return web.json_response(await _stats())


async def leave(request):
    await _admin(request)
    await database.pool.execute("DELETE FROM app_admins WHERE token_hash = $1", _token_hash(request))

    return web.json_response({"ok": True})


# ---------- So'rov va javob ----------

async def _body(request):
    try:
        body = await request.json()
    except ValueError:
        body = None

    if not isinstance(body, dict):
        raise ApiError(400, "bad_request")

    return body


async def _text(request, key="text", limit=api.MESSAGE_LIMIT):
    value = (await _body(request)).get(key)
    value = value.replace("\x00", "").strip() if isinstance(value, str) else ""

    if not 0 < len(value) <= limit:
        raise ApiError(400, "bad_request")

    return value


def _iso(value):
    return value.isoformat() if value else None


def _short(row):
    until = max(filter(None, (row["premium_until"], row["bot_until"]))) if row["paid"] else (
        row["trial_until"] if row["trial"] else None)

    return {
        "id": row["id"], "name": row["name"], "status": "paid" if row["paid"] else "trial" if row["trial"] else "free",
        "until": _iso(until), "waiting": row["waiting"], "blocked": row["blocked"], "sites": [s["site"] for s in row["sites"]],
        "created": _iso(row["created_at"]), "seen": _iso(row["last_seen"]),
    }


async def _card(user_id):
    row = await api.admin_user(user_id)

    if not row:
        raise ApiError(404, "no_user")

    return {
        **_short(row),
        "accounts": [{"site": s["site"], "login": s["login"], "name": s["name"], "group": s["group"],
                      "broken": s["auth_error"], "updated": _iso(s["fetched_at"])} for s in row["sites"]],
        "telegram": [{"id": p["telegram_id"], "name": p["full_name"] or "", "username": p["username"] or "",
                      "active": p["active"], "until": _iso(p["access_until"])} for p in row["telegram"]],
        "messages": [{"id": m["id"], "admin": m["from_admin"], "text": m["body"], "at": _iso(m["created_at"]),
                      "seen": bool(m["seen_at"]), "broadcast": m["broadcast"]}
                     for m in await api.admin_messages(user_id, HISTORY)],
    }


def _id(request):
    value = request.match_info["id"]

    if not value.isdigit() or len(value) > 15:
        raise ApiError(404, "no_user")

    return int(value)


async def _stats():
    await api.sync_bot_links()
    stats = await api.admin_stats()
    today = api._now().date()
    rows = {row["day"]: row["count"] for row in await database.pool.fetch("""
        SELECT (created_at AT TIME ZONE 'Asia/Tashkent')::date AS day, COUNT(*) AS count FROM app_users
        WHERE created_at > NOW() - INTERVAL '8 days' GROUP BY 1
    """)}
    read = {row["site"]: row["last"] for row in await database.pool.fetch(
        "SELECT site, MAX(fetched_at) AS last FROM app_accounts GROUP BY site"
    )}
    # Botda pullik obunasi bor, lekin ilovaga hali o'tmaganlar
    bot_only = await database.pool.fetchval(f"""
        SELECT COUNT(*) FROM users b WHERE {api._BOT_TERM} AND b.telegram_id <> $1 AND NOT EXISTS (
            SELECT 1 FROM app_bot_links l JOIN app_accounts a ON a.site = l.site AND a.login_hash = l.login_hash
            WHERE l.telegram_id = b.telegram_id)
    """, api.OWNER_ID)

    return {
        **{key: stats[key] for key in ("total", "new_today", "seen_today", "seen_week", "paid", "trial", "waiting", "broken")},
        "free": stats["total"] - stats["paid"] - stats["trial"], "blocked": stats["blocked"], "bot_only": bot_only,
        "days": [{"day": (today - timedelta(days=ago)).isoformat(), "count": rows.get(today - timedelta(days=ago), 0)}
                 for ago in range(6, -1, -1)],
        "sites": [{"site": site, "users": stats["sites"].get(site, 0), "read": _iso(read.get(site)),
                   "down": site == "uz" and portal.site_is_down()} for site in api.SITES],
        "prices": await api.prices(),
        "audience": {kind: await database.pool.fetchval(
            f"SELECT COUNT(*) FROM app_users u WHERE {api._USER_KINDS[kind]} AND NOT {api._BLOCKED}"
        ) for kind in AUDIENCES},
    }


# ---------- So'rovlar ----------

async def stats(request):
    await _admin(request)

    return web.json_response(await _stats())


async def users(request):
    await _admin(request)
    query = request.query.get("q", "").strip()[:100]
    offset = request.query.get("offset", "0")
    offset = int(offset) if offset.isdigit() and len(offset) < 9 else 0

    if query:
        rows = await api.admin_find(query, 50)
        total = len(rows)
    else:
        rows, total = await api.admin_list(request.query.get("kind", "all"), offset, PAGE)

    return web.json_response({"users": [_short(row) for row in rows], "total": total})


async def user(request):
    await _admin(request)

    return web.json_response(await _card(_id(request)))


async def grant(request):
    await _admin(request)
    user_id, period = _id(request), (await _body(request)).get("period")

    if not access.is_period(period):
        raise ApiError(400, "bad_request")

    await api.admin_grant(user_id, period)

    return web.json_response(await _card(user_id))


async def end(request):
    """Obuna loginga tegishli: shu login ulangan barcha Telegram'larda ham tugaydi."""

    await _admin(request)
    user_id = _id(request)

    if not await api.admin_user(user_id):
        raise ApiError(404, "no_user")

    await end_everywhere(user_id=user_id)

    return web.json_response(await _card(user_id))


async def end_everywhere(**who):
    for telegram_id, lang in await api.end_terms(**who):
        if api.notify_bot:
            try:
                await api.notify_bot(telegram_id, lang, None)
            except Exception:
                api.logger.warning("Muddat tugatilgani haqida xabar yuborilmadi: %s", telegram_id)


async def message(request):
    await _admin(request)
    user_id, text = _id(request), await _text(request)

    if not await api.admin_reply(user_id, text):
        raise ApiError(404, "no_user")

    return web.json_response(await _card(user_id))


async def block(request):
    """Bloklangan login ilovaga kira olmaydi (hisobini o'chirib, qayta ochsa ham)."""

    me = await _admin(request)
    user_id, on = _id(request), (await _body(request)).get("blocked")

    if not isinstance(on, bool) or (on and user_id == me):
        raise ApiError(400, "bad_request")

    async with database.pool.acquire() as conn:
        async with conn.transaction():
            if on:
                await conn.execute("""
                    INSERT INTO app_blocked (login_hash) SELECT login_hash FROM app_accounts WHERE user_id = $1
                    ON CONFLICT DO NOTHING
                """, user_id)
                await conn.execute("DELETE FROM app_tokens WHERE user_id = $1", user_id)
            else:
                await conn.execute(
                    "DELETE FROM app_blocked WHERE login_hash IN (SELECT login_hash FROM app_accounts WHERE user_id = $1)",
                    user_id,
                )

    return web.json_response(await _card(user_id))


async def broadcast(request):
    await _admin(request)
    body = await _body(request)
    kind, text = body.get("kind"), await _text(request)
    preview = body.get("preview", False)

    if kind not in AUDIENCES or not isinstance(preview, bool):
        raise ApiError(400, "bad_request")

    async with api._lock("broadcast"):
        # Tugma ikki marta bosilsa yoki internet uzilib qayta yuborilsa, talabaga ikki marta bormasin
        if await database.pool.fetchval("""
            SELECT TRUE FROM app_messages WHERE broadcast AND body = $1 AND created_at > NOW() - INTERVAL '10 minutes' LIMIT 1
        """, text):
            raise ApiError(409, "duplicate")

        rows = await database.pool.fetch(f"""
            INSERT INTO app_messages (user_id, from_admin, body, broadcast, show_preview)
            SELECT u.id, TRUE, $1, TRUE, $2 FROM app_users u WHERE {api._USER_KINDS[kind]} AND NOT {api._BLOCKED} RETURNING user_id
        """, text, preview)

    await api.push.notify([row["user_id"] for row in rows])

    return web.json_response({"sent": len(rows), "preview": preview})


async def set_prices(request):
    await _admin(request)
    new = (await _body(request)).get("prices")

    if not isinstance(new, dict) or set(new) != set(PLANS) or not all(
        type(value) is int and 1000 <= value <= 10_000_000 for value in new.values()
    ):
        raise ApiError(400, "bad_prices")

    await database.pool.execute("""
        INSERT INTO app_settings (key, value) VALUES ('prices', $1::jsonb)
        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
    """, json.dumps(new))

    return web.json_response(await _stats())


def routes():
    return [
        web.post("/app/admin/activate", activate),
        web.post("/app/admin/leave", leave),
        web.get("/app/admin/stats", stats),
        web.get("/app/admin/users", users),
        web.get("/app/admin/users/{id}", user),
        web.post("/app/admin/users/{id}/grant", grant),
        web.post("/app/admin/users/{id}/end", end),
        web.post("/app/admin/users/{id}/message", message),
        web.post("/app/admin/users/{id}/block", block),
        web.post("/app/admin/broadcast", broadcast),
        web.post("/app/admin/prices", set_prices),
    ]
