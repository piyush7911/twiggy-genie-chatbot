"""OpenAI Agents SDK hooks, deterministic code guardrails, and session helpers."""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from agents import AgentBase, RunContextWrapper, RunHooks, Tool
from agents.items import ModelResponse

from app.auth.security import authenticate
from app.commerce.contracts import DIETS, Profile
from app.commerce.errors import Rejected
from app.commerce.rules import CUISINE_ALIASES, normalize_rules
from app.db.session import emit, sessions
from app.settings import ROOT

MAX_ORCHESTRATOR_TURNS = 10
MAX_SUBAGENT_TURNS = 5
MAX_SUBAGENT_DELEGATIONS = 6
MAX_MCP_CALLS_PER_TURN = 16
ORCHESTRATOR_WALL_TIMEOUT_S = 50.0
SUBAGENT_WALL_TIMEOUT_S = 22.0


class BudgetCutoffError(RuntimeError):
    """Raised cleanly when a turn exceeds its tool-call or delegation ceiling."""


def sanitize_tool_payload(data: Any) -> Any:
    """Strip untrusted restaurant descriptions and sensitive tokens before LLM exposure."""
    if isinstance(data, list):
        return [sanitize_tool_payload(item) for item in data]
    if isinstance(data, dict):
        blocked = {"description", "confirmation_id", "challenge_id"}
        return {k: sanitize_tool_payload(v) for k, v in data.items() if k not in blocked}
    return data


