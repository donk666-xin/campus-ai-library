import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import AuthSession, User
from app.security import COOKIE_NAME, csrf_token, token_digest

DB = Annotated[Session, Depends(get_db, scope="function")]
Config = Annotated[Settings, Depends(get_settings)]
SECURITY_LOCK = 73492001


def security_lock(db: Session) -> None:
    # Serialize privilege mutations, bootstrap and authenticated writes (small V1 workload).
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": SECURITY_LOCK})


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(
        get_settings().redis_url.get_secret_value(),
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
    )


RedisDep = Annotated[Redis, Depends(get_redis)]

RATE_SCRIPT = """
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return n
"""


def rate_limit(redis: Redis, settings: Settings, request: Request, email: str) -> None:
    # Ignore untrusted X-Forwarded-For. Deploy uvicorn behind a trusted proxy only.
    ip = request.client.host if request.client else "unknown"
    keys = [("ip", ip, settings.auth_ip_limit), ("account", email, settings.auth_account_limit)]
    try:
        for category, identity, limit in keys:
            count = int(
                cast(
                    str,
                    redis.eval(
                        RATE_SCRIPT,
                        1,
                        f"auth:{category}:{token_digest(identity)}",
                        settings.auth_window_seconds,
                    ),
                )
            )
            if count > limit:
                raise HTTPException(429, "尝试过于频繁，请稍后再试")
    except RedisError:
        raise HTTPException(503, "认证服务暂时不可用，请稍后再试") from None


@dataclass
class AuthContext:
    user: User
    session: AuthSession
    token: str


def authenticate(request: Request, db: DB, settings: Config) -> AuthContext:
    return authenticate_session(request, db, settings, lock_writes=True)


def authenticate_unlocked(request: Request, db: DB, settings: Config) -> AuthContext:
    # Binary uploads must not hold the global permission lock during network/file I/O.
    # The upload endpoint reauthenticates under the lock before finalizing its task.
    return authenticate_session(request, db, settings, lock_writes=False)


def authenticate_session(
    request: Request, db: Session, settings: Settings, *, lock_writes: bool
) -> AuthContext:
    token = request.cookies.get(COOKIE_NAME, "")
    if not token or len(token) > 128:
        raise HTTPException(401, "请先登录")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        if lock_writes:
            security_lock(db)
        provided = request.headers.get("X-CSRF-Token", "")
        if not hmac.compare_digest(provided, csrf_token(token, settings)):
            raise HTTPException(403, "请求校验失败，请刷新页面")
    session = db.scalar(
        select(AuthSession).where(
            AuthSession.token_hash == token_digest(token),
            AuthSession.expires_at > datetime.now(UTC),
        )
    )
    if session is None:
        raise HTTPException(401, "登录已过期，请重新登录")
    user = db.get(User, session.user_id)
    if user is None or user.status != "active":
        raise HTTPException(401, "登录已失效")
    return AuthContext(user, session, token)


Auth = Annotated[AuthContext, Depends(authenticate)]
UploadAuth = Annotated[AuthContext, Depends(authenticate_unlocked)]
