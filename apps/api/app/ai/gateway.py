import asyncio
import math
from collections.abc import AsyncGenerator
from contextlib import aclosing

from pydantic import SecretStr

from app.ai.adapters import ProviderAdapter
from app.ai.schemas import Invocation
from app.ai.transport import AIError


def messages(data: Invocation) -> list[dict[str, str]]:
    if data.operation == "chat":
        return [m.model_dump() for m in data.messages]
    instruction = {
        "explain": "请清楚解释下面的学习材料。",
        "summarize": "请概括下面的学习材料。",
        "translate": f"请将下面的学习材料翻译成{data.language}。",
    }[data.operation]
    return [{"role": "user", "content": instruction + "\n\n" + data.text}]


class StreamRedactor:
    def __init__(self, secret: SecretStr):
        self.secret, self.pending = secret.get_secret_value(), ""

    def feed(self, value: str, final: bool = False) -> str:
        self.pending = (self.pending + value).replace(self.secret, "***")
        count = len(self.pending) if final else max(0, len(self.pending) - len(self.secret) + 1)
        result, self.pending = self.pending[:count], self.pending[count:]
        return result


class AIGateway:
    def __init__(self, provider: ProviderAdapter, model: str, secret: SecretStr, timeout: int):
        self.provider, self.model, self.secret, self.timeout = provider, model, secret, timeout

    async def run(self, data: Invocation) -> dict[str, object]:
        try:
            async with asyncio.timeout(self.timeout):
                if data.operation == "embedding":
                    if not self.provider.supports_embedding:
                        raise AIError("EMBEDDING_UNSUPPORTED")
                    if not data.embedding_model:
                        raise AIError("EMBEDDING_MODEL_REQUIRED")
                    vector = await self.provider.embedding(data.embedding_model, data.text)
                    if (
                        not vector
                        or len(vector) > 65536
                        or any(
                            not isinstance(n, int | float) or not math.isfinite(n) for n in vector
                        )
                    ):
                        raise AIError("PROVIDER_FORMAT_INVALID")
                    return {"embedding": vector}
                result = await self.provider.chat(self.model, messages(data), data.max_tokens)
                if not result:
                    raise AIError("PROVIDER_EMPTY_RESPONSE")
                if len(result) > 200000:
                    raise AIError("PROVIDER_RESPONSE_LIMIT")
                return {"text": result.replace(self.secret.get_secret_value(), "***")}
        except AIError:
            raise
        except TimeoutError:
            raise AIError("PROVIDER_TIMEOUT") from None
        except Exception:
            raise AIError() from None

    async def stream_chat(self, data: Invocation) -> AsyncGenerator[str, None]:
        try:
            async with asyncio.timeout(self.timeout):
                redactor = StreamRedactor(self.secret)
                length = 0
                async with aclosing(
                    self.provider.stream_chat(self.model, messages(data), data.max_tokens)
                ) as source:
                    async for part in source:
                        length += len(part)
                        if length > 200000:
                            raise AIError("PROVIDER_RESPONSE_LIMIT")
                        safe = redactor.feed(part)
                        if safe:
                            yield safe
                if not length:
                    raise AIError("PROVIDER_EMPTY_RESPONSE")
                tail = redactor.feed("", final=True)
                if tail:
                    yield tail
        except AIError:
            raise
        except TimeoutError:
            raise AIError("PROVIDER_TIMEOUT") from None
        except Exception:
            raise AIError() from None
