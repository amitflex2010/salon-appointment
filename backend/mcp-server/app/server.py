import logging
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver import Context

from .api_client import booking_api
from .config import settings
from .validation import validate_date, validate_offset_datetime, validate_uuid

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("salon.mcp")

mcp = MCPServer(
    "Salon Appointment MCP",
    instructions=(
        "Tools for the salon appointment booking system. "
        "Always check live availability before offering a slot. "
        "A booking is successful only when confirm_booking returns ok=true. Reschedules and cancellations require prepare_reschedule or prepare_cancellation followed by explicit confirmation through confirm_appointment_change. "
        "Never claim a failed or unavailable operation succeeded. If a tool returns outcome_unknown=true, do not repeat the mutation; first retrieve the appointment or pending-action status."
    ),
)


async def _call(ctx: Context, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
    """A booking API request for the salon the chat agent is serving."""
    headers = {name.lower(): value for name, value in (ctx.headers or {}).items()}
    salon_id = validate_uuid(headers.get("x-salon-id", ""), "X-Salon-ID header")
    return await booking_api.request(method, path, salon_id=salon_id, **kwargs)


@mcp.tool()
async def list_services(ctx: Context) -> dict[str, Any]:
    """List active salon services, including duration, buffer and price."""
    return await _call(ctx, "GET", "/services", authenticated=False)


@mcp.tool()
async def list_stylists(ctx: Context, service_id: str | None = None) -> dict[str, Any]:
    """List active stylists. Optionally filter by a service UUID."""
    params = None
    if service_id:
        params = {"service_id": validate_uuid(service_id, "service_id")}
    return await _call(ctx, "GET", "/stylists", params=params, authenticated=False)


@mcp.tool()
async def check_availability(
    ctx: Context,
    date: str,
    service_ids: list[str],
    stylist_id: str | None = None,
) -> dict[str, Any]:
    """Find current appointment slots. Date is YYYY-MM-DD; provide service UUIDs."""
    normalized_date = validate_date(date)
    if not service_ids:
        raise ValueError("At least one service_id is required")
    if len(service_ids) > 8:
        raise ValueError("A maximum of 8 services can be checked at once")

    params: list[tuple[str, str]] = [("date", normalized_date)]
    for index, service_id in enumerate(service_ids):
        params.append(("service_ids", validate_uuid(service_id, f"service_ids[{index}]")))
    if stylist_id:
        params.append(("stylist_id", validate_uuid(stylist_id, "stylist_id")))

    return await _call(ctx, "GET", "/availability", params=params, authenticated=False)


@mcp.tool()
async def find_next_availability(
    ctx: Context,
    from_date: str,
    service_ids: list[str],
    stylist_id: str | None = None,
) -> dict[str, Any]:
    """Find the next days with free slots, when the wanted day has none. from_date is YYYY-MM-DD."""
    params: list[tuple[str, str]] = [("from_date", validate_date(from_date))]
    for index, service_id in enumerate(service_ids):
        params.append(("service_ids", validate_uuid(service_id, f"service_ids[{index}]")))
    if stylist_id:
        params.append(("stylist_id", validate_uuid(stylist_id, "stylist_id")))
    return await _call(ctx, "GET", "/availability/next", params=params, authenticated=False)


@mcp.tool()
async def find_my_appointment(ctx: Context, booking_reference: str, customer_phone: str) -> dict[str, Any]:
    """Show a customer's appointment. Needs both the booking reference and the phone number used to book."""
    return await _call(ctx, "POST", "/appointments/lookup",
        json_body={"booking_reference": booking_reference, "customer_phone": customer_phone},
        authenticated=True,
    )


@mcp.tool()
async def book_appointment(
    ctx: Context,
    customer_name: str,
    customer_phone: str,
    service_ids: list[str],
    stylist_id: str,
    start_at: str,
    idempotency_key: str,
    customer_email: str | None = None,
) -> dict[str, Any]:
    """
    Create an appointment. Call only after the customer explicitly confirms
    the displayed booking summary. start_at must include a timezone offset.
    """
    if not customer_name.strip():
        raise ValueError("customer_name is required")
    if not customer_phone.strip():
        raise ValueError("customer_phone is required")
    if not service_ids:
        raise ValueError("At least one service_id is required")
    if len(service_ids) > 8:
        raise ValueError("A maximum of 8 services can be booked")
    if len(idempotency_key.strip()) < 8:
        raise ValueError("idempotency_key must contain at least 8 characters")

    payload = {
        "customer_name": customer_name.strip(),
        "customer_phone": customer_phone.strip(),
        "customer_email": customer_email,
        "service_ids": [
            validate_uuid(value, f"service_ids[{index}]")
            for index, value in enumerate(service_ids)
        ],
        "stylist_id": validate_uuid(stylist_id, "stylist_id"),
        "start_at": validate_offset_datetime(start_at, "start_at"),
        "idempotency_key": idempotency_key.strip(),
    }
    return await _call(ctx, "POST", "/appointments", json_body=payload, authenticated=True)


@mcp.tool()
async def get_appointment(ctx: Context, appointment_id: str) -> dict[str, Any]:
    """Retrieve an appointment by its UUID."""
    appointment_id = validate_uuid(appointment_id, "appointment_id")
    return await _call(ctx, "GET", f"/appointments/{appointment_id}", authenticated=True)


@mcp.tool()
async def reschedule_appointment(ctx: Context, appointment_id: str, new_start_at: str) -> dict[str, Any]:
    """Reschedule an appointment; new_start_at must include a timezone offset."""
    appointment_id = validate_uuid(appointment_id, "appointment_id")
    payload = {
        "new_start_at": validate_offset_datetime(new_start_at, "new_start_at")
    }
    return await _call(ctx, "PATCH", f"/appointments/{appointment_id}/reschedule",
        json_body=payload, authenticated=True)


@mcp.tool()
async def cancel_appointment(
    ctx: Context,
    appointment_id: str,
    reason: str | None = None,
) -> dict[str, Any]:
    """Cancel an appointment with an optional reason."""
    appointment_id = validate_uuid(appointment_id, "appointment_id")
    return await _call(ctx, "POST", f"/appointments/{appointment_id}/cancel",
        json_body={"reason": reason}, authenticated=True)




@mcp.tool()
async def prepare_booking(
    ctx: Context,
    thread_id: str,
    customer_name: str,
    customer_phone: str,
    service_ids: list[str],
    stylist_id: str,
    start_at: str,
    customer_email: str | None = None,
) -> dict[str, Any]:
    """Prepare an immutable pending booking and return its summary. Never execute booking here."""
    payload = {
        "thread_id": thread_id,
        "customer_name": customer_name,
        "customer_phone": customer_phone,
        "customer_email": customer_email,
        "service_ids": service_ids,
        "stylist_id": validate_uuid(stylist_id, "stylist_id"),
        "start_at": validate_offset_datetime(start_at, "start_at"),
    }
    return await _call(ctx, "POST", "/pending-actions/booking", json_body=payload, authenticated=True)


@mcp.tool()
async def confirm_booking(
    ctx: Context,
    action_id: str,
    thread_id: str,
    confirmation_token: str,
) -> dict[str, Any]:
    """Execute only the exact pending booking after the chat API explicitly enables confirmation."""
    action_id = validate_uuid(action_id, "action_id")
    return await _call(ctx, "POST", f"/pending-actions/{action_id}/confirm",
        json_body={"thread_id": thread_id, "confirmation_token": confirmation_token},
        authenticated=True,
    )


@mcp.tool()
async def reject_booking(
    ctx: Context,
    action_id: str,
    thread_id: str,
    confirmation_token: str,
) -> dict[str, Any]:
    """Reject a pending booking without creating an appointment."""
    action_id = validate_uuid(action_id, "action_id")
    return await _call(ctx, "POST", f"/pending-actions/{action_id}/reject",
        json_body={"thread_id": thread_id, "confirmation_token": confirmation_token},
        authenticated=True,
    )


@mcp.tool()
async def prepare_reschedule(ctx: Context, thread_id: str, booking_reference: str, customer_phone: str,
                             new_start_at: str) -> dict[str, Any]:
    """Prepare a reschedule for explicit customer approval; new_start_at must include timezone."""
    payload = {"thread_id": thread_id, "booking_reference": booking_reference,
               "customer_phone": customer_phone,
               "new_start_at": validate_offset_datetime(new_start_at, "new_start_at")}
    return await _call(ctx, "POST", "/pending-actions/reschedule", json_body=payload, authenticated=True)


@mcp.tool()
async def prepare_cancellation(ctx: Context, thread_id: str, booking_reference: str, customer_phone: str,
                               reason: str | None = None) -> dict[str, Any]:
    """Prepare an appointment cancellation for explicit customer approval."""
    payload = {"thread_id": thread_id, "booking_reference": booking_reference,
               "customer_phone": customer_phone, "reason": reason}
    return await _call(ctx, "POST", "/pending-actions/cancellation", json_body=payload, authenticated=True)


@mcp.tool()
async def confirm_appointment_change(ctx: Context, action_id: str, thread_id: str, confirmation_token: str) -> dict[str, Any]:
    """Execute a prepared reschedule or cancellation after explicit approval."""
    action_id = validate_uuid(action_id, "action_id")
    return await _call(ctx, "POST", f"/pending-actions/{action_id}/confirm-change",
        json_body={"thread_id": thread_id, "confirmation_token": confirmation_token}, authenticated=True)


if __name__ == "__main__":
    mcp.run(
        transport="streamable-http",
        host=settings.mcp_host,
        port=settings.mcp_port,
        stateless_http=True,
        json_response=True,
    )
