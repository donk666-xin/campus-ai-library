import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy import select

from app.ai.adapters import adapter
from app.ai.crypto import decrypt
from app.ai.gateway import AIGateway, StreamRedactor
from app.ai.models import AIConfiguration
from app.ai.schemas import ENDPOINTS, ConfigurationInput, Invocation
from app.ai.transport import (
    AIError,
    ProviderTransport,
    endpoint,
    get_transport,
    public_ip,
    quiet_transport,
    resolve_public,
)
from app.config import get_settings
from app.models import AuditLog, UserPermission
from tests.conftest import login

KEY = f"fixture-{uuid.uuid4().hex}"
REPLACEMENT_KEY = f"fixture-{uuid.uuid4().hex}"
BASE = "/api/v1/ai"


class FakeTransport(ProviderTransport):
    def __init__(self):
        self.calls = []
        self.fail = False
        self.reflect = False
        self.before = None

    async def json(self, base, path, headers, payload):
        self.calls.append((base, path, headers, payload))
        if self.before:
            self.before()
        if self.fail:
            raise RuntimeError(KEY)
        text = KEY if self.reflect else "answer"
        if path.endswith("embeddings"):
            return {"data": [{"embedding": [0.1, 0.2]}]}
        if path.endswith(":embedContent"):
            return {"embedding": {"values": [0.1, 0.2]}}
        if path == "/messages":
            return {"content": [{"type": "text", "text": text}]}
        if path.endswith(":generateContent"):
            return {"candidates": [{"content": {"parts": [{"text": text}]}}]}
        return {"choices": [{"message": {"content": text}}]}

    async def events(self, base, path, headers, payload):
        self.calls.append((base, path, headers, payload))
        if self.fail:
            raise RuntimeError(KEY)
        pieces = [KEY[:8], KEY[8:]] if self.reflect else ["hello ", "world"]
        for piece in pieces:
            if path == "/messages":
                yield {
                    "type": "content_block_delta",
                    "delta": {"type": "text_delta", "text": piece},
                }
            elif ":streamGenerateContent" in path:
                yield {"candidates": [{"content": {"parts": [{"text": piece}]}}]}
            else:
                yield {"choices": [{"delta": {"content": piece}}]}
        if path == "/messages":
            yield {"type": "message_stop"}
        elif ":streamGenerateContent" in path:
            yield {"candidates": [{"finishReason": "STOP"}]}
        else:
            yield {"_done": True}


@pytest.fixture
def ai(client, monkeypatch):
    monkeypatch.setenv("AI_ENCRYPTION_KEY", "ab" * 32)
    get_settings.cache_clear()
    transport = FakeTransport()
    client.app.dependency_overrides[get_transport] = lambda: transport
    login(client, "student")
    yield transport
    get_settings.cache_clear()


