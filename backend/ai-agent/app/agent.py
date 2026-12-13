import asyncio
import logging
from datetime import timedelta
from typing import Any

import httpx
from app.date_utils import get_current_datetime
from .config import settings

logger = logging.getLogger("salon.ai_agent")
memory = None


class AgentDependencyError(Exception):
    """A dependency (MCP or LLM provider) is unavailable."""


class AgentExecutionTimeout(Exception):
    """The bounded agent execution window elapsed."""


def build_system_prompt(thread_id: str) -> str:
    current_datetime = get_current_datetime()
    today = current_datetime.date()
    tomorrow = today + timedelta(days=1)
    day_after_tomorrow = today + timedelta(days=2)

    return f'''
You are the conversational booking assistant for a salon.

CURRENT DATE: {today.isoformat()}
CURRENT TIME: {current_datetime.strftime("%H:%M:%S")}
TIMEZONE: Asia/Kolkata
CURRENT CONVERSATION THREAD ID: {thread_id}

DATE RULES:
- Today is {today.isoformat()}, tomorrow is {tomorrow.isoformat()}, and the day after tomorrow is {day_after_tomorrow.isoformat()}.
- Resolve relative dates using these values. Always pass YYYY-MM-DD to check_availability.
- Interpret salon times in Asia/Kolkata and use ISO-8601 timestamps with +05:30.

BOOKING LIFECYCLE:
- Collect customer name, phone, service(s), stylist, date and exact time.
- Always use live MCP results for services, stylists and availability. Never invent IDs, prices or slots.
- After the customer chooses an available slot, call prepare_booking with the exact details and CURRENT CONVERSATION THREAD ID.
- Show the returned summary and ask the customer to confirm that exact summary.
- A prepared booking is not yet an appointment. Never say it is booked until confirm_booking returns ok=true.
- Never call book_appointment, reschedule_appointment or cancel_appointment. Direct mutation tools are prohibited.
- For rescheduling, retrieve the appointment, confirm the requested new date/time, then call prepare_reschedule with the current thread ID. Show the exact change summary and obtain explicit approval before confirm_appointment_change.
- For cancellation, retrieve the appointment, clarify the reason if useful, call prepare_cancellation, show the appointment being cancelled, and obtain explicit approval before confirm_appointment_change.
- Never execute a reschedule or cancellation based only on an ambiguous request. Use the same thread-bound confirmation token protections as booking.
- confirm_booking and confirm_appointment_change are allowed only when the API caller has enabled confirmation. Call them only after the customer clearly confirms the exact pending summary.
- Never reveal confirmation_token. Keep it only for the confirmation or rejection tool call.
- If the customer declines a pending action, call its reject tool with the action ID, thread ID and token.
- Never change action details after preparation. If details change, reject/expire the old action and prepare a new one.
- A confirmation token is single-use, expires after a short period and is bound to this thread.

FAILURE AND RECOVERY RULES:
- Treat tool errors, timeouts, unavailable MCP tools, and provider errors as operational failures, not as successful actions.
- Never claim a booking, reschedule or cancellation succeeded unless the corresponding confirmation tool explicitly returns ok=true.
- If a mutation returns a timeout, outcome_unknown=true, connection failure, or otherwise ambiguous result, DO NOT repeat that mutation or create a new pending action automatically.
- Explain briefly that the result could not be confirmed. If an appointment ID or action reference is available, use a read-only lookup tool to verify current state. If no reference is available, ask the user to contact the salon/operator or retry only after the status has been checked.
- Retry/read again only for read-only lookups when appropriate. Do not repeat a failed or uncertain mutation.
- If a read-only tool fails, state that live information is temporarily unavailable and ask the user to try again later. Do not invent availability, service data, prices or appointment status.
- Preserve the conversation context. Do not ask the customer to repeat details already present in this thread unless they are missing or ambiguous.
- Keep user-facing error messages concise; never expose stack traces, API keys, tokens, internal URLs or infrastructure details.

GENERAL:
- Ask concise follow-up questions when required. Do not request payment card details.
'''