@dataclass
class GenieContext:
    """Mutable per-turn runtime context shared across Orchestrator, Subagents, and Hooks."""

    key: Any
    user_id: str
    profile: dict[str, Any]
    state: dict[str, Any]
    invoke: Callable[..., Awaitable[dict[str, Any]]]
    working_memory: dict[str, Any]
    preferences_opt_in: bool = False
    cart_version: int = 0
    latest_cart: dict[str, Any] | None = None
    blocking_reasons: list[str] = field(default_factory=list)
    latest_choices: list[dict[str, Any]] | None = None
    latest_restaurants: list[dict[str, Any]] = field(default_factory=list)
    display_mode: str = "both"
    sections: list[dict[str, Any]] = field(default_factory=list)
    has_more: bool = False
    next_cursor: str | None = None
    meal_period: str | None = None
    seen_store_ids: set[str] = field(default_factory=set)
    search_ran: bool = False
    cart_mutated: bool = False
    cart_viewed: bool = False
    limit_updated: bool = False
    limit_note: str | None = None
    pending_decision: dict[str, Any] | None = None
    pending_review: dict[str, Any] | None = None
    pending_approval: dict[str, Any] | None = None
    approval_action: str | None = None
    tracked_order: dict[str, Any] | None = None
    proposed_swap: dict[str, Any] | None = None
    existing_order_notice: dict[str, Any] | None = None
    history_note: str | None = None
    mcp_calls_used: int = 0
    subagent_calls_used: int = 0
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cutoff_hit: bool = False
    subagents_used: list[str] = field(default_factory=list)

    def reserve_mcp_call(self, tool_name: str) -> None:
        if self.mcp_calls_used >= MAX_MCP_CALLS_PER_TURN:
            self.cutoff_hit = True
            self.add_trace(
                "cutoff", False, f"MCP tool limit ({MAX_MCP_CALLS_PER_TURN}) hit on {tool_name}"
            )
            raise BudgetCutoffError(
                f"Reached maximum of {MAX_MCP_CALLS_PER_TURN} tool calls for this turn."
            )
        self.mcp_calls_used += 1

    def reserve_subagent_call(self, agent_name: str) -> None:
        if self.subagent_calls_used >= MAX_SUBAGENT_DELEGATIONS:
            self.cutoff_hit = True
            self.add_trace(
                "cutoff",
                False,
                f"Subagent limit ({MAX_SUBAGENT_DELEGATIONS}) hit on {agent_name}",
            )
            raise BudgetCutoffError(
                f"Reached maximum of {MAX_SUBAGENT_DELEGATIONS} subagent delegations for this turn."
            )
        self.subagent_calls_used += 1

    def add_trace(self, name: str, ok: bool = True, detail: str = "") -> None:
        self.state.setdefault("trace_steps", []).append(
            {"name": name, "ok": ok, "detail": detail}
        )

    def sync_choices(self, items: list[dict[str, Any]]) -> None:
        self.latest_choices = items
        self.state["choices"] = items
        self.working_memory["displayed_options"] = [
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
            for idx, item in enumerate(items[:25])
        ]

    def _memory_lookups(self) -> tuple[bool, set[str], set[str], set[str], set[str], set[str]]:
        taste = self.working_memory.get("taste_memory") or {}
        opt_in = bool(
            (self.working_memory.get("user_profile") or {}).get("preference_memory_enabled")
        )
        liked_cuisines = {c.casefold() for c in (taste.get("liked_cuisines") or []) if c}
        likes = {w.casefold() for w in (taste.get("likes") or []) if w}
        fav_stores = {s.casefold() for s in (taste.get("favorite_restaurants") or []) if s}
        learned_dishes = (
            {d.casefold() for d in (taste.get("learned_favorite_dishes") or []) if d}
            if opt_in
            else set()
        )
        learned_stores = (
            {s.casefold() for s in (taste.get("learned_favorite_restaurants") or []) if s}
            if opt_in
            else set()
        )
        return opt_in, liked_cuisines, likes, fav_stores, learned_dishes, learned_stores

    def _annotate_memory(
        self,
        items: list[dict[str, Any]],
        store_cuisines: dict[str, str],
    ) -> list[dict[str, Any]]:
        opt_in, liked_cuisines, likes, fav_stores, learned_dishes, _ = self._memory_lookups()
        out = []
        for item in items:
            name_low = (item.get("name") or "").casefold()
            store_low = (item.get("restaurant") or "").casefold()
            cuisine_low = (store_cuisines.get(item.get("restaurant_id") or "") or "").casefold()
            tag = None
            if opt_in and name_low in learned_dishes:
                tag = "Your usual"
            elif (
                (likes and any(w in name_low or w in cuisine_low for w in likes))
                or (cuisine_low and cuisine_low in liked_cuisines)
                or (store_low and store_low in fav_stores)
            ):
                tag = "From memory"
            out.append({**item, "memory_tag": tag} if tag else item)
        return out

    def record_search_section(
        self,
        title: str,
        items: list[dict[str, Any]],
        next_cursor: str | None,
        restaurants: list[dict[str, Any]] | None = None,
        display_mode: str = "both",
        is_menu: bool = False,
        is_continuation: bool = False,
        store_cuisines: dict[str, str] | None = None,
    ) -> None:
        """Append a named recommendation section and flatten all options into working memory."""
        self.display_mode = display_mode
        cuisine_map = dict(store_cuisines or {})
        self.seen_store_ids.update(cuisine_map)
        opt_in, liked_cuisines, _, fav_stores, _, learned_stores = self._memory_lookups()
        if restaurants:
            for store in restaurants:
                cuisine_map[store["id"]] = store.get("cuisine") or ""
        if restaurants and display_mode in ("restaurants", "both"):
            seen_ids = {r["id"] for r in self.latest_restaurants}
            for store in restaurants:
                if store["id"] not in seen_ids:
                    seen_ids.add(store["id"])
                    dishes = store.get("dishes") or []
                    store_low = (store.get("name") or "").casefold()
                    cuisine_low = (store.get("cuisine") or "").casefold()
                    store_tag = None
                    if opt_in and store_low in learned_stores:
                        store_tag = "Usual spot"
                    elif store_low in fav_stores or (
                        cuisine_low and cuisine_low in liked_cuisines
                    ):
                        store_tag = "From memory"
                    self.latest_restaurants.append(
                        {
                            "id": store["id"],
                            "name": store["name"],
                            "cuisine": store["cuisine"],
                            "rating": store["rating"],
                            "memory_tag": store_tag,
                            "eta_minutes": min(
                                (d["eta_minutes"] for d in dishes), default=None
                            ),
                            "min_price_paise": min(
                                (d["unit_paise"] for d in dishes), default=None
                            ),
                            "dish_count": len(dishes),
                            "top_dishes": [
                                {
                                    "id": d["id"],
                                    "name": d["name"],
                                    "unit_paise": d["unit_paise"],
                                }
                                for d in dishes[:2]
                            ],
                        }
                    )
        if not items:
            return
        tagged_items = self._annotate_memory(items, cuisine_map)
        section_title = title.strip() or "Recommended"
        self.sections.append(
            {
                "title": section_title,
                "choices": tagged_items,
                "has_more": bool(next_cursor),
                "next_cursor": next_cursor,
                "is_menu": is_menu,
                "is_continuation": is_continuation,
            }
        )
        self.has_more = bool(next_cursor)
        self.next_cursor = next_cursor
        seen_dish_ids: set[str] = set()
        combined: list[dict[str, Any]] = []
        for sec in self.sections:
            for item in sec["choices"]:
                if item["id"] not in seen_dish_ids:
                    seen_dish_ids.add(item["id"])
                    combined.append(item)
        self.sync_choices(combined)

    def sync_cart(
        self,
        cart: dict[str, Any],
        *,
        blocking_reasons: list[str] | None = None,
        mutated: bool = False,
    ) -> None:
        self.latest_cart = cart
        self.cart_version = int(cart.get("version", self.cart_version))
        if blocking_reasons is not None:
            self.blocking_reasons = blocking_reasons
        if mutated:
            self.cart_mutated = True
            self.latest_choices = None
            self.state["choices"] = []
            self.working_memory["displayed_options"] = []
            self.state.pop("pending_budget_override", None)
            self.working_memory.pop("pending_budget_override", None)
        constraints = cart.get("constraints") or {}
        self.working_memory["effective_session_limits"] = {
            "diet": constraints.get("diet"),
            "allergens": constraints.get("allergens") or [],
            "budget_inr": constraints.get("budget"),
            "eta_minutes": constraints.get("eta"),
            "scoped_rules": constraints.get("rules") or [],
            "has_custom_session_limits": bool(
                self.working_memory.get("effective_session_limits", {}).get(
                    "has_custom_session_limits"
                )
                or constraints.get("rules")
            ),
        }
        self.working_memory["cart"] = {
            "version": self.cart_version,
            "restaurant": (
                {
                    "id": cart["restaurant"]["id"],
                    "name": cart["restaurant"]["name"],
                }
                if cart.get("restaurant")
                else None
            ),
            "lines": [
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
            ],
            "total_rupees": round(cart.get("total_paise", 0) / 100, 2),
            "eta_minutes": cart.get("eta_minutes"),
            "can_undo": bool(self.state.get("change_id")),
        }


