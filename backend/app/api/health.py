from alembic.script import ScriptDirectory
from fastapi import APIRouter
from sqlalchemy import func, select, text

from app.commerce.errors import require
from app.db.models import Dish, Restaurant
from app.db.session import sessions
from app.settings import ROOT

router = APIRouter()
SCHEMA_HEAD = ScriptDirectory(str(ROOT / "backend/migrations")).get_current_head()


@router.get("/healthz")
def health():
    return {"status": "ok"}


@router.get("/readyz")
async def readiness():
    async with sessions() as db:
        revision = await db.scalar(text("SELECT version_num FROM alembic_version"))
        require(revision == SCHEMA_HEAD, "MIGRATION_REQUIRED", 503)
        for table, count in ((Restaurant, 120), (Dish, 3000)):
            require(
                await db.scalar(select(func.count()).select_from(table)) == count,
                "CATALOG_UNAVAILABLE",
                503,
            )
    return {"status": "ready"}
