"""
Mobil ilovaga push (Firebase Cloud Messaging, HTTP v1).

Xabarda matn YO'Q: u faqat ilovani uyg'otadi («serverda yangilik bor»). Ilova jadvalni serverdan o'zi oladi, xabarni
o'zi ko'rsatadi va dars eslatmalarini yangi vaqtga ko'chiradi. Shuning uchun Google'ga dars yoki talaba haqida ma'lumot
bormaydi va bitta o'zgarish ikki marta ko'rsatilmaydi.

Railway Variables: FIREBASE_KEY — Firebase «service account» JSON faylining to'liq matni. Bo'lmasa push yuborilmaydi,
qolgan hammasi avvalgidek ishlaydi (ilova o'zi taxminan 30 daqiqada bir tekshiradi). Bu yerdagi xato hech narsani to'xtatmaydi.

iPhone: xuddi shunday matnsiz xabar to'g'ridan-to'g'ri Apple (APNs) orqali ketadi. Railway Variables: APNS_KEY (.p8 faylining
to'liq matni), APNS_KEY_ID, APNS_TEAM_ID; APNS_SANDBOX=1 — faqat Xcode'dan o'rnatilgan sinov ilovasi uchun. Ilova iPhone
manzilini «ios:» bilan beradi. Android va iPhone bir-biriga bog'liq emas: birining kaliti bo'lmasa, ikkinchisi ishlayveradi.
"""

import asyncio
import base64
import json
import logging
import os
import time

import aiohttp
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

import database

logger = logging.getLogger(__name__)

# APNs includes the private device token in the request path. Keep status diagnostics only.
logging.getLogger("httpx").setLevel(logging.WARNING)

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SEND_URL = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"
TTL = "86400s"                # telefon o'chiq bo'lsa, xabar bir kun kutadi
PARALLEL = 10

APPLE = "ios:"
APPLE_TOPIC = os.getenv("APNS_TOPIC", "uz.kazanschedule.app")
APPLE_TOKEN_SECONDS = 50 * 60   # Apple imzoni 20 daqiqadan tez-tez almashtirmaslikni, 1 soatdan eskirtirmaslikni talab qiladi

_tasks = set()
_access = {"token": None, "until": 0}
_key = None
_apple = None
_apple_access = {"token": None, "at": 0}


def load_key():
    """Kalitni o'qiydi. Qaytaradi: True — push yoqilgan. Xatoda kalitning o'zi jurnalga yozilmaydi."""

    apple = _load_apple()

    return _load_firebase() or apple


def _load_apple():
    global _apple
    _apple = None
    values = [(os.getenv(name) or "").strip() for name in ("APNS_KEY", "APNS_KEY_ID", "APNS_TEAM_ID")]

    if not any(values):
        return False

    try:
        if not all(values):
            raise ValueError("APNS_KEY, APNS_KEY_ID va APNS_TEAM_ID uchalasi kerak")

        private = serialization.load_pem_private_key(values[0].replace("\\n", "\n").encode(), None)

        if not isinstance(private, ec.EllipticCurvePrivateKey):
            raise ValueError("bu .p8 kalit emas")

        host = "api.sandbox.push.apple.com" if os.getenv("APNS_SANDBOX") == "1" else "api.push.apple.com"
        _apple = {"private": private, "kid": values[1], "team": values[2], "url": f"https://{host}/3/device/"}
        _apple_access.update(token=None, at=0)
    except Exception as error:
        logger.error("Apple push kaliti noto'g'ri (%s): iPhone'larga push o'chiq.", type(error).__name__)
        return False

    return True


def _load_firebase():
    global _key
    _key = None
    raw = (os.getenv("FIREBASE_KEY") or "").strip()

    if not raw:
        return False

    try:
        data = json.loads(raw, strict=False)
        _key = {
            "project": data["project_id"], "email": data["client_email"],
            "private": serialization.load_pem_private_key(data["private_key"].replace("\\n", "\n").encode(), None),
        }
    except Exception as error:
        logger.error("FIREBASE_KEY noto'g'ri (%s): push o'chiq. JSON faylning to'liq matni kerak.", type(error).__name__)
        return False

    return True