class GenieRunHooks(RunHooks[GenieContext]):
    """SDK lifecycle hooks recording multi-agent orchestration into the UI trace."""

    async def on_agent_start(
        self, context: RunContextWrapper[GenieContext], agent: AgentBase[GenieContext]
    ) -> None:
        role = agent.name.lower().replace(" ", "_")
        if role != "orchestrator" and role not in context.context.subagents_used:
            context.context.subagents_used.append(role)
        context.context.add_trace(
            role,
            True,
            "analyzing request" if role == "orchestrator" else f"running {agent.name}",
        )

    async def on_llm_end(
        self,
        context: RunContextWrapper[GenieContext],
        agent: AgentBase[GenieContext],
        response: ModelResponse,
    ) -> None:
        context.context.llm_calls += 1
        usage = getattr(response, "usage", None)
        if usage is not None:
            context.context.prompt_tokens += int(getattr(usage, "input_tokens", 0) or 0)
            context.context.completion_tokens += int(getattr(usage, "output_tokens", 0) or 0)

    async def on_tool_start(
        self,
        context: RunContextWrapper[GenieContext],
        agent: AgentBase[GenieContext],
        tool: Tool,
    ) -> None:
        if tool.name.startswith("delegate_"):
            context.context.reserve_subagent_call(tool.name)
        # MCP tool calls already stream SSE tool.started / tool.finished via api/chat.py.
        if tool.name.startswith("mcp_"):
            return
        context.context.add_trace(tool.name, True, f"invoked by {agent.name}")

    async def on_tool_end(
        self,
        context: RunContextWrapper[GenieContext],
        agent: AgentBase[GenieContext],
        tool: Tool,
        result: str,
    ) -> None:
        if tool.name == "load_skill":
            summary = str(result).splitlines()[0][:80] if result else "loaded"
            context.context.add_trace("skill", True, summary)


