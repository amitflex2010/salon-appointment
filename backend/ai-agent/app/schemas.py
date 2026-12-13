from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    thread_id: str = Field(min_length=8, max_length=100)
    message: str = Field(min_length=1, max_length=8000)
    # Set true only after explicit approval of the exact pending action summary.
    confirm_action: bool = False


class ChatResponse(BaseModel):
    thread_id: str
    response: str
    confirmation_required: bool
    correlation_id: str | None = None
