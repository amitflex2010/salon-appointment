from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Each salon brings its own OpenAI key; the model below is used when it names none.
    booking_api_url: str = "http://booking-api:8000"
    openai_base_url: str | None = None
    llm_model: str = "gpt-4o-mini"
    llm_temperature: float = 0.1
    mcp_server_url: str = "http://mcp-server:8001/mcp"
    api_key: str
    log_level: str = "INFO"
    mcp_discovery_timeout_seconds: float = 10.0
    llm_timeout_seconds: float = 30.0
    agent_turn_timeout_seconds: float = 90.0
    rate_limit_per_minute: int = 60
    chat_rate_limit_per_minute: int = 15
    max_request_body_bytes: int = 1048576
    web_chat_enabled: bool = False
    # Unset derives the signing key from api_key.
    web_session_secret: str | None = None
    web_session_hours: int = 12
    redis_url: str | None = None
    # Plain libpq URL (postgresql://...). Unset keeps state in process memory.
    agent_database_url: str | None = None
    agent_db_pool_size: int = 10
    agent_db_timeout_seconds: float = 5.0
    agent_max_concurrent_turns: int = 20


settings = Settings()
