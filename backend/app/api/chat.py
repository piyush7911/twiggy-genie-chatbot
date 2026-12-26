import asyncio
import json
import logging
import time
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, select

from app.auth.security import authenticate, principal
from app.commerce.errors import Rejected, require
from app.commerce.faithfulness import verify_faithfulness
from app.db.models import Event, Message, TurnTrace
from app.db.session import sessions
from app.genie.client import call, connect
from app.genie.controller import (
    Turn,
    finish,
    public,
    reset_principal_key,
    respond,
    set_principal_key,
    start,
)

router = APIRouter(prefix="/api")
running = set()


def frame(kind, payload):
    return f"event: {kind}\ndata: {json.dumps(payload)}\n\n"


def _tool_detail(name: str, kwargs: dict, result: dict) -> str:
    """Build a safe human-readable summary of what an MCP tool actually returned."""
    if name == "view_cart":
        cart = result.get("cart") or {}
        qty = cart.get("quantity", 0)
        return (
            f"{qty} item(s) · ₹{cart.get('total_paise', 0) / 100:.0f}" if qty else "empty cart"
        )
    if name == "search_restaurants":
        if result.get("proposals"):
            return f"{len(result['proposals'])} meal proposal(s)"
        recs = result.get("recommendations") or []
        label = (
            repr(kwargs["query"])
            if kwargs.get("query")
            else (repr(kwargs["cuisine"]) if kwargs.get("cuisine") else "all eligible")
        )
        return f"query={label} → {len(recs)} match(es)"
    if name == "get_menu":
        store = (result.get("restaurant") or {}).get("name", "restaurant")
        return f"{store} · {len(result.get('dishes') or [])} dishes"
    if name == "add_to_cart":
        cart = result.get("cart") or {}
        op = kwargs.get("operation", "edit")
        return f"{op} → {cart.get('quantity', 0)} item(s) · ₹{cart.get('total_paise', 0) / 100:.0f}"
    if name == "preview_order":
        quote = result.get("quote") or {}
        return f"quote ₹{quote.get('total_paise', 0) / 100:.0f}"
    if name in ("place_order", "track_order", "cancel_order"):
        return f"status {result.get('status', 'OK')}"
    return ""


