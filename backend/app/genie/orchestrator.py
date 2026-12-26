"""Main Orchestrator Agent coordinating specialist subagents, memory, skills, and hooks."""

import asyncio
import json
import re
from typing import Any

from agents import (
    Agent,
    MaxTurnsExceeded,
    ModelSettings,
    RunContextWrapper,
    Runner,
    function_tool,
)

from app.commerce.contracts import Cancel, Change, Place

from .hooks import (
    MAX_ORCHESTRATOR_TURNS,
    MAX_SUBAGENT_TURNS,
    ORCHESTRATOR_WALL_TIMEOUT_S,
    SUBAGENT_WALL_TIMEOUT_S,
    BudgetCutoffError,
    GenieContext,
    GenieRunHooks,
)
from .llm import build_run_config
from .memory import build_working_memory, load_episodic_history
from .skills import render_skill, render_skill_index
from .subagents import (
    build_cart_agent,
    build_catalog_agent,
    build_order_agent,
    build_safety_agent,
    load_skill,
)

_FALSE_REVIEW_RE = re.compile(
    r"\b(?:"
    r"ready\s+for\s+(?:your\s+)?review"
    r"|review\s+(?:your\s+)?order\s+card"
    r"|click\s+[\"']?(?:yes,\s*place\s*order|confirm)\b"
    r")",
    re.IGNORECASE,
)

_FALSE_COMPLETION_RE = re.compile(
    r"\b(?:"
    r"order\s+(?:is|has\s+been|was)\s+(?:confirmed|placed)"
    r"|order\s+(?:confirmed|placed)"
    r"|(?:already|successfully)\s+placed"
    r"|has\s+been\s+placed"
    r"|order\s+(?:is|has\s+been)\s+cancell?ed"
    r")\b",
    re.IGNORECASE,
)


def _grounded_review_prompt(
    pending_decision: dict[str, Any], pending_review: dict[str, Any]
) -> str:
    kind = pending_decision.get("type")
    if kind == "Place":
        quote = pending_review.get("quote") or {}
        total_paise = quote.get("total_paise")
        eta = quote.get("eta_minutes")
        details = (
            f" (₹{total_paise / 100:.0f}" + (f", ~{eta} min" if eta else "") + ")"
            if total_paise
            else ""
        )
        return f'Your order review card{details} is ready below. Click "Yes, place order" or reply yes to place it.'
    if kind == "Cancel":
        return 'Your cancellation review card is ready below. Click "Yes, cancel order" or reply yes to confirm.'
    return 'Your cart change review is ready below. Click "Apply cart change" or reply yes to apply it.'


@function_tool
async def confirm_pending_prompt(
    ctx: RunContextWrapper[GenieContext],
    approve: bool,
) -> str:
    """Confirm (`approve=True`) or decline (`approve=False`) the active UI approval card."""
    runtime = ctx.context
    if not runtime.pending_approval:
        return json.dumps(
            {
                "ok": False,
                "message": "There is no active rendered approval card to confirm or decline.",
            }
        )
    runtime.approval_action = "confirm" if approve else "decline"
    runtime.state["_approval_action"] = runtime.approval_action
    if approve:
        return json.dumps(
            {
                "ok": True,
                "action": "confirm",
                "message": "Confirmation recorded. Finish briefly without calling any more tools.",
            }
        )
    return json.dumps(
        {
            "ok": True,
            "action": "decline",
            "message": "Approval card declined. If the user asked for another edit or search, handle it now; otherwise finish briefly.",
        }
    )


