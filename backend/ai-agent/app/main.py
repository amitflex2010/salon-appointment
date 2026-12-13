import logging
import secrets
import re
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Response, Request
from fastapi.responses import JSONResponse

from .agent import AgentDependencyError, AgentExecutionTimeout, run_agent
from .config import settings
from .schemas import ChatRequest, ChatResponse
from .observability import RequestProtectionMiddleware, configure_json_logging

configure_json_logging(settings.log_level)
logger = logging.getLogger("salon.ai_agent.api")
app = FastAPI(title="Salon AI Agent", version="0.7.0")
app.add_middleware(
    RequestProtectionMiddleware,
    default_limit=settings.rate_limit_per_minute,
    mutation_limit=settings.chat_rate_limit_per_minute,
    chat_limit=settings.chat_rate_limit_per_minute,
    max_body_bytes=settings.max_request_body_bytes,
)


@app.get("/health/live")
async def live():
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    request: Request,
    response: Response,
    x_api_key: str | None = Header(default=None),
):
    if not x_api_key or not secrets.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(status_code=401, detail="Invalid API key")

    # Accept only a short, log-safe caller ID; otherwise issue a UUID.
    correlation_id = getattr(request.state, "correlation_id", None)

    if not correlation_id:
        correlation_id = str(uuid4())

    response.headers["X-Correlation-ID"] = correlation_id
    logger.info(
        "Chat request started correlation_id=%s thread_id=%s confirm_action=%s",
        correlation_id, payload.thread_id, payload.confirm_action,
    )

    try:
        answer = await run_agent(
            thread_id=payload.thread_id,
            message=payload.message,
            confirm_action=payload.confirm_action,
            correlation_id=correlation_id,
        )
        return ChatResponse(
            thread_id=payload.thread_id,
            response=answer,
            confirmation_required=not payload.confirm_action,
            correlation_id=correlation_id,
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
    except AgentDependencyError:
        logger.warning("Agent dependency failure correlation_id=%s", correlation_id)
        return JSONResponse(
            status_code=503,
            headers={"X-Correlation-ID": correlation_id},
            content={
                "detail": "The booking assistant is temporarily unable to reach a required service. Your conversation has not been intentionally reset; please try again shortly.",
                "error_code": "AGENT_DEPENDENCY_UNAVAILABLE",
                "retryable": True,
                "outcome_unknown": False,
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
