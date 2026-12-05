from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False, hide_input_in_errors=True)


class RegisterInput(StrictModel):
    email: EmailStr = Field(max_length=254)
    password: str = Field(min_length=12, max_length=128)
    display_name: str = Field(min_length=1, max_length=80)

    @field_validator("display_name")
    @classmethod
    def nonempty_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("显示名称不能为空")
        return value


class LoginInput(StrictModel):
    email: EmailStr = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)


class ProfileInput(StrictModel):
    display_name: str = Field(min_length=1, max_length=80)

    @field_validator("display_name")
    @classmethod
    def nonempty_name(cls, value: str) -> str:
        return RegisterInput.nonempty_name(value)


class StatusInput(StrictModel):
    status: Literal["active", "disabled"]


class RolesInput(StrictModel):
    roles: list[Literal["USER", "ADMIN"]] = Field(min_length=1, max_length=2)


class PermissionOverrideInput(StrictModel):
    allowed: bool | None  # null removes the override and restores inheritance


class RolePermissionsInput(StrictModel):
    permissions: list[str] = Field(max_length=100)


class UploadPermissionInput(StrictModel):
    allowed: bool