def enabled():
    return _key is not None or _apple is not None


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


async def _bearer(session, fresh=False):
    if not fresh and _access["token"] and _access["until"] > time.time() + 60:
        return _access["token"]

    now = int(time.time())
    body = b".".join(_b64(json.dumps(part).encode()) for part in (
        {"alg": "RS256", "typ": "JWT"},
        {"iss": _key["email"], "scope": SCOPE, "aud": TOKEN_URL, "iat": now, "exp": now + 3600},
    ))
    signed = body + b"." + _b64(_key["private"].sign(body, padding.PKCS1v15(), hashes.SHA256()))

    async with session.post(TOKEN_URL, data={
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": signed.decode(),
    }) as response:
        if response.status != 200:
            raise RuntimeError(f"Google kalitni qabul qilmadi ({response.status})")

        data = await response.json()

    _access.update(token=data["access_token"], until=now + int(data.get("expires_in", 3600)))

    return _access["token"]


def _invalid_token(status, text):
    """Only a token-specific FCM response should remove a device."""
    if status not in (400, 404):
        return False
    try:
        error = json.loads(text)["error"]
        details = error["details"]
    except (ValueError, KeyError, TypeError):
        return False
    if not isinstance(details, list):
        return False
    for detail in details:
        if not isinstance(detail, dict) or detail.get("@type") != "type.googleapis.com/google.firebase.fcm.v1.FcmError":
            continue
        code = detail.get("errorCode")
        if status == 404 and code == "UNREGISTERED":
            return True
        if status == 400 and code == "INVALID_ARGUMENT":
            message = str(error.get("message", "")).lower()
            if "registration token" in message and "not a valid" in message:
                return True
    return False


async def _send_one(session, slots, target, urgent):
    message = {"message": {
        "token": target,
        "data": {"kind": "sync"},
        "android": {"priority": "HIGH" if urgent else "NORMAL", "ttl": TTL, "collapse_key": "sync"},
    }}

    async with slots:
        for attempt in range(3):
            headers = {"Authorization": f"Bearer {await _bearer(session, fresh=attempt > 0 and status == 401)}"}

            async with session.post(SEND_URL.format(project=_key["project"]), json=message, headers=headers) as response:
                status, text = response.status, await response.text()

            if status == 200:
                return True

            if _invalid_token(status, text):
                # Ilova o'chirilgan yoki token eskirgan
                await database.pool.execute("UPDATE app_tokens SET push_token = NULL WHERE push_token = $1", target)
                return False

            if status not in (401, 429) and status < 500:
                break

            if attempt < 2:
                await asyncio.sleep(2 * (attempt + 1))

    logger.warning("Push yuborilmadi: javob %s", status)
    return False


def _apple_bearer(fresh=False):
    now = int(time.time())

    if fresh or not _apple_access["token"] or now - _apple_access["at"] > APPLE_TOKEN_SECONDS:
        body = b".".join(_b64(json.dumps(part).encode()) for part in (
            {"alg": "ES256", "kid": _apple["kid"]}, {"iss": _apple["team"], "iat": now},
        ))
        r, s = decode_dss_signature(_apple["private"].sign(body, ec.ECDSA(hashes.SHA256())))
        token = body + b"." + _b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
        _apple_access.update(token=token.decode(), at=now)

    return _apple_access["token"]


async def _send_apple(client, slots, target):
    status = reason = None

    async with slots:
        for attempt in range(3):
            response = await client.post(
                _apple["url"] + target.removeprefix(APPLE),
                json={"aps": {"content-available": 1}, "kind": "sync"},
                # Matnsiz xabar uchun Apple faqat 5-darajani qabul qiladi
                headers={"authorization": f"bearer {_apple_bearer(reason == 'ExpiredProviderToken')}",
                         "apns-topic": APPLE_TOPIC, "apns-push-type": "background", "apns-priority": "5",
                         "apns-expiration": str(int(time.time()) + 86400), "apns-collapse-id": "sync"},
            )
            status = response.status_code

            if status == 200:
                return True

            try:
                reason = response.json().get("reason")
            except ValueError:
                reason = None

            if status == 410:
                # Ilova o'chirilgan. BadDeviceToken'da o'chirilmaydi: u server sozlamasi (sandbox) xatosidan ham chiqadi
                await database.pool.execute("UPDATE app_tokens SET push_token = NULL WHERE push_token = $1", target)
                return False

            if reason != "ExpiredProviderToken" and status != 429 and status < 500:
                break

            if attempt < 2 and reason != "ExpiredProviderToken":
                await asyncio.sleep(2 * (attempt + 1))

    logger.warning("iPhone push yuborilmadi: javob %s %s", status, reason)
    return False


