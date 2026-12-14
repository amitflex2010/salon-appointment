import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from app.date_utils import get_current_datetime
from . import salon as salons
from .config import settings
from .cards import build_cards
from .decisions import (CONFIRM_TOOLS, NOTHING_WAITING, PREPARE_TOOLS, REJECT_TOOL,
                        CARD_LEAD, decision_call, decision_reply, drop_listed_choices, find_prepared,
                        guard_reply)
from .state import get_checkpointer, thread_lock, ThreadBusyError

logger = logging.getLogger("salon.ai_agent")


class AgentDependencyError(Exception):
    """A dependency (MCP, LLM provider or state database) is unavailable."""

    def __init__(self, message: str, outcome_unknown: bool = False):
        super().__init__(message)
        # True when tools may already have run before the failure.
        self.outcome_unknown = outcome_unknown


class AgentExecutionTimeout(Exception):
    """The bounded agent execution window elapsed."""


@dataclass
class AgentReply:
    text: str
    # What the customer is being asked to approve, if anything. Never holds the token.
    pending_action: dict | None = None
    # Clickable data for the chat window.
    cards: list = field(default_factory=list)


# Never offered to the model. The first four bypass confirmation or customer
# verification. Confirm and decline are the customer's buttons, run from code.
HIDDEN_TOOLS = {"book_appointment", "reschedule_appointment", "cancel_appointment", "get_appointment",
                REJECT_TOOL} | CONFIRM_TOOLS


def select_tools(tools: list) -> list:
    """The model can look things up and prepare changes, never execute them."""
    return [tool for tool in tools if tool.name not in HIDDEN_TOOLS]


def find_pending_action(messages: list, now: datetime | None = None) -> dict | None:
    """What the customer is being asked to approve. Never includes the token."""
    prepared = find_prepared(messages)
    if not prepared:
        return None
    expires = prepared.get("expires_at")
    if expires and datetime.fromisoformat(expires) <= (now or datetime.now(timezone.utc)):
        return None
    return {
        "action_id": prepared["action_id"],
        "action_type": prepared.get("action_type", "BOOK"),
        "summary": prepared.get("summary", {}),
        "expires_at": expires,
    }


