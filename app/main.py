"""FastAPI application entry point."""

from __future__ import annotations

from fastapi import FastAPI

from app.api.mini_butler import router as mini_butler_router
from app.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title="Member Space Butler API",
        version=settings.app_version,
        description=(
            "Member-facing butler conversation API: reviewed knowledge answers, "
            "AI drafts held for human review, and incremental message polling."
        ),
    )
    application.include_router(mini_butler_router)

    @application.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return application


app = create_app()
