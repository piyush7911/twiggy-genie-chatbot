import asyncio
import logging
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.db.models import Order, User, identifier
from app.db.session import emit, sessions

from .cart import check_version, empty_cart, inspect_cart
from .contracts import Limits
from .errors import require

STAGES = (
    (0, "PLACED"),
    (20, "ACCEPTED"),
    (40, "PREPARING"),
    (60, "OUT_FOR_DELIVERY"),
    (80, "DELIVERED"),
)


def now():
    return datetime.now(UTC)


async def quote(db, user, limits):
    result = await inspect_cart(db, user, user.cart, limits, user.cart["lines"])
    require(result["cart"]["lines"], "EMPTY_CART")
    if result["blocking_reasons"]:
        require(False, result["blocking_reasons"][0])
    return result["cart"]


async def preview(db, user, args, channel):
    check_version(user.cart, args)
    snapshot = await quote(db, user, args.constraints)
    expires = now() + timedelta(minutes=5)
    response = dict(
        confirmation_id=secrets.token_urlsafe(),
        quote=snapshot,
        expires_at=expires.isoformat(),
        requires_second_confirmation=snapshot["total_paise"] > 200000,
    )
    user.preview = {
        **response,
        "channel": channel,
        "limits": (args.constraints or Limits()).model_dump(mode="json"),
    }
    emit(db, user, "quote.ready", version=user.cart["version"])
    return response


def advance(db, user, order, at):
    events = order.timeline["events"].copy()
    if events and events[-1]["status"] == "CANCELLED":
        return
    order.due = None
    for seconds, status in STAGES[len(events) :]:
        scheduled = order.created + timedelta(seconds=seconds)
        if scheduled > at:
            order.due = scheduled
            break
        events.append(dict(status=status, at=scheduled.isoformat()))
        emit(db, user, "order.updated", order_id=order.id, status=status)
    order.timeline = {"events": events}


async def place(db, user, args, channel):
    existing = await db.scalar(
        select(Order).where(
            Order.owner == user.id,
            Order.confirmation == args.confirmation_id,
            Order.channel == channel,
        )
    )
    if existing:
        order = existing
    else:
        saved = user.preview
        require(
            saved
            and saved["channel"] == channel
            and args.confirmation_id == saved["confirmation_id"],
            "INVALID_CONFIRMATION",
        )
        snapshot = await quote(db, user, Limits.model_validate(saved["limits"]))
        require(snapshot == saved["quote"], "STALE_QUOTE")
        at = now()
        require(at < datetime.fromisoformat(saved["expires_at"]), "EXPIRED_QUOTE")
        if saved["requires_second_confirmation"]:
            if args.challenge_id is None:
                challenge = saved.get("challenge_id") or secrets.token_urlsafe()
                user.preview = {**saved, "challenge_id": challenge}
                return dict(
                    status="SECOND_CONFIRMATION_REQUIRED",
                    challenge_id=challenge,
                    quote=snapshot,
                )
            require(args.challenge_id == saved.get("challenge_id"), "INVALID_CHALLENGE")
        else:
            require(not args.challenge_id, "INVALID_CHALLENGE")
        order = Order(
            id=identifier(),
            owner=user.id,
            channel=channel,
            confirmation=args.confirmation_id,
            quote=snapshot,
            created=at,
            timeline={"events": []},
        )
        db.add(order)
        advance(db, user, order, at)
        user.preview = None
        prefs = dict(user.preferences or {})
        if prefs.get("opt_in"):
            fav_cuisines = dict(prefs.get("favorite_cuisines") or {})
            fav_dishes = dict(prefs.get("favorite_dishes") or {})
            fav_stores = dict(prefs.get("favorite_restaurants") or {})
            store_info = snapshot.get("restaurant") or {}
            cuisine = store_info.get("cuisine")
            store_name = store_info.get("name")
            if cuisine:
                fav_cuisines[cuisine] = fav_cuisines.get(cuisine, 0) + 1
            if store_name:
                fav_stores[store_name] = fav_stores.get(store_name, 0) + 1
            for line in snapshot.get("lines") or []:
                fav_dishes[line["name"]] = fav_dishes.get(line["name"], 0) + 1
            user.preferences = {
                **prefs,
                "favorite_cuisines": fav_cuisines,
                "favorite_dishes": fav_dishes,
                "favorite_restaurants": fav_stores,
            }
            # Auto-promote items/restaurants/cuisines ordered 2+ times into user taste memory.
            prof = dict(user.profile)
            dislikes_low = {d.casefold() for d in (prof.get("dislikes") or [])}
            likes_list = list(prof.get("likes") or [])
            cuisines_list = list(prof.get("liked_cuisines") or [])
            rest_list = list(prof.get("favorite_restaurants") or [])
            changed_prof = False
            sources = dict(prefs.get("memory_sources") or {})
            for d_name, count in fav_dishes.items():
                if (
                    count >= 2
                    and d_name.casefold() not in dislikes_low
                    and d_name.casefold() not in {x.casefold() for x in likes_list}
                    and len(likes_list) < 20
                ):
                    likes_list.append(d_name)
                    sources[d_name] = f"ordered {count}x"
                    changed_prof = True
            for r_name, count in fav_stores.items():
                if (
                    count >= 2
                    and r_name.casefold() not in dislikes_low
                    and r_name.casefold() not in {x.casefold() for x in rest_list}
                    and len(rest_list) < 12
                ):
                    rest_list.append(r_name)
                    sources[r_name] = f"ordered {count}x"
                    changed_prof = True
            for c_name, count in fav_cuisines.items():
                if (
                    count >= 2
                    and c_name.casefold() not in dislikes_low
                    and c_name.casefold() not in {x.casefold() for x in cuisines_list}
                    and len(cuisines_list) < 12
                ):
                    cuisines_list.append(c_name)
                    sources[c_name] = f"ordered {count}x"
                    changed_prof = True
            if changed_prof:
                user.preferences = {**user.preferences, "memory_sources": sources}
                user.profile = {
                    **prof,
                    "likes": likes_list,
                    "liked_cuisines": cuisines_list,
                    "favorite_restaurants": rest_list,
                }
        user.cart = {
            **empty_cart(),
            "profile_version": user.cart.get("profile_version", 0),
            "version": user.cart["version"] + 1,
        }
        emit(db, user, "cart.updated", version=user.cart["version"])
    return dict(
        status="PLACED",
        order_id=order.id,
        total_paise=order.quote["total_paise"],
        eta_minutes=order.quote["eta_minutes"],
    )


