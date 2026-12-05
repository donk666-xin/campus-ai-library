import asyncio
import ipaddress
import json
import logging
import re
import socket
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.ai.schemas import ENDPOINTS


class AIError(Exception):
    """Only fixed, public error codes may cross the provider boundary."""

    def __init__(self, code: str = "PROVIDER_UNAVAILABLE") -> None:
        super().__init__(code)
        self.code = code


def endpoint(value: str, provider: str) -> str:
    value = value.rstrip("/")
    if provider not in ENDPOINTS:
        raise AIError("PROVIDER_UNSUPPORTED")
    if provider != "openai_compatible" and value != ENDPOINTS[provider]:
        raise AIError("ENDPOINT_INVALID")
    try:
        url = urlsplit(value)
        host = url.hostname or ""
        if (
            url.scheme != "https"
            or not host
            or url.port not in (None, 443)
            or url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
            or not re.fullmatch(r"[A-Za-z0-9.-]+", host)
            or not re.fullmatch(r"/[A-Za-z0-9/_-]*|", url.path)
            or ".." in value
            or host.endswith(".")
            or len(value) > 300
        ):
            raise ValueError
        if host.lower() in {"localhost", "metadata.google.internal"} or host.lower().endswith(
            (".local", ".localhost", ".internal")
        ):
            raise ValueError
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if "." not in host:
                raise AIError("ENDPOINT_INVALID") from None
        else:
            if not public_ip(str(address)):
                raise ValueError
    except (ValueError, TypeError):
        raise AIError("ENDPOINT_INVALID") from None
    return value


async def resolve_public(host: str) -> str:
    try:
        result = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        addresses = [str(row[4][0]) for row in result]
        if not addresses or any(not public_ip(ip) for ip in addresses):
            raise AIError("ENDPOINT_BLOCKED")
        return addresses[0]
    except AIError:
        raise
    except Exception:
        raise AIError("ENDPOINT_UNREACHABLE") from None


class NoTransportLogs(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return False


def public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped or ip.sixtofour or ip.teredo:
            return False
        if ip in ipaddress.ip_network("64:ff9b::/96") or ip in ipaddress.ip_network(
            "64:ff9b:1::/48"
        ):
            return False
    return True


def quiet_transport() -> None:
    # Upstream response headers may themselves echo credentials. Never log HTTP payloads.
    for name in [
        "httpx",
        "httpcore",
        "httpcore.connection",
        "httpcore.http11",
        "httpcore.http2",
        "httpcore.proxy",
    ]:
        logger = logging.getLogger(name)
        if not any(isinstance(item, NoTransportLogs) for item in logger.filters):
            logger.addFilter(NoTransportLogs())


class ProviderTransport:
    @asynccontextmanager
    async def response(
        self, base: str, path: str, headers: dict[str, str], payload: dict[str, Any]
    ) -> AsyncIterator[httpx.Response]:
        quiet_transport()
        host = urlsplit(base).hostname
        if not host:
            raise AIError("ENDPOINT_INVALID")
        ip = await resolve_public(host)
        url = httpx.URL(base + path).copy_with(host=ip)
        # Pin the resolved public IP; TLS still verifies the original hostname.
        async with httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(30, connect=8),
            limits=httpx.Limits(max_connections=1),
        ) as client:
            async with client.stream(
                "POST",
                url,
                headers={**headers, "Host": host, "Accept-Encoding": "identity"},
                json=payload,
                extensions={"sni_hostname": host},
            ) as response:
                if response.status_code in (401, 403):
                    raise AIError("PROVIDER_AUTH_FAILED")
                if response.status_code == 429:
                    raise AIError("PROVIDER_RATE_LIMITED")
                if response.status_code < 200 or response.status_code >= 300:
                    raise AIError("PROVIDER_REQUEST_FAILED")
                yield response

    async def json(
        self, base: str, path: str, headers: dict[str, str], payload: dict[str, Any]
    ) -> dict[str, Any]:
        async with self.response(base, path, headers, payload) as response:
            data = bytearray()
            async for block in response.aiter_bytes():
                data.extend(block)
                if len(data) > 2_000_000:
                    raise AIError("PROVIDER_RESPONSE_LIMIT")
            result = json.loads(data)
            if not isinstance(result, dict):
                raise AIError("PROVIDER_FORMAT_INVALID")
            return result

    async def events(
        self, base: str, path: str, headers: dict[str, str], payload: dict[str, Any]
    ) -> AsyncGenerator[dict[str, Any], None]:
        async with self.response(base, path, headers, payload) as response:
            pending = b""
            total = 0
            data: list[str] = []
            async for block in response.aiter_bytes():
                total += len(block)
                if total > 2_000_000:
                    raise AIError("PROVIDER_RESPONSE_LIMIT")
                pending += block
                if len(pending) > 262144:
                    raise AIError("PROVIDER_RESPONSE_LIMIT")
                while b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    decoded = line.rstrip(b"\r").decode("utf-8")
                    if decoded.startswith("data:"):
                        data.append(decoded[5:].lstrip())
                    elif decoded == "" and data:
                        value = "\n".join(data)
                        data = []
                        if value == "[DONE]":
                            yield {"_done": True}
                            return
                        item = json.loads(value)
                        if (
                            not isinstance(item, dict)
                            or "error" in item
                            or item.get("type") == "error"
                        ):
                            raise AIError("PROVIDER_STREAM_FAILED")
                        yield item


def get_transport() -> ProviderTransport:
    return ProviderTransport()
