"""Pydantic request schemas for the SmartPayGuard API."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Message cannot be empty")
        return value


class ChatInput(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=10)

    @field_validator("messages")
    @classmethod
    def require_user_message_last(cls, value: list[ChatMessage]) -> list[ChatMessage]:
        if value[-1].role != "user":
            raise ValueError("The latest chat message must be from the user")
        return value


class LoginInput(BaseModel):
    email: EmailStr
    password: str


class RegisterInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    role: Literal["investigator", "admin"] = "investigator"

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name is required")
        return value

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return str(value).strip().lower()

    @field_validator("password")
    @classmethod
    def validate_password_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must be 72 bytes or fewer")
        return value


class IngestInput(BaseModel):
    transaction: dict[str, Any]


class ReviewInput(BaseModel):
    status: str = Field(pattern="^(Pending|Approved|Blocked)$")
    note: str = ""


class TrainModelsInput(BaseModel):
    use_synthetic_fallback: bool = True


class TestPipelineInput(BaseModel):
    use_synthetic_fallback: bool = True
    test_size: float = Field(default=0.25, ge=0.1, le=0.5)


class PaymentOrderInput(BaseModel):
    amount: float = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    customer_id: str = Field(min_length=1, max_length=64)
    merchant_id: str = Field(min_length=1, max_length=64)
    payment_method: Literal["UPI", "CARD", "NETBANKING", "WALLET", "TRANSFER", "CASH_OUT", "PAYMENT"] = "UPI"
    oldbalanceOrg: float = Field(default=100000.0, ge=0)
    oldbalanceDest: float = Field(default=0.0, ge=0)


class PaymentVerifyInput(BaseModel):
    order_id: str = Field(min_length=1)
    payment_id: str = Field(min_length=1)
    signature: str = Field(min_length=1)
    amount: float = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    customer_id: str = Field(min_length=1, max_length=64)
    merchant_id: str = Field(min_length=1, max_length=64)
    payment_method: str = "UPI"
    oldbalanceOrg: float = Field(default=100000.0, ge=0)
    oldbalanceDest: float = Field(default=0.0, ge=0)
