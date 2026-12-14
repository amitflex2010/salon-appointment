from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class Decision(BaseModel):
    # Set by the Confirm / Decline buttons, only for the exact pending action shown.
    confirm_action: bool = False
    decline_action: bool = False

    @model_validator(mode="after")
    def one_decision(self):
        if self.confirm_action and self.decline_action:
            raise ValueError("Send confirm_action or decline_action, not both")
        return self


class ChatRequest(Decision):
    salon_id: UUID
    thread_id: str = Field(min_length=8, max_length=100)
    message: str = Field(min_length=1, max_length=8000)


class WebSessionRequest(BaseModel):
    salon_id: UUID


class WebChatRequest(Decision):
    session: str = Field(min_length=10, max_length=200)
    message: str = Field(min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    thread_id: str
    response: str
    confirmation_required: bool
    pending_action: dict | None = None
    cards: list[dict] = Field(default_factory=list)
    correlation_id: str | None = None
