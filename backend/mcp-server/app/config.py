import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    booking_api_url: str
    booking_api_key: str
    mcp_host: str
    mcp_port: int
    request_timeout_seconds: float
    max_get_retries: int
    retry_backoff_seconds: float
    max_retry_backoff_seconds: float
    log_level: str

    @classmethod
    def from_env(cls) -> "Settings":
        url = os.getenv("BOOKING_API_URL", "http://booking-api:8000").rstrip("/")
        key = os.getenv("BOOKING_API_KEY", "")
        if not key:
            raise RuntimeError("BOOKING_API_KEY must be configured")

        timeout = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "15"))
        retries = int(os.getenv("BOOKING_API_MAX_GET_RETRIES", "2"))
        backoff = float(os.getenv("BOOKING_API_RETRY_BACKOFF_SECONDS", "0.25"))
        max_backoff = float(os.getenv("BOOKING_API_MAX_RETRY_BACKOFF_SECONDS", "2"))
        if timeout <= 0:
            raise RuntimeError("REQUEST_TIMEOUT_SECONDS must be greater than zero")
        if retries < 0 or backoff < 0 or max_backoff < 0:
            raise RuntimeError("Retry settings cannot be negative")

        return cls(
            booking_api_url=url,
            booking_api_key=key,
            mcp_host=os.getenv("MCP_HOST", "0.0.0.0"),
            mcp_port=int(os.getenv("MCP_PORT", "8001")),
            request_timeout_seconds=timeout,
            max_get_retries=retries,
            retry_backoff_seconds=backoff,
            max_retry_backoff_seconds=max_backoff,
            log_level=os.getenv("LOG_LEVEL", "INFO"),
        )


settings = Settings.from_env()
