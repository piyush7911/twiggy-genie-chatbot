import asyncio

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, Response
from pydantic import Field, SecretStr
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.auth.quotas import limit_identity
from app.auth.security import authenticate, issue, principal
from app.commerce.cart import empty_cart, inspect_cart
from app.commerce.contracts import Contract, Profile
from app.commerce.errors import Rejected, require
from app.db.models import Credential, User, identifier
from app.db.session import emit, sessions

router = APIRouter(prefix="/api")
hasher = PasswordHasher()


class Login(Contract):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: SecretStr = Field(min_length=10, max_length=128)


class Signup(Login):
    profile: Profile


def new_user(profile):
    return User(id=identifier(), profile=profile.model_dump(), cart=empty_cart())


@router.post("/eval/token", dependencies=[Depends(limit_identity)])
async def evaluation(profile: Profile):
    require(profile.address is None, "INVALID_REQUEST", 422)
    async with sessions.begin() as db:
        user = new_user(profile)
        db.add(user)
        await db.flush()
        token, _ = issue(db, user, "evaluation")
        return {"token": token}


def browser_session(db, user, response):
    token, cred = issue(db, user, "session")
    cred.id = identifier()
    response.set_cookie(
        "session", token, secure=True, httponly=True, samesite="lax", max_age=86400
    )
    return {"csrf_token": cred.id, "profile": user.profile}


@router.post("/auth/signup", dependencies=[Depends(limit_identity)])
async def signup(body: Signup, response: Response):
    user = new_user(body.profile)
    user.email = body.email.casefold()
    user.password_hash = await asyncio.to_thread(hasher.hash, body.password.get_secret_value())
    try:
        async with sessions.begin() as db:
            db.add(user)
            await db.flush()
            return browser_session(db, user, response)
    except IntegrityError:
        raise Rejected("ACCOUNT_UNAVAILABLE") from None


@router.post("/auth/login", dependencies=[Depends(limit_identity)])
async def login(body: Login, response: Response):
    async with sessions() as db:
        user = await db.scalar(select(User).where(User.email == body.email.casefold()))
    require(user, "INVALID_LOGIN", 401)
    try:
        await asyncio.to_thread(
            hasher.verify, user.password_hash, body.password.get_secret_value()
        )
    except VerifyMismatchError:
        raise Rejected("INVALID_LOGIN", 401) from None
    async with sessions.begin() as db:
        return browser_session(db, user, response)


async def browser(db, key):
    user, credential = await authenticate(db, key, lock=True)
    require(credential.kind == "session", "BROWSER_REQUIRED", 403)
    return user, credential


@router.post("/auth/logout")
async def logout(response: Response, key=Depends(principal)):
    async with sessions.begin() as db:
        _, cred = await browser(db, key)
        await db.delete(cred)
    response.delete_cookie("session", secure=True, httponly=True, samesite="lax")
    return {"logged_out": True}


@router.get("/me")
async def me(key=Depends(principal)):
    async with sessions() as db:
        user, cred = await authenticate(db, key)
        return {
            **({"email": user.email} if cred.kind == "session" else {}),
            "profile": user.profile
            if cred.kind == "session"
            else {k: v for k, v in user.profile.items() if k not in ("address", "lat", "lng")},
            "profile_version": user.cart.get("profile_version", 0),
            "conversation_id": user.conversation.get("id") if cred.kind == "session" else None,
            "csrf_token": cred.id if cred.kind == "session" else None,
        }


@router.patch("/me")
async def update_profile(changes: dict, key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        version = user.cart.get("profile_version", 0)
        require(changes.pop("expected_version", version) == version, "STALE_PROFILE")
        if "city" in changes and changes["city"] != user.profile["city"]:
            changes.setdefault("address", None)
        if "city" in changes and "lat" not in changes:
            changes.update(lat=None, lng=None)
        updated = Profile.model_validate({**user.profile, **changes}).model_dump()
        if updated["diet"] != user.profile["diet"] and user.conversation:
            user.conversation = {**user.conversation, "choices": [], "choice_expiry": 0}
        user.profile = updated
        user.preview = None
        user.cart = {
            **user.cart,
            "profile_version": version + 1,
            "version": user.cart["version"] + 1,
        }
        emit(db, user, "cart.updated", version=user.cart["version"])
        return {
            "profile": user.profile,
            "profile_version": version + 1,
            **await inspect_cart(db, user, user.cart),
        }


@router.post("/me/tokens")
async def create_token(key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        token, cred = issue(db, user, "personal")
        await db.flush()
        return {"token": token, "id": cred.id, "expires_at": cred.expires}


@router.delete("/me/tokens/{token_id}")
async def revoke(token_id: str, key=Depends(principal)):
    async with sessions.begin() as db:
        user, _ = await browser(db, key)
        result = await db.execute(
            delete(Credential).where(
                Credential.owner == user.id,
                Credential.kind == "personal",
                Credential.id == token_id,
            )
        )
        require(result.rowcount, "NOT_FOUND", 404)
        return {"revoked": True}


@router.get("/me/tokens")
async def tokens(key=Depends(principal)):
    async with sessions() as db:
        user, credential = await authenticate(db, key)
        require(credential.kind == "session", "BROWSER_REQUIRED", 403)
        rows = await db.scalars(
            select(Credential)
            .where(Credential.owner == user.id, Credential.kind == "personal")
            .order_by(Credential.expires.desc())
            .limit(100)
        )
        return [{"id": row.id, "expires_at": row.expires} for row in rows]