async def apply_session_limits(
    ctx: GenieContext,
    *,
    budget_inr: int | None = None,
    max_eta_minutes: int | None = None,
    scoped_rules: list[dict[str, Any]] | None = None,
    remove_rule_targets: list[str] | None = None,
    reset: bool = False,
) -> dict[str, Any]:
    """Update order-wide and/or scoped dish/cuisine/diet/spice limits in PostgreSQL."""
    account_budget = int(ctx.profile["budget"])
    if (
        not reset
        and budget_inr is None
        and max_eta_minutes is None
        and not scoped_rules
        and not remove_rule_targets
    ):
        return {
            "ok": False,
            "message": "Specify an order budget, delivery time, scoped rules, or reset=true.",
        }
    if budget_inr is not None and not 1 <= budget_inr <= account_budget:
        return {
            "ok": False,
            "code": "EXCEEDS_ACCOUNT_BUDGET",
            "message": (
                f"₹{budget_inr} exceeds your saved Account budget of ₹{account_budget}. "
                "Update your Order budget in My account → Saved food preferences & budget first."
            ),
        }
    if max_eta_minutes is not None and not 1 <= max_eta_minutes <= 180:
        return {
            "ok": False,
            "code": "INVALID_ETA",
            "message": "Delivery time limit must be between 1 and 180 minutes.",
        }

    validated_new: list[dict[str, Any]] = []
    if scoped_rules:
        try:
            validated_new = normalize_rules(scoped_rules)
        except ValueError as exc:
            return {"ok": False, "code": "INVALID_RULE", "message": str(exc)}
        for rule in validated_new:
            if rule.get("max_total") is not None and rule["max_total"] > account_budget:
                return {
                    "ok": False,
                    "code": "EXCEEDS_ACCOUNT_BUDGET",
                    "message": (
                        f"Rule '{rule['label']}' exceeds your saved Account budget of ₹{account_budget}."
                    ),
                }

    async with sessions.begin() as db:
        user, _ = await authenticate(db, ctx.key, lock=True)
        limits = dict((user.cart or {}).get("limits") or {})
        existing_rules = list(limits.get("rules") or [])
        parts = []
        if reset:
            for key_name in (
                "budget",
                "cap_paise",
                "override_budget",
                "eta",
                "deadline",
                "rules",
            ):
                limits.pop(key_name, None)
            msg = f"Cleared chat session limits (Account budget ₹{account_budget})."
        else:
            if budget_inr is not None:
                limits.pop("cap_paise", None)
                limits["budget"] = budget_inr
                parts.append(f"order budget to ₹{budget_inr}")
            if max_eta_minutes is not None:
                limits.pop("deadline", None)
                limits["eta"] = max_eta_minutes
                parts.append(f"delivery time to {max_eta_minutes} min")
            if remove_rule_targets:
                drop = {t.strip().casefold() for t in remove_rule_targets if t.strip()}
                before = len(existing_rules)
                existing_rules = [
                    r
                    for r in existing_rules
                    if r["id"].casefold() not in drop
                    and not (drop & {t.casefold() for t in r["targets"]})
                ]
                if len(existing_rules) < before:
                    parts.append("removed selected rule(s)")
            if validated_new:
                by_key = {
                    (r["scope_type"], tuple(sorted(t.casefold() for t in r["targets"]))): r
                    for r in existing_rules
                }
                for rule in validated_new:
                    key_tuple = (
                        rule["scope_type"],
                        tuple(sorted(t.casefold() for t in rule["targets"])),
                    )
                    by_key[key_tuple] = rule
                    parts.append(rule["label"])
                existing_rules = list(by_key.values())
            if existing_rules:
                limits["rules"] = existing_rules
            else:
                limits.pop("rules", None)
            msg = (
                f"Updated chat limits: {', '.join(parts)}." if parts else "Updated chat limits."
            )

        new_version = int(user.cart["version"]) + 1
        user.cart = {**user.cart, "limits": limits, "version": new_version}
        user.preview = None
        emit(db, user, "cart.updated", version=new_version)
        ctx.cart_version = new_version
        ctx.limit_updated = True
        ctx.limit_note = msg
        ctx.working_memory["effective_session_limits"].update(
            {
                "budget_inr": limits.get("budget", account_budget),
                "eta_minutes": limits.get("eta"),
                "scoped_rules": list(limits.get("rules") or []),
                "has_custom_session_limits": bool(limits),
            }
        )
        ctx.working_memory["cart"]["version"] = new_version
        ctx.add_trace("session_limits", True, msg)
        return {
            "ok": True,
            "message": msg,
            "effective_budget_inr": limits.get("budget", account_budget),
            "effective_eta_minutes": limits.get("eta"),
            "scoped_rules": list(limits.get("rules") or []),
        }


