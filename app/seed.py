"""Seed the local knowledge projection with the 30 fictional Q&A entries.

Usage:
    python -m app.seed [--dataset PATH] [--org-id UUID] [--site-id UUID]

All entries are fictional test data. The knowledge-base work order remains the
owner of the source of truth; this script exists for local runs and tests.
"""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import ButlerKnowledge, ButlerMembership

DEFAULT_DATASET = Path(__file__).resolve().parents[1] / "data" / "knowledge_qa_30.json"


def knowledge_uuid(org_id: uuid.UUID, site_id: uuid.UUID | None, question: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"butler-kb/{org_id}/{site_id}/{question}")


def load_dataset(path: Path | None = None) -> dict[str, Any]:
    dataset_path = path or DEFAULT_DATASET
    return json.loads(dataset_path.read_text(encoding="utf-8"))


def membership_uuid(org_id: uuid.UUID, site_id: uuid.UUID, member_id: uuid.UUID) -> uuid.UUID:
    return uuid.uuid5(
        uuid.NAMESPACE_URL, f"butler-membership/{org_id}/{site_id}/{member_id}"
    )


def seed_membership(
    db: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    member_id: uuid.UUID,
    status: str = "active",
) -> uuid.UUID:
    """Upsert the local membership projection for one member.

    The member-auth/space-membership work order is the source of truth; this is
    a deterministic local row for demos, tests and seed data.
    """

    row_id = membership_uuid(org_id, site_id, member_id)
    row = db.get(ButlerMembership, row_id)
    if row is None:
        row = ButlerMembership(
            id=row_id,
            org_id=org_id,
            site_id=site_id,
            member_id=member_id,
        )
        db.add(row)
    row.status = status
    row.deleted_at = None
    db.commit()
    return row_id


def seed_knowledge(
    db: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID | None,
    dataset_path: Path | None = None,
) -> int:
    dataset = load_dataset(dataset_path)
    items = dataset["items"]
    for item in items:
        entry_id = knowledge_uuid(org_id, site_id, item["question"])
        row = db.get(ButlerKnowledge, entry_id)
        if row is None:
            row = ButlerKnowledge(id=entry_id, org_id=org_id, site_id=site_id)
            db.add(row)
        row.category = item.get("category", "faq")
        row.title = item["title"]
        row.question = item["question"]
        row.answer = item["answer"]
        row.keywords = list(item.get("keywords", []))
        row.status = "published"
    db.commit()
    return len(items)


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed fictional butler knowledge entries")
    parser.add_argument("--dataset", type=Path, default=None)
    parser.add_argument("--org-id", type=uuid.UUID, default=None)
    parser.add_argument("--site-id", type=uuid.UUID, default=None)
    parser.add_argument(
        "--member-id",
        type=uuid.UUID,
        default=None,
        help="also seed an active membership row for this member",
    )
    args = parser.parse_args()

    dataset = load_dataset(args.dataset)
    org_id = args.org_id or uuid.UUID(dataset["org_id"])
    site_id = args.site_id or uuid.UUID(dataset["site_id"])

    with SessionLocal() as db:
        count = seed_knowledge(db, org_id=org_id, site_id=site_id, dataset_path=args.dataset)
        if args.member_id is not None:
            seed_membership(
                db,
                org_id=org_id,
                site_id=site_id,
                member_id=args.member_id,
            )
            print(f"seeded active membership for member={args.member_id}")
    print(f"seeded {count} published knowledge entries for org={org_id} site={site_id}")


if __name__ == "__main__":
    main()
