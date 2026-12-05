import os
import uuid

import pytest
from fastapi import HTTPException
from redis import Redis
from starlette.requests import Request

from app.config import get_settings
from app.dependencies import rate_limit


def test_real_redis_connection_and_atomic_rate_limit():
    url = os.environ.get("TEST_REDIS_URL")
    if not url:
        pytest.skip("TEST_REDIS_URL not set; real Redis integration runs in CI")
    redis = Redis.from_url(url, decode_responses=True)
    settings = get_settings().model_copy(update={"auth_account_limit": 1})
    key = uuid.uuid4().hex
    request = Request(
        {"type": "http", "method": "POST", "path": "/", "headers": [], "client": (key, 12345)}
    )
    try:
        assert redis.ping()
        rate_limit(redis, settings, request, key)
        with pytest.raises(HTTPException) as error:
            rate_limit(redis, settings, request, key)
        assert error.value.status_code == 429
    finally:
        # Keys expire naturally; never FLUSH a shared Redis instance.
        redis.close()
