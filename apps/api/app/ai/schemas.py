import re
import uuid
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator

from app.schemas import StrictModel

Provider = Literal["openai", "anthropic", "gemini", "deepseek", "openai_compatible"]
ENDPOINTS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "deepseek": "https://api.deepseek.com/v1",
    "openai_compatible": "",
}


class ConfigurationInput(StrictModel):
    provider: Provider
    endpoint: str = Field(max_length=300)
    model: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
    api_key: SecretStr | None = None
    enabled: bool = True
    is_default: bool = False

    @field_validator("api_key")
    @classmethod
    def key_format(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not re.fullmatch(r"[!-~]{8,512}", value.get_secret_value()):
            raise ValueError("API Key 格式无效")
        return value

    @model_validator(mode="after")
    def default_enabled(self) -> "ConfigurationInput":
        if self.is_default and not self.enabled:
            raise ValueError("默认配置必须启用")
        if self.api_key and any(
            self.api_key.get_secret_value() in v for v in (self.endpoint, self.model)
        ):
            raise ValueError("公开配置字段不能包含凭证")
        return self


class PolicyInput(StrictModel):
    allowed: list[Provider] = Field(max_length=5)


class Message(StrictModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20000)


class Invocation(StrictModel):
    config_id: uuid.UUID | None = None
    operation: Literal["chat", "explain", "summarize", "translate", "embedding"] = "chat"
    messages: list[Message] = Field(default_factory=list, max_length=30)
    text: str = Field(default="", max_length=30000)
    language: str = Field(default="简体中文", min_length=1, max_length=40)
    embedding_model: str | None = Field(
        default=None, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$"
    )
    max_tokens: int = Field(default=2048, ge=16, le=8192)

    @model_validator(mode="after")
    def bounded(self) -> "Invocation":
        if sum(len(m.content) for m in self.messages) + len(self.text) > 40000:
            raise ValueError("上下文过长")
        if self.operation == "chat" and not self.messages:
            raise ValueError("请输入消息")
        if self.operation != "chat" and not self.text.strip():
            raise ValueError("请输入文本")
        return self