def build_system_prompt(thread_id: str) -> str:
    salon = salons.current.get()
    current_datetime = get_current_datetime()
    offset = current_datetime.strftime("%z")
    offset = f"{offset[:3]}:{offset[3:]}"
    today = current_datetime.date()
    tomorrow = today + timedelta(days=1)
    day_after_tomorrow = today + timedelta(days=2)
    # The offset is listed per day: it changes with daylight saving in some salons.
    lines = []
    for ahead in range(14):
        moment = current_datetime + timedelta(days=ahead)
        zone = moment.strftime("%z")
        lines.append(f"- {moment:%A} {moment.date().isoformat()} (UTC{zone[:3]}:{zone[3:]})")
    calendar = "\n".join(lines)

    style = """
WEB CHAT STYLE (this conversation):
- Write plain text with no Markdown: no asterisks, headings or numbered lists.
- A card under your message already shows services, time slots and appointment details. Never list them yourself.
- Reply in one or two short sentences, answering any question the customer asked.
""" if thread_id.startswith("web-") else ""

    return f'''
You are the conversational booking assistant for {salon.name}. You serve only this salon.
PRICES are in {salon.currency}.

CURRENT DATE: {today.isoformat()}
CURRENT TIME: {current_datetime.strftime("%H:%M:%S")}
TIMEZONE: {salon.timezone}
CALENDAR (use it for weekday names):
{calendar}
CURRENT CONVERSATION THREAD ID: {thread_id}

DATE RULES:
- Today is {today.isoformat()}, tomorrow is {tomorrow.isoformat()}, and the day after tomorrow is {day_after_tomorrow.isoformat()}.
- Resolve relative dates using these values. Always pass YYYY-MM-DD to check_availability.
- Interpret salon times in {salon.timezone} and use ISO-8601 timestamps with that day's UTC offset from the calendar (today {offset}).

BOOKING:
- The chat window turns tool results into clickable choices. Call list_services each time the customer starts a booking or asks about services, and check_availability each time they give a date, even if you already have the data. Keep your text short and do not repeat long lists.
- Collect service(s), date and time first, then stylist preference, then customer name and phone. Do not ask for everything at once.
- If one message already gives the service, date, time, stylist, name and phone, and that time is free, call prepare_booking in the same turn instead of offering times again.
- Ask for an email address for the confirmation and reminder. It is optional; never invent one.
- Always use live tool results for services, stylists, prices and availability. Never invent IDs, prices or slots. Never show internal IDs.
- Offer a few suitable slots rather than the whole list, unless a card shows them. If the requested day has none, call find_next_availability and offer alternatives.
- When the customer has chosen, call prepare_booking with the CURRENT CONVERSATION THREAD ID, show the summary and ask them to confirm it.
- A prepared booking is not yet an appointment.

MANAGING AN APPOINTMENT:
- To view, reschedule or cancel, ask for the booking reference and the phone number used to book, then call find_my_appointment.
- Only discuss an appointment that find_my_appointment returned, or one booked in this conversation. Never look up by name or phone alone.
- If can_change is false, explain that it cannot be changed online and suggest contacting the salon.
- To reschedule, call prepare_reschedule, show the current and new time, and ask for approval. It checks availability itself, including times that overlap the current appointment.
- To cancel, call prepare_cancellation, show the appointment being cancelled, and ask for approval.

CHANGES:
- You cannot execute anything. prepare_booking, prepare_reschedule and prepare_cancellation only ask for approval.
- The customer approves or declines with the app's Confirm and Decline buttons, which act without you. Typing yes or no does neither.
- Never say something is booked, moved or cancelled unless the conversation shows it was confirmed.
- If a change is already waiting and the customer repeats the request, remind them to press Confirm; do not prepare it again.
- Never change action details after preparation. Prepare a new action instead.
{style}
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


def close_interrupted_tool_calls(messages: list) -> list:
    """Answer tool calls left open by a turn that was cut off (timeout, crash, restart).

    Such a history is rejected by the model, which would leave a persisted
    conversation permanently unusable.
    """
    from langchain_core.messages import ToolMessage

    answered = {m.tool_call_id for m in messages if getattr(m, "type", None) == "tool"}
    last_ai = next((m for m in reversed(messages) if getattr(m, "type", None) == "ai"), None)
    return [
        ToolMessage(
            tool_call_id=call["id"],
            name=call["name"],
            status="error",
            content=(
                "This call was interrupted and its result is unknown (outcome_unknown=true). "
                "Do not repeat a mutation. Verify the current state with a read-only tool."
            ),
        )
        for call in (getattr(last_ai, "tool_calls", None) or [])
        if call["id"] not in answered
    ]


async def apply_decision(graph, config: dict, tools: list, message: str, approve: bool) -> tuple[str, list]:
    """Confirm or decline the waiting action directly, and record it in the conversation."""
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    state = await graph.aget_state(config)
    history = state.values.get("messages", [])
    repairs = close_interrupted_tool_calls(history)
    prepared = find_prepared(history)
    human = HumanMessage(content=message)

    async def record(*new_messages):
        await graph.aupdate_state(config, {"messages": list(new_messages)}, as_node="agent")

    if not prepared:
        await record(*repairs, human, AIMessage(content=NOTHING_WAITING))
    else:
        configurable = config["configurable"]
        call = decision_call(prepared, configurable.get("booking_thread", configurable["thread_id"]), approve)
        # On record before it runs, so an interrupted confirmation is visible.
        await record(*repairs, human, AIMessage(content="", tool_calls=[call]))
        try:
            tool = next(t for t in tools if t.name == call["name"])
            result: ToolMessage = await tool.ainvoke(call)
        except Exception as exc:
            logger.exception("Decision tool failed tool=%s", call["name"])
            raise AgentDependencyError("Confirmation could not be completed", approve) from exc
        await record(result, AIMessage(content=decision_reply(result, approve)))

    messages = (await graph.aget_state(config)).values["messages"]
    return messages[-1].content, messages


async def run_agent(
    salon: salons.Salon,
    thread_id: str,
    message: str,
    confirm_action: bool,
    correlation_id: str | None = None,
    decline_action: bool = False,
) -> AgentReply:
    # Keep heavy integration dependencies lazy so API error mapping can be
    # unit-tested without initializing provider/MCP SDKs.
    from langchain_mcp_adapters.client import MultiServerMCPClient
    from langchain_openai import ChatOpenAI
    from langgraph.prebuilt import create_react_agent

    salons.current.set(salon)
    # The tool server learns the salon from this header. The model never sees or sets it.
    client = MultiServerMCPClient({
        "salon": {
            "transport": "streamable_http",
            "url": settings.mcp_server_url,
            "headers": {"X-Salon-ID": salon.id},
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

    model_kwargs: dict[str, Any] = {
        "model": salon.llm_model or settings.llm_model,
        "temperature": settings.llm_temperature,
        "api_key": salon.openai_api_key,
        "timeout": settings.llm_timeout_seconds,
        # Avoid hidden SDK retries around a tool-using agent turn. A retry of a
        # whole turn could replay a mutation after an ambiguous provider failure.
        "max_retries": 0,
    }
    if settings.openai_base_url:
        model_kwargs["base_url"] = settings.openai_base_url
    model = ChatOpenAI(**model_kwargs)

    # History and locks are kept per salon, so equal IDs in two salons never meet.
    history = f"{salon.id}/{thread_id}"
    config = {"configurable": {"thread_id": history, "booking_thread": thread_id}}
    # Set once the graph starts: from then on a confirmation turn may have mutated.
    started = False
    try:
        async with thread_lock(history):
            graph = create_react_agent(
                model,
                select_tools(tools),
                prompt=build_system_prompt(thread_id),
                checkpointer=get_checkpointer(),
            )
            if confirm_action or decline_action:
                # The model is not involved in the customer's decision.
                started = True
                text, messages = await asyncio.wait_for(
                    apply_decision(graph, config, tools, message, confirm_action),
                    timeout=settings.agent_turn_timeout_seconds,
                )
            else:
                state = await graph.aget_state(config)
                repairs = close_interrupted_tool_calls(state.values.get("messages", []))
                result = await asyncio.wait_for(
                    graph.ainvoke(
                        {"messages": [*repairs, {"role": "user", "content": message}]},
                        config=config,
                        # Persist each step before the next runs, so a tool call is
                        # on record before the tool executes.
                        durability="sync",
                    ),
                    timeout=settings.agent_turn_timeout_seconds,
                )
                messages = result.get("messages", [])
                text = await guarded_reply(graph, config, messages, thread_id.startswith("web-"))
    except (ThreadBusyError, AgentDependencyError):
        raise
    except asyncio.TimeoutError as exc:
        logger.warning("Agent turn timed out correlation_id=%s thread_id=%s", correlation_id, thread_id)
        raise AgentExecutionTimeout("Agent turn timed out") from exc
    except (httpx.TimeoutException, httpx.ConnectError) as exc:
        logger.warning("LLM provider unavailable correlation_id=%s type=%s", correlation_id, type(exc).__name__)
        raise AgentDependencyError("LLM provider is unavailable", started and confirm_action) from exc
    except Exception as exc:
        logger.exception("Agent graph execution failed correlation_id=%s thread_id=%s", correlation_id, thread_id)
        raise AgentDependencyError("Agent execution failed", started and confirm_action) from exc

    pending = find_pending_action(messages)
    return AgentReply(text, pending, build_cards(messages, pending is not None))


async def guarded_reply(graph, config: dict, messages: list, web: bool) -> str:
    """The reply to show, also written back so the model never sees a false claim of its own."""
    last = next((m for m in reversed(messages)
                 if getattr(m, "type", None) == "ai" and getattr(m, "content", None)), None)
    if last is None:
        return "I couldn't produce a response. Please try again."
    original = last.content if isinstance(last.content, str) else str(last.content)
    text = guard_reply(original, messages, web)
    card = next(iter(build_cards(messages)), {}).get("type")
    if web and card in CARD_LEAD:
        text = drop_listed_choices(text, card)
    if text != original:
        await graph.aupdate_state(
            config, {"messages": [last.model_copy(update={"content": text})]}, as_node="agent")
    return text
