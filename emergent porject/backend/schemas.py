"""Compatibility facade re-exporting Pydantic request schemas."""
from backend.app.schemas.requests import (
    ChatInput,
    ChatMessage,
    IngestInput,
    LoginInput,
    PaymentOrderInput,
    PaymentVerifyInput,
    RegisterInput,
    ReviewInput,
    TestPipelineInput,
    TrainModelsInput,
)

__all__ = [
    "ChatInput",
    "ChatMessage",
    "IngestInput",
    "LoginInput",
    "PaymentOrderInput",
    "PaymentVerifyInput",
    "RegisterInput",
    "ReviewInput",
    "TestPipelineInput",
    "TrainModelsInput",
]
