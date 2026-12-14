import logging
import secrets
import re
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Response, Request
from fastapi.responses import JSONResponse

from .agent import AgentDependencyError, AgentExecutionTimeout, run_agent
from .config import settings
from .salon import Salon, SalonNotFound, SalonUnavailable, fetch_salon
from .state import ThreadBusyError, open_state, close_state, database_ready
from .schemas import ChatRequest, ChatResponse, WebChatRequest, WebSessionRequest
from .web_session import issue_session, read_session
from .observability import RequestProtectionMiddleware, configure_json_logging

configure_json_logging(settings.log_level)
logger = logging.getLogger("salon.ai_agent.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await open_state()
    try:
        yield
    finally:
        await close_state()


app = FastAPI(title="Salon AI Agent", version="0.8.0", lifespan=lifespan)
app.add_middleware(
    RequestProtectionMiddleware,
    default_limit=settings.rate_limit_per_minute,
    # A ceiling per address across all salons; each salon's own limit is applied below.
    mutation_limit=settings.chat_rate_limit_per_minute * 20,
    chat_limit=settings.chat_rate_limit_per_minute * 20,
    max_body_bytes=settings.max_request_body_bytes,
    redis_url=settings.redis_url,
)
# One salon using up its allowance must not stop the others.
salon_limiter = RequestProtectionMiddleware(None, redis_url=settings.redis_url, redis_prefix="ai-agent-salon")


async def open_salon(salon_id) -> Salon:
    """The salon, if its chat can be used."""
    try:
        salon = await fetch_salon(salon_id)
    except SalonNotFound:
        raise HTTPException(status_code=404, detail="Salon not found")
    except SalonUnavailable:
        raise HTTPException(status_code=503, detail="The booking assistant is temporarily unavailable")
    if not salon.openai_api_key:
        raise HTTPException(status_code=409, detail="Chat is not available for this salon yet")
    return salon


@app.get("/health/live")
async def live():
    return {"status": "ok"}


@app.get("/health/ready")
async def ready():
    if not await database_ready():
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return {"status": "ready"}


@app.post("/chat", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    request: Request,
    response: Response,
    x_api_key: str | None = Header(default=None),
):
    if not x_api_key or not secrets.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(status_code=401, detail="Invalid API key")
    return await handle_turn(payload, request, response)


async def handle_turn(payload: ChatRequest, request: Request, response: Response):
    # Accept only a short, log-safe caller ID; otherwise issue a UUID.
    correlation_id = getattr(request.state, "correlation_id", None)

    if not correlation_id:
        correlation_id = str(uuid4())

    response.headers["X-Correlation-ID"] = correlation_id
    salon = await open_salon(payload.salon_id)
    limit = salon.chat_limit_per_minute or settings.chat_rate_limit_per_minute
    allowed, retry_after = await salon_limiter._check(f"chat:{salon.id}", limit)
    if not allowed:
        raise HTTPException(status_code=429, detail="The assistant is busy. Please try again in a minute.",
                            headers={"Retry-After": str(retry_after)})
    logger.info(
        "Chat request started correlation_id=%s thread_id=%s confirm_action=%s",
        correlation_id, payload.thread_id, payload.confirm_action,
    )

    try:
        reply = await run_agent(
            salon=salon,
            thread_id=payload.thread_id,
            message=payload.message,
            confirm_action=payload.confirm_action,
            correlation_id=correlation_id,
            decline_action=payload.decline_action,
        )
        return ChatResponse(
            thread_id=payload.thread_id,
            response=reply.text,
            confirmation_required=reply.pending_action is not None,
            pending_action=reply.pending_action,
            cards=reply.cards,
            correlation_id=correlation_id,
        )
    except ThreadBusyError:
        return JSONResponse(
            status_code=409,
            headers={"X-Correlation-ID": correlation_id, "Retry-After": "2"},
            content={
                "detail": "A previous message in this conversation is still being processed. Please wait a moment.",
                "error_code": "THREAD_BUSY",
                "retryable": True,
                "outcome_unknown": False,
                "correlation_id": correlation_id,
            },
        )
    except AgentExecutionTimeout:
        # If this was an approval turn, the caller must verify status before
        # trying the mutation again; never automatically replay the graph turn.
        return JSONResponse(
            status_code=504,
            headers={"X-Correlation-ID": correlation_id},
            content={
                "detail": "The request timed out before the result could be confirmed. Please check the appointment status before trying the action again.",
                "error_code": "AGENT_TIMEOUT",
                "retryable": False,
                "outcome_unknown": bool(payload.confirm_action),
                "correlation_id": correlation_id,
            },
        )
    except AgentDependencyError as exc:
        logger.warning("Agent dependency failure correlation_id=%s", correlation_id)
        return JSONResponse(
            status_code=503,
            headers={"X-Correlation-ID": correlation_id},
            content={
                "detail": "The booking assistant is temporarily unable to reach a required service. Your conversation has not been intentionally reset; please try again shortly.",
                "error_code": "AGENT_DEPENDENCY_UNAVAILABLE",
                "retryable": not exc.outcome_unknown,
                "outcome_unknown": exc.outcome_unknown,
                "correlation_id": correlation_id,
            },
        )
    except Exception:
        logger.exception("Unexpected chat failure correlation_id=%s", correlation_id)
        return JSONResponse(
            status_code=500,
            headers={"X-Correlation-ID": correlation_id},
            content={
                "detail": "The booking assistant encountered an unexpected error. Please try again later.",
                "error_code": "AGENT_INTERNAL_ERROR",
                "retryable": False,
                "outcome_unknown": bool(payload.confirm_action),
                "correlation_id": correlation_id,
            },
        )


# ---- Public web chat API, used by the app in frontend/. Off unless WEB_CHAT_ENABLED is set.
def require_web_chat():
    if not settings.web_chat_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


@app.post("/web/session", dependencies=[Depends(require_web_chat)])
async def web_session(payload: WebSessionRequest):
    await open_salon(payload.salon_id)
    return {"session": issue_session(payload.salon_id)}


@app.post("/web/chat", response_model=ChatResponse, dependencies=[Depends(require_web_chat)])
async def web_chat(payload: WebChatRequest, request: Request, response: Response):
    session = read_session(payload.session)
    if not session:
        raise HTTPException(status_code=401, detail="Session expired")
    salon_id, thread_id = session
    turn = ChatRequest(salon_id=salon_id, thread_id=thread_id, message=payload.message,
                       confirm_action=payload.confirm_action, decline_action=payload.decline_action)
    return await handle_turn(turn, request, response)