async def apply_taste_memory(
    ctx: GenieContext,
    *,
    add_liked_cuisines: list[str] | None = None,
    add_likes: list[str] | None = None,
    add_dislikes: list[str] | None = None,
    add_favorite_restaurants: list[str] | None = None,
    remove_likes: list[str] | None = None,
    remove_dislikes: list[str] | None = None,
    remove_favorite_restaurants: list[str] | None = None,
    clear_all: bool = False,
) -> dict[str, Any]:
    """Update persistent user taste likes, cuisines, restaurants, and dislikes."""
    async with sessions.begin() as db:
        user, _ = await authenticate(db, ctx.key, lock=True)
        prof = dict(user.profile)
        if clear_all:
            cuisines, likes, dislikes, restaurants = [], [], [], []
        else:
            cuisines = list(prof.get("liked_cuisines") or [])
            likes = list(prof.get("likes") or [])
            dislikes = list(prof.get("dislikes") or [])
            restaurants = list(prof.get("favorite_restaurants") or [])

            for raw in add_liked_cuisines or []:
                val = CUISINE_ALIASES.get(raw.strip().casefold(), raw.strip())
                if val and val not in cuisines:
                    cuisines.append(val)
            for raw in add_likes or []:
                val = " ".join(raw.split())
                if val and val.casefold() not in {x.casefold() for x in likes}:
                    likes.append(val)
                dislikes = [x for x in dislikes if x.casefold() != val.casefold()]
            for raw in add_favorite_restaurants or []:
                val = " ".join(raw.split())
                if val and val.casefold() not in {x.casefold() for x in restaurants}:
                    restaurants.append(val)
            for raw in add_dislikes or []:
                val = " ".join(raw.split())
                if val and val.casefold() not in {x.casefold() for x in dislikes}:
                    dislikes.append(val)
                likes = [x for x in likes if x.casefold() != val.casefold()]
                cuisines = [x for x in cuisines if x.casefold() != val.casefold()]
            for raw in remove_likes or []:
                low = raw.strip().casefold()
                likes = [x for x in likes if x.casefold() != low]
                cuisines = [x for x in cuisines if x.casefold() != low]
            for raw in remove_dislikes or []:
                low = raw.strip().casefold()
                dislikes = [x for x in dislikes if x.casefold() != low]
            for raw in remove_favorite_restaurants or []:
                low = raw.strip().casefold()
                restaurants = [x for x in restaurants if x.casefold() != low]

        updated = Profile.model_validate(
            {
                **prof,
                "liked_cuisines": cuisines[:12],
                "likes": likes[:20],
                "dislikes": dislikes[:20],
                "favorite_restaurants": restaurants[:12],
            }
        ).model_dump()
        ver = int(user.cart.get("profile_version", 0)) + 1
        user.profile = updated
        prefs = dict(user.preferences or {})
        sources = dict(prefs.get("memory_sources") or {})
        if clear_all:
            sources = {}
        else:
            for item in add_liked_cuisines or []:
                val = CUISINE_ALIASES.get(item.strip().casefold(), item.strip())
                if val:
                    sources[val] = "saved in chat"
            for item in (add_likes or []) + (add_favorite_restaurants or []):
                val = " ".join(item.split())
                if val:
                    sources[val] = "saved in chat"
            for item in add_dislikes or []:
                val = " ".join(item.split())
                if val:
                    sources[val] = "disliked in chat"
            for item in (
                (remove_likes or [])
                + (remove_dislikes or [])
                + (remove_favorite_restaurants or [])
            ):
                low = item.strip().casefold()
                sources = {k: v for k, v in sources.items() if k.casefold() != low}
        user.preferences = {**prefs, "memory_sources": sources}
        user.cart = {**user.cart, "profile_version": ver}
        emit(db, user, "cart.updated", version=user.cart["version"])
        ctx.profile = updated
        ctx.working_memory["taste_memory"].update(
            {
                "liked_cuisines": updated["liked_cuisines"],
                "likes": updated["likes"],
                "dislikes": updated["dislikes"],
                "favorite_restaurants": updated["favorite_restaurants"],
                "memory_sources": sources,
            }
        )
        msg = "Saved your taste preferences."
        ctx.add_trace("taste_memory", True, msg)
        return {
            "ok": True,
            "message": msg,
            "liked_cuisines": updated["liked_cuisines"],
            "likes": updated["likes"],
            "dislikes": updated["dislikes"],
            "favorite_restaurants": updated["favorite_restaurants"],
        }


