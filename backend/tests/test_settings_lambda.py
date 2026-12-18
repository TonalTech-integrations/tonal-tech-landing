import os
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from backend import config
from backend.config import Settings
from backend.services import storage

TEMPLATE = Path(__file__).resolve().parents[2] / "infra" / "cloudformation" / "backend.yaml"

SSM_VALUES = {
    "/tonal-tech/staging/stripe/secret-key": "sk_test_ssm",
    "/tonal-tech/staging/stripe/webhook-secret": "whsec_ssm",
    "/tonal-tech/staging/stripe/price-id": "price_ssm",
    "/tonal-tech/staging/jwt/secret-key": "jwt-ssm-secret-32-chars-minimum-1234",
    "/tonal-tech/staging/database/url": "postgresql://user:pass@localhost:5432/tonal_backend",
}


def _parameter(name: str, value: str, type_: str = "SecureString") -> dict:
    return {"Name": name, "Type": type_, "Value": value}


@pytest.fixture(autouse=True)
def clear_ssm_cache():
    config._load_ssm_parameters.cache_clear()
    yield
    config._load_ssm_parameters.cache_clear()


@pytest.fixture()
def ssm_calls(monkeypatch):
    calls = []

    def fake_client(service_name, **kwargs):
        assert service_name == "ssm"
        assert kwargs == {}

        class FakeSsm:
            def get_parameters(self, **kwargs):
                calls.append(kwargs)
                names = list(kwargs["Names"])
                return {
                    "Parameters": [
                        _parameter(name, SSM_VALUES[name]) for name in reversed(names)
                    ]
                }

        return FakeSsm()

    monkeypatch.setattr(config.boto3, "client", fake_client)
    return calls


@pytest.fixture()
def lambda_env(monkeypatch):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "tonal-tech-backend-staging")
    monkeypatch.setenv("ENVIRONMENT", "staging")


class CfnLoader(yaml.SafeLoader):
    """Carga YAML de CloudFormation resolviendo las etiquetas cortas como diccionarios."""


