import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "infra" / "cloudformation" / "observability.yaml"
BACKEND_TEMPLATE = ROOT / "infra" / "cloudformation" / "backend.yaml"
ROLLBACK_LAMBDA = ROOT / "infra" / "scripts" / "rollback-lambda.sh"
ROLLBACK_FRONTEND = ROOT / "infra" / "scripts" / "rollback-frontend.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "deploy-aws.yml"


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


@pytest.fixture(scope="module")
def alarms(resources):
    return {
        name: resource["Properties"]
        for name, resource in resources.items()
        if resource["Type"] == "AWS::CloudWatch::Alarm"
    }


def test_log_group_has_retention():
    template = yaml.load(BACKEND_TEMPLATE.read_text(encoding="utf-8"), Loader=CfnLoader)
    log_group = template["Resources"]["BackendLogGroup"]["Properties"]

    assert log_group["RetentionInDays"] == 30


def test_alarm_exists_for_lambda_errors(alarms):
    alarm = alarms["LambdaErrorsAlarm"]

    assert alarm["MetricName"] == "Errors"
    assert alarm["Namespace"] == "AWS/Lambda"
    assert alarm["Dimensions"] == [{"Name": "FunctionName", "Value": {"!Ref": "LambdaFunctionName"}}]
    assert alarm["AlarmActions"] == [{"!Ref": "AlertTopic"}]


def test_alarm_exists_for_throttles(alarms):
    alarm = alarms["LambdaThrottlesAlarm"]

    assert alarm["MetricName"] == "Throttles"
    assert alarm["AlarmActions"] == [{"!Ref": "AlertTopic"}]


def test_duration_alarm_uses_p95(alarms):
    alarm = alarms["LambdaDurationAlarm"]

    assert alarm["MetricName"] == "Duration"
    assert alarm["ExtendedStatistic"] == "p95"
    assert alarm["ComparisonOperator"] == "GreaterThanThreshold"


def test_api_5xx_alarm_exists(alarms):
    alarm = alarms["Api5xxAlarm"]

    assert alarm["MetricName"] == "5XXError"
    assert alarm["Namespace"] == "AWS/ApiGateway"
    assert alarm["Dimensions"] == [{"Name": "ApiId", "Value": {"!Ref": "ApiId"}}]


def test_api_4xx_rate_uses_metric_math(alarms):
    alarm = alarms["Api4xxRateAlarm"]
    metrics = {metric["Id"]: metric for metric in alarm["Metrics"]}

    assert metrics["rate"]["Expression"] == "(errors / total) * 100"
    assert metrics["rate"]["ReturnData"] is True
    assert metrics["errors"]["ReturnData"] is False
    assert metrics["total"]["ReturnData"] is False


def test_alarm_notifies_once_per_transition(alarms):
    for name, alarm in alarms.items():
        assert alarm["EvaluationPeriods"] >= 1, name
        assert alarm["TreatMissingData"] == "notBreaching", name

    errors = alarms["LambdaErrorsAlarm"]
    assert errors["EvaluationPeriods"] == 1
    assert errors["OKActions"] == [{"!Ref": "AlertTopic"}]


def test_all_alarms_notify_to_sns(alarms):
    for name, alarm in alarms.items():
        assert alarm["AlarmActions"] == [{"!Ref": "AlertTopic"}], name


def test_alert_topic_exists(resources):
    topic = resources["AlertTopic"]["Properties"]

    assert topic["TopicName"] == {"!Sub": "tonal-tech-alerts-${Environment}"}


def test_alert_subscription_is_optional(resources):
    subscription = resources["AlertSubscription"]

    assert subscription["Condition"] == "HasAlertEmail"
    assert subscription["Properties"]["Protocol"] == "email"


def test_rollback_alias_points_to_previous_version():
    script = ROLLBACK_LAMBDA.read_text(encoding="utf-8")

    assert "update-alias" in script
    assert "--function-version" in script
    assert "list-versions-by-function" in script
    assert "curl" in script
    assert 'test "${STATUS}" != "200"' in script or '"${STATUS}" != "200"' in script


def test_rollback_does_not_delete_versions():
    script = ROLLBACK_LAMBDA.read_text(encoding="utf-8")

    assert "delete-function" not in script
    assert "delete-alias" not in script
    assert "delete-function-version" not in script


def test_rollback_frontend_restores_previous_index():
    script = ROLLBACK_FRONTEND.read_text(encoding="utf-8")

    assert "releases/${TARGET_SHA}" in script
    assert "s3 sync" in script
    assert "create-invalidation" in script
    assert "--delete" in script


def test_rollback_frontend_keeps_releases():
    script = ROLLBACK_FRONTEND.read_text(encoding="utf-8")

    assert '--exclude "releases/*"' in script


def test_rollback_is_registered():
    for script_path in (ROLLBACK_LAMBDA, ROLLBACK_FRONTEND):
        script = script_path.read_text(encoding="utf-8")

        assert "ROLLBACK_LOG" in script, script_path.name
        assert "date -u" in script, script_path.name
        assert "ACTOR" in script, script_path.name
        assert ">>" in script, script_path.name


def test_rollback_scripts_are_valid_bash():
    for script_path in (ROLLBACK_LAMBDA, ROLLBACK_FRONTEND):
        result = subprocess.run(
            ["bash", "-n", str(script_path)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"{script_path.name}: {result.stderr}"


def test_rollback_scripts_are_executable():
    for script_path in (ROLLBACK_LAMBDA, ROLLBACK_FRONTEND):
        assert script_path.stat().st_mode & 0o111, script_path.name


def test_smoke_test_hits_health_endpoint():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    commands = "\n".join(
        step.get("run", "") for step in workflow["jobs"]["smoke"]["steps"]
    )

    assert "--max-time 60" in commands
    assert 'test "${STATUS}" = "200"' in commands


def test_smoke_test_covers_cors_preflight():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    commands = "\n".join(
        step.get("run", "") for step in workflow["jobs"]["smoke"]["steps"]
    )

    assert "OPTIONS" in commands
    assert "access-control-allow-origin" in commands


def test_smoke_covers_catalog_and_login():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    commands = "\n".join(
        step.get("run", "") for step in workflow["jobs"]["smoke"]["steps"]
    )

    assert "/courses" in commands
    assert "/auth/login" in commands


def test_template_outputs_topic_arn(resources):
    template = yaml.load(TEMPLATE.read_text(encoding="utf-8"), Loader=CfnLoader)

    assert "AlertTopicArn" in template["Outputs"]
    assert template["Outputs"]["AlertTopicArn"]["Value"] == {"!Ref": "AlertTopic"}
