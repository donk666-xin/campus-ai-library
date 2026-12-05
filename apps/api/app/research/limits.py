import uuid
from typing import cast

from fastapi import HTTPException
from redis import Redis
from redis.exceptions import RedisError

from app.dependencies import RATE_SCRIPT


def limit_retrieval(redis: Redis, user_id: uuid.UUID) -> None:
    try:
        count = int(cast(str, redis.eval(RATE_SCRIPT, 1, f"retrieval:{user_id}", 60)))
        if count > 30:
            raise HTTPException(429, "语义检索过于频繁，请稍后再试")
    except RedisError:
        raise HTTPException(503, "检索限流服务暂时不可用") from None