def _cfn_tag(loader, tag_suffix, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    return {f"!{tag_suffix}": value}


CfnLoader.add_multi_constructor("!", _cfn_tag)


@pytest.fixture(scope="module")
def resources():
    template = yaml.load(TEMPLATE.read_text(encoding="utf-8"), Loader=CfnLoader)
    return template["Resources"]


def test_settings_allow_absent_static_aws_keys(monkeypatch):
    monkeypatch.delenv("AWS_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY", raising=False)

    settings = Settings(_env_file=None)

    assert settings.aws_access_key_id is None
    assert settings.aws_secret_access_key is None


def test_settings_use_static_keys_when_present(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secreto-local")

    settings = Settings(_env_file=None)

    assert settings.aws_access_key_id == "AKIAEXAMPLE"
    assert settings.aws_secret_access_key == "secreto-local"


def test_settings_blank_static_keys_are_absent(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "   ")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "")

    settings = Settings(_env_file=None)

    assert settings.aws_access_key_id is None
    assert settings.aws_secret_access_key is None


def test_storage_uses_default_credential_chain_when_keys_absent(monkeypatch):
    monkeypatch.delenv("AWS_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY", raising=False)
    config = Settings(_env_file=None)

    captured = {}

    def fake_client(service_name, **kwargs):
        captured["service"] = service_name
        captured["kwargs"] = kwargs
        return object()

    monkeypatch.setattr(storage.boto3, "client", fake_client)

    storage.build_s3_client(config)

    assert captured["service"] == "s3"
    assert "aws_access_key_id" not in captured["kwargs"]
    assert "aws_secret_access_key" not in captured["kwargs"]
    assert captured["kwargs"]["region_name"] == config.aws_region


def test_storage_passes_explicit_keys_when_present(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secreto-local")
    config = Settings(_env_file=None)

    captured = {}

    def fake_client(service_name, **kwargs):
        captured["kwargs"] = kwargs
        return object()

    monkeypatch.setattr(storage.boto3, "client", fake_client)

    storage.build_s3_client(config)

    assert captured["kwargs"]["aws_access_key_id"] == "AKIAEXAMPLE"
    assert captured["kwargs"]["aws_secret_access_key"] == "secreto-local"


def test_prod_rejects_payments_mock_true(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("PAYMENTS_MOCK", "true")

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)

    assert "PAYMENTS_MOCK" in str(error.value)


def test_prod_rejects_wildcard_cors(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("PAYMENTS_MOCK", "false")
    monkeypatch.setenv("CORS_ORIGINS", "*")

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)

    assert "CORS_ORIGINS" in str(error.value)


def test_prod_accepts_valid_configuration(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("PAYMENTS_MOCK", "false")
    monkeypatch.setenv("CORS_ORIGINS", "https://www.example.com")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost:5432/tonal_backend")

    settings = Settings(_env_file=None)

    assert settings.environment == "prod"
    assert settings.get_cors_origins() == ["https://www.example.com"]


def test_missing_required_env_var_names_it_in_error(monkeypatch):
    monkeypatch.delenv("AWS_S3_BUCKET", raising=False)

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)

    assert "AWS_S3_BUCKET" in str(error.value)


def test_empty_env_var_treated_as_missing(monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "")

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)

    assert "JWT_SECRET_KEY" in str(error.value)


def test_cors_origins_are_normalized(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", " https://a.example.com , , https://b.example.com ")

    settings = Settings(_env_file=None)

    assert settings.get_cors_origins() == ["https://a.example.com", "https://b.example.com"]


def test_lambda_reads_five_secure_strings_once(lambda_env, ssm_calls):
    first = config.get_settings()
    second = config.get_settings()

    assert len(ssm_calls) == 1
    assert ssm_calls[0]["WithDecryption"] is True
    assert sorted(ssm_calls[0]["Names"]) == sorted(SSM_VALUES)

    assert first.stripe_secret_key == "sk_test_ssm"
    assert first.stripe_webhook_secret == "whsec_ssm"
    assert first.stripe_price_id == "price_ssm"
    assert first.jwt_secret_key == "jwt-ssm-secret-32-chars-minimum-1234"
    assert first.database_url == "postgresql://user:pass@localhost:5432/tonal_backend"
    assert second.stripe_secret_key == first.stripe_secret_key


def test_lambda_maps_parameters_by_name_not_order(lambda_env, ssm_calls):
    settings = config.get_settings()

    assert settings.stripe_secret_key == "sk_test_ssm"
    assert settings.stripe_webhook_secret == "whsec_ssm"
    assert settings.stripe_price_id == "price_ssm"
    assert settings.jwt_secret_key == "jwt-ssm-secret-32-chars-minimum-1234"
    assert settings.database_url == "postgresql://user:pass@localhost:5432/tonal_backend"


def test_lambda_cache_is_per_environment(lambda_env, ssm_calls, monkeypatch):
    config.get_settings()
    monkeypatch.setenv("ENVIRONMENT", "prod")

    with pytest.raises(RuntimeError):
        config.get_settings()

    assert len(ssm_calls) == 2
    assert all("/tonal-tech/staging/" in name for name in ssm_calls[0]["Names"])
    assert all("/tonal-tech/prod/" in name for name in ssm_calls[1]["Names"])


def test_lambda_rejects_missing_parameter(lambda_env, monkeypatch):
    def fake_client(service_name, **kwargs):
        class FakeSsm:
            def get_parameters(self, **kwargs):
                return {
                    "Parameters": [
                        _parameter(name, SSM_VALUES[name])
                        for name in kwargs["Names"]
                        if not name.endswith("/stripe/price-id")
                    ]
                }

        return FakeSsm()

    monkeypatch.setattr(config.boto3, "client", fake_client)

    with pytest.raises(RuntimeError) as error:
        config.get_settings()

    assert "/tonal-tech/staging/stripe/price-id" in str(error.value)


def test_lambda_rejects_non_secure_string(lambda_env, monkeypatch):
    def fake_client(service_name, **kwargs):
        class FakeSsm:
            def get_parameters(self, **kwargs):
                return {
                    "Parameters": [
                        _parameter(
                            name,
                            SSM_VALUES[name],
                            "String" if name.endswith("/jwt/secret-key") else "SecureString",
                        )
                        for name in kwargs["Names"]
                    ]
                }

        return FakeSsm()

    monkeypatch.setattr(config.boto3, "client", fake_client)

    with pytest.raises(RuntimeError) as error:
        config.get_settings()

    assert "/tonal-tech/staging/jwt/secret-key" in str(error.value)
    assert "jwt-ssm-secret" not in str(error.value)


def test_lambda_rejects_empty_parameter_value(lambda_env, monkeypatch):
    def fake_client(service_name, **kwargs):
        class FakeSsm:
            def get_parameters(self, **kwargs):
                return {
                    "Parameters": [
                        _parameter(
                            name,
                            "   " if name.endswith("/database/url") else SSM_VALUES[name],
                        )
                        for name in kwargs["Names"]
                    ]
                }

        return FakeSsm()

    monkeypatch.setattr(config.boto3, "client", fake_client)

    with pytest.raises(RuntimeError) as error:
        config.get_settings()

    assert "/tonal-tech/staging/database/url" in str(error.value)


def test_lambda_fails_closed_even_with_env_fallback(lambda_env, monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_env_fallback")

    def fake_client(service_name, **kwargs):
        class FakeSsm:
            def get_parameters(self, **kwargs):
                return {"Parameters": []}

        return FakeSsm()

    monkeypatch.setattr(config.boto3, "client", fake_client)

    with pytest.raises(RuntimeError):
        config.get_settings()


def test_lambda_sdk_error_does_not_leak_values(lambda_env, monkeypatch):
    def fake_client(service_name, **kwargs):
        class FakeSsm:
            def get_parameters(self, **kwargs):
                raise RuntimeError("AccessDeniedException: sk_test_ssm whsec_ssm")

        return FakeSsm()

    monkeypatch.setattr(config.boto3, "client", fake_client)

    with pytest.raises(RuntimeError) as error:
        config.get_settings()

    message = str(error.value)
    assert "AccessDeniedException" not in message
    assert "sk_test_ssm" not in message
    assert "whsec_ssm" not in message


def test_lambda_requires_staging_or_prod_environment(monkeypatch, ssm_calls):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "tonal-tech-backend-staging")
    monkeypatch.setenv("ENVIRONMENT", "dev")

    with pytest.raises(RuntimeError) as error:
        config.get_settings()

    assert "ENVIRONMENT" in str(error.value)
    assert ssm_calls == []


def test_lambda_does_not_modify_os_environ(lambda_env, ssm_calls):
    before = dict(os.environ)

    config.get_settings()

    assert dict(os.environ) == before


def test_lambda_validation_error_hides_pydantic_inputs(lambda_env, ssm_calls, monkeypatch):
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "no-es-numero")

    with pytest.raises(RuntimeError) as error:
        config.get_settings()

    message = str(error.value)
    assert "input_value" not in message
    assert "no-es-numero" not in message
    assert "sk_test_ssm" not in message


def test_local_settings_do_not_call_ssm(monkeypatch, ssm_calls):
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)

    settings = config.get_settings()

    assert ssm_calls == []
    assert settings.stripe_secret_key == "sk_test_dummy"


