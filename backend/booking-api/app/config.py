from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str
    salon_timezone: str = "Asia/Kolkata"
    api_key: str
    cors_origins: str = "http://localhost:3000"
    log_level: str = "INFO"
    rate_limit_per_minute: int = 60
    mutation_rate_limit_per_minute: int = 20
    max_request_body_bytes: int = 1048576
    redis_url: str | None = None
    default_country_code: str = "91"
    booking_min_notice_minutes: int = 0
    booking_max_days_ahead: int = 90
    change_cutoff_minutes: int = 0
    reminder_hours_before: int = 24
    # Unset derives the token signing key from api_key.
    token_secret: str | None = None
    # Lets scripts use the admin API. Unset means dashboard logins only.
    admin_api_key: str | None = None
    # Encrypts the OpenAI keys salons store. Losing it means entering them again.
    settings_encryption_key: str | None = None
    # The Google account shared by all salons: its own calendar is refused.
    shared_calendar_account: str | None = None

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
