"""Pytest wiring for a real PostgreSQL 16 and Redis instance.

Required environment variables:
    TEST_DATABASE_URL  disposable PostgreSQL 16 database
    TEST_REDIS_URL     disposable Redis database (tests FLUSHDB it)

The suite applies the Alembic migration once, truncates the business tables
before every test and flushes the dedicated Redis database.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATASET = json.loads((ROOT / "data" / "knowledge_qa_30.json").read_text(encoding="utf-8"))

if not os.environ.get("TEST_DATABASE_URL"):
    raise pytest.UsageError("TEST_DATABASE_URL must point to a disposable PostgreSQL 16 database")
if not (os.environ.get("TEST_REDIS_URL") or os.environ.get("REDIS_URL")):
    raise pytest.UsageError("TEST_REDIS_URL must point to a disposable Redis database")

os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS_URL") or os.environ["REDIS_URL"]

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
import redis  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed_knowledge  # noqa: E402

BUSINESS_TABLES = "butler_events, butler_messages, butler_sessions, butler_knowledge"


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> None:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    command.upgrade(config, "head")


@pytest.fixture(autouse=True)
def clean_state(migrated_database: None) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(f"TRUNCATE TABLE {BUSINESS_TABLES} RESTART IDENTITY CASCADE")
        )
    redis_client = redis.Redis.from_url(get_settings().redis_url, decode_responses=True)
    redis_client.flushdb()
    redis_client.close()

    from app.services.butler_service import get_stub_service

    get_stub_service().calls.clear()
    yield


@pytest.fixture
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


def make_headers(member_id: uuid.UUID | None = None) -> dict[str, str]:
    return {
        "X-Member-Id": str(member_id or uuid.uuid4()),
        "X-Org-Id": DATASET["org_id"],
        "X-Site-Id": DATASET["site_id"],
    }


@pytest.fixture
def identity() -> dict[str, str]:
    return make_headers()


@pytest.fixture
def kb() -> list[dict]:
    with SessionLocal() as db:
        count = seed_knowledge(
            db,
            org_id=uuid.UUID(DATASET["org_id"]),
            site_id=uuid.UUID(DATASET["site_id"]),
        )
    assert count == 30
    return DATASET["items"]