def config(client, provider="openai", **changes):
    body = {
        "provider": provider,
        "endpoint": ENDPOINTS[provider] or "https://ai.example.com/v1",
        "model": "test-model",
        "api_key": KEY,
        "enabled": True,
        "is_default": True,
        **changes,
    }
    response = client.post(f"{BASE}/configurations", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def invoke(client, **changes):
    return client.post(
        f"{BASE}/invoke", json={"messages": [{"role": "user", "content": "hello"}], **changes}
    )


def test_encryption_replacement_deletion_and_no_key_response(client, db, ai, caplog):
    caplog.set_level(logging.DEBUG)
    item = config(client)
    row = db.get(AIConfiguration, uuid.UUID(item["id"]))
    original = row.credential
    assert KEY.encode() not in original and decrypt(row, get_settings()).get_secret_value() == KEY
    assert KEY not in json.dumps(item) and "credential" not in item
    assert KEY not in client.get(f"{BASE}/configurations").text
    body = {k: item[k] for k in ("provider", "endpoint", "model", "enabled", "is_default")}
    assert (
        client.put(
            f"{BASE}/configurations/{item['id']}",
            json={**body, "api_key": REPLACEMENT_KEY},
        ).status_code
        == 200
    )
    db.refresh(row)
    assert (
        row.credential != original
        and decrypt(row, get_settings()).get_secret_value() == REPLACEMENT_KEY
    )
    changed = row.credential
    assert client.put(f"{BASE}/configurations/{item['id']}", json=body).status_code == 200
    db.refresh(row)
    assert row.credential == changed
    assert client.delete(f"{BASE}/configurations/{item['id']}").status_code == 204
    assert db.scalar(select(AIConfiguration).where(AIConfiguration.id == row.id)) is None
    assert KEY not in caplog.text and REPLACEMENT_KEY not in caplog.text
    assert KEY not in str([a.details for a in db.scalars(select(AuditLog))])


@pytest.mark.parametrize("name", ["other", "admin", "owner"])
def test_configuration_isolation_even_owner(client, ai, name):
    item = config(client)
    client.post("/api/v1/auth/logout")
    login(client, name)
    path = f"{BASE}/configurations/{item['id']}"
    assert client.get(f"{BASE}/configurations").json()["items"] == []
    assert client.get(path).status_code == 404
    assert client.delete(path).status_code == 404
    assert client.post(path + "/test").status_code == 404
    assert invoke(client, config_id=item["id"]).status_code == 404
    body = {k: item[k] for k in ("provider", "endpoint", "model", "enabled", "is_default")}
    assert client.put(path, json={**body, "api_key": KEY}).status_code == 404


def test_one_default_and_disabled_config(client, ai):
    one = config(client)
    two = config(client)
    rows = client.get(f"{BASE}/configurations").json()["items"]
    assert sum(row["is_default"] for row in rows) == 1
    assert next(row for row in rows if row["id"] == two["id"])["is_default"]
    body = {k: two[k] for k in ("provider", "endpoint", "model")}
    assert (
        client.put(
            f"{BASE}/configurations/{two['id']}",
            json={**body, "enabled": False, "is_default": False},
        ).status_code
        == 200
    )
    assert invoke(client, config_id=two["id"]).status_code == 409
    assert invoke(client).status_code == 409
    assert invoke(client, config_id=one["id"]).status_code == 200


def test_allowlist_permission_and_missing_configuration(client, db, accounts, ai):
    assert invoke(client).status_code == 409
    assert client.get("/api/v1/documents").status_code == 200
    item = config(client)
    assert client.put(f"{BASE}/providers", json={"allowed": []}).status_code == 403
    client.post("/api/v1/auth/logout")
    login(client, "admin")
    assert client.put(f"{BASE}/providers", json={"allowed": []}).status_code == 403
    client.post("/api/v1/auth/logout")
    login(client, "owner")
    assert client.put(f"{BASE}/providers", json={"allowed": ["anthropic"]}).status_code == 200
    client.post("/api/v1/auth/logout")
    login(client, "student")
    assert invoke(client).status_code == 403
    assert not ai.calls
    assert client.delete(f"{BASE}/configurations/{item['id']}").status_code == 204
    db.add(UserPermission(user_id=accounts["student"].id, permission_code="ai.use", allowed=False))
    db.commit()
    assert invoke(client).status_code == 403


def test_absent_master_key_and_csrf(client, ai, monkeypatch):
    monkeypatch.setenv("AI_ENCRYPTION_KEY", "")
    get_settings.cache_clear()
    assert client.get("/api/v1/documents").status_code == 200
    assert not client.get(f"{BASE}/providers").json()["encryption_ready"]
    result = client.post(
        f"{BASE}/configurations",
        json={
            "provider": "openai",
            "endpoint": ENDPOINTS["openai"],
            "model": "test",
            "api_key": KEY,
        },
    )
    assert result.status_code == 503 and KEY not in result.text
    client.headers.pop("X-CSRF-Token")
    assert invoke(client).status_code == 403


def test_ciphertext_binding_and_tampering(client, db, ai):
    one, two = config(client), config(client)
    row1, row2 = (
        db.get(AIConfiguration, uuid.UUID(one["id"])),
        db.get(AIConfiguration, uuid.UUID(two["id"])),
    )
    assert row1.credential != row2.credential
    row2.credential = row1.credential
    db.commit()
    assert invoke(client, config_id=two["id"]).status_code == 503
    with pytest.raises(HTTPException):
        decrypt(row2, get_settings())


@pytest.mark.parametrize("provider", list(ENDPOINTS))
def test_provider_chat_stream_connection_and_embedding(client, ai, provider):
    item = config(client, provider)
    assert invoke(client).json()["text"] == "answer"
    assert client.post(f"{BASE}/configurations/{item['id']}/test").json() == {"ok": True}
    response = client.post(f"{BASE}/stream", json={"messages": [{"role": "user", "content": "Hi"}]})
    assert response.status_code == 200 and '"type":"done"' in response.text
    events = [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    assert "".join(e.get("text", "") for e in events) == "hello world"
    result = invoke(client, operation="embedding", text="hello", embedding_model="embedding-model")
    if provider in {"anthropic", "deepseek"}:
        assert result.status_code == 502 and "EMBEDDING_UNSUPPORTED" in result.text
    else:
        assert result.json()["embedding"] == [0.1, 0.2]
    first = ai.calls[0]
    if provider == "anthropic":
        assert first[1] == "/messages" and first[2]["x-api-key"] == KEY
    elif provider == "gemini":
        assert first[1].endswith(":generateContent") and first[2]["x-goog-api-key"] == KEY
        assert "key=" not in first[1]
    else:
        assert first[1] == "/chat/completions" and first[2]["Authorization"] == f"Bearer {KEY}"
    assert KEY not in repr(first[3])


@pytest.mark.parametrize("operation", ["explain", "summarize", "translate"])
def test_gateway_operations(client, ai, operation):
    config(client)
    assert (
        invoke(
            client, operation=operation, text="Learning material", language="English"
        ).status_code
        == 200
    )
    assert "Learning material" in ai.calls[-1][3]["messages"][0]["content"]


def test_exceptions_and_stream_do_not_expose_key(client, ai, caplog):
    config(client)
    ai.fail = True
    for route in ("invoke", "stream"):
        response = client.post(
            f"{BASE}/{route}", json={"messages": [{"role": "user", "content": "hello"}]}
        )
        assert KEY not in response.text and "PROVIDER_UNAVAILABLE" in response.text
    ai.fail, ai.reflect = False, True
    assert KEY not in invoke(client).text
    stream = client.post(
        f"{BASE}/stream", json={"messages": [{"role": "user", "content": "hello"}]}
    )
    assert KEY not in stream.text and "***" in stream.text
    assert KEY not in caplog.text
    invalid = client.post(f"{BASE}/configurations", json={"api_key": KEY, "provider": "bad"})
    assert KEY not in invalid.text


def test_request_releases_database_transaction(client, db, ai):
    config(client)
    ai.before = lambda: pytest.fail("transaction retained") if db.in_transaction() else None
    assert invoke(client).status_code == 200


@pytest.mark.parametrize(
    "url",
    [
        "http://api.example.com/v1",
        "https://localhost/v1",
        "https://127.0.0.1/v1",
        "https://169.254.169.254/v1",
        "https://10.0.0.1/v1",
        "https://[::1]/v1",
        "https://user:secret@api.example.com/v1",
        "https://api.example.com:444/v1",
        "https://api.example.com/v1?key=secret",
        "https://api.example.com/v1#foo",
        "https://api.example.com/../internal",
        "https://api.example.com/%2e%2e",
        "https://api.internal/v1",
        "https://224.0.0.1/v1",
    ],
)
def test_unsafe_endpoint_rejected(url):
    with pytest.raises(AIError):
        endpoint(url, "openai_compatible")


def test_dns_rebinding_private_mixed_answers(monkeypatch):
    async def run():
        loop = asyncio.get_running_loop()

        async def resolve(*args, **kwargs):
            return [
                (None, None, None, None, ("8.8.8.8", 443)),
                (None, None, None, None, ("127.0.0.1", 443)),
            ]

        monkeypatch.setattr(loop, "getaddrinfo", resolve)
        with pytest.raises(AIError, match="ENDPOINT_BLOCKED"):
            await resolve_public("attacker.example.com")

    asyncio.run(run())
    assert not public_ip("64:ff9b::7f00:1")
    assert not public_ip("2002:7f00:1::")


def test_stream_redaction_every_split():
    for split in range(1, len(KEY)):
        redactor = StreamRedactor(SecretStr(KEY))
        result = (
            redactor.feed("before " + KEY[:split])
            + redactor.feed(KEY[split:] + " after")
            + redactor.feed("", final=True)
        )
        assert result == "before *** after"


def test_transport_log_payloads_suppressed(caplog):
    quiet_transport()
    with caplog.at_level(logging.DEBUG):
        logging.getLogger("httpcore.http11").debug("upstream headers: %s", KEY)
        logging.getLogger("httpx").info("response: %s", KEY)
    assert KEY not in caplog.text


def test_provider_transport_pins_ip_keeps_sni_and_disables_redirects(monkeypatch):
    observed = {}

    async def resolve(host):
        observed["host"] = host
        return "8.8.8.8"

    class Client:
        def __init__(self, **kwargs):
            observed.update(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        @asynccontextmanager
        async def stream(self, method, url, **kwargs):
            observed["url"], observed["request"] = str(url), kwargs
            yield httpx.Response(200, json={"ok": True})

    monkeypatch.setattr("app.ai.transport.resolve_public", resolve)
    monkeypatch.setattr("app.ai.transport.httpx.AsyncClient", Client)
    result = asyncio.run(
        ProviderTransport().json(
            "https://api.example.com/v1", "/chat/completions", {"Authorization": KEY}, {}
        )
    )
    assert result == {"ok": True}
    assert observed["url"] == "https://8.8.8.8/v1/chat/completions"
    assert observed["request"]["headers"]["Host"] == "api.example.com"
    assert observed["request"]["extensions"]["sni_hostname"] == "api.example.com"
    assert not observed["trust_env"] and not observed["follow_redirects"]


def test_endpoint_change_requires_replacement_key(client, ai):
    item = config(client, "openai_compatible")
    body = {k: item[k] for k in ("provider", "endpoint", "model", "enabled", "is_default")}
    body["endpoint"] = "https://new-provider.example.com/v1"
    assert client.put(f"{BASE}/configurations/{item['id']}", json=body).status_code == 422
    assert KEY not in repr(
        ConfigurationInput(
            provider="openai", endpoint=ENDPOINTS["openai"], model="test", api_key=KEY
        )
    )


def test_ai_rate_limit(client, ai):
    config(client)
    for _ in range(20):
        assert invoke(client).status_code == 200
    assert invoke(client).status_code == 429


def test_gateway_deadline_and_invalid_vectors():
    class Hung:
        supports_embedding = True

        async def chat(self, *args):
            await asyncio.sleep(1)

        async def embedding(self, *args):
            return [float("nan")]

    gateway = AIGateway(Hung(), "model", SecretStr(KEY), 0.01)
    with pytest.raises(AIError, match="PROVIDER_TIMEOUT"):
        asyncio.run(gateway.run(Invocation(messages=[{"role": "user", "content": "hi"}])))
    with pytest.raises(AIError, match="PROVIDER_FORMAT_INVALID"):
        asyncio.run(
            gateway.run(Invocation(operation="embedding", text="hi", embedding_model="embed"))
        )


class WireTransport(ProviderTransport):
    def __init__(self, wire):
        self.wire, self.closed = wire, False

    @asynccontextmanager
    async def response(self, *args):
        wire = self.wire

        class Bytes(httpx.AsyncByteStream):
            async def __aiter__(self):
                # Deliberately split UTF-8 and SSE frame boundaries.
                for byte in wire:
                    yield bytes([byte])

        response = httpx.Response(200, stream=Bytes())
        try:
            yield response
        finally:
            await response.aclose()
            self.closed = True


def test_actual_sse_parser_unicode_multiline_and_done():
    wire = (
        ': heartbeat\r\ndata: {"choices":\r\n'
        'data: [{"delta":{"content":"你好😀"}}]}\r\n\r\ndata: [DONE]\r\n\r\n'
    ).encode()
    transport = WireTransport(wire)

    async def collect():
        client = adapter("openai", ENDPOINTS["openai"], SecretStr(KEY), transport)
        return "".join([part async for part in client.stream_chat("model", [], 64)])

    assert asyncio.run(collect()) == "你好😀"
    assert transport.closed


@pytest.mark.parametrize(
    "wire",
    [
        b'data: {"error":{"message":"secret"}}\n\n',
        b"data: not-json\n\n",
        b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n',
    ],
)
def test_malformed_and_incomplete_streams_are_not_success(wire):
    transport = WireTransport(wire)
    gateway = AIGateway(
        adapter("openai", ENDPOINTS["openai"], SecretStr(KEY), transport),
        "model",
        SecretStr(KEY),
        10,
    )

    async def collect():
        return [
            part
            async for part in gateway.stream_chat(
                Invocation(messages=[{"role": "user", "content": "hi"}])
            )
        ]

    with pytest.raises(AIError):
        asyncio.run(collect())
    assert transport.closed


def test_cancel_closes_provider_stream():
    class LongStream(FakeTransport):
        closed = False

        async def events(self, *args):
            try:
                while True:
                    yield {"choices": [{"delta": {"content": "x" * 100}}]}
                    await asyncio.sleep(0)
            finally:
                self.closed = True

    transport = LongStream()
    gateway = AIGateway(
        adapter("openai", ENDPOINTS["openai"], SecretStr(KEY), transport),
        "model",
        SecretStr(KEY),
        10,
    )

    async def cancel():
        source = gateway.stream_chat(Invocation(messages=[{"role": "user", "content": "hi"}]))
        await anext(source)
        await source.aclose()
        assert transport.closed

    asyncio.run(cancel())


@pytest.mark.parametrize(
    "status,code",
    [
        (302, "PROVIDER_REQUEST_FAILED"),
        (401, "PROVIDER_AUTH_FAILED"),
        (429, "PROVIDER_RATE_LIMITED"),
        (500, "PROVIDER_REQUEST_FAILED"),
    ],
)
def test_http_error_body_never_leaves_transport(monkeypatch, status, code):
    real_client = httpx.AsyncClient

    async def resolve(host):
        return "8.8.8.8"

    def factory(**kwargs):
        return real_client(
            **kwargs,
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    status, headers={"Location": "http://127.0.0.1/", "X-Echo": KEY}, text=KEY
                )
            ),
        )

    monkeypatch.setattr("app.ai.transport.resolve_public", resolve)
    monkeypatch.setattr("app.ai.transport.httpx.AsyncClient", factory)
    with pytest.raises(AIError, match=code) as error:
        asyncio.run(ProviderTransport().json(ENDPOINTS["openai"], "/chat/completions", {}, {}))
    assert KEY not in str(error.value)


def test_default_unique_constraint_and_nonempty_downgrade_guard(client, db, ai):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import SQLAlchemyError

    item = config(client)
    config(client, is_default=False)
    with pytest.raises(SQLAlchemyError), db.begin_nested():
        from sqlalchemy import update

        db.execute(update(AIConfiguration).values(is_default=True))
    migration = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    with pytest.raises(SQLAlchemyError), db.begin_nested():
        migration.attributes["connection"] = db.connection()
        command.downgrade(migration, "0005_reader")
    assert db.get(AIConfiguration, uuid.UUID(item["id"])) is not None


def test_revoke_ai_permission_allows_credential_removal(client, db, ai, accounts):
    item = config(client)
    db.add(UserPermission(user_id=accounts["student"].id, permission_code="ai.use", allowed=False))
    db.commit()
    assert invoke(client).status_code == 403
    assert client.delete(f"{BASE}/configurations/{item['id']}").status_code == 204
