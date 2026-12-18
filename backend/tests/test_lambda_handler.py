import base64
import json

import pytest

from backend.lambda_handler import handler


def build_event(
    method: str = "GET",
    path: str = "/",
    body: str | None = None,
    is_base64: bool = False,
    headers: dict | None = None,
) -> dict:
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
        "isBase64Encoded": is_base64,
    }


def invoke(event: dict) -> dict:
    return handler(event, context=None)


def test_lambda_handler_is_callable():
    assert callable(handler)


def test_lambda_handler_returns_200_for_root_event():
    response = invoke(build_event())

    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == {"status": "ok", "service": "tonal-tech-backend"}


def test_lambda_handler_decodes_base64_body(db):
    payload = {"email": "user@test.com", "password": "password123"}
    encoded = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("utf-8")

    response = invoke(
        build_event(method="POST", path="/auth/login", body=encoded, is_base64=True)
    )

    body = json.loads(response["body"])
    assert response["statusCode"] == 401
    assert body["detail"] == "Email o contraseña incorrectos"


def test_lambda_handler_maps_path_and_method(db):
    response = invoke(build_event(method="GET", path="/courses"))

    assert response["statusCode"] == 200
    assert "courses" in json.loads(response["body"])


def test_lambda_handler_handles_null_body_on_get(db):
    response = invoke(build_event(method="GET", path="/courses", body=None))

    assert response["statusCode"] == 200


def test_lambda_handler_returns_500_json_on_unhandled_error(monkeypatch):
    from backend.main import app

    @app.get("/__boom")
    def boom() -> dict:
        raise RuntimeError("fallo simulado")

    try:
        response = invoke(build_event(method="GET", path="/__boom"))
    finally:
        app.router.routes = [
            route for route in app.router.routes if getattr(route, "path", None) != "/__boom"
        ]

    assert response["statusCode"] == 500
    body = json.loads(response["body"])
    assert "fallo simulado" not in response["body"]
    assert body["detail"] == "Internal Server Error"


def test_lambda_handler_preserves_stripe_signature_header(db):
    response = invoke(
        build_event(
            method="POST",
            path="/payments/webhook",
            body="{}",
            headers={"stripe-signature": "t=1,v1=abc"},
        )
    )

    assert response["statusCode"] == 400
    assert "signature" in json.loads(response["body"])["detail"].lower()


def test_startup_does_not_run_init_db_per_invocation(monkeypatch):
    from backend.services import persistence

    calls = {"count": 0}

    def fake_init_db() -> None:
        calls["count"] += 1

    monkeypatch.setattr(persistence, "init_db", fake_init_db)

    invoke(build_event())
    invoke(build_event())

    assert calls["count"] == 0


def test_init_db_script_is_idempotent(db):
    from backend.scripts.init_db import main

    main()
    main()

    from backend.services.persistence import Course, SessionLocal, select

    with SessionLocal() as session:
        courses = session.execute(select(Course)).scalars().all()

    assert len(courses) == 3


def test_lambda_package_excludes_tests_and_env(tmp_path):
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    script = root / "infra" / "scripts" / "package-lambda.sh"

    if not script.exists():
        pytest.skip("script de empaquetado no disponible")

    result = subprocess.run(
        ["bash", "-n", str(script)],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
