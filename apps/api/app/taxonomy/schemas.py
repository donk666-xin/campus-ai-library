import uuid
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.schemas import StrictModel

Kind = Literal["schools", "colleges", "majors", "courses", "resource-types"]
Code = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_upper=True,
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
    ),
]


class NodeInput(StrictModel):
    code: Code
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    is_active: bool = True
    sort_order: int = Field(default=0, ge=0, le=10000)

    @field_validator("name")
    @classmethod
    def nonempty_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("名称不能为空")
        return value.strip()


class CollegeInput(NodeInput):
    school_id: uuid.UUID


class MajorInput(NodeInput):
    college_id: uuid.UUID


class CourseInput(CollegeInput):
    major_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)


class NodeUpdate(StrictModel):
    code: Code | None = None
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=10000)
    major_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def validate_changes(self) -> "NodeUpdate":
        if not self.model_fields_set:
            raise ValueError("至少提供一个修改字段")
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("修改字段不允许为 null")
        if self.name is not None:
            self.name = NodeInput.nonempty_name(self.name)
        return self


class SettingsInput(StrictModel):
    single_school: bool
    default_school_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def school_required(self) -> "SettingsInput":
        if self.single_school and self.default_school_id is None:
            raise ValueError("单校模式必须选择学校")
        return self