def _orchestrator_instructions(
    ctx: RunContextWrapper[GenieContext], _agent: Agent[GenieContext]
) -> str:
    base_skill = render_skill("orchestrator")
    skill_index = render_skill_index()
    memory_json = json.dumps(ctx.context.working_memory, ensure_ascii=False)
    approval_block = ""
    if ctx.context.pending_approval:
        approval_json = json.dumps(ctx.context.pending_approval, ensure_ascii=False)
        approval_block = (
            f"\n\n### Active Staged Approval Card (waiting for user's yes/no decision)\n{approval_json}\n"
            "An interactive approval card is currently rendered in the UI.\n"
            "- If the user confirms, approves, or tells you to go ahead with this staged action "
            '(e.g. "yes", "yes order it", "proceed", "place order", "I confirm my order", "ok go ahead", '
            '"haan kar do", or confirming a cancellation/cart change when kind matches it), '
            "IMMEDIATELY call confirm_pending_prompt(approve=True) and finish briefly without calling delegate_order_agent or mcp_preview_order.\n"
            '- If kind is place_order and the user says "no", "decline", "cancel", "don\'t order", or "never mind", '
            "call confirm_pending_prompt(approve=False) and reply briefly that the order was not placed.\n"
            '- If kind is cancel_order and the user says "no" or "keep the order", call confirm_pending_prompt(approve=False).\n'
            "- If the user instead asks to edit the cart, add/swap items, or browse dishes, call confirm_pending_prompt(approve=False) and run the requested subagent."
        )
    else:
        approval_block = (
            "\n\n### Active Staged Approval Card: NONE\n"
            "No checkout, cart-change, or cancellation approval card is currently open (any earlier review card in history is closed). "
            "If the user asks to checkout, review, preview, or place their cart now, ALWAYS call delegate_order_agent so mcp_preview_order stages a fresh Review card."
        )
    return (
        f"{base_skill}\n\n"
        f"### Available Skills Directory (call load_skill if needed)\n{skill_index}\n\n"
        f"### Current Session Working Memory\n{memory_json}"
        f"{approval_block}\n\n"
        "Respond naturally in plain text only (no Markdown tables, pipes, or **bold** syntax), "
        "concisely (1–2 short sentences). Do NOT dump JSON or repeat card details in a table/list; "
        "let the UI cards show full dish, restaurant, and cart details."
    )


def _bounded_tool(
    agent: Agent[GenieContext],
    tool_name: str,
    tool_description: str,
    hooks: GenieRunHooks,
    run_config: Any,
):
    base_tool = agent.as_tool(
        tool_name=tool_name,
        tool_description=tool_description,
        hooks=hooks,
        max_turns=MAX_SUBAGENT_TURNS,
        run_config=run_config,
        failure_error_function=lambda _ctx, exc: json.dumps(
            {
                "ok": False,
                "error": type(exc).__name__,
                "message": str(exc) or "Subagent exceeded step or time limit.",
            }
        ),
    )
    original_invoke = base_tool.on_invoke_tool

    async def timed_invoke(tool_ctx: Any, input_json: str) -> str:
        try:
            async with asyncio.timeout(SUBAGENT_WALL_TIMEOUT_S):
                return await original_invoke(tool_ctx, input_json)
        except TimeoutError:
            tool_ctx.context.add_trace(
                "cutoff", False, f"{tool_name} timed out after {SUBAGENT_WALL_TIMEOUT_S:.0f}s"
            )
            return json.dumps(
                {
                    "ok": False,
                    "cutoff": True,
                    "message": f"{agent.name} timed out after {SUBAGENT_WALL_TIMEOUT_S:.0f}s.",
                }
            )

    base_tool.on_invoke_tool = timed_invoke
    return base_tool


def build_orchestrator(
    hooks: GenieRunHooks, run_config: Any, *, has_pending_approval: bool = False
) -> Agent[GenieContext]:
    catalog_tool = _bounded_tool(
        build_catalog_agent(),
        "delegate_catalog_agent",
        "Delegate dish/cuisine/restaurant discovery, menu inspection, weather/time picks, or multi-diner meal planning.",
        hooks,
        run_config,
    )
    cart_tool = _bounded_tool(
        build_cart_agent(),
        "delegate_cart_agent",
        "Delegate session chat budget/ETA limit updates, adding options, quantity changes, removals, clearing cart, swaps, or undo.",
        hooks,
        run_config,
    )
    order_tool = _bounded_tool(
        build_order_agent(),
        "delegate_order_agent",
        "Delegate viewing cart, starting checkout preview review, tracking live orders, requesting order cancellation review, or usual order recall.",
        hooks,
        run_config,
    )
    safety_tool = _bounded_tool(
        build_safety_agent(),
        "delegate_safety_agent",
        "Delegate dietary restrictions, allergen exclusions, unverified safety checks, or contradictory dish safety checks.",
        hooks,
        run_config,
    )
    tools: list[Any] = [
        catalog_tool,
        cart_tool,
        order_tool,
        safety_tool,
        load_skill,
    ]
    if has_pending_approval:
        tools.append(confirm_pending_prompt)
    return Agent[GenieContext](
        name="Orchestrator",
        model_settings=ModelSettings(
            temperature=0.0,
            max_tokens=550,
            parallel_tool_calls=False,
        ),
        instructions=_orchestrator_instructions,
        tools=tools,
    )


