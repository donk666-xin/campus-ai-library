import uuid
from typing import Literal

from pydantic import Field, model_validator

from app.schemas import StrictModel


class Rect(StrictModel):
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)
    width: float = Field(gt=0, le=1, allow_inf_nan=False)
    height: float = Field(gt=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def bounds(self) -> "Rect":
        if self.x + self.width > 1.001 or self.y + self.height > 1.001:
            raise ValueError("位置超出页面")
        return self


class TextRange(StrictModel):
    start: int = Field(ge=0, le=2_000_000)
    end: int = Field(gt=0, le=2_000_000)
    source: Literal["pdf_text", "section_text"]
    unit: Literal["utf16", "codepoint"]

    @model_validator(mode="after")
    def bounds(self) -> "TextRange":
        if self.end <= self.start or (self.source == "pdf_text" and self.unit != "utf16"):
            raise ValueError("文字范围无效")
        return self


class Geometry(StrictModel):
    version: Literal[1] = 1
    coordinate_space: Literal["normalized_page"] = "normalized_page"
    section_id: uuid.UUID | None = None
    rects: list[Rect] = Field(default_factory=list, max_length=200)


class ReaderLocation(StrictModel):
    document_id: uuid.UUID
    page_number: int = Field(ge=1, le=2000)
    chunk_id: uuid.UUID | None = None
    text_range: TextRange | None = None
    location: Geometry = Field(default_factory=Geometry)
    quote: str = Field(default="", max_length=5000)
    file_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class EntryInput(StrictModel):
    kind: Literal["HIGHLIGHT", "ANNOTATION", "NOTE"]
    anchor: ReaderLocation
    content: str = Field(default="", max_length=10000)
    color: Literal["yellow", "green", "blue", "pink"] = "yellow"

    @model_validator(mode="after")
    def content_required(self) -> "EntryInput":
        self.content = self.content.strip()
        if self.kind != "HIGHLIGHT" and not self.content:
            raise ValueError("笔记或标注内容不能为空")
        if self.kind == "HIGHLIGHT" and not self.anchor.quote.strip():
            raise ValueError("高亮需要选择文本")
        return self


class EntryPatch(StrictModel):
    version: int = Field(ge=1)
    content: str | None = Field(default=None, max_length=10000)
    color: Literal["yellow", "green", "blue", "pink"] | None = None

    @model_validator(mode="after")
    def nonempty(self) -> "EntryPatch":
        if self.model_fields_set == {"version"} or any(
            getattr(self, k) is None for k in self.model_fields_set
        ):
            raise ValueError("提供修改字段")
        return self