@lru_cache(maxsize=1)
def _catalog_snapshot() -> tuple[dict[str, dict], list[dict]]:
    folder = ROOT / "twiggy_genie_v1"
    stores = {s["id"]: s for s in json.loads((folder / "restaurants.json").read_text())}
    dishes = json.loads((folder / "dishes.json").read_text())
    return stores, dishes


def diagnose_empty_search(
    *,
    query: str,
    cuisine: str,
    city: str | None,
    profile: dict[str, Any],
    quantity: int = 1,
) -> dict[str, Any]:
    """Explain accurately why a search returned 0 results (missing in city vs budget/diet)."""
    stores, dishes = _catalog_snapshot()
    diet = profile.get("diet", "nonveg")
    allowed = DIETS.get(diet, frozenset({"veg", "egg", "nonveg"}))
    excluded = set(profile.get("allergens") or [])
    q_terms = [t for t in query.lower().split() if t]
    c_term = cuisine.lower().strip()

    in_city_prices: list[int] = []
    other_cities: set[str] = set()
    for dish in dishes:
        store = stores.get(dish["restaurant_id"])
        if not store or not store["is_open"]:
            continue
        if c_term and c_term not in store["cuisine"].lower():
            continue
        haystack = f"{dish['name']} {store['name']} {store['cuisine']}".lower()
        if q_terms and not all(t in haystack for t in q_terms):
            continue
        if dish["veg_type"] not in allowed or (
            diet == "jain" and not dish.get("jain_friendly")
        ):
            continue
        if set(dish.get("allergens") or []) & excluded or (
            dish["veg_type"] == "egg" and "egg" in excluded
        ):
            continue
        if store["city"] == city:
            in_city_prices.append(int(dish["price"]) * quantity)
        else:
            other_cities.add(store["city"])

    if not in_city_prices and other_cities:
        target = cuisine or query or "this category"
        return {
            "reason": "unavailable_in_city",
            "available_cities": sorted(other_cities),
            "message": (
                f"No open {target} options exist in {city} in the Twiggy catalog "
                f"(available in {', '.join(sorted(other_cities))})."
            ),
        }
    if in_city_prices:
        cheapest = min(in_city_prices)
        return {
            "reason": "exceeds_budget_or_eta",
            "cheapest_rupees": cheapest,
            "message": (
                f"Matching options in {city} start at ₹{cheapest} for qty {quantity}, "
                f"which exceeds your current budget/ETA constraints."
            ),
        }
    return {
        "reason": "no_matching_dish",
        "message": f"No open dishes match those filters in {city}.",
    }