async def run_turn(key, turn, token, state, queue):
    events = []
    turn_started = time.monotonic()
    tool_failures = 0

    def send(kind, **payload):
        event = dict(
            turn_id=turn.client_turn_id,
            sequence=len(events) + 1,
            type=kind,
            payload=payload,
        )
        events.append(event)
        queue.put_nowait(frame(kind, event))

    send("turn.started", conversation_id=state["id"])
    try:
        async with asyncio.timeout(75), connect(token) as client:

            async def invoke(name, **kwargs):
                nonlocal tool_failures
                started = time.monotonic()
                send("tool.started", name=name)
                if name in ("add_to_cart", "preview_order") and "proposal_id" not in kwargs:
                    kwargs["request_id"] = f"{state['active']}-{len(events)}"
                try:
                    result = await call(client, name, **kwargs)
                except Rejected:
                    tool_failures += 1
                    send(
                        "tool.finished",
                        name=name,
                        ok=False,
                        elapsed_ms=round((time.monotonic() - started) * 1000),
                    )
                    raise
                except Exception:
                    tool_failures += 1
                    send(
                        "tool.finished",
                        name=name,
                        ok=False,
                        elapsed_ms=round((time.monotonic() - started) * 1000),
                    )
                    if name != "place_order":
                        raise
                    send("tool.started", name="track_order")
                    recovered = await call(
                        client, "track_order", confirmation_id=kwargs["confirmation_id"]
                    )
                    send("tool.finished", name="track_order", ok=True)
                    state.update(order_id=recovered["order_id"], choices=[])
                    return recovered

                if result.get("change_id"):
                    state["change_id"] = result["change_id"]
                send(
                    "tool.finished",
                    name=name,
                    ok=True,
                    elapsed_ms=round((time.monotonic() - started) * 1000),
                    detail=_tool_detail(name, kwargs, result),
                )
                if name == "add_to_cart":
                    send("cart.updated", cart=result["cart"])
                if name == "preview_order":
                    send("quote.ready", quote=result["quote"])
                if name == "place_order" and result.get("order_id"):
                    send("order.placed", order_id=result["order_id"])
                return result

            ctx_token = set_principal_key(key)
            try:
                state["reply"] = await respond(turn, state, invoke)
            finally:
                reset_principal_key(ctx_token)
    except Exception as exc:
        while isinstance(exc, BaseExceptionGroup):
            exc = exc.exceptions[0]
        state["reply"] = (
            exc.payload if isinstance(exc, Rejected) else {"code": "TURN_UNAVAILABLE"}
        )
        logging.getLogger(__name__).warning("Turn failed (%s)", type(exc).__name__)
    try:
        for step in state.pop("trace_steps", []):
            send("tool.finished", **step)
        state["events"] = events.copy()
        result = await finish(key, state, turn)
        turn_metrics = result.pop("metrics", None) or {}
        elapsed_ms = round((time.monotonic() - turn_started) * 1000)
        reply_obj = result.get("reply")
        reply_text = (
            reply_obj
            if isinstance(reply_obj, str)
            else (reply_obj.get("message") or "" if isinstance(reply_obj, dict) else "")
        )
        faith = verify_faithfulness(
            reply_text,
            allowed_dish_ids=set(turn_metrics.get("allowed_dish_ids") or []),
            allowed_store_ids=set(turn_metrics.get("allowed_store_ids") or []),
            allowed_rupees=set(),
        )
        ptok = int(turn_metrics.get("prompt_tokens") or 0)
        ctok = int(turn_metrics.get("completion_tokens") or 0)
        cost_usd = round((ptok * 0.40 + ctok * 1.60) / 1_000_000, 6)
        try:
            async with sessions.begin() as db:
                user, _ = await authenticate(db, key)
                existing = await db.scalar(
                    select(TurnTrace).where(TurnTrace.turn_id == turn.client_turn_id)
                )
                if existing is None:
                    db.add(
                        TurnTrace(
                            owner=user.id,
                            thread=state["id"],
                            turn_id=turn.client_turn_id,
                            created=datetime.now(UTC),
                            latency_ms=elapsed_ms,
                            llm_calls=int(turn_metrics.get("llm_calls") or 0),
                            prompt_tokens=ptok,
                            completion_tokens=ctok,
                            cost_usd=cost_usd,
                            tool_failures=tool_failures,
                            cutoff_hit=bool(turn_metrics.get("cutoff_hit")),
                            data={
                                "subagents": turn_metrics.get("subagents") or [],
                                "faithfulness_score": faith["faithfulness_score"],
                                "hallucinated_claims": faith["hallucinated_claims"],
                            },
                        )
                    )
        except Exception:
            logging.getLogger(__name__).debug("TurnTrace persistence skipped", exc_info=True)
        if limit_trace := result.pop("limit_trace", None):
            send("tool.finished", **limit_trace)
        if result.pop("cart_updated", False):
            send("cart.updated")
        # Only publish the committed answer. A stop or preference change can race the plan.
        send("reply.delta", reply=result["reply"])
        if result.get("prompt"):
            send("approval.required", prompt=result["prompt"])
        send("turn.finished", revision=result["revision"])
    except Exception:
        send("turn.failed", code="REFRESH_REQUIRED")
    finally:
        queue.put_nowait(None)


@router.post("/chat/turns")
async def post_turn(turn: Turn, key=Depends(principal)):
    token, state = await start(key, turn)
    queue = asyncio.Queue()
    task = asyncio.create_task(run_turn(key, turn, token, state, queue))
    running.add(task)
    task.add_done_callback(running.discard)

    async def stream():
        while (data := await queue.get()) is not None:
            yield data

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store, no-transform"},
    )


