import asyncio
import json
import logging

from sqlalchemy.dialects.postgresql import insert

from app.commerce.contracts import ALLERGENS, CENTRES, DishInfo, RestaurantInfo
from app.commerce.enrichment import enrich_dish_metadata, scan_prompt_injection
from app.settings import ROOT

from .models import Dish, Restaurant
from .session import engine, sessions

logger = logging.getLogger(__name__)


def read_catalog():
    directory = ROOT / "twiggy_genie_v1"
    restaurants = json.loads((directory / "restaurants.json").read_text())
    dishes = json.loads((directory / "dishes.json").read_text())
    ids = {r["id"] for r in restaurants}
    if (
        len(ids) != 120
        or len(restaurants) != 120
        or len(dishes) != 3000
        or len({d["id"] for d in dishes}) != 3000
    ):
        raise ValueError("Unexpected v1 catalog")
    store_cuisines = {}
    quarantined = 0
    for r in restaurants:
        desc = r.pop("description", None)
        if scan_prompt_injection(desc):
            quarantined += 1
        RestaurantInfo.model_validate(r, strict=True)
        if r["city"] not in CENTRES or type(r["is_open"]) is not bool:
            raise ValueError("Invalid restaurant")
        store_cuisines[r["id"]] = r["cuisine"]
    for d in dishes:
        if d["restaurant_id"] not in ids or set(d["allergens"]) - ALLERGENS or d["price"] <= 0:
            raise ValueError("Invalid dish")
        d["unit_paise"] = d.pop("price") * 100
        DishInfo.model_validate({**d, "eta_minutes": d["prep_minutes"]}, strict=True)
        enrich_dish_metadata(d, cuisine=store_cuisines[d["restaurant_id"]])
    if quarantined:
        logger.info(
            "Quarantined %d untrusted restaurant descriptions on ingestion", quarantined
        )
    return restaurants, dishes


async def seed():
    restaurants, dishes = read_catalog()
    async with sessions.begin() as db:
        for model, rows, key in [
            (Restaurant, restaurants, "city"),
            (Dish, dishes, "restaurant_id"),
        ]:
            stmt = insert(model)
            await db.execute(
                stmt.on_conflict_do_update(
                    index_elements=["id"],
                    set_={"data": stmt.excluded.data, key: getattr(stmt.excluded, key)},
                ),
                [{"id": row["id"], key: row[key], "data": row} for row in rows],
            )


if __name__ == "__main__":

    async def main():
        await seed()
        await engine.dispose()

    asyncio.run(main())
