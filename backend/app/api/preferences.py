from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, Field

from app.auth.security import principal
from app.commerce.cart import inspect_cart
from app.commerce.contracts import Contract, Key, Money
from app.commerce.errors import require
from app.commerce.rules import ScopedRule, normalize_rules
from app.db.models import identifier
from app.db.session import emit, sessions

from .identity import browser

router = APIRouter(prefix="/api")


class Preferences(Contract):
    opt_in: bool = False
    version: int = Field(0, ge=0)
    preferred_spice_max: int | None = Field(None, ge=0, le=5)
    time_aware: bool = False
    rank_by: Literal["rating", "price", "eta"] = "rating"
    favorite_cuisines: dict[str, int] = Field(default_factory=dict)
    favorite_dishes: dict[str, int] = Field(default_factory=dict)
    favorite_restaurants: dict[str, int] = Field(default_factory=dict)


def current_preferences(user):
    return Preferences.model_validate(
        {
            k: v
            for k, v in (user.preferences or {}).items()
            if k not in ("since", "memory_sources")
        }
    )


@router.get("/me/preferences")
async def get_preferences(key=Depends(principal)) -> Preferences:
    async with sessions() as db:
        user, _ = await browser(db, key)
        return current_preferences(user)


@router.patch("/me/preferences")
async def save_preferences(value: Preferences, key=Depends(principal)) -> Preferences:
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        previous = current_preferences(user)
        require(previous.version == value.version, "STALE_PREFERENCES")
        updated = Preferences.model_validate(
            {**previous.model_dump(), **value.model_dump(exclude_unset=True)}
        )
        store_preferences(user, updated)
        return current_preferences(user)


@router.delete("/me/preferences")
async def reset_preferences(key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        store_preferences(user, Preferences())
        if user.profile and any(
            user.profile.get(k)
            for k in ("liked_cuisines", "likes", "dislikes", "favorite_restaurants")
        ):
            version = user.cart.get("profile_version", 0)
            user.profile = {
                **user.profile,
                "liked_cuisines": [],
                "likes": [],
                "dislikes": [],
                "favorite_restaurants": [],
            }
            user.cart = {**user.cart, "profile_version": version + 1}
        return current_preferences(user)


def store_preferences(user, value):
    previous = current_preferences(user)
    since = (user.preferences or {}).get("since", 0)
    memory_sources = (user.preferences or {}).get("memory_sources") or {}
    if not value.opt_in:
        value = Preferences(
            opt_in=False,
            rank_by=value.rank_by,
            preferred_spice_max=value.preferred_spice_max,
            time_aware=value.time_aware,
        )
        since = datetime.now(UTC).timestamp()
        user.conversation = {**user.conversation, "choices": []} if user.conversation else {}
    user.preferences = {
        **value.model_dump(),
        "version": previous.version + 1,
        "since": since,
        "memory_sources": memory_sources,
    }


class LimitReview(Contract):
    expected_version: int = Field(ge=0)
    max_total: Money | None = None
    max_eta_minutes: int | None = Field(None, ge=0)
    deliver_by: AwareDatetime | None = None
    rules: list[ScopedRule] | None = None


class Decision(Contract):
    review_id: Key


@router.post("/cart/limits/review")
async def review(args: LimitReview, key=Depends(principal)):
    async with sessions.begin() as db:
        user, cred = await browser(db, key)
        cart = user.cart
        require(cart["version"] == args.expected_version, "STALE_CART")
        require(len(args.model_fields_set) > 1)
        require(
            args.max_total is None or args.max_total <= user.profile["budget"],
            "BUDGET_EXCEEDED",
        )
        require(
            all(
                r.max_total is None or r.max_total <= user.profile["budget"]
                for r in (args.rules or [])
            ),
            "BUDGET_EXCEEDED",
        )
        limits = cart["limits"].copy()
        for field, target in (
            ("max_total", "budget"),
            ("max_eta_minutes", "eta"),
            ("deliver_by", "deadline"),
        ):
            if field in args.model_fields_set:
                if target == "budget":
                    limits.pop("cap_paise", None)
                value = getattr(args, field)
                if value is None:
                    limits.pop(target, None)
                else:
                    limits[target] = value.timestamp() if field == "deliver_by" else value
        if "rules" in args.model_fields_set:
            if args.rules:
                limits["rules"] = normalize_rules([r.model_dump() for r in args.rules])
            else:
                limits.pop("rules", None)
        pending = dict(
            review_id=identifier(),
            limits=limits,
            version=cart["version"],
            channel=cred.id,
            expires=(datetime.now(UTC) + timedelta(minutes=5)).timestamp(),
        )
        user.cart = {**cart, "review": pending}
        return {
            "review_id": pending["review_id"],
            "current": {k: v for k, v in cart["limits"].items() if k != "guest_exclusions"},
            "proposed": {k: v for k, v in limits.items() if k != "guest_exclusions"},
            "expires": pending["expires"],
        }


@router.post("/cart/limits/confirm")
async def confirm(args: Decision, key=Depends(principal)):
    async with sessions.begin() as db:
        user, cred = await browser(db, key)
        cart = user.cart.copy()
        pending = cart.pop("review", None)
        require(
            pending
            and pending["review_id"] == args.review_id
            and pending["channel"] == cred.id
            and pending["version"] == cart["version"]
            and pending["expires"] > datetime.now(UTC).timestamp(),
            "STALE_REVIEW",
        )
        user.cart = {**cart, "limits": pending["limits"], "version": cart["version"] + 1}
        user.preview = None
        emit(db, user, "cart.updated", version=user.cart["version"])
        return await inspect_cart(db, user, user.cart)


class SafetyReview(Contract):
    expected_version: int
    withdraw_unverified_request: Literal[True]


@router.post("/cart/safety/review")
async def review_safety(args: SafetyReview, key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        require(
            user.cart.get("safety_review") and args.expected_version == user.cart["version"],
            "STALE_REVIEW",
        )
        user.cart = {**user.cart, "safety_review": False, "version": user.cart["version"] + 1}
        user.preview = None
        emit(db, user, "cart.updated", version=user.cart["version"])
        return await inspect_cart(db, user, user.cart)
