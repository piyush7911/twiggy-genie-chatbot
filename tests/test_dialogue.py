"""Multi-turn approval, safety review, and history tests via OpenAI Agents SDK."""

from agent_helpers import ScriptedAgentModel, agent_role, conversation, text_msg, tool_call
from app.genie.llm import reset_test_model, set_test_model


def _has_out(items: list) -> bool:
    return any(isinstance(i, dict) and i.get("type") == "function_call_output" for i in items)


def test_group_meal_approval(client, loopback):
    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        if role == "orchestrator":
            if not _has_out(items):
                return tool_call(
                    "delegate_catalog_agent", input="Plan 2-diner jain and veg meal"
                )
            return text_msg("Please review and confirm your group meal selection.")
        if role == "catalog":
            if not _has_out(items):
                return tool_call(
                    "mcp_propose_multi_diner_meal",
                    slots=[{"diet": "jain"}, {"diet": "veg"}],
                    distinct=True,
                )
            return text_msg("Multi-diner proposal staged for approval.")
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Pune", diet="veg", allergens=[], budget=1500))
        result = send(text="Suggest a meal for two diners")
        prompt = result["prompt"]
        assert prompt["action"] == "apply_meal"
        assert not client.get("/api/cart").json()["cart"]["lines"]
        send(button="rendered", reply_to_prompt_id=prompt["id"])
        applied = send(button="confirm", reply_to_prompt_id=prompt["id"])
        assert applied["reply"]["cart"]["quantity"] == 2
        assert "order_id" not in applied
    finally:
        reset_test_model(tok)


def test_unverified_allergy(client, loopback):
    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        if role == "orchestrator":
            return (
                tool_call("delegate_safety_agent", input="User has sesame allergy")
                if not _has_out(items)
                else text_msg("Sesame cannot be verified automatically; safety review marked.")
            )
        if role == "safety":
            return (
                tool_call("mcp_restrict_cart_safety", safety_review_required=True)
                if not _has_out(items)
                else text_msg("Marked SAFETY_REVIEW_REQUIRED.")
            )
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Bengaluru", diet="veg", allergens=[]))
        send(text="I am allergic to sesame")
        assert "SAFETY_REVIEW_REQUIRED" in client.get("/api/cart").json()["blocking_reasons"]
    finally:
        reset_test_model(tok)


def test_history(client, loopback):
    send = conversation(client, dict(city="Bengaluru", diet="veg", allergens=[]))
    for _ in range(51):
        result = send(button="view")
    path = "/api/chat/" + result["id"] + "/history"
    recent = client.get(path).json()
    assert len(recent) == 50
    assert client.get(path + "?before=2").json()[0]["revision"] == 1
    client.cookies.clear()
    assert client.get(path).status_code == 401


def test_review_edit_and_replace(client, loopback):
    step = {"turn": 0}

    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        has_out = _has_out(items)
        if role == "orchestrator":
            if has_out:
                return text_msg("Done.")
            step["turn"] += 1
            if step["turn"] == 1:
                return tool_call(
                    "delegate_catalog_agent", input="Spicy veg no peanuts <=300 30m"
                )
            if step["turn"] == 2:
                return tool_call("delegate_cart_agent", input="Add D2114")
            if step["turn"] == 3:
                return tool_call("delegate_order_agent", input="Preview order")
            if step["turn"] == 4:
                return tool_call("delegate_cart_agent", input="Swap D2114 for D2101")
            return tool_call("delegate_order_agent", input="Preview order")
        if role == "catalog":
            return (
                tool_call(
                    "mcp_search_restaurants",
                    max_total_inr=300,
                    strict_under=True,
                    max_eta_minutes=30,
                    min_spice=4,
                    diet="veg",
                    exclude_allergens=["peanut"],
                )
                if not has_out
                else text_msg("Found D2114.")
            )
        if role == "cart":
            if step["turn"] == 2:
                return (
                    tool_call(
                        "mcp_add_or_edit_cart", operation="add", dish_id="D2114", quantity=1
                    )
                    if not has_out
                    else text_msg("Added D2114.")
                )
            return (
                tool_call(
                    "mcp_add_or_edit_cart",
                    operation="swap",
                    dish_id="D2101",
                    replace_dish_id="D2114",
                )
                if not has_out
                else text_msg("Swapped to D2101.")
            )
        if role == "order":
            return (
                tool_call("mcp_preview_order")
                if not has_out
                else text_msg("Please review and confirm your order.")
            )
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Bengaluru", diet="veg", allergens=[]))
        choices = send(text="Spicy veg, no peanuts, under ₹300 in 30 minutes.")
        assert choices["choices"][0]["id"] == "D2114"
        send(text="First one, order it.")
        first_preview = send(text="Review my order.")
        assert first_preview["prompt"]["quote"]["total_paise"] == 27200
        send(text="Swap to something milder.")
        prompt = send(text="Review again.")["prompt"]
        assert prompt["quote"]["eta_minutes"] == 25
        send(button="rendered", reply_to_prompt_id=prompt["id"])
        placed = send(button="confirm", reply_to_prompt_id=prompt["id"])
        assert placed["reply"]["status"] == "PLACED"
        client.cookies.clear()
    finally:
        reset_test_model(tok)