def test_lambda_env_has_no_secret_values(resources):
    variables = resources["BackendFunction"]["Properties"]["Environment"]["Variables"]

    secret_keys = [
        "STRIPE_SECRET_KEY",
        "STRIPE_WEBHOOK_SECRET",
        "STRIPE_PRICE_ID",
        "JWT_SECRET_KEY",
        "DATABASE_URL",
    ]

    for key in secret_keys:
        assert key not in variables, f"{key} no debe inyectarse en el despliegue"

    assert variables["PAYMENTS_MOCK"] == "false"


def test_lambda_env_has_no_reserved_aws_region(resources):
    variables = resources["BackendFunction"]["Properties"]["Environment"]["Variables"]

    assert "AWS_REGION" not in variables


def test_lambda_has_no_static_aws_keys(resources):
    variables = resources["BackendFunction"]["Properties"]["Environment"]["Variables"]

    assert "AWS_ACCESS_KEY_ID" not in variables
    assert "AWS_SECRET_ACCESS_KEY" not in variables


def test_iam_role_has_no_wildcard_s3(resources):
    policies = resources["LambdaExecutionRole"]["Properties"]["Policies"]

    for policy in policies:
        for statement in policy["PolicyDocument"]["Statement"]:
            actions = statement["Action"]
            actions = actions if isinstance(actions, list) else [actions]
            resource = statement["Resource"]

            assert "s3:*" not in actions
            if any(action.startswith("s3:") for action in actions):
                assert resource != "*"
                assert "arn:aws:s3:::" in resource["!Sub"]


def test_iam_role_scopes_logs_and_ssm(resources):
    policies = {
        policy["PolicyName"]: policy["PolicyDocument"]["Statement"]
        for policy in resources["LambdaExecutionRole"]["Properties"]["Policies"]
    }

    logs_actions = policies["cloudwatch-logs"][0]["Action"]
    assert set(logs_actions) == {"logs:CreateLogStream", "logs:PutLogEvents"}

    statement = policies["read-own-parameters"][0]
    assert statement["Action"] == ["ssm:GetParameters"]

    arns = statement["Resource"]
    assert isinstance(arns, list)
    assert len(arns) == 5

    for arn in arns:
        assert arn["!Sub"].startswith(
            "arn:aws:ssm:${AWS::Region}:${AWS::AccountId}:parameter"
        )

    suffixes = sorted(arn["!Sub"].rsplit(":parameter", 1)[1] for arn in arns)
    assert suffixes == sorted(
        [
            "/tonal-tech/${Environment}/stripe/secret-key",
            "/tonal-tech/${Environment}/stripe/webhook-secret",
            "/tonal-tech/${Environment}/stripe/price-id",
            "/tonal-tech/${Environment}/jwt/secret-key",
            "/tonal-tech/${Environment}/database/url",
        ]
    )


def test_lambda_runtime_and_limits(resources):
    function = resources["BackendFunction"]["Properties"]

    assert function["Runtime"] == "python3.12"
    assert function["Architectures"] == ["arm64"]
    assert function["Handler"] == "backend.lambda_handler.handler"
    assert function["Timeout"] == {"!Ref": "Timeout"}


def test_timeout_parameter_caps_at_29s():
    template = yaml.load(TEMPLATE.read_text(encoding="utf-8"), Loader=CfnLoader)
    timeout = template["Parameters"]["Timeout"]

    assert timeout["Default"] <= 29
    assert timeout["MaxValue"] == 29


def test_log_group_has_retention(resources):
    log_group = resources["BackendLogGroup"]["Properties"]

    assert log_group["RetentionInDays"] == 30
