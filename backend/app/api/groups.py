"""Separate group drafts. Only a frozen, reviewed proposal reaches the host cart."""

import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, Field
from sqlalchemy import select

from app.auth.security import digest, principal
from app.commerce.catalog import load_catalog
from app.commerce.contracts import Contract, Key, Limits, Money, Quantity
from app.commerce.errors import require
from app.commerce.groups import validate
from app.commerce.meals import propose
from app.db.models import Draft, Invitation, identifier
from app.db.session import sessions

from .identity import browser

router = APIRouter(prefix="/api/groups")


def now():
    return datetime.now(UTC)


class NewDraft(Contract):
    restaurant_id: Key
    deadline: AwareDatetime
    budget: Money
    per_member: Money
    constraints: Limits = Field(default_factory=Limits)


class Invite(Contract):
    uses: int = Field(default=1, ge=1, le=6, strict=True)


class Join(Contract):
    token: Key


class Revision(Contract):
    version: int = Field(ge=0)


class Contribution(Revision):
    dish_id: Key | None = None
    quantity: Quantity = 1


def member():
    return {"id": identifier(), "line": None}


def view(draft, uid):
    members = draft.data["members"]
    own = members[uid]
    result = dict(
        id=draft.id,
        version=draft.version,
        frozen=draft.frozen,
        restaurant_id=draft.restaurant,
        expires=draft.expires,
        own=own,
        total_paise=sum(m["line"]["amount"] for m in members.values() if m["line"]),
    )
    if uid == draft.owner:
        result["members"] = list(members.values())
    return result


async def access(db, uid, did, host=False, version=None):
    draft = await db.get(Draft, did, with_for_update=True)
    require(
        draft and uid in draft.data["members"] and (not host or uid == draft.owner),
        "NOT_FOUND",
        404,
    )
    require(draft.expires > now() and not draft.data.get("applied"), "DRAFT_CLOSED")
    require(version is None or version == draft.version, "STALE_DRAFT")
    return draft


@router.post("")
async def create(body: NewDraft, key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        require(
            now() < body.deadline <= now() + timedelta(days=1)
            and body.budget <= user.profile["budget"],
            "INVALID_DRAFT",
        )
        stores, _ = await load_catalog(db, user.profile)
        require(stores.get(body.restaurant_id, {}).get("is_open"), "RESTAURANT_UNAVAILABLE")
        draft = Draft(
            owner=user.id,
            restaurant=body.restaurant_id,
            expires=body.deadline,
            data={**body.model_dump(mode="json"), "members": {user.id: member()}},
        )
        db.add(draft)
        await db.flush()
        return view(draft, user.id)


@router.post("/{did}/invites")
async def invite(did: str, args: Invite, key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        draft = await access(db, user.id, did, True)
        require(not draft.frozen, "FROZEN")
        token = secrets.token_urlsafe(32)
        invitation = Invitation(
            id=identifier(),
            digest=digest(token),
            draft=did,
            expires=draft.expires,
            remaining=args.uses,
        )
        db.add(invitation)
        return {"token": token, "invite_id": invitation.id, "expires": draft.expires}


@router.delete("/{did}/invites/{invite_id}")
async def revoke(did: str, invite_id: str, key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        await access(db, user.id, did, True)
        inv = await db.scalar(
            select(Invitation).where(Invitation.draft == did, Invitation.id == invite_id)
        )
        require(inv, "NOT_FOUND", 404)
        inv.remaining = 0
        return {"revoked": True}


@router.post("/join")
async def join(args: Join, key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        code = digest(args.token)
        did = await db.scalar(select(Invitation.draft).where(Invitation.digest == code))
        require(did, "NOT_FOUND", 404)
        draft = await db.get(Draft, did, with_for_update=True)
        inv = await db.get(Invitation, code, with_for_update=True)
        require(
            inv.remaining and inv.expires > now() and not draft.frozen, "INVITE_UNAVAILABLE"
        )
        members = draft.data["members"]
        require(user.id not in members and len(members) < 6, "MEMBERSHIP_UNAVAILABLE")
        inv.remaining -= 1
        draft.data = {**draft.data, "members": {**members, user.id: member()}}
        draft.version += 1
        return view(draft, user.id)


@router.get("/{did}")
async def read(did: str, key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        return view(await access(db, user.id, did), user.id)


@router.delete("/{did}/members/{mid}")
async def remove(did: str, mid: str, version: int, key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        draft = await access(db, user.id, did, True, version)
        require(not draft.frozen, "FROZEN")
        members = {
            uid: m
            for uid, m in draft.data["members"].items()
            if m["id"] != mid or uid == user.id
        }
        require(len(members) < len(draft.data["members"]), "NOT_FOUND", 404)
        draft.data = {**draft.data, "members": members}
        draft.version += 1
        return view(draft, user.id)


@router.put("/{did}/contribution")
async def contribute(did: str, args: Contribution, key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        draft = await access(db, user.id, did, version=args.version)
        require(not draft.frozen, "FROZEN")
        members = draft.data["members"].copy()
        line = dict(dish_id=args.dish_id, quantity=args.quantity) if args.dish_id else None
        members[user.id] = {**members[user.id], "line": line}
        if line:
            await validate(db, draft, members)
        draft.data = {**draft.data, "members": members}
        draft.version += 1
        return view(draft, user.id)


@router.post("/{did}/freeze")
async def freeze(did: str, args: Revision, key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        draft = await access(db, user.id, did, True, args.version)
        require(not draft.frozen, "FROZEN")
        lines, limits, allocations = await validate(db, draft, draft.data["members"])
        require(lines, "EMPTY_DRAFT")
        draft.version += 1
        draft.frozen = True
        proposal = await propose(
            db, user, lines, limits, allocations, {"draft": did, "version": draft.version}
        )
        return {**view(draft, user.id), "proposal": proposal}


@router.post("/{did}/reopen")
async def reopen(did: str, args: Revision, key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        draft = await access(db, user.id, did, True, args.version)
        require(draft.frozen, "NOT_FROZEN")
        draft.version += 1
        draft.frozen = False
        return view(draft, user.id)