async def lookup(db, user, args, cancel=False):
    confirmation = getattr(args, "confirmation_id", None)
    require(bool(args.order_id) != bool(confirmation), "INVALID_LOOKUP", 422)
    lookup = Order.id == args.order_id if args.order_id else Order.confirmation == confirmation
    order = await db.scalar(
        select(Order).where(Order.owner == user.id, lookup).with_for_update()
    )
    require(order, "NOT_FOUND", 404)
    at = now()
    advance(db, user, order, at)
    events = order.timeline["events"]
    status = events[-1]["status"]
    if cancel:
        require(status in ("PLACED", "ACCEPTED", "CANCELLED"), "TOO_LATE_TO_CANCEL")
        if status != "CANCELLED":
            order.timeline = {"events": [*events, dict(status="CANCELLED", at=at.isoformat())]}
            order.due = None
            emit(db, user, "order.updated", order_id=order.id, status="CANCELLED")
        return dict(order_id=order.id, status="CANCELLED", changed=status != "CANCELLED")
    return dict(
        order_id=order.id,
        status=status,
        timeline=events,
        total_paise=order.quote["total_paise"],
        updated_at=events[-1]["at"],
        eta_minutes=order.quote["eta_minutes"],
    )


async def simulator():
    while True:
        await asyncio.sleep(1)
        try:
            async with sessions.begin() as db:
                # Use the same user-before-order lock order as synchronous commands.
                users = await db.scalars(
                    select(User)
                    .where(User.id.in_(select(Order.owner).where(Order.due <= now())))
                    .limit(100)
                    .with_for_update(skip_locked=True)
                )
                for user in users:
                    for order in await db.scalars(
                        select(Order)
                        .where(Order.owner == user.id, Order.due <= now())
                        .with_for_update(skip_locked=True)
                    ):
                        advance(db, user, order, now())
        except SQLAlchemyError:
            logging.getLogger(__name__).warning("Order reconciliation unavailable")
