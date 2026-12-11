from pydantic import model_validator
from pydantic_settings import BaseSettings
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    model_config = {"env_file": ".env", "extra": "ignore"}
    app_env: str = "development"
    database_url: str = "sqlite:///./local.db"
    redis_url: str = "redis://localhost:6379/0"
    postgres_user: str = "psaassistant"
    postgres_password: str = "tamilai"
    postgres_db: str = "psaassistant"
    llm_provider: str = "anthropic"  # "anthropic" or "groq"
    anthropic_api_key: str = ""
    llm_model: str = "claude-sonnet-5"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    embed_api_key: str = ""
    embed_base_url: str = "https://api.openai.com/v1"
    embed_model: str = "text-embedding-3-small"
    wa_token: str = ""
    wa_phone_id: str = ""
    wa_verify_token: str = "verify-me"
    wa_app_secret: str = ""  # Meta App Secret, used to verify webhook signatures
    email_enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True
    admin_email: str = ""
    admin_phone: str = ""
    admin_api_key: str = "change-me"
    admin_username: str = "admin"
    admin_password: str = "change-me"
    business_name: str = "PS Service Center"
    open_hour: int = 10
    close_hour: int = 18
    slot_minutes: int = 30

    @model_validator(mode="after")
    def validate_production_settings(self):
        if self.app_env.strip().lower() not in {"prod", "production"}:
            return self

        invalid_settings = []
        if len(self.admin_api_key) < 32 or self.admin_api_key == "change-me":
            invalid_settings.append("ADMIN_API_KEY")
        if len(self.admin_password) < 12 or self.admin_password == "change-me":
            invalid_settings.append("ADMIN_PASSWORD")
        if len(self.wa_verify_token) < 32 or self.wa_verify_token == "verify-me":
            invalid_settings.append("WA_VERIFY_TOKEN")
        if len(self.wa_app_secret) < 32:
            invalid_settings.append("WA_APP_SECRET")
        if not self.wa_token:
            invalid_settings.append("WA_TOKEN")
        if not self.wa_phone_id:
            invalid_settings.append("WA_PHONE_ID")
        if not self.admin_phone:
            invalid_settings.append("ADMIN_PHONE")
        if self.email_enabled:
            if not self.smtp_host:
                invalid_settings.append("SMTP_HOST")
            if not self.smtp_from:
                invalid_settings.append("SMTP_FROM")
            if not self.admin_email:
                invalid_settings.append("ADMIN_EMAIL")
        if len(self.postgres_password) < 24 or self.postgres_password == "tamilai":
            invalid_settings.append("POSTGRES_PASSWORD")
        try:
            database_url = make_url(self.database_url)
        except ArgumentError:
            invalid_settings.append("DATABASE_URL")
        else:
            if (
                database_url.get_backend_name() != "postgresql"
                or database_url.username != self.postgres_user
                or database_url.password != self.postgres_password
                or database_url.database != self.postgres_db
            ):
                invalid_settings.append("DATABASE_URL")
        if invalid_settings:
            raise ValueError(
                "Production configuration requires strong values for: "
                + ", ".join(invalid_settings)
            )
        return self


settings = Settings()
