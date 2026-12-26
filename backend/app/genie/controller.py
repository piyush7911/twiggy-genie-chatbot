"""Genie conversation turn lifecycle, deterministic approvals, and orchestrator entry."""

import contextvars
import time
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator

from app.auth.quotas import reserve
from app.auth.security import authenticate, issue
from app.commerce.cart import inspect_cart
from app.commerce.contracts import Cancel, Contract, Key, Place
from app.commerce.errors import require
from app.db.models import Message, Receipt
from app.db.session import sessions
from app.settings import settings

from .llm import has_live_llm
from .orchestrator import run_orchestrator

_principal_key: contextvars.ContextVar[bytes | None] = contextvars.ContextVar(
    "twiggy_turn_principal_key", default=None
)


_CONFIRM_PHRASES = frozenset(
    {
        "yes",
        "yes please",
        "yes confirm",
        "yes place it",
        "yes place order",
        "yes go ahead",
        "confirm",
        "i confirm",
        "confirm it",
        "confirm order",
        "confirm please",
        "ok confirm",
        "okay confirm",
        "ok place it",
        "ok place order",
        "place order",
        "place the order",
        "go ahead",
        "haan",
        "haan confirm",
        "haan kar do",
        "हाँ",
        "हाँ कन्फर्म",
        "हाँ कर दो",
    }
)


def _is_confirm_phrase(text: str) -> bool:
    normalized = " ".join(text.strip().rstrip(".!").casefold().split())
    return normalized in _CONFIRM_PHRASES


def set_principal_key(key: bytes | None):
    return _principal_key.set(key)


def reset_principal_key(token) -> None:
    _principal_key.reset(token)


class Turn(Contract):
    conversation_id: Key | None = None
    client_turn_id: Key
    expected_revision: int = Field(ge=0)
    reply_to_prompt_id: Key | None = None
    order_id: Key | None = None
    text: str | None = Field(None, min_length=1, max_length=256)
    button: (
        Literal["rendered", "confirm", "decline", "preview", "view", "track", "cancel"] | None
    ) = None

    @model_validator(mode="after")
    def one_event(self):
        if self.order_id and self.button not in ("track", "cancel"):
            raise ValueError("Only tracking and cancellation accept an order ID")
        if self.text is not None and not self.text.strip():
            raise ValueError("Empty message")
        if bool(self.text) == bool(self.button):
            raise ValueError("Send one event")
        return self


def handle():
    return uuid4().hex


def public(state):
    return {
        key: state[key]
        for key in (
            "id",
            "revision",
            "choices",
            "reply",
            "prompt",
            "order_id",
            "events",
        )
        if key in state
    }


async def start(key, turn):
    async with sessions.begin() as db:
        user, session = await authenticate(db, key, lock=True)
        require(session.kind == "session", "BROWSER_REQUIRED", 403)
        state = user.conversation.copy() or dict(id=handle(), revision=0, choices=[])
        require(
            turn.conversation_id == state["id"]
            or (not turn.conversation_id and not state["revision"]),
            "NOT_FOUND",
            404,
        )
        require(turn.expected_revision == state["revision"], "STALE_TURN")
        require(not state.get("active") or time.time() > state["lease"], "TURN_IN_PROGRESS")
        receipt = "turn:" + turn.client_turn_id
        require(not await db.get(Receipt, (user.id, receipt)), "DUPLICATE_TURN")
        db.add(Receipt(owner=user.id, key=receipt, fingerprint=state["id"], result={}))
        if turn.text and turn.reply_to_prompt_id and _is_confirm_phrase(turn.text):
            turn.button = "confirm"
            turn.text = None
        if turn.text:
            await reserve(db, "model:" + user.id, 20, 60)
            await reserve(db, "model:global", settings.model_calls_per_day, 86400)
            basket = await inspect_cart(db, user, user.cart)
        else:
            basket = None

        active = handle()
        token, credential = issue(db, user, "genie", key)
        credential.id = active
        state.update(
            received=time.time(),
            active=active,
            preference_version=(user.preferences or {}).get("version", 0),
            profile_diet=user.profile["diet"],
            lease=time.time() + 85,
            turn=turn.client_turn_id,
            grant=None,
        )
        prompt_card = state.get("prompt")
        if turn.button in ("rendered", "confirm", "decline"):
            require(
                prompt_card and turn.reply_to_prompt_id == prompt_card["id"], "STALE_PROMPT"
            )
            if turn.button == "confirm":
                _grant_prompt_in_db(db, user, state, turn, prompt_card)
        elif (
            turn.text
            and prompt_card
            and turn.reply_to_prompt_id == prompt_card["id"]
            and prompt_card.get("rendered")
        ):
            state["_pending_approval"] = _safe_pending_approval(
                prompt_card, state.get("decision") or {}
            )
        else:
            if prompt_card and state.get("decision", {}).get("confirmation_id") == (
                user.preview or {}
            ).get("confirmation_id"):
                user.preview = None
            state.pop("prompt", None)
            state.pop("decision", None)
        user.conversation = state.copy()
        if turn.text:
            state.update(
                _user_id=user.id,
                _profile=user.profile,
                _preferences=user.preferences or {},
                _preferences_opt_in=bool((user.preferences or {}).get("opt_in")),
                _has_session_limits=bool((user.cart or {}).get("limits")),
                _basket=basket,
            )
        return token, state


