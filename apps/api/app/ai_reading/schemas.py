import uuid
from typing import Literal

from pydantic import Field, model_validator

from app.reader.schemas import ReaderLocation
from app.schemas import StrictModel


class ReadingRequest(StrictModel):
    config_id: uuid.UUID
    operation: Literal["chat", "explain", "summarize", "translate"] = "chat"
    scope: Literal["selection", "page", "section", "document", "library"] = "page"
    page_number: int = Field(1, ge=1, le=2000)
    section_start: int | None = Field(None, ge=1, le=2000)
    section_end: int | None = Field(None, ge=1, le=2000)
    selection: ReaderLocation | None = None
    question: str = Field("", max_length=1000)
    language: str = Field("简体中文", min_length=1, max_length=40)
    token_budget: int = Field(8192, ge=8192, le=16384)
    max_tokens: int = Field(1024, ge=128, le=2048)
    mode: Literal["new", "retry", "regenerate"] = "new"
    source_turn_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def valid(self) -> "ReadingRequest":
        if (
            self.mode == "new"
            and self.scope == "library"
            and (self.operation != "chat" or not self.question.strip())
        ):
            raise ValueError("Library research requires a question")
        if self.mode == "new":
            if self.source_turn_id:
                raise ValueError("New turns cannot have a source")
            if self.operation == "chat" and not self.question.strip():
                raise ValueError("Question required")
            if self.scope == "selection" and (
                not self.selection or not self.selection.quote.strip()
            ):
                raise ValueError("Selection required")
        elif not self.source_turn_id:
            raise ValueError("Source required")
        if (self.section_start is None) != (self.section_end is None):
            raise ValueError("Both section boundaries required")
        if self.section_start and self.section_end:
            if not self.section_start <= self.page_number <= self.section_end:
                raise ValueError("Current page must be within section")
        return self