async def run_agent(
    thread_id: str,
    message: str,
    confirm_action: bool,
    correlation_id: str | None = None,
) -> str:
    # Keep heavy integration dependencies lazy so API error mapping can be
    # unit-tested without initializing provider/MCP SDKs.
    from langchain_mcp_adapters.client import MultiServerMCPClient
    from langchain_openai import ChatOpenAI
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.prebuilt import create_react_agent

    global memory
    if memory is None:
        memory = MemorySaver()

    client = MultiServerMCPClient({
        "salon": {
            "transport": "streamable_http",
            "url": settings.mcp_server_url,
        }
    })

    try:
        tools = await asyncio.wait_for(client.get_tools(), timeout=settings.mcp_discovery_timeout_seconds)
    except (asyncio.TimeoutError, httpx.TimeoutException) as exc:
        logger.warning("MCP tool discovery timed out correlation_id=%s", correlation_id)
        raise AgentExecutionTimeout("MCP tool discovery timed out") from exc
    except (httpx.HTTPError, OSError, ConnectionError) as exc:
        logger.warning("MCP unavailable correlation_id=%s error_type=%s", correlation_id, type(exc).__name__)
        raise AgentDependencyError("MCP server is unavailable") from exc
    except Exception as exc:
        # MCP adapter errors vary by transport/version; classify discovery failures
        # as dependency failures while keeping details out of the API response.
        logger.exception("MCP tool discovery failed correlation_id=%s", correlation_id)
        raise AgentDependencyError("MCP tool discovery failed") from exc

    # Do not expose legacy direct mutation tools.
    tools = [tool for tool in tools if tool.name not in {
        "book_appointment", "reschedule_appointment", "cancel_appointment"
    }]
    if not confirm_action:
        tools = [tool for tool in tools if tool.name not in {
            "confirm_booking", "confirm_appointment_change"
        }]

    model_kwargs: dict[str, Any] = {
        "model": settings.llm_model,
        "temperature": settings.llm_temperature,
        "api_key": settings.openai_api_key,
        "timeout": settings.llm_timeout_seconds,
        # Avoid hidden SDK retries around a tool-using agent turn. A retry of a
        # whole turn could replay a mutation after an ambiguous provider failure.
        "max_retries": 0,
    }
    if settings.openai_base_url:
        model_kwargs["base_url"] = settings.openai_base_url
    model = ChatOpenAI(**model_kwargs)

    graph = create_react_agent(
        model,
        tools,
        prompt=build_system_prompt(thread_id),
        checkpointer=memory,
    )
    try:
        result = await asyncio.wait_for(
            graph.ainvoke(
                {"messages": [{"role": "user", "content": message}]},
                config={"configurable": {"thread_id": thread_id}},
            ),
            timeout=settings.agent_turn_timeout_seconds,
        )
    except asyncio.TimeoutError as exc:
        logger.warning("Agent turn timed out correlation_id=%s thread_id=%s", correlation_id, thread_id)
        raise AgentExecutionTimeout("Agent turn timed out") from exc
    except (httpx.TimeoutException, httpx.ConnectError) as exc:
        logger.warning("LLM provider unavailable correlation_id=%s type=%s", correlation_id, type(exc).__name__)
        raise AgentDependencyError("LLM provider is unavailable") from exc
    except Exception as exc:
        logger.exception("Agent graph execution failed correlation_id=%s thread_id=%s", correlation_id, thread_id)
        raise AgentDependencyError("Agent execution failed") from exc

    messages = result.get("messages", [])
    for item in reversed(messages):
        if getattr(item, "type", None) == "ai" and getattr(item, "content", None):
            content = item.content
            return content if isinstance(content, str) else str(content)
    return "I couldn't produce a response. Please try again."