def prompt(state, decision, review):
    state.update(
        prompt={"id": handle(), "rendered": False, **review},
        decision=decision.model_dump(),
    )
    return "Please review and confirm, or decline."


def _safe_pending_approval(prompt_card: dict, decision: dict) -> dict:
    if "confirmation_id" in decision:
        return {
            "kind": "place_order",
            "stage": prompt_card.get("stage", 1),
            "quote": prompt_card.get("quote"),
        }
    if "proposal_id" in decision:
        return {
            "kind": "cart_change",
            "action": prompt_card.get("action"),
            "quote": prompt_card.get("quote"),
        }
    return {
        "kind": "cancel_order",
        "order_id": prompt_card.get("order_id"),
        "status": prompt_card.get("status"),
    }


def _grant_prompt_in_db(db, user, state, turn, prompt_card) -> None:
    require(prompt_card.get("rendered"), "REVIEW_REQUIRED")
    state["grant"] = state["decision"]
    db.add(
        Receipt(
            owner=user.id,
            key="approval:" + prompt_card["id"],
            fingerprint=state["id"],
            result={
                "turn_id": turn.client_turn_id,
                "revision": state["revision"],
                "stage": prompt_card.get("stage"),
                "version": user.cart["version"],
            },
        )
    )


async def _grant_pending_approval(key, state, turn) -> None:
    async with sessions.begin() as db:
        user, _ = await authenticate(db, key, lock=True)
        require(
            user.conversation.get("active") == state["active"]
            and user.conversation.get("revision") == state["revision"],
            "TURN_INVALIDATED",
        )
        prompt_card = state.get("prompt")
        require(
            prompt_card and turn.reply_to_prompt_id == prompt_card["id"],
            "STALE_PROMPT",
        )
        _grant_prompt_in_db(db, user, state, turn, prompt_card)
        user.conversation = {**user.conversation, "grant": state["grant"]}


async def _execute_confirmed_decision(state, invoke):
    decision = state.pop("decision")
    previous = state.pop("prompt")
    if "proposal_id" in decision:
        applied = await invoke("add_to_cart", **decision)
        return {**applied, "message": "Applied the updated selection to your cart."}
    if "confirmation_id" in decision:
        result = await invoke("place_order", **decision)
        if result["status"] == "SECOND_CONFIRMATION_REQUIRED":
            return prompt(
                state,
                Place(
                    confirmation_id=decision["confirmation_id"],
                    challenge_id=result["challenge_id"],
                ),
                dict(stage=2, quote=result["quote"], expires_at=previous.get("expires_at")),
            )
        state["order_id"] = result["order_id"]
        state["choices"] = []
        return {
            "order_id": result["order_id"],
            "status": "PLACED",
            "total_paise": result["total_paise"],
        }
    current = await invoke("track_order", order_id=decision["order_id"])
    require(current["status"] == previous["status"], "STATUS_CHANGED")
    return await invoke("cancel_order", **decision)


