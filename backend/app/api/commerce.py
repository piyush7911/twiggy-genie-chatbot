from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import field_validator
from sqlalchemy import select

from app.auth.security import authenticate, principal
from app.commerce import contracts as c
from app.commerce.service import execute
from app.db.models import Order
from app.db.session import sessions

router = APIRouter(prefix="/api")
Key = Annotated[str, Depends(principal)]


class FilterQuery(c.Page):
    """REST clients pass nested constraints as one URL-encoded JSON value."""

    @field_validator("constraints", mode="before")
    @classmethod
    def parse_constraints(cls, value):
        return c.Limits.model_validate_json(value) if isinstance(value, str) else value


class SearchQuery(FilterQuery, c.Discovery):
    pass


@router.get("/restaurants")
async def restaurants(key: Key, args: Annotated[SearchQuery, Query()]) -> c.Matches:
    return await execute(key, "search_restaurants", args.model_dump())


@router.get("/restaurants/{restaurant_id}/menu")
async def menu(
    restaurant_id: str, key: Key, args: Annotated[FilterQuery, Query()]
) -> c.MenuResult:
    return await execute(
        key, "get_menu", c.Menu(restaurant_id=restaurant_id, **args.model_dump())
    )


@router.get("/cart")
async def cart(key: Key, include_usual: bool = False) -> c.Basket:
    return await execute(key, "view_cart", c.View(include_usual=include_usual))


@router.post("/cart/items")
async def edit(args: c.Change, key: Key) -> c.Basket:
    return await execute(key, "add_to_cart", args)


@router.post("/orders/preview")
async def preview(key: Key, args: c.Preview = c.Preview()) -> c.Reviewed:
    return await execute(key, "preview_order", args)


@router.post("/orders", response_model_exclude_none=True)
async def place(args: c.Place, key: Key) -> c.Placement:
    return await execute(key, "place_order", args)


@router.get("/orders/{order_id}")
async def track(order_id: str, key: Key) -> c.Tracking:
    return await execute(key, "track_order", c.Track(order_id=order_id))


@router.post("/orders/{order_id}/cancel")
async def cancel(order_id: str, key: Key) -> c.Cancelled:
    return await execute(key, "cancel_order", c.Cancel(order_id=order_id))


@router.post("/restaurants/search")
async def plan(key: Key, args: c.Search) -> c.Matches:
    return await execute(key, "search_restaurants", args)


@router.get("/orders")
async def order_history(
    key: Key,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    async with sessions() as db:
        user, _ = await authenticate(db, key)
        rows = await db.scalars(
            select(Order)
            .where(Order.owner == user.id)
            .order_by(Order.created.desc(), Order.id)
            .limit(limit)
            .offset(offset)
        )
        return [
            {
                "order_id": order.id,
                "created_at": order.created,
                "status": order.timeline["events"][-1]["status"],
                "quote": order.quote,
            }
            for order in rows
        ]
