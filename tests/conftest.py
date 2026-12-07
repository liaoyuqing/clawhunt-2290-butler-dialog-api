"""Pytest wiring.

PostgreSQL 16 and Redis are only needed for the integration suite. When
TEST_DATABASE_URL or TEST_REDIS_URL is missing, db-marked tests are skipped so
that the pure offline suite can run anywhere with plain pytest.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATASET = json.loads((ROOT / "data" / "knowledge_qa_30.json").read_text(encoding="utf-8"))

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL") or os.environ.get("REDIS_URL")
HAS_SERVICES = bool(TEST_DATABASE_URL and TEST_REDIS_URL)

if TEST_DATABASE_URL:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
if TEST_REDIS_URL:
    os.environ["REDIS_URL"] = TEST_REDIS_URL

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
import redis  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed_knowledge, seed_membership  # noqa: E402

BUSINESS_TABLES = (
    "butler_events, butler_messages, butler_sessions, butler_knowledge, butler_memberships"
)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Mark everything outside tests/offline as requiring real services."""

    for item in items:
        if "offline" not in item.path.parts:
            item.add_marker(pytest.mark.db)


@pytest.fixture(scope="session")
def migrated_database() -> None:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    command.upgrade(config, "head")


@pytest.fixture(autouse=True)
def clean_state(request: pytest.FixtureRequest) -> None:
    if request.node.get_closest_marker("db") is None:
        yield
        return

    if not HAS_SERVICES:
        pytest.skip(
            "PostgreSQL/Redis test services are not configured; "
            "set TEST_DATABASE_URL and TEST_REDIS_URL"
        )

    request.getfixturevalue("migrated_database")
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


def make_headers(
    member_id: uuid.UUID | None = None, *, with_membership: bool = True
) -> dict[str, str]:
    member = member_id or uuid.uuid4()
    headers = {
        "X-Member-Id": str(member),
        "X-Org-Id": DATASET["org_id"],
        "X-Site-Id": DATASET["site_id"],
    }
    if with_membership:
        with SessionLocal() as db:
            seed_membership(
                db,
                org_id=uuid.UUID(DATASET["org_id"]),
                site_id=uuid.UUID(DATASET["site_id"]),
                member_id=member,
            )
    return headers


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
