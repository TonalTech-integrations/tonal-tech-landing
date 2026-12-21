import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "infra" / "cloudformation" / "frontend.yaml"
REWRITE = ROOT / "infra" / "cloudfront" / "rewrite-index.js"
OUT_DIR = ROOT / "out"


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


@pytest.fixture(scope="module")
def distribution(resources):
    return resources["Distribution"]["Properties"]["DistributionConfig"]


def test_site_bucket_blocks_every_public_access(resources):
    block = resources["SiteBucket"]["Properties"]["PublicAccessBlockConfiguration"]

    assert block == {
        "BlockPublicAcls": True,
        "BlockPublicPolicy": True,
        "IgnorePublicAcls": True,
        "RestrictPublicBuckets": True,
    }


def test_bucket_policy_only_allows_cloudfront(resources):
    statements = resources["BucketPolicy"]["Properties"]["PolicyDocument"]["Statement"]

    assert len(statements) == 1
    statement = statements[0]
    assert statement["Principal"] == {"Service": "cloudfront.amazonaws.com"}
    assert statement["Action"] == "s3:GetObject"
    assert statement["Condition"] == {
        "StringEquals": {"AWS:SourceArn": {"!Sub": "arn:aws:cloudfront::${AWS::AccountId}:distribution/${Distribution}"}}
    }


def test_distribution_redirects_viewers_to_https(distribution):
    assert distribution["DefaultCacheBehavior"]["ViewerProtocolPolicy"] == "redirect-to-https"


def test_missing_route_returns_404_page(distribution):
    responses = {item["ErrorCode"]: item for item in distribution["CustomErrorResponses"]}

    assert set(responses) == {403, 404}
    for response in responses.values():
        assert response["ResponseCode"] == 404
        assert response["ResponsePagePath"] == "/404.html"
        assert response["ErrorCachingMinTTL"] == 0


def test_rewrite_function_matches_the_versioned_file(resources):
    inline = resources["RewriteFunction"]["Properties"]["FunctionCode"]

    assert inline.strip() == REWRITE.read_text(encoding="utf-8").strip()


def test_rewrite_function_is_attached_to_viewer_request(distribution):
    associations = distribution["DefaultCacheBehavior"]["FunctionAssociations"]

    assert associations == [
        {
            "EventType": "viewer-request",
            "FunctionARN": {"!GetAtt": "RewriteFunction.FunctionARN"},
        }
    ]


@pytest.mark.parametrize(
    "uri,expected",
    [
        ("/", "/index.html"),
        ("/academy/", "/academy/index.html"),
        ("/success/", "/success/index.html"),
        ("/academy", "/academy/index.html"),
        ("/no-existe/", "/no-existe/index.html"),
        ("/404.html", "/404.html"),
        ("/_next/static/chunk.js", "/_next/static/chunk.js"),
        ("/logo.jpg", "/logo.jpg"),
    ],
)
def test_rewrite_function_output(uri, expected):
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node no disponible")

    script = (
        REWRITE.read_text(encoding="utf-8")
        + "\nvar event = {request: {uri: process.argv[1]}};"
        + "\nprocess.stdout.write(JSON.stringify(handler(event).uri));"
    )
    result = subprocess.run(
        [node, "-e", script, uri],
        capture_output=True,
        text=True,
        check=True,
    )

    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("route", ["index.html", "academy/index.html", "success/index.html", "404.html"])
def test_export_contains_the_pages_the_criteria_request(route):
    if not OUT_DIR.exists():
        pytest.skip("out/ no generado; ejecutar pnpm run build")

    assert (OUT_DIR / route).is_file(), f"falta {route} en out/"


def test_default_root_object_is_index_html(distribution):
    assert distribution["DefaultRootObject"] == "index.html"


def test_origin_uses_oac_with_sigv4(resources, distribution):
    control = resources["OriginAccessControl"]["Properties"]["OriginAccessControlConfig"]

    assert control["OriginAccessControlOriginType"] == "s3"
    assert control["SigningBehavior"] == "always"
    assert control["SigningProtocol"] == "sigv4"

    origin = distribution["Origins"][0]
    assert origin["OriginAccessControlId"] == {"!GetAtt": "OriginAccessControl.Id"}
    assert origin["S3OriginConfig"] == {"OriginAccessIdentity": ""}


def test_bucket_name_is_scoped_by_environment(resources):
    assert resources["SiteBucket"]["Properties"]["BucketName"] == {
        "!Sub": "tonal-tech-landing-${Environment}"
    }


def test_site_url_uses_https_in_both_branches(template):
    value = template["Outputs"]["SiteUrl"]["Value"]

    assert value["!If"][1] == {"!Sub": "https://${DomainName}"}
    assert value["!If"][2] == {"!Sub": "https://${Distribution.DomainName}"}


def test_cache_policy_is_caching_optimized(distribution):
    assert re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        distribution["DefaultCacheBehavior"]["CachePolicyId"],
    )