@router.get("/chat/{conversation_id}")
async def recover(conversation_id: str, key=Depends(principal)):
    async with sessions() as db:
        user, cred = await authenticate(db, key)
        require(
            cred.kind == "session" and user.conversation.get("id") == conversation_id,
            "NOT_FOUND",
            404,
        )
        state = user.conversation
        result = public(state)
        if state.get("active") and state["lease"] > time.time():
            result["running_turn"] = state["turn"]
        return result


@router.post("/chat/{conversation_id}/turns/{turn_id}/stop")
async def stop(conversation_id: str, turn_id: str, key=Depends(principal)):
    async with sessions.begin() as db:
        user, cred = await authenticate(db, key, lock=True)
        state = user.conversation
        require(
            cred.kind == "session"
            and state.get("id") == conversation_id
            and state.get("turn") == turn_id,
            "NOT_FOUND",
            404,
        )
        if state.get("active"):
            user.conversation = {
                **state,
                "active": None,
                "grant": None,
                "prompt": None,
                "revision": state["revision"] + 1,
            }
            user.preview = None
        return public(user.conversation)


@router.delete("/chat/{conversation_id}")
async def forget(conversation_id: str, key=Depends(principal)):
    async with sessions.begin() as db:
        user, cred = await authenticate(db, key, lock=True)
        require(
            cred.kind == "session" and user.conversation.get("id") == conversation_id,
            "NOT_FOUND",
            404,
        )
        await db.execute(
            delete(Message).where(Message.thread == conversation_id, Message.owner == user.id)
        )
        user.conversation = {}
        user.preview = None
        if not user.cart.get("lines") and user.cart.get("limits"):
            user.cart = {**user.cart, "limits": {}, "version": user.cart["version"] + 1}
        return {"deleted": True}


@router.get("/events")
async def events(request: Request, key=Depends(principal)):
    raw = request.headers.get("last-event-id", "0")
    require(raw.isdecimal() and len(raw) < 10, "INVALID_CURSOR", 422)

    async def stream():
        cursor = int(raw)
        count = 0
        while not await request.is_disconnected():
            async with sessions() as db:
                try:
                    user, _ = await authenticate(db, key)
                except Rejected:
                    return
                rows = (
                    await db.scalars(
                        select(Event)
                        .where(Event.owner == user.id, Event.cursor > cursor)
                        .order_by(Event.cursor)
                        .limit(100)
                    )
                ).all()
            if cursor > user.cursor or user.cursor - cursor > 1000:
                cursor = user.cursor
                yield f"id: {cursor}\n" + frame(
                    "snapshot.required", {"cursor": cursor, "version": user.cart["version"]}
                )
                continue
            for row in rows:
                cursor = row.cursor
                yield f"id: {cursor}\n" + frame(row.payload["type"], row.payload)
            if count % 15 == 0:
                yield ": heartbeat\n\n"
            count += 1
            await asyncio.sleep(1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store, no-transform"},
    )


@router.get("/chat/{conversation_id}/history")
async def history(conversation_id: str, before: int = 2147483647, key=Depends(principal)):
    async with sessions() as db:
        user, cred = await authenticate(db, key)
        require(
            cred.kind == "session" and user.conversation.get("id") == conversation_id,
            "NOT_FOUND",
            404,
        )
        rows = (
            await db.scalars(
                select(Message)
                .where(
                    Message.owner == user.id,
                    Message.thread == conversation_id,
                    Message.revision < before,
                )
                .order_by(Message.revision.desc())
                .limit(50)
            )
        ).all()
        turn_ids = [
            row.data["turn_id"]
            for row in rows
            if isinstance(row.data, dict) and row.data.get("turn_id")
        ]
        fb_map: dict[str, str | None] = {}
        if turn_ids:
            traces = await db.scalars(
                select(TurnTrace).where(
                    TurnTrace.owner == user.id, TurnTrace.turn_id.in_(turn_ids)
                )
            )
            fb_map = {t.turn_id: t.feedback for t in traces}
        return [
            {
                "revision": row.revision,
                **row.data,
                **(
                    {"feedback": fb_map[row.data["turn_id"]]}
                    if row.data.get("turn_id") in fb_map and fb_map[row.data["turn_id"]]
                    else {}
                ),
            }
            for row in rows
        ]
