import uuid
from pathlib import PurePosixPath

from pydantic import Field, field_validator, model_validator

from app.schemas import StrictModel


class UploadInput(StrictModel):
    filename: str = Field(min_length=1, max_length=200)
    mime_type: str = Field(default="application/octet-stream", max_length=120)
    course_id: uuid.UUID
    resource_type_id: uuid.UUID
    year: int = Field(ge=1900, le=2200)
    description: str = Field(default="", max_length=2000)

    @field_validator("filename")
    @classmethod
    def safe_filename(cls, value: str) -> str:
        value = PurePosixPath(value.replace("\\", "/")).name.strip()
        if not value or any(ord(char) < 32 for char in value):
            raise ValueError("文件名不正确")
        return value


class MetadataInput(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    course_id: uuid.UUID | None = None
    resource_type_id: uuid.UUID | None = None
    year: int | None = Field(default=None, ge=1900, le=2200)
    description: str | None = Field(default=None, max_length=2000)
    tags: list[str] | None = Field(default=None, max_length=20)
    keywords: list[str] | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def validate_changes(self) -> "MetadataInput":
        if not self.model_fields_set or any(
            getattr(self, k) is None for k in self.model_fields_set
        ):
            raise ValueError("提供非空修改字段")
        if self.title is not None:
            self.title = self.title.strip()
            if not self.title:
                raise ValueError("标题不能为空")
        for field in ("tags", "keywords"):
            values = getattr(self, field)
            if values is not None:
                values = list(dict.fromkeys(tag.strip() for tag in values))
                if any(not tag or len(tag) > 40 for tag in values):
                    raise ValueError("标签和关键词长度必须为 1–40")
                setattr(self, field, values)
        return self


class ReviewInput(StrictModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reason: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def reason_required(self) -> "ReviewInput":
        self.reason = self.reason.strip()
        if self.decision == "reject" and not self.reason:
            raise ValueError("拒绝时需要填写原因")
        return self