async def _handle_button(turn, state, invoke):
    if turn.button == "rendered":
        state["prompt"]["rendered"] = True
        return "Ready for your decision."
    if turn.button == "decline":
        state.pop("prompt")
        state.pop("decision")
        return "Declined."
    if turn.button == "confirm":
        return await _execute_confirmed_decision(state, invoke)

    basket = await invoke("view_cart")
    cart = basket["cart"]
    if turn.button == "view":
        return basket
    if turn.button == "preview":
        quote = await invoke("preview_order", expected_version=cart["version"])
        return prompt(
            state,
            Place(confirmation_id=quote["confirmation_id"]),
            dict(stage=1, quote=quote["quote"], expires_at=quote["expires_at"]),
        )
    if turn.button in ("track", "cancel"):
        target = turn.order_id or state.get("order_id")
        if not target:
            return "There is no order in this conversation yet."
        current = await invoke("track_order", order_id=target)
        if turn.button == "track":
            return current
        if current["status"] not in ("PLACED", "ACCEPTED"):
            return "This order is already too far along to cancel."
        return prompt(
            state,
            Cancel(order_id=current["order_id"]),
            dict(order_id=current["order_id"], status=current["status"]),
        )
    return "Please send a message or choose an action."


async def respond(turn, state, invoke):
    if turn.button:
        return await _handle_button(turn, state, invoke)

    if state.get("choice_expiry", 0) < time.time():
        state["choices"] = []

    if not has_live_llm():
        return {"code": "LLM_UNAVAILABLE"}

    had_pending_approval = bool(state.get("_pending_approval"))
    reply = await run_orchestrator(
        key=_principal_key.get(),
        user_id=state.get("_user_id", ""),
        profile=state.get("_profile") or {},
        preferences_opt_in=bool(state.get("_preferences_opt_in", False)),
        preferences=state.get("_preferences") or {},
        turn_text=turn.text or "",
        state=state,
        invoke=invoke,
        prompt_fn=prompt,
    )
    approval_action = state.pop("_approval_action", None)
    staged_new_prompt = state.pop("_staged_new_prompt", False)
    if approval_action == "confirm":
        await _grant_pending_approval(_principal_key.get(), state, turn)
        return await _execute_confirmed_decision(state, invoke)
    if had_pending_approval and not staged_new_prompt:
        state.pop("prompt", None)
        state.pop("decision", None)
    return reply


async def finish(key, state, turn):
    async with sessions.begin() as db:
        user, _ = await authenticate(db, key, lock=True)
        require(
            user.conversation.get("active") == state["active"]
            and user.conversation.get("revision") == state["revision"],
            "TURN_INVALIDATED",
        )
        require(
            (user.preferences or {}).get("version", 0) == state["preference_version"]
            and user.profile["diet"] == state["profile_diet"],
            "PREFERENCES_CHANGED",
        )
        committed = user.conversation.get("order_id")
        if committed and state.get("order_id") != committed:
            state.update(order_id=committed, reply=user.conversation["reply"], choices=[])

        cart_updated = bool(state.pop("limit_updated", False))
        turn_metrics = state.pop("_metrics", None)
        for internal_key in (
            "_user_id",
            "_profile",
            "_preferences",
            "_preferences_opt_in",
            "_has_session_limits",
            "_basket",
            "_pending_approval",
            "_approval_action",
            "_staged_new_prompt",
        ):
            state.pop(internal_key, None)

        if (
            not state.get("prompt")
            and user.preview
            and user.preview["channel"] == "genie:" + state["id"]
        ):
            user.preview = None

        state.update(active=None, grant=None, revision=state["revision"] + 1)
        db.add(
            Message(
                owner=user.id,
                thread=state["id"],
                revision=state["revision"],
                data={
                    "turn_id": turn.client_turn_id,
                    "text": turn.text,
                    "button": turn.button,
                    "tools": [
                        e for e in state.get("events", []) if e["type"] == "tool.finished"
                    ],
                    "reply": state["reply"],
                },
            )
        )
        user.conversation = state
        result = public(state)
        if cart_updated:
            result["cart_updated"] = True
        if turn_metrics is not None:
            result["metrics"] = turn_metrics
        return result