def test_text_confirm_phrase(client, loopback):
    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        has_out = _has_out(items)
        if role == "orchestrator":
            if has_out:
                return text_msg("Ready for review.")
            text = str(items[-1].get("content", "")) if isinstance(items[-1], dict) else ""
            if "add" in text.lower():
                return tool_call("delegate_cart_agent", input=text)
            return tool_call("delegate_order_agent", input=text)
        if role == "cart":
            return (
                tool_call("mcp_add_or_edit_cart", operation="add", dish_id="D0001")
                if not has_out
                else text_msg("Added D0001.")
            )
        if role == "order":
            return (
                tool_call("mcp_preview_order")
                if not has_out
                else text_msg("Please review and confirm.")
            )
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Bengaluru", diet="veg", allergens=[]))
        send(text="Add D0001")
        prompt = send(text="Review my order")["prompt"]
        send(button="rendered", reply_to_prompt_id=prompt["id"])
        placed = send(text="i confirm", reply_to_prompt_id=prompt["id"])
        assert placed["reply"]["status"] == "PLACED"
        client.cookies.clear()
    finally:
        reset_test_model(tok)


def test_card_vs_text_responses(client, loopback):
    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        has_out = _has_out(items)
        if role == "orchestrator":
            if has_out:
                return text_msg("Here is what you asked for.")
            text = (
                str(items[-1].get("content", "")) if isinstance(items[-1], dict) else ""
            ).lower()
            if "budget" in text:
                return text_msg("Your account budget is ₹1000.")
            if "cart" in text:
                return tool_call("delegate_cart_agent", input=text)
            return tool_call("delegate_catalog_agent", input=text)
        if role == "catalog":
            return (
                tool_call("mcp_search_restaurants", query="dosa", result_limit=3)
                if not has_out
                else text_msg("Found dosa options.")
            )
        if role == "cart":
            return tool_call("mcp_view_cart") if not has_out else text_msg("Here is your cart.")
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Bengaluru", diet="veg", allergens=[]))
        text_only = send(text="What is my budget?")
        assert isinstance(text_only["reply"], str) and not text_only.get("choices")

        cards = send(text="Recommend dosa")
        assert cards.get("choices") and isinstance(cards["reply"], dict)
        assert cards["reply"].get("restaurants")

        cart_view = send(text="Show my cart")
        assert isinstance(cart_view["reply"], dict) and "cart" in cart_view["reply"]
        client.cookies.clear()
    finally:
        reset_test_model(tok)