async def _deliver_apple(targets):
    try:
        import httpx   # HTTP/2: Apple boshqasini qabul qilmaydi

        async with httpx.AsyncClient(http2=True, timeout=20) as client:
            slots = asyncio.Semaphore(PARALLEL)
            done = await asyncio.gather(*(_send_apple(client, slots, target) for target in targets), return_exceptions=True)

        failed = [result for result in done if isinstance(result, Exception)]

        if failed:
            logger.warning("iPhone push yuborilmadi: %s (%s ta)", type(failed[0]).__name__, len(failed))

        return sum(result is True for result in done)
    except Exception as error:
        logger.warning("iPhone push yuborilmadi: %s", type(error).__name__)
        return 0


async def deliver(targets, urgent):
    apple = [target for target in targets if target.startswith(APPLE)]
    google = [target for target in targets if not target.startswith(APPLE)]

    return sum(await asyncio.gather(
        _deliver_google(google, urgent) if google and _key else _nothing(),
        _deliver_apple(apple) if apple and _apple else _nothing(),
    ))


async def _nothing():
    return 0


async def _deliver_google(targets, urgent):
    try:
        timeout = aiohttp.ClientTimeout(total=20)

        async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as session:
            await _bearer(session)
            slots = asyncio.Semaphore(PARALLEL)
            done = await asyncio.gather(
                *(_send_one(session, slots, target, urgent) for target in targets), return_exceptions=True
            )

        return sum(result is True for result in done)
    except Exception as error:
        logger.warning("Push yuborilmadi: %s", error if isinstance(error, RuntimeError) else type(error).__name__)
        return 0


def _start(targets, urgent):
    if targets:
        task = asyncio.create_task(deliver(targets, urgent))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)


async def notify(user_ids, urgent=True, skip=None):
    """Shu talabalarning hamma telefonini uyg'otadi (skip — so'rovni o'zi yuborgan telefon). Kutib turmaydi, xato bermaydi."""

    user_ids = [user_id for user_id in user_ids if user_id]

    if not enabled() or not user_ids:
        return

    try:
        _start([row["push_token"] for row in await database.pool.fetch("""
            SELECT DISTINCT push_token FROM app_tokens
            WHERE user_id = ANY($1::bigint[]) AND push_token IS NOT NULL AND token_hash IS DISTINCT FROM $2
        """, user_ids, skip)], urgent)
    except Exception:
        logger.exception("Push: telefonlar ro'yxati o'qilmadi")


async def notify_admins():
    """Admin panel ochilgan telefonlar: talaba xabar yozdi."""

    if not enabled():
        return

    try:
        _start([row["push_token"] for row in await database.pool.fetch("""
            SELECT DISTINCT t.push_token FROM app_tokens t JOIN app_admins a ON a.token_hash = t.token_hash
            WHERE t.push_token IS NOT NULL
        """)], True)
    except Exception:
        logger.exception("Push: admin telefonlari o'qilmadi")


async def save_token(token_hash, value):
    """Bitta telefon — bitta kirish: hisob almashsa, avvalgisiga xabar bormaydi."""

    async with database.pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                "UPDATE app_tokens SET push_token = NULL WHERE push_token = $1 AND token_hash <> $2", value, token_hash
            )
            await conn.execute("UPDATE app_tokens SET push_token = $1 WHERE token_hash = $2", value, token_hash)


async def phones():
    return await database.pool.fetchval("SELECT COUNT(DISTINCT push_token) FROM app_tokens WHERE push_token IS NOT NULL")
