import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy.pool import StaticPool

from backend.config import Settings
from backend.services.persistence import (
    LAMBDA_POOL_SETTINGS,
    POSTGRES_CONNECT_TIMEOUT,
    build_engine,
    postgres_connect_args,
)

ROOT = Path(__file__).resolve().parents[2]
POSTGRES_URL = "postgresql://user:pass@localhost:5432/tonal_backend"
LAMBDA_CONCURRENCY_LIMIT = 10
POSTGRES_MAX_CONNECTIONS = 100
MIGRATION_CONNECTIONS = 2
ADMIN_CONNECTIONS = 3


def test_engine_uses_pool_pre_ping_and_small_pool():
    engine = build_engine(POSTGRES_URL, "prod")

    assert engine.pool._pre_ping is True
    assert engine.pool.size() == 1
    assert engine.pool._max_overflow == 0

    engine.dispose()


def test_engine_recycles_connections():
    engine = build_engine(POSTGRES_URL, "prod")

    assert engine.pool._recycle == 300

    engine.dispose()


def test_lambda_pool_settings_are_explicit():
    assert LAMBDA_POOL_SETTINGS == {
        "pool_pre_ping": True,
        "pool_size": 1,
        "max_overflow": 0,
        "pool_recycle": 300,
    }


def test_sqlite_memory_engine_keeps_static_pool():
    engine = build_engine("sqlite:///:memory:", "prod")

    assert isinstance(engine.pool, StaticPool)
    assert engine.dialect.name == "sqlite"

    engine.dispose()


def test_sqlite_file_engine_allows_concurrent_connections(tmp_path):
    engine = build_engine(f"sqlite:///{tmp_path}/test.db", "prod")

    assert not isinstance(engine.pool, StaticPool)
    assert engine.pool.size() >= 1

    engine.dispose()


def test_connect_timeout_is_five_seconds():
    engine = build_engine(POSTGRES_URL, "prod")

    creator_args = [
        cell.cell_contents
        for cell in engine.pool._creator.__closure__
        if isinstance(cell.cell_contents, dict)
    ]

    assert creator_args
    assert creator_args[0]["connect_timeout"] == 5
    assert postgres_connect_args() == {"connect_timeout": 5}
    assert POSTGRES_CONNECT_TIMEOUT == 5

    engine.dispose()


def test_connection_budget_fits_postgres_max_connections():
    per_container = LAMBDA_POOL_SETTINGS["pool_size"] + LAMBDA_POOL_SETTINGS["max_overflow"]
    lambda_budget = LAMBDA_CONCURRENCY_LIMIT * per_container
    reserved = MIGRATION_CONNECTIONS + ADMIN_CONNECTIONS

    assert per_container == 1
    assert lambda_budget + reserved <= POSTGRES_MAX_CONNECTIONS


def test_runbook_documents_pooler_and_migration_executor():
    runbook = (ROOT / "infra" / "README.md").read_text(encoding="utf-8")
    section = runbook.split("## 8. Base de datos y pooler", 1)[1].split("\n## 9.", 1)[0]

    assert "RDS Proxy" in section
    assert "pool_size=1" in section
    assert "python -m backend.scripts.init_db" in section
    assert "Presupuesto de conexiones" in section
    assert "ejecutor de migraciones" in section.lower()


def test_dev_engine_does_not_limit_pool():
    engine = build_engine(POSTGRES_URL, "dev")

    assert engine.pool._pre_ping is False

    engine.dispose()


def test_init_db_is_idempotent(db):
    from backend.services.persistence import Course, SessionLocal, init_db, select

    init_db()
    init_db()

    with SessionLocal() as session:
        courses = session.execute(select(Course)).scalars().all()

    assert len(courses) == 3


def test_init_db_not_called_on_startup(monkeypatch):
    from backend.services import persistence

    calls = {"count": 0}

    def fake_init_db() -> None:
        calls["count"] += 1

    monkeypatch.setattr(persistence, "init_db", fake_init_db)

    from fastapi.testclient import TestClient

    from backend.main import app

    with TestClient(app) as client:
        assert client.get("/").status_code == 200

    assert calls["count"] == 0


def test_init_db_script_runs_standalone(tmp_path):
    database = tmp_path / "standalone.db"
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{database}",
        "PAYMENTS_MOCK": "true",
        "JWT_SECRET_KEY": "test-secret-key-32-chars-minimum-1234",
        "STRIPE_SECRET_KEY": "sk_test_dummy",
        "STRIPE_WEBHOOK_SECRET": "whsec_dummy",
        "STRIPE_PRICE_ID": "price_global_test",
        "AWS_S3_BUCKET": "dummy-bucket",
        "PYTHONPATH": str(ROOT),
    }

    result = subprocess.run(
        [sys.executable, "-m", "backend.scripts.init_db"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout
    assert database.exists()

    import sqlite3

    with sqlite3.connect(database) as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        courses = connection.execute("SELECT COUNT(*) FROM courses").fetchone()[0]

    assert {"users", "courses", "purchases"} <= tables
    assert courses == 3


def test_prod_rejects_sqlite_url(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("PAYMENTS_MOCK", "false")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./local.db")

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)

    assert "SQLite" in str(error.value)


def test_staging_accepts_postgres_url(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("DATABASE_URL", POSTGRES_URL)

    settings = Settings(_env_file=None)

    assert settings.environment == "staging"
