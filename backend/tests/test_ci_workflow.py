import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "deploy-aws.yml"
OIDC_TEMPLATE = ROOT / "infra" / "cloudformation" / "oidc.yaml"
MAIN_GUARD = "github.ref == 'refs/heads/main'"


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
def workflow():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def oidc_template():
    return yaml.load(OIDC_TEMPLATE.read_text(encoding="utf-8"), Loader=CfnLoader)


@pytest.fixture(scope="module")
def jobs(workflow):
    return workflow["jobs"]


def steps_of(job: dict) -> list:
    return job.get("steps", [])


def step_names(job: dict) -> list:
    return [step.get("name", "") for step in steps_of(job)]


def run_commands(job: dict) -> str:
    return "\n".join(step.get("run", "") for step in steps_of(job))


def test_workflow_uses_oidc_not_static_keys(workflow, jobs):
    assert workflow["permissions"]["id-token"] == "write"

    for name in ("deploy-frontend", "deploy-lambda", "smoke"):
        configure = [
            step
            for step in steps_of(jobs[name])
            if step.get("uses", "").startswith("aws-actions/configure-aws-credentials")
        ]
        assert configure, f"{name} no configura credenciales"
        options = configure[0]["with"]
        assert "role-to-assume" in options
        assert "aws-access-key-id" not in options
        assert "aws-secret-access-key" not in options


def test_workflow_has_no_static_aws_keys():
    content = WORKFLOW.read_text(encoding="utf-8")

    assert "AWS_ACCESS_KEY_ID" not in content
    assert "AWS_SECRET_ACCESS_KEY" not in content
    assert "aws-access-key-id" not in content
    assert "aws-secret-access-key" not in content


def test_deploy_requires_tests_to_pass(jobs):
    assert jobs["build-frontend"]["needs"] == ["frontend-checks"]
    assert jobs["package-lambda"]["needs"] == ["backend-tests"]
    assert jobs["deploy-frontend"]["needs"] == ["build-frontend"]
    assert set(jobs["deploy-lambda"]["needs"]) == {"package-lambda", "deploy-frontend"}
    assert jobs["smoke"]["needs"] == ["deploy-lambda"]


def test_prod_deploy_requires_manual_approval(workflow, jobs):
    triggers = workflow[True] if True in workflow else workflow["on"]

    assert "workflow_dispatch" in triggers
    options = triggers["workflow_dispatch"]["inputs"]["environment"]
    assert options["type"] == "choice"
    assert options["options"] == ["staging", "prod"]

    for name in ("deploy-frontend", "deploy-lambda", "smoke"):
        assert "environment" in jobs[name], f"{name} no usa un GitHub Environment"


def test_frontend_deploy_invalidates_cloudfront(jobs):
    commands = run_commands(jobs["deploy-frontend"])

    assert "create-invalidation" in commands
    assert '--paths "/*"' in commands
    assert commands.index("s3 sync") < commands.index("create-invalidation")


def test_frontend_sync_deletes_stale_objects(jobs):
    commands = run_commands(jobs["deploy-frontend"])

    assert commands.count("--delete") == 2
    assert "_next/static" in commands


def test_frontend_build_uses_root_base_path(jobs):
    build = [
        step
        for step in steps_of(jobs["build-frontend"])
        if step.get("name") == "Build static site"
    ][0]

    assert build["env"]["NEXT_PUBLIC_BASE_PATH"] == ""
    assert "NEXT_PUBLIC_API_BASE_URL" in build["env"]


def test_lambda_deploy_updates_alias(jobs):
    commands = run_commands(jobs["deploy-lambda"])

    assert "publish-version" in commands
    assert "update-alias" in commands
    assert "--name live" in commands


def test_migrations_run_before_alias_update(jobs):
    commands = run_commands(jobs["deploy-lambda"])

    assert "backend.scripts.init_db" in commands
    assert commands.index("backend.scripts.init_db") < commands.index("update-alias")


def test_migrations_run_after_code_update(jobs):
    commands = run_commands(jobs["deploy-lambda"])

    assert commands.index("update-function-code") < commands.index("backend.scripts.init_db")


def test_smoke_test_hits_health_endpoint(jobs):
    commands = run_commands(jobs["smoke"])

    assert "curl" in commands
    assert "--max-time 60" in commands
    assert 'test "${STATUS}" = "200"' in commands


def test_smoke_test_covers_cors_preflight(jobs):
    commands = run_commands(jobs["smoke"])

    assert "OPTIONS" in commands
    assert "access-control-allow-origin" in commands


def test_failed_smoke_triggers_alias_rollback(jobs):
    rollback = [
        step
        for step in steps_of(jobs["smoke"])
        if step.get("name") == "Rollback alias on failure"
    ]

    assert rollback, "falta el paso de rollback"
    assert rollback[0]["if"] == "failure()"
    assert "update-alias" in rollback[0]["run"]
    assert "previous_version" in rollback[0]["run"]