def _decision_from_spec(spec: dict[str, Any]):
    kind = spec["type"]
    kwargs = spec["kwargs"]
    if kind == "Place":
        return Place(**kwargs)
    if kind == "Cancel":
        return Cancel(**kwargs)
    if kind == "Change":
        return Change(**kwargs)
    raise ValueError(f"Unknown approval decision type: {kind}")


async def run_orchestrator(
    *,
    key: Any,
    user_id: str,
    profile: dict[str, Any],
    preferences_opt_in: bool,
    preferences: dict[str, Any] | None = None,
    turn_text: str,
    state: dict[str, Any],
    invoke: Any,
    prompt_fn: Any,
) -> Any:
    """Execute one user text turn through Main Orchestrator + Subagents + Hooks + Memory."""
    basket = state.pop("_basket", None) or await invoke("view_cart")
    cart = basket["cart"]
    working_memory = build_working_memory(
        profile=profile,
        cart=cart,
        choices=state.get("choices") or [],
        state=state,
        preferences_opt_in=preferences_opt_in,
        preferences=preferences,
    )
    pending_approval = state.pop("_pending_approval", None)
    ctx = GenieContext(
        key=key,
        user_id=user_id,
        profile=profile,
        state=state,
        invoke=invoke,
        working_memory=working_memory,
        preferences_opt_in=preferences_opt_in,
        cart_version=int(cart.get("version", 0)),
        latest_cart=cart,
        blocking_reasons=basket.get("blocking_reasons") or [],
        pending_approval=pending_approval,
    )
    history = await load_episodic_history(user_id, state["id"], limit=8)
    input_items = [*history, {"role": "user", "content": turn_text}]

    hooks = GenieRunHooks()
    run_config = build_run_config("Twiggy Genie Orchestrator")
    orchestrator = build_orchestrator(
        hooks, run_config, has_pending_approval=pending_approval is not None
    )

    final_text: str | None = None
    try:
        async with asyncio.timeout(ORCHESTRATOR_WALL_TIMEOUT_S):
            result = await Runner.run(
                orchestrator,
                input_items,
                context=ctx,
                hooks=hooks,
                run_config=run_config,
                max_turns=MAX_ORCHESTRATOR_TURNS,
            )
            if result.final_output is not None:
                final_text = str(result.final_output).strip()
            if (
                not ctx.pending_decision
                and not ctx.pending_approval
                and not ctx.cutoff_hit
                and (ctx.latest_cart or cart).get("lines")
                and _FALSE_REVIEW_RE.search(final_text or "")
            ):
                retry = await Runner.run(
                    orchestrator,
                    [
                        *input_items,
                        {"role": "assistant", "content": final_text or ""},
                        {
                            "role": "user",
                            "content": (
                                "No review card was staged in this turn because delegate_order_agent was not called. "
                                "Call delegate_order_agent now to run mcp_preview_order if the user wants checkout/review, "
                                "or answer accurately without claiming a review card is shown."
                            ),
                        },
                    ],
                    context=ctx,
                    hooks=hooks,
                    run_config=run_config,
                    max_turns=4,
                )
                if retry.final_output is not None:
                    final_text = str(retry.final_output).strip()
    except (MaxTurnsExceeded, BudgetCutoffError, TimeoutError) as exc:
        ctx.cutoff_hit = True
        ctx.add_trace("cutoff", False, type(exc).__name__)
        if ctx.limit_note:
            final_text = ctx.limit_note
        elif ctx.latest_choices:
            final_text = "Here are the closest matching options before reaching the step limit."
        elif ctx.cart_mutated:
            final_text = "Updated your cart."
        else:
            final_text = (
                "That request required too many steps to complete in one go. "
                "Could you break it down or narrow what you're looking for?"
            )

    if ctx.limit_updated:
        state["limit_updated"] = True

    allowed_dishes = {c["id"] for c in (ctx.latest_choices or []) if "id" in c}
    allowed_stores = {s["id"] for s in (ctx.latest_restaurants or []) if "id" in s} | set(
        ctx.seen_store_ids
    )
    for c in ctx.latest_choices or []:
        if c.get("restaurant_id"):
            allowed_stores.add(c["restaurant_id"])
    latest_cart_obj = ctx.latest_cart or cart
    for line in latest_cart_obj.get("lines") or []:
        if "id" in line:
            allowed_dishes.add(line["id"])
    if isinstance(latest_cart_obj.get("restaurant"), dict):
        allowed_stores.add(latest_cart_obj["restaurant"]["id"])
    state["_metrics"] = {
        "llm_calls": ctx.llm_calls,
        "prompt_tokens": ctx.prompt_tokens,
        "completion_tokens": ctx.completion_tokens,
        "cutoff_hit": ctx.cutoff_hit,
        "subagents": ctx.subagents_used,
        "allowed_dish_ids": sorted(allowed_dishes),
        "allowed_store_ids": sorted(allowed_stores),
    }

    final_text = (final_text or "").replace("**", "")
    if not final_text:
        final_text = ctx.limit_note or "How can I help with your food order?"

    if ctx.approval_action == "confirm":
        return final_text

    if ctx.pending_decision and ctx.pending_review:
        decision = _decision_from_spec(ctx.pending_decision)
        prompt_msg = prompt_fn(state, decision, ctx.pending_review)
        state["_staged_new_prompt"] = True
        if ctx.cart_mutated:
            state["choices"] = []
        if _FALSE_COMPLETION_RE.search(final_text):
            return _grounded_review_prompt(ctx.pending_decision, ctx.pending_review)
        return final_text or prompt_msg

    if (
        not state.get("order_id")
        and not ctx.tracked_order
        and _FALSE_COMPLETION_RE.search(final_text)
    ):
        has_items = bool((ctx.latest_cart or cart).get("lines"))
        if has_items:
            final_text = (
                "Your order has not been placed yet—your cart still has items ready for checkout. "
                "Ask me to review your order when you want to place it."
            )
        else:
            final_text = (
                "No order has been placed in this conversation yet. "
                "Add dishes to your cart first, then ask to review your order."
            )
    elif (
        not ctx.pending_decision
        and not ctx.pending_approval
        and _FALSE_REVIEW_RE.search(final_text)
    ):
        final_text = "No review card is active yet. Ask me to review your order when you're ready to see the checkout card."

    if (
        (ctx.cart_mutated or ctx.cart_viewed)
        and not ctx.sections
        and not ctx.latest_choices
        and not ctx.latest_restaurants
    ):
        latest_cart = ctx.latest_cart or cart
        payload: dict[str, Any] = {
            "cart": latest_cart,
            "message": final_text,
        }
        if ctx.blocking_reasons:
            payload["blocking_reasons"] = ctx.blocking_reasons
        return payload

    if ctx.sections and len(ctx.sections) >= 2:
        payload: dict[str, Any] = {
            "sections": ctx.sections,
            "choices": ctx.latest_choices or [],
            "meal_period": ctx.meal_period,
            "message": final_text,
            "display_mode": ctx.display_mode,
            "constraints": (ctx.latest_cart or cart).get("constraints") or {},
        }
        if ctx.sections:
            payload["is_menu"] = bool(ctx.sections[0].get("is_menu"))
            payload["is_continuation"] = bool(ctx.sections[0].get("is_continuation"))
        if ctx.latest_restaurants and ctx.display_mode in ("restaurants", "both"):
            payload["restaurants"] = ctx.latest_restaurants
        return payload

    if ctx.latest_choices or ctx.latest_restaurants:
        payload = {
            "choices": (
                [] if ctx.display_mode == "restaurants" else (ctx.latest_choices or [])
            ),
            "has_more": ctx.has_more,
            "next_cursor": ctx.next_cursor,
            "meal_period": ctx.meal_period,
            "message": final_text,
            "display_mode": ctx.display_mode,
            "constraints": (ctx.latest_cart or cart).get("constraints") or {},
        }
        if ctx.sections:
            payload["is_menu"] = bool(ctx.sections[0].get("is_menu"))
            payload["is_continuation"] = bool(ctx.sections[0].get("is_continuation"))
        if ctx.latest_restaurants and ctx.display_mode in ("restaurants", "both"):
            payload["restaurants"] = ctx.latest_restaurants
        return payload

    if ctx.tracked_order:
        return {**ctx.tracked_order, "message": final_text}

    if ctx.existing_order_notice:
        return {**ctx.existing_order_notice, "message": final_text}

    return final_text
