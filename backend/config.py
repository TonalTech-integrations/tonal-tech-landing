import os
from pathlib import Path
from typing import List

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings

REQUIRED_ENV_VARS = {
    "stripe_secret_key": "STRIPE_SECRET_KEY",
    "stripe_webhook_secret": "STRIPE_WEBHOOK_SECRET",
    "stripe_price_id": "STRIPE_PRICE_ID",
    "aws_s3_bucket": "AWS_S3_BUCKET",
    "jwt_secret_key": "JWT_SECRET_KEY",
}


class Settings(BaseSettings):
    stripe_secret_key: str = Field("", env="STRIPE_SECRET_KEY")
    stripe_webhook_secret: str = Field("", env="STRIPE_WEBHOOK_SECRET")
    stripe_price_id: str = Field("", env="STRIPE_PRICE_ID")

    aws_access_key_id: str | None = Field(None, env="AWS_ACCESS_KEY_ID")
    aws_secret_access_key: str | None = Field(None, env="AWS_SECRET_ACCESS_KEY")
    aws_region: str = Field("us-east-1", env="AWS_REGION")
    aws_s3_bucket: str = Field("", env="AWS_S3_BUCKET")

    cors_origins: str = Field("http://localhost:3000", env="CORS_ORIGINS")
    database_url: str = Field("postgresql://postgres:postgres@localhost:5432/tonal_backend", env="DATABASE_URL")

    webhook_path: str = Field("/payments/webhook")
    app_url: str = Field("http://localhost:3000", env="APP_URL")

    environment: str = Field("dev", env="ENVIRONMENT")
    payments_mock: bool = Field(False, env="PAYMENTS_MOCK")

    jwt_secret_key: str = Field("", env="JWT_SECRET_KEY")
    jwt_algorithm: str = Field("HS256", env="JWT_ALGORITHM")
    access_token_expire_minutes: int = Field(60 * 24, env="ACCESS_TOKEN_EXPIRE_MINUTES")

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

    @field_validator("aws_access_key_id", "aws_secret_access_key", mode="before")
    @classmethod
    def blank_static_keys_are_absent(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def validate_required_and_environment(self) -> "Settings":
        missing = [
            env_name
            for field_name, env_name in REQUIRED_ENV_VARS.items()
            if not str(getattr(self, field_name) or "").strip()
        ]
        if missing:
            raise ValueError(
                "Variables de entorno obligatorias ausentes o vacias: " + ", ".join(missing)
            )

        if self.environment.strip().lower() == "prod":
            if self.payments_mock:
                raise ValueError("PAYMENTS_MOCK debe ser false en produccion")
            if "*" in self.get_cors_origins():
                raise ValueError("CORS_ORIGINS no puede ser '*' en produccion")
            if self.database_url.strip().lower().startswith("sqlite"):
                raise ValueError("DATABASE_URL no puede ser SQLite en produccion")

        return self

    def get_cors_origins(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


def get_settings() -> Settings:
    return Settings()
