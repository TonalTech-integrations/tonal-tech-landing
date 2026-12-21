import json
import re
from itertools import product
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


@pytest.fixture(params=["api.yaml", "frontend.yaml"])
def domain_template(request):
    return yaml.load(TEMPLATE.with_name(request.param).read_text(encoding="utf-8"), Loader=CfnLoader)


def test_domain_rules_and_conditions(domain_template):
    parameters = domain_template["Parameters"]
    conditions = domain_template["Conditions"]
    has_zone = "HostedZoneId" in parameters
    keys = ["DomainName", "CertificateArn"] + (["HostedZoneId"] if has_zone else [])
    assert all(parameters[key]["Default"] == "" for key in keys)

    def evaluate(expr):
        if not isinstance(expr, dict):
            return expr
        op, value = next(iter(expr.items()))
        if op == "!Ref":
            return params[value]
        if op == "!Condition":
            return evaluate(conditions[value])
        args = [evaluate(item) for item in value]
        if op == "!Equals":
            return args[0] == args[1]
        if op == "!Not":
            return not args[0]
        if op == "!And":
            return all(args)
        assert op == "!Or"
        return any(args)

    for values in product(["", "present"], repeat=len(keys)):
        params = dict(zip(keys, values))
        domain, cert = map(bool, values[:2])
        zone = bool(params.get("HostedZoneId"))
        accepted = all(
            evaluate(assertion["Assert"])
            for rule in domain_template["Rules"].values()
            if evaluate(rule.get("RuleCondition", True))
            for assertion in rule["Assertions"]
        )
        assert accepted == (domain == cert and (not zone or domain)), params
        assert evaluate(conditions["HasCustomDomain"]) == (domain and cert), params
        if has_zone:
            assert evaluate(conditions["HasHostedZone"]) == (domain and cert and zone), params
            assert domain_template["Resources"]["ApiDnsRecord"]["Condition"] == "HasHostedZone"


def test_domain_parameter_patterns(domain_template):
    parameters = domain_template["Parameters"]
    domain = re.compile(parameters["DomainName"]["AllowedPattern"])
    cert = re.compile(parameters["CertificateArn"]["AllowedPattern"])
    arn = "arn:aws:acm:us-east-1:123456789012:certificate/12345678-abcd-4321-abcd-123456789012"
    assert domain.fullmatch("") and domain.fullmatch("api.example.com")
    assert not domain.fullmatch("api .example.com")
    assert cert.fullmatch("") and cert.fullmatch(arn)
    assert bool(cert.fullmatch(arn.replace("us-east-1", "mx-central-1"))) == ("HostedZoneId" in parameters)
    assert not cert.fullmatch(arn.replace("us-east-1", "us-east-9"))
    assert not cert.fullmatch(arn.replace(":123456789012:", ":1234:"))
    assert not cert.fullmatch(arn[:-1])
    assert not cert.fullmatch(arn.replace("abcd", "zzzz"))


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
