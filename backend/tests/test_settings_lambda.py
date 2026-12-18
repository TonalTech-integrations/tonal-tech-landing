from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from backend.config import Settings
from backend.services import storage

TEMPLATE = Path(__file__).resolve().parents[2] / "infra" / "cloudformation" / "backend.yaml"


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
        value = variables[key]
        assert isinstance(value, dict), f"{key} debe ser una referencia dinamica"
        reference = value["!Sub"]
        assert reference.startswith("{{resolve:ssm-secure:/tonal-tech/"), key

    assert variables["PAYMENTS_MOCK"] == "false"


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

    ssm_actions = policies["read-own-parameters"][0]["Action"]
    assert set(ssm_actions) == {"ssm:GetParameter", "ssm:GetParameters"}
    assert "/tonal-tech/" in policies["read-own-parameters"][0]["Resource"]["!Sub"]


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
