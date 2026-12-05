from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Any, Protocol
from urllib.parse import quote

from pydantic import SecretStr

from app.ai.transport import AIError, ProviderTransport


class ProviderAdapter(Protocol):
    supports_embedding: bool

    async def chat(self, model: str, messages: list[dict[str, str]], tokens: int) -> str: ...
    def stream_chat(
        self, model: str, messages: list[dict[str, str]], tokens: int
    ) -> AsyncGenerator[str, None]: ...
    async def embedding(self, model: str, text: str) -> list[float]: ...


class OpenAIAdapter:
    supports_embedding = True

    def __init__(
        self, endpoint: str, key: SecretStr, transport: ProviderTransport, provider: str = "openai"
    ):
        self.endpoint, self.key, self.transport, self.provider = endpoint, key, transport, provider
        self.supports_embedding = provider != "deepseek"

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.key.get_secret_value()}"}

    def payload(
        self, model: str, messages: list[dict[str, str]], tokens: int, stream: bool
    ) -> dict[str, Any]:
        limit = "max_completion_tokens" if self.provider == "openai" else "max_tokens"
        return {"model": model, "messages": messages, limit: tokens, "stream": stream}

    async def chat(self, model: str, messages: list[dict[str, str]], tokens: int) -> str:
        data = await self.transport.json(
            self.endpoint,
            "/chat/completions",
            self.headers(),
            self.payload(model, messages, tokens, False),
        )
        result = data["choices"][0]["message"].get("content")
        if not isinstance(result, str) or not result:
            raise AIError("PROVIDER_EMPTY_RESPONSE")
        return result

    async def stream_chat(
        self, model: str, messages: list[dict[str, str]], tokens: int
    ) -> AsyncGenerator[str, None]:
        async with aclosing(
            self.transport.events(
                self.endpoint,
                "/chat/completions",
                self.headers(),
                self.payload(model, messages, tokens, True),
            )
        ) as source:
            async for event in source:
                if event.get("_done"):
                    return
                choices = event.get("choices", [])
                if choices:
                    value = choices[0].get("delta", {}).get("content")
                    if isinstance(value, str):
                        yield value
        raise AIError("PROVIDER_STREAM_INCOMPLETE")

    async def embedding(self, model: str, text: str) -> list[float]:
        if not self.supports_embedding:
            raise AIError("EMBEDDING_UNSUPPORTED")
        data = await self.transport.json(
            self.endpoint,
            "/embeddings",
            self.headers(),
            {"model": model, "input": text, "encoding_format": "float"},
        )
        return list(data["data"][0]["embedding"])


class AnthropicAdapter(OpenAIAdapter):
    supports_embedding = False

    def __init__(self, endpoint: str, key: SecretStr, transport: ProviderTransport):
        super().__init__(endpoint, key, transport, "anthropic")
        self.supports_embedding = False

    def headers(self) -> dict[str, str]:
        return {"x-api-key": self.key.get_secret_value(), "anthropic-version": "2023-06-01"}

    async def chat(self, model: str, messages: list[dict[str, str]], tokens: int) -> str:
        data = await self.transport.json(
            self.endpoint, "/messages", self.headers(), self.payload(model, messages, tokens, False)
        )
        return "".join(block["text"] for block in data["content"] if block.get("type") == "text")

    async def stream_chat(
        self, model: str, messages: list[dict[str, str]], tokens: int
    ) -> AsyncGenerator[str, None]:
        async with aclosing(
            self.transport.events(
                self.endpoint,
                "/messages",
                self.headers(),
                self.payload(model, messages, tokens, True),
            )
        ) as source:
            async for event in source:
                if event.get("type") == "message_stop":
                    return
                delta = event.get("delta", {})
                if event.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                    yield delta["text"]
        raise AIError("PROVIDER_STREAM_INCOMPLETE")


class GeminiAdapter(OpenAIAdapter):
    def headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self.key.get_secret_value()}

    def payload(
        self, model: str, messages: list[dict[str, str]], tokens: int, stream: bool
    ) -> dict[str, Any]:
        return {
            "contents": [
                {
                    "role": "model" if m["role"] == "assistant" else "user",
                    "parts": [{"text": m["content"]}],
                }
                for m in messages
            ],
            "generationConfig": {"maxOutputTokens": tokens},
        }

    @staticmethod
    def extract(data: dict[str, Any]) -> str:
        candidates = data.get("candidates", [])
        if not candidates:
            return ""
        return "".join(
            part["text"]
            for part in candidates[0].get("content", {}).get("parts", [])
            if "text" in part and not part.get("thought")
        )

    async def chat(self, model: str, messages: list[dict[str, str]], tokens: int) -> str:
        data = await self.transport.json(
            self.endpoint,
            f"/models/{quote(model, safe='')}:generateContent",
            self.headers(),
            self.payload(model, messages, tokens, False),
        )
        return self.extract(data)

    async def stream_chat(
        self, model: str, messages: list[dict[str, str]], tokens: int
    ) -> AsyncGenerator[str, None]:
        finished = False
        async with aclosing(
            self.transport.events(
                self.endpoint,
                f"/models/{quote(model, safe='')}:streamGenerateContent?alt=sse",
                self.headers(),
                self.payload(model, messages, tokens, True),
            )
        ) as source:
            async for event in source:
                value = self.extract(event)
                if value:
                    yield value
                finished = finished or any(
                    c.get("finishReason") for c in event.get("candidates", [])
                )
        if not finished:
            raise AIError("PROVIDER_STREAM_INCOMPLETE")

    async def embedding(self, model: str, text: str) -> list[float]:
        data = await self.transport.json(
            self.endpoint,
            f"/models/{quote(model, safe='')}:embedContent",
            self.headers(),
            {"model": f"models/{model}", "content": {"parts": [{"text": text}]}},
        )
        return list(data["embedding"]["values"])


def adapter(
    provider: str, endpoint: str, key: SecretStr, transport: ProviderTransport
) -> ProviderAdapter:
    if provider == "anthropic":
        return AnthropicAdapter(endpoint, key, transport)
    if provider == "gemini":
        return GeminiAdapter(endpoint, key, transport)
    if provider in {"openai", "deepseek", "openai_compatible"}:
        return OpenAIAdapter(endpoint, key, transport, provider)
    # Local models can implement ProviderAdapter without changing business callers.
    raise AIError("PROVIDER_UNSUPPORTED")
