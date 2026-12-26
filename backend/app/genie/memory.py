"""Episodic conversation history and structured working-memory builder."""

import json
from typing import Any

from sqlalchemy import select

from app.db.models import Message
from app.db.session import sessions


def _summarize_reply(reply: Any) -> str:
    """Compact an assistant turn payload into a concise memory note."""
    if isinstance(reply, str):
        return reply
    if not isinstance(reply, dict):
        return str(reply)
    if "sections" in reply:
        parts = [
            f"{sec['title']}: {len(sec.get('choices', []))} items" for sec in reply["sections"]
        ]
        prefix = reply.get("message") or "Showed sections:"
        return f"{prefix} (" + ", ".join(parts) + ")"
    if reply.get("choices"):
        items = [
            f"{i + 1}. {c['name']} ({c['restaurant']}, ₹{c['unit_paise'] / 100:.0f}, {c['eta_minutes']}m)"
            for i, c in enumerate(reply["choices"][:8])
        ]
        prefix = reply.get("message") or "Showed options:"
        return f"{prefix} " + "; ".join(items)
    if reply.get("restaurants"):
        stores = [
            f"{i + 1}. {s['name']} ({s['id']}, {s['cuisine']}, {s['rating']}★)"
            for i, s in enumerate(reply["restaurants"][:8])
        ]
        prefix = reply.get("message") or "Showed restaurants:"
        return f"{prefix} " + "; ".join(stores)
    if "cart" in reply:
        cart = reply["cart"]
        lines = [f"{row['quantity']}x {row['name']}" for row in cart.get("lines", [])]
        summary = ", ".join(lines) if lines else "empty cart"
        msg = reply.get("message") or "Cart updated"
        return f"{msg} ({summary}, total ₹{cart.get('total_paise', 0) / 100:.0f})"
    if "order_id" in reply and "status" in reply:
        return f"Order {reply['order_id']} status: {reply['status']}"
    return reply.get("message") or json.dumps(reply, ensure_ascii=False)[:240]


async def load_episodic_history(
    owner_id: str, thread_id: str, limit: int = 8
) -> list[dict[str, str]]:
    """Fetch recent turns with a rolling summary prefix for older conversation context."""
    async with sessions() as db:
        rows = (
            await db.scalars(
                select(Message)
                .where(Message.owner == owner_id, Message.thread == thread_id)
                .order_by(Message.revision.desc())
                .limit(max(limit, 24))
            )
        ).all()
    ordered = list(reversed(rows))
    older_rows = ordered[:-limit] if len(ordered) > limit else []
    recent_rows = ordered[-limit:]
    turns: list[dict[str, str]] = []
    if older_rows:
        highlights = []
        for row in older_rows[-10:]:
            data = row.data or {}
            user_text = data.get("text") or (
                f"[button:{data['button']}]" if data.get("button") else ""
            )
            if user_text:
                highlights.append(f"User: {str(user_text)[:80]}")
        if highlights:
            turns.append(
                {
                    "role": "assistant",
                    "content": "Earlier conversation summary: " + " | ".join(highlights),
                }
            )
    for row in recent_rows:
        data = row.data or {}
        if data.get("button") == "rendered":
            continue
        user_msg = data.get("text") or (
            f"[button:{data['button']}]" if data.get("button") else None
        )
        if user_msg:
            turns.append({"role": "user", "content": str(user_msg)})
        if data.get("reply") is not None:
            turns.append({"role": "assistant", "content": _summarize_reply(data["reply"])})
    return turns


def build_working_memory(
    profile: dict[str, Any],
    cart: dict[str, Any],
    choices: list[dict[str, Any]],
    state: dict[str, Any],
    preferences_opt_in: bool,
    preferences: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble verified session working memory passed to the orchestrator and subagents."""
    constraints = cart.get("constraints") or {}
    prefs = preferences or {}
    lines = [
        {
            "dish_id": row["id"],
            "name": row["name"],
            "quantity": row["quantity"],
            "unit_rupees": round(row["unit_paise"] / 100, 2),
            "amount_rupees": round(row["amount_paise"] / 100, 2),
            "spice_level": row.get("spice_level"),
            "veg_type": row.get("veg_type"),
        }
        for row in cart.get("lines", [])
    ]
    options = [
        {
            "option_number": idx + 1,
            "dish_id": item["id"],
            "name": item["name"],
            "restaurant": item["restaurant"],
            "restaurant_id": item["restaurant_id"],
            "unit_rupees": round(item["unit_paise"] / 100, 2),
            "spice_level": item.get("spice_level"),
            "veg_type": item.get("veg_type"),
            "eta_minutes": item.get("eta_minutes"),
            "requested_quantity": item.get("requested_quantity", 1),
        }
        for idx, item in enumerate(choices[:25])
    ]
    return {
        "user_profile": {
            "city": profile.get("city"),
            "diet": profile.get("diet"),
            "allergens": profile.get("allergens") or [],
            "account_budget_inr": profile.get("budget"),
            "preference_memory_enabled": preferences_opt_in,
        },
        "taste_memory": {
            "liked_cuisines": profile.get("liked_cuisines") or [],
            "likes": profile.get("likes") or [],
            "dislikes": profile.get("dislikes") or [],
            "favorite_restaurants": profile.get("favorite_restaurants") or [],
            "learned_favorite_cuisines": [
                k
                for k, _ in sorted(
                    (prefs.get("favorite_cuisines") or {}).items(),
                    key=lambda kv: (-kv[1], kv[0]),
                )[:5]
            ],
            "learned_favorite_dishes": [
                k
                for k, _ in sorted(
                    (prefs.get("favorite_dishes") or {}).items(),
                    key=lambda kv: (-kv[1], kv[0]),
                )[:5]
            ],
            "learned_favorite_restaurants": [
                k
                for k, _ in sorted(
                    (prefs.get("favorite_restaurants") or {}).items(),
                    key=lambda kv: (-kv[1], kv[0]),
                )[:5]
            ],
            "preferred_spice_max": prefs.get("preferred_spice_max"),
            "rank_by": prefs.get("rank_by", "rating"),
            "time_aware": bool(prefs.get("time_aware")),
            "memory_sources": prefs.get("memory_sources") or {},
        },
        "effective_session_limits": {
            "diet": constraints.get("diet"),
            "allergens": constraints.get("allergens") or [],
            "budget_inr": constraints.get("budget"),
            "eta_minutes": constraints.get("eta"),
            "scoped_rules": constraints.get("rules") or [],
            "has_custom_session_limits": bool(
                state.get("_has_session_limits") or constraints.get("rules")
            ),
        },
        "cart": {
            "version": cart.get("version", 0),
            "restaurant": (
                {
                    "id": cart["restaurant"]["id"],
                    "name": cart["restaurant"]["name"],
                }
                if cart.get("restaurant")
                else None
            ),
            "lines": lines,
            "total_rupees": round(cart.get("total_paise", 0) / 100, 2),
            "eta_minutes": cart.get("eta_minutes"),
            "can_undo": bool(state.get("change_id")),
        },
        "displayed_options": options,
        "last_search": state.get("last_search"),
        "last_searches_by_section": state.get("last_searches_by_section"),
        "pending_budget_override": state.get("pending_budget_override"),
        "active_order_id": state.get("order_id"),
    }
