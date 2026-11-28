from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator


class RegisterRequest(BaseModel):

    name: str = Field(min_length=2, max_length=80)

    email: str = Field(min_length=5, max_length=254)

    password: str = Field(min_length=8, max_length=128)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if len(normalized) < 2:
            raise ValueError("Name must contain at least two characters.")
        return normalized

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        local_part, separator, domain = normalized.partition("@")
        if not separator or not local_part or "." not in domain:
            raise ValueError("Enter a valid email address.")
        return normalized


class LoginRequest(BaseModel):

    email: str = Field(min_length=5, max_length=254)

    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        local_part, separator, domain = normalized.partition("@")
        if not separator or not local_part or "." not in domain:
            raise ValueError("Enter a valid email address.")
        return normalized


class JobMatchRequest(BaseModel):

    skills: str = Field(min_length=1, max_length=3000)


class SampleResumeRequest(BaseModel):

    role_title: str

    resume_skills: list[str]


class CareerAssistantMessage(BaseModel):

    role: Literal["user", "assistant"]

    content: str = Field(min_length=1, max_length=5000)


class CareerAssistantRequest(BaseModel):

    question: str = Field(min_length=1, max_length=1000)

    resume_skills: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        default_factory=list,
        max_length=40,
    )

    expected_role: str | None = Field(default=None, max_length=100)

    expected_role_score: float | None = Field(default=None, ge=0, le=100)

    recommended_role: str | None = Field(default=None, max_length=100)

    format_issues: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        default_factory=list,
        max_length=20,
    )

    history: list[CareerAssistantMessage] = Field(default_factory=list, max_length=10)