def test_previous_version_is_captured_before_deploy(jobs):
    commands = run_commands(jobs["deploy-lambda"])

    assert "get-alias" in commands
    assert commands.index("get-alias") < commands.index("update-function-code")
    assert jobs["deploy-lambda"]["outputs"]["previous_version"]


def test_frontend_release_is_archived_for_rollback(jobs):
    commands = run_commands(jobs["deploy-frontend"])

    assert "releases/" in commands
    assert "github.sha" in commands


def test_no_aws_keys_in_repository():
    pattern = re.compile(r"AKIA[0-9A-Z]{16}")
    secret_assignment = re.compile(r"aws_secret_access_key\s*=\s*['\"][^'\"]+['\"]")

    offenders = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in {".git", "node_modules", ".next", "out", "build", ".venv"} for part in path.parts):
            continue
        if path.suffix not in {".py", ".yml", ".yaml", ".json", ".md", ".sh", ".ts", ".tsx", ".mjs"}:
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if pattern.search(content) or secret_assignment.search(content):
            offenders.append(str(path.relative_to(ROOT)))

    assert offenders == []


def test_every_job_declares_runner(jobs):
    for name, job in jobs.items():
        assert "runs-on" in job, f"{name} no declara runs-on"


def test_every_step_has_uses_or_run(jobs):
    for name, job in jobs.items():
        for index, step in enumerate(steps_of(job)):
            assert "uses" in step or "run" in step, f"{name}[{index}] no tiene uses ni run"


def test_job_dependencies_exist(jobs):
    for name, job in jobs.items():
        for dependency in job.get("needs", []):
            assert dependency in jobs, f"{name} depende de {dependency}, que no existe"


def test_expressions_are_balanced():
    content = WORKFLOW.read_text(encoding="utf-8")

    assert content.count("${{") == content.count("}}")


def test_workflow_triggers_on_main_and_dispatch(workflow):
    triggers = workflow[True] if True in workflow else workflow["on"]

    assert triggers["push"]["branches"] == ["main"]
    assert "workflow_dispatch" in triggers


def test_concurrency_prevents_parallel_deploys(workflow):
    assert "concurrency" in workflow
    assert "group" in workflow["concurrency"]


def test_oidc_template_has_no_branch_parameter(oidc_template):
    assert "GitHubBranch" not in oidc_template["Parameters"]
    assert "GitHubBranch" not in OIDC_TEMPLATE.read_text(encoding="utf-8")


def test_oidc_template_uses_string_equals_for_aud_and_sub(oidc_template):
    statement = oidc_template["Resources"]["DeployRole"]["Properties"][
        "AssumeRolePolicyDocument"
    ]["Statement"][0]
    condition = statement["Condition"]

    assert "StringLike" not in condition
    assert set(condition["StringEquals"]) == {
        "token.actions.githubusercontent.com:aud",
        "token.actions.githubusercontent.com:sub",
    }


def test_oidc_template_scopes_sub_to_environment(oidc_template):
    statement = oidc_template["Resources"]["DeployRole"]["Properties"][
        "AssumeRolePolicyDocument"
    ]["Statement"][0]
    sub = statement["Condition"]["StringEquals"][
        "token.actions.githubusercontent.com:sub"
    ]

    assert sub == {
        "!Sub": "repo:${GitHubOwner}/${GitHubRepo}:environment:${Environment}"
    }
    assert "*" not in sub["!Sub"]
    assert "ref:refs/heads" not in sub["!Sub"]


def test_build_frontend_guards_main_branch(jobs):
    guard = jobs["build-frontend"]["if"]

    assert MAIN_GUARD in guard
    assert "workflow_dispatch" not in guard


def test_deploy_frontend_guards_main_branch(jobs):
    guard = jobs["deploy-frontend"]["if"]

    assert MAIN_GUARD in guard
    assert "workflow_dispatch" not in guard


def test_deploy_chain_has_no_branch_bypass(jobs):
    def guarded(name: str) -> bool:
        job = jobs[name]
        if MAIN_GUARD in job.get("if", ""):
            return True
        needs = job.get("needs", [])
        return any(guarded(dependency) for dependency in needs)

    for name in ("build-frontend", "deploy-frontend", "deploy-lambda", "smoke"):
        assert guarded(name), f"{name} puede ejecutarse fuera de main"


def test_build_frontend_uses_environment_variables(jobs):
    assert jobs["build-frontend"]["environment"] == jobs["deploy-frontend"]["environment"]
    assert jobs["build-frontend"]["environment"] == (
        "${{ github.event.inputs.environment || 'staging' }}"
    )


def test_build_frontend_fails_without_api_base_url(jobs):
    build = [
        step
        for step in steps_of(jobs["build-frontend"])
        if step.get("name") == "Build static site"
    ][0]
    commands = build["run"]

    assert 'if [ -z "${NEXT_PUBLIC_API_BASE_URL}" ]' in commands
    assert "exit 1" in commands
    assert "localhost" in commands
    assert "127.0.0.1" in commands
    assert commands.index("exit 1") < commands.index("pnpm run build")