def test_natural_language_confirm_and_decline(client, loopback):
    seen_approval_tool = []

    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        has_out = _has_out(items)
        tool_names = [getattr(t, "name", "") for t in tools]
        if role == "orchestrator":
            if has_out:
                return text_msg("Updated as requested.")
            text = (
                str(items[-1].get("content", "")) if isinstance(items[-1], dict) else ""
            ).lower()
            seen_approval_tool.append("confirm_pending_prompt" in tool_names)
            if "confirm_pending_prompt" in tool_names:
                if "no " in text or "don't" in text:
                    return tool_call("confirm_pending_prompt", approve=False)
                return tool_call("confirm_pending_prompt", approve=True)
            if "add" in text:
                return tool_call("delegate_cart_agent", input=text)
            if "review" in text:
                return tool_call("delegate_order_agent", input=text)
            return text_msg("No active review card to confirm.")
        if role == "cart":
            return (
                tool_call("mcp_add_or_edit_cart", operation="add", dish_id="D0001")
                if not has_out
                else text_msg("Added D0001.")
            )
        if role == "order":
            return (
                tool_call("mcp_preview_order")
                if not has_out
                else text_msg("Please review and confirm.")
            )
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Bengaluru", diet="veg", allergens=[]))
        send(text="Add D0001")

        # Attempting natural confirmation before UI renders cannot confirm or place.
        p1 = send(text="Review my order")["prompt"]
        blocked = send(text="I confirm my order", reply_to_prompt_id=p1["id"])
        assert seen_approval_tool[-1] is False
        assert "order_id" not in blocked

        # Declining in natural language after render clears the prompt and keeps cart intact.
        p2 = send(text="Review my order")["prompt"]
        send(button="rendered", reply_to_prompt_id=p2["id"])
        declined = send(text="no don't order", reply_to_prompt_id=p2["id"])
        assert seen_approval_tool[-1] is True
        assert "prompt" not in declined
        assert "order_id" not in declined
        assert client.get("/api/cart").json()["cart"]["quantity"] == 1

        # Confirming in natural language after render executes placement via MCP.
        p3 = send(text="Review my order")["prompt"]
        send(button="rendered", reply_to_prompt_id=p3["id"])
        placed = send(text="I confirm my order", reply_to_prompt_id=p3["id"])
        assert placed["reply"]["status"] == "PLACED"
        assert placed.get("order_id")
        client.cookies.clear()
    finally:
        reset_test_model(tok)


def test_natural_language_double_approval(client, loopback):
    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        has_out = _has_out(items)
        tool_names = [getattr(t, "name", "") for t in tools]
        if role == "orchestrator":
            if has_out:
                return text_msg("Processed.")
            text = (
                str(items[-1].get("content", "")) if isinstance(items[-1], dict) else ""
            ).lower()
            if "confirm_pending_prompt" in tool_names:
                return tool_call("confirm_pending_prompt", approve=True)
            if "add" in text:
                return tool_call("delegate_cart_agent", input=text)
            return tool_call("delegate_order_agent", input=text)
        if role == "cart":
            return (
                tool_call("mcp_add_or_edit_cart", operation="add", dish_id="D0001", quantity=6)
                if not has_out
                else text_msg("Added 6 items.")
            )
        if role == "order":
            return (
                tool_call("mcp_preview_order")
                if not has_out
                else text_msg("Please review and confirm.")
            )
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(
            client, dict(city="Bengaluru", diet="veg", allergens=[], budget=3000)
        )
        send(text="Add 6 of D0001")
        p1 = send(text="Review my order")["prompt"]
        assert p1["stage"] == 1
        send(button="rendered", reply_to_prompt_id=p1["id"])

        stage2 = send(text="yes order it", reply_to_prompt_id=p1["id"])
        p2 = stage2["prompt"]
        assert p2["stage"] == 2
        assert p2["id"] != p1["id"]
        assert "order_id" not in stage2

        send(button="rendered", reply_to_prompt_id=p2["id"])
        placed = send(
            text="proceed and confirm my high value order", reply_to_prompt_id=p2["id"]
        )
        assert placed["reply"]["status"] == "PLACED"
        client.cookies.clear()
    finally:
        reset_test_model(tok)


def test_hallucinated_order_confirmation_suppressed(client, loopback):
    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        has_out = _has_out(items)
        if role == "orchestrator":
            if has_out:
                return text_msg("Your order is confirmed! Order placed: 1x D0001.")
            text = (
                str(items[-1].get("content", "")) if isinstance(items[-1], dict) else ""
            ).lower()
            if "add" in text:
                return tool_call("delegate_cart_agent", input=text)
            if "checkout" in text:
                return tool_call("delegate_order_agent", input=text)
            return text_msg("Your order is already placed!")
        if role == "cart":
            return (
                tool_call("mcp_add_or_edit_cart", operation="add", dish_id="D0001")
                if not has_out
                else text_msg("Added.")
            )
        if role == "order":
            return (
                tool_call("mcp_preview_order")
                if not has_out
                else text_msg("Your order is confirmed! Order placed.")
            )
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Bengaluru", diet="veg", allergens=[]))
        send(text="Add D0001")
        staged = send(text="checkout")
        assert staged["prompt"]["stage"] == 1
        assert "order is confirmed" not in staged["reply"].lower()
        assert "ready below" in staged["reply"].lower()

        unplaced = send(text="place this order")
        assert "already placed" not in unplaced["reply"].lower()
        assert "not been placed yet" in unplaced["reply"].lower()
        client.cookies.clear()
    finally:
        reset_test_model(tok)
