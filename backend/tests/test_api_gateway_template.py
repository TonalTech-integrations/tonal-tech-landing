import json
from pathlib import Path

import pytest
import yaml

from backend.lambda_handler import handler

TEMPLATE = Path(__file__).resolve().parents[2] / "infra" / "cloudformation" / "api.yaml"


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
def template():
    return yaml.load(TEMPLATE.read_text(encoding="utf-8"), Loader=CfnLoader)


@pytest.fixture(scope="module")
def resources(template):
    return template["Resources"]


def build_event(method: str, path: str, headers: dict | None = None, body: str | None = None) -> dict:
    return {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": path,
        "rawQueryString": "",
        "headers": {"content-type": "application/json", **(headers or {})},
        "requestContext": {
            "http": {
                "method": method,
                "path": path,
                "protocol": "HTTP/1.1",
                "sourceIp": "127.0.0.1",
                "userAgent": "pytest",
            },
            "stage": "$default",
            "requestId": "test-request-id",
        },
        "body": body,
        "isBase64Encoded": False,
    }


def test_template_is_valid_yaml(resources):
    assert resources


def test_default_route_catches_root_path(resources):
    route = resources["DefaultRoute"]["Properties"]

    assert route["RouteKey"] == "$default"
    assert route["Target"] == {"!Sub": "integrations/${LambdaIntegration}"}


def test_default_route_covers_all_paths(resources):
    routes = [name for name in resources if name.endswith("Route")]

    assert routes == ["DefaultRoute"]


def test_payload_format_is_2_0(resources):
    integration = resources["LambdaIntegration"]["Properties"]

    assert integration["PayloadFormatVersion"] == "2.0"
    assert integration["IntegrationType"] == "AWS_PROXY"


def test_integration_timeout_is_29s_or_less(resources):
    integration = resources["LambdaIntegration"]["Properties"]

    assert integration["TimeoutInMillis"] <= 29000


def test_stage_auto_deploys(resources):
    stage = resources["DefaultStage"]["Properties"]

    assert stage["StageName"] == "$default"
    assert stage["AutoDeploy"] is True


def test_gateway_cors_not_duplicated(resources):
    api = resources["HttpApi"]["Properties"]

    assert "CorsConfiguration" not in api


def test_lambda_permission_scoped_to_api(resources):
    permission = resources["LambdaInvokePermission"]["Properties"]

    assert permission["Principal"] == "apigateway.amazonaws.com"
    assert permission["Action"] == "lambda:InvokeFunction"
    assert "execute-api" in permission["SourceArn"]["!Sub"]


def test_access_logs_include_integration_error(resources):
    stage = resources["DefaultStage"]["Properties"]
    log_format = stage["AccessLogSettings"]["Format"]

    assert "integrationErrorMessage" in log_format
    assert "requestId" in log_format


def test_access_log_group_has_retention(resources):
    log_group = resources["AccessLogGroup"]["Properties"]

    assert log_group["RetentionInDays"] == 14


def test_throttling_limits_are_explicit(resources):
    settings = resources["DefaultStage"]["Properties"]["DefaultRouteSettings"]

    assert settings["ThrottlingBurstLimit"] == 10000
    assert settings["ThrottlingRateLimit"] == 5000


def test_preflight_options_returns_cors_headers(db):
    response = handler(
        build_event(
            "OPTIONS",
            "/courses",
            headers={
                "origin": "http://localhost:3000",
                "access-control-request-method": "GET",
            },
        ),
        None,
    )

    assert response["statusCode"] == 200
    headers = {key.lower(): value for key, value in response["headers"].items()}
    assert headers["access-control-allow-origin"] == "http://localhost:3000"


def test_unknown_method_returns_405_from_backend(db):
    response = handler(build_event("DELETE", "/courses"), None)

    assert response["statusCode"] == 405


def test_nested_path_reaches_backend(db):
    response = handler(build_event("GET", "/admin/leads/12"), None)

    assert response["statusCode"] == 401
    assert "detail" in json.loads(response["body"])