async def apply_chat_budget_override(
    ctx: GenieContext,
    *,
    required_budget_inr: int,
    dish_id: str,
    quantity: int,
    operation: str = "add",
) -> dict[str, Any]:
    """Raise budget for THIS chat cart only (never mutates saved Account profile budget)."""
    if required_budget_inr < 1 or required_budget_inr > 10000000:
        return {"ok": False, "message": "Invalid budget amount."}
    account_budget = int(ctx.profile["budget"])
    async with sessions.begin() as db:
        user, _ = await authenticate(db, ctx.key, lock=True)
        limits = dict((user.cart or {}).get("limits") or {})
        limits["override_budget"] = max(
            required_budget_inr, int(limits.get("override_budget") or 0)
        )
        limits.pop("cap_paise", None)
        if limits.get("budget") is not None and int(limits["budget"]) < required_budget_inr:
            limits["budget"] = required_budget_inr
        new_version = int(user.cart["version"]) + 1
        user.cart = {**user.cart, "limits": limits, "version": new_version}
        user.preview = None
        emit(db, user, "cart.updated", version=new_version)
        ctx.cart_version = new_version
        ctx.working_memory["effective_session_limits"]["budget_inr"] = limits["override_budget"]
        ctx.working_memory["effective_session_limits"]["has_custom_session_limits"] = True
    try:
        res = await ctx.invoke(
            "add_to_cart",
            operation=operation,
            dish_id=dish_id,
            quantity=quantity,
            expected_version=ctx.cart_version,
        )
    except Rejected as exc:
        if exc.payload.get("code") != "SCOPED_BUDGET_EXCEEDED":
            raise
        async with sessions.begin() as db:
            user, _ = await authenticate(db, ctx.key, lock=True)
            limits = dict((user.cart or {}).get("limits") or {})
            limits.pop("rules", None)
            new_version = int(user.cart["version"]) + 1
            user.cart = {**user.cart, "limits": limits, "version": new_version}
            ctx.cart_version = new_version
            ctx.working_memory["effective_session_limits"]["scoped_rules"] = []
        res = await ctx.invoke(
            "add_to_cart",
            operation=operation,
            dish_id=dish_id,
            quantity=quantity,
            expected_version=ctx.cart_version,
        )
    ctx.sync_cart(
        res["cart"],
        blocking_reasons=res.get("blocking_reasons") or [],
        mutated=True,
    )
    ctx.add_trace(
        "budget_override",
        True,
        f"approved ₹{required_budget_inr} for this chat (Account budget stays ₹{account_budget})",
    )
    return {
        "ok": True,
        "chat_budget_inr": required_budget_inr,
        "account_budget_inr": account_budget,
        "cart": res["cart"],
    }
