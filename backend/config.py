import functools
import os
from pathlib import Path
from typing import List

import boto3
from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings

REQUIRED_ENV_VARS = {
    "stripe_secret_key": "STRIPE_SECRET_KEY",
    "stripe_webhook_secret": "STRIPE_WEBHOOK_SECRET",
    "stripe_price_id": "STRIPE_PRICE_ID",
    "aws_s3_bucket": "AWS_S3_BUCKET",
    "jwt_secret_key": "JWT_SECRET_KEY",
}

SSM_PARAMETER_PATHS = {
    "stripe_secret_key": "/tonal-tech/{environment}/stripe/secret-key",
    "stripe_webhook_secret": "/tonal-tech/{environment}/stripe/webhook-secret",
    "stripe_price_id": "/tonal-tech/{environment}/stripe/price-id",
    "jwt_secret_key": "/tonal-tech/{environment}/jwt/secret-key",
    "database_url": "/tonal-tech/{environment}/database/url",
}

LAMBDA_ENVIRONMENTS = ("staging", "prod")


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


@functools.cache
def _load_ssm_parameters(environment: str) -> dict[str, str]:
    names = [
        path.format(environment=environment) for path in SSM_PARAMETER_PATHS.values()
    ]
    try:
        response = boto3.client("ssm").get_parameters(Names=names, WithDecryption=True)
    except Exception:
        raise RuntimeError(
            f"No se pudieron leer los parametros SSM del ambiente {environment}"
        ) from None

    by_name = {
        parameter.get("Name"): parameter
        for parameter in response.get("Parameters") or []
    }

    values = {}
    for field_name, path in SSM_PARAMETER_PATHS.items():
        name = path.format(environment=environment)
        parameter = by_name.get(name)
        if parameter is None:
            raise RuntimeError(f"Parametro SSM ausente: {name}")
        if parameter.get("Type") != "SecureString":
            raise RuntimeError(f"Parametro SSM sin cifrado SecureString: {name}")
        value = parameter.get("Value")
        if not isinstance(value, str) or not value.strip():
            raise RuntimeError(f"Parametro SSM vacio: {name}")
        values[field_name] = value

    return values


def _lambda_settings_kwargs() -> dict[str, str]:
    environment = os.environ.get("ENVIRONMENT", "").strip().lower()
    if environment not in LAMBDA_ENVIRONMENTS:
        raise RuntimeError(
            "ENVIRONMENT debe ser staging o prod cuando corre en Lambda"
        )
    return _load_ssm_parameters(environment)


def _validation_summary(error: ValidationError) -> str:
    return "; ".join(entry.get("msg", "") for entry in error.errors())


def get_settings() -> Settings:
    if not os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        return Settings()

    try:
        return Settings(**_lambda_settings_kwargs())
    except ValidationError as error:
        raise RuntimeError(_validation_summary(error)) from None
