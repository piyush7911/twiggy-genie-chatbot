"""End-to-end tests for the OpenAI Agents SDK Orchestrator, Subagents, Memory, and Hooks."""

import json

from agent_helpers import ScriptedAgentModel, agent_role, conversation, text_msg, tool_call
from app.genie.hooks import MAX_MCP_CALLS_PER_TURN
from app.genie.llm import reset_test_model, set_test_model
from app.settings import settings


def _has_tool_output(items: list) -> list[dict]:
    outputs = []
    for item in items:
        if isinstance(item, dict) and item.get("type") == "function_call_output":
            raw = item["output"]
            try:
                parsed = json.loads(raw)
                outputs.append(parsed if isinstance(parsed, dict) else {"text": raw})
            except ValueError:
                outputs.append({"text": raw})
    return outputs


def test_off_topic_handled_by_orchestrator_and_preserves_user_bubble(client, loopback):
    def handler(sys_text, items, tools):
        assert agent_role(sys_text) == "orchestrator"
        return text_msg(
            "I can help with food orders, menus, cart edits, and order tracking. What would you like to order?"
        )

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Pune", diet="nonveg", allergens=[], budget=1000))
        state = send(text="What is the capital of France?")
        assert "food orders" in state["reply"].lower()
        assert not [
            e
            for e in state["events"]
            if e["type"] == "tool.started" and e["payload"]["name"] != "view_cart"
        ]
        history = client.get(f"/api/chat/{state['id']}/history").json()
        assert history[0]["text"] == "What is the capital of France?"
    finally:
        reset_test_model(tok)


def test_multi_subagent_limit_update_and_sweet_retry_in_one_turn(client, loopback):
    model_turns = {"orchestrator": 0, "cart": 0, "catalog": 0}

    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        if role == "orchestrator":
            step = model_turns["orchestrator"]
            model_turns["orchestrator"] += 1
            if step == 0:
                return tool_call("delegate_cart_agent", input="Set chat budget to 500")
            if step == 1:
                return tool_call(
                    "delegate_catalog_agent",
                    input="Find something sweet under this chat budget",
                )
            return text_msg(
                "Updated chat budget to ₹500 and found Desserts in Pune under ₹500."
            )
        if role == "cart":
            step = model_turns["cart"]
            model_turns["cart"] += 1
            if step == 0:
                return tool_call("set_session_limits", budget_inr=500)
            return text_msg("Chat budget updated to ₹500.")
        if role == "catalog":
            step = model_turns["catalog"]
            model_turns["catalog"] += 1
            if step == 0:
                return tool_call("mcp_search_restaurants", query="sweet")
            if step == 1:
                outs = _has_tool_output(items)
                assert outs[-1]["count"] == 0
                return tool_call("mcp_search_restaurants", cuisine="Desserts")
            return text_msg("Found 3 dessert options in Pune under ₹500.")
        raise AssertionError(f"Unexpected role {role}")

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Pune", diet="nonveg", allergens=[], budget=1000))
        state = send(text="Set my budget to 500 and find something sweet")
        choices = state["reply"]["choices"]
        assert len(choices) == 3
        assert all(c["unit_paise"] <= 50000 for c in choices)
        cart = client.get("/api/cart").json()["cart"]
        assert cart["constraints"]["budget"] == 500
        tool_names = [
            e["payload"]["name"] for e in state["events"] if e["type"] == "tool.finished"
        ]
        assert "delegate_cart_agent" in tool_names
        assert "delegate_catalog_agent" in tool_names
        assert "session_limits" in tool_names
        assert "search_restaurants" in tool_names
    finally:
        reset_test_model(tok)


def test_plural_dessert_search_succeeds_directly_in_catalog(client, loopback):
    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        outs = _has_tool_output(items)
        if role == "orchestrator":
            if not outs:
                return tool_call(
                    "delegate_catalog_agent", input="Find dessert in Pune under 200"
                )
            return text_msg("Here are open dessert options under ₹200 in Pune.")
        if role == "catalog":
            if not outs:
                return tool_call("mcp_search_restaurants", query="dessert", max_total_inr=200)
            assert outs[-1]["count"] == 3
            return text_msg("Found 3 desserts under ₹200.")
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Pune", diet="nonveg", allergens=[], budget=200))
        state = send(text="I want to order something sweet.")
        assert len(state["reply"]["choices"]) == 3
        assert all(c["unit_paise"] <= 20000 for c in state["reply"]["choices"])
    finally:
        reset_test_model(tok)


def test_episodic_memory_passed_across_turns_and_tool_cutoff_recovers_cleanly(client, loopback):
    seen_inputs: list[list] = []
    loop_count = {"n": 0}

    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        if role == "orchestrator":
            seen_inputs.append(items)
            outs = _has_tool_output(items)
            if not outs:
                last_user = next(
                    (
                        i["content"]
                        for i in reversed(items)
                        if isinstance(i, dict) and i.get("role") == "user"
                    ),
                    "",
                )
                if "loop" in str(last_user):
                    return tool_call("delegate_catalog_agent", input="keep searching forever")
                return text_msg("First turn remembered.")
            return text_msg("Completed with cutoff handling.")
        if role == "catalog":
            loop_count["n"] += 1
            return tool_call("mcp_search_restaurants", query=f"nonexistent{loop_count['n']}")
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Pune", diet="nonveg", allergens=[], budget=500))
        send(text="Remember I prefer mild food.")
        state = send(text="trigger tool loop")
        # Turn 2 received turn 1 user & assistant messages via episodic history.
        assert any(
            isinstance(item, dict)
            and "Remember I prefer mild food." in str(item.get("content", ""))
            for item in seen_inputs[-1]
        )
        assert isinstance(state["reply"], str) and state["reply"]
        mcp_searches = [
            e
            for e in state["events"]
            if e["type"] == "tool.finished" and e["payload"]["name"] == "search_restaurants"
        ]
        assert len(mcp_searches) <= MAX_MCP_CALLS_PER_TURN
    finally:
        reset_test_model(tok)
        _ = settings


def test_scoped_sweet_limit_keeps_spicy_unrestricted_and_returns_two_sections(client, loopback):
    step = {"orch": 0, "cart": 0, "cat": 0}

    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        if role == "orchestrator":
            i = step["orch"]
            step["orch"] += 1
            if i == 0:
                return tool_call("delegate_cart_agent", input="Set ₹200 rule for Desserts only")
            if i == 1:
                return tool_call("delegate_catalog_agent", input="Search Desserts and Spicy")
            return text_msg("Here are both Sweets under ₹200 and Spicy picks.")
        if role == "cart":
            i = step["cart"]
            step["cart"] += 1
            if i == 0:
                return tool_call(
                    "set_session_limits",
                    scoped_rules=[
                        {"scope_type": "cuisine", "targets": ["Desserts"], "max_total_inr": 200}
                    ],
                )
            return text_msg("Scoped rule saved.")
        if role == "catalog":
            i = step["cat"]
            step["cat"] += 1
            if i == 0:
                return tool_call(
                    "mcp_search_restaurants",
                    cuisine="Desserts",
                    section_title="Sweets (≤ ₹200)",
                    result_limit=3,
                )
            if i == 1:
                return tool_call(
                    "mcp_search_restaurants",
                    min_spice=4,
                    section_title="Spicy dishes",
                    result_limit=3,
                )
            return text_msg("Found both sections.")
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Pune", diet="nonveg", allergens=[], budget=1000))
        state = send(text="I have budget 200 for sweet and no budget for spicy")
        sections = state["reply"]["sections"]
        assert len(sections) == 2
        assert sections[0]["title"] == "Sweets (≤ ₹200)"
        assert all(c["unit_paise"] <= 20000 for c in sections[0]["choices"])
        assert sections[1]["title"] == "Spicy dishes"
        assert all(c["spice_level"] >= 4 for c in sections[1]["choices"])

        # Overall order budget stayed ₹1000 while scoped Desserts rule is active.
        cart = client.get("/api/cart").json()["cart"]
        assert cart["constraints"]["budget"] == 1000
        assert cart["constraints"]["rules"][0]["max_total"] == 200

        # Enforced in code: 2x ₹151 = ₹302 Desserts fails SCOPED_BUDGET_EXCEEDED even within ₹1000 order budget.
        sweet_id = sections[0]["choices"][0]["id"]
        headers = {
            "origin": settings.public_origin,
            "x-csrf-token": client.get("/api/me").json()["csrf_token"],
        }
        over = client.post(
            "/api/cart/items", headers=headers, json={"dish_id": sweet_id, "quantity": 3}
        )
        assert over.status_code == 409
        assert over.json()["code"] == "SCOPED_BUDGET_EXCEEDED"
    finally:
        reset_test_model(tok)


def test_dynamic_result_limit_returns_ten_dishes_and_has_more(client, loopback):
    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        outs = _has_tool_output(items)
        if role == "orchestrator":
            return (
                tool_call("delegate_catalog_agent", input="Show 10 desserts in Pune")
                if not outs
                else text_msg("Showing 10 desserts.")
            )
        if role == "catalog":
            return (
                tool_call(
                    "mcp_search_restaurants",
                    cuisine="Desserts",
                    result_limit=10,
                    section_title="Desserts",
                )
                if not outs
                else text_msg("Returned 10 desserts.")
            )
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Pune", diet="nonveg", allergens=[], budget=1000))
        state = send(text="Show me 10 desserts")
        assert len(state["reply"]["choices"]) == 10
        assert state["reply"]["has_more"] is True
        assert state["reply"]["next_cursor"] == "10"
    finally:
        reset_test_model(tok)


def test_user_taste_memory_and_catalog_personalization(client, loopback):
    taste_seen = {}

    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        outs = _has_tool_output(items)
        if role == "orchestrator":
            if "taste_memory" in sys_text:
                taste_seen["snapshot"] = sys_text
            if not outs:
                last_user = next(
                    (
                        i["content"]
                        for i in reversed(items)
                        if isinstance(i, dict) and i.get("role") == "user"
                    ),
                    "",
                )
                if "remember" in str(last_user).lower():
                    return tool_call(
                        "delegate_cart_agent",
                        input="Remember user likes Desserts and dislikes Seafood",
                    )
                return tool_call("delegate_catalog_agent", input="Suggest dishes")
            return text_msg("Personalized recommendations ready.")
        if role == "cart":
            return (
                tool_call(
                    "update_taste_memory",
                    add_liked_cuisines=["Desserts"],
                    add_dislikes=["Seafood"],
                )
                if not outs
                else text_msg("Taste memory updated.")
            )
        if role == "catalog":
            return (
                tool_call("mcp_search_restaurants", result_limit=5, section_title="For you")
                if not outs
                else text_msg("Found top dishes.")
            )
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(
            client,
            dict(
                city="Pune",
                diet="nonveg",
                allergens=[],
                budget=1000,
                liked_cuisines=["South Indian"],
                likes=["dosa"],
                dislikes=["fish"],
            ),
        )
        send(text="Please remember I like Desserts and dislike Seafood")
        me = client.get("/api/me").json()["profile"]
        assert "Desserts" in me["liked_cuisines"]
        assert "South Indian" in me["liked_cuisines"]
        assert "Seafood" in me["dislikes"]

        rec = send(text="Suggest something good")
        assert rec["reply"]["choices"]
        assert '"Desserts"' in taste_seen["snapshot"]
        assert '"Seafood"' in taste_seen["snapshot"]
    finally:
        reset_test_model(tok)


def test_empty_city_diagnosis_and_restaurant_both_mode(client, loopback):
    seen_diag = {}
    mode = {"val": "both", "query": "Seafood"}

    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        outs = _has_tool_output(items)
        if role == "orchestrator":
            return (
                tool_call("delegate_catalog_agent", input=f"search {mode['query']}")
                if not outs
                else text_msg("Done.")
            )
        if role == "catalog":
            if outs:
                if outs[-1].get("diagnosis"):
                    seen_diag["data"] = outs[-1]["diagnosis"]
                return text_msg("Checked.")
            return tool_call(
                "mcp_search_restaurants",
                query=mode["query"],
                display_mode=mode["val"],
                result_limit=3,
            )
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Pune", diet="nonveg", allergens=[], budget=1000))
        send(text="i want to eat seafood")
        assert seen_diag["data"]["reason"] == "unavailable_in_city"
        assert "Mumbai" in seen_diag["data"]["available_cities"]

        mode["query"] = "dosa"
        mode["val"] = "both"
        both = send(text="dosa")
        assert both["reply"]["choices"] and both["reply"]["restaurants"]

        mode["val"] = "restaurants"
        only_stores = send(text="best dosa restaurants")
        assert only_stores["reply"]["restaurants"] and not only_stores["reply"]["choices"]
    finally:
        reset_test_model(tok)


def test_budget_exceeded_warning_and_explicit_override(client, loopback):
    stage = {"n": 0}
    warned = {}

    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        outs = _has_tool_output(items)
        if role == "orchestrator":
            if not outs:
                stage["n"] += 1
                return tool_call("delegate_cart_agent", input=f"stage {stage['n']}")
            return text_msg("Cart updated or warned.")
        if role == "cart":
            if outs:
                if stage["n"] == 1:
                    warned["out"] = outs[-1]
                return text_msg("Handled.")
            if stage["n"] == 1:
                return tool_call(
                    "mcp_add_or_edit_cart", operation="add", dish_id="D0559", quantity=3
                )
            return tool_call(
                "override_chat_budget_and_add",
                dish_id="D0559",
                quantity=3,
                chat_budget_inr=300,
                operation="add",
            )
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Pune", diet="nonveg", allergens=[], budget=200))
        send(text="Add 3 of Gulab Jamun")
        assert warned["out"]["ok"] is False and warned["out"]["code"] == "BUDGET_EXCEEDED"
        assert client.get("/api/cart").json()["cart"]["quantity"] == 0

        after = send(text="Still place the order anyway")
        assert after["reply"]["cart"]["quantity"] == 3
        assert client.get("/api/me").json()["profile"]["budget"] == 200
    finally:
        reset_test_model(tok)


def test_show_more_pagination_advances_cursor_and_stops_when_exhausted(client, loopback):
    turn_idx = {"n": 0}
    seen_pages = []

    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        outs = _has_tool_output(items)
        if role == "orchestrator":
            if not outs:
                turn_idx["n"] += 1
                return tool_call("delegate_catalog_agent", input=f"page {turn_idx['n']}")
            return text_msg("Listed results.")
        if role == "catalog":
            if outs:
                seen_pages.append(outs[-1])
                return text_msg("Done.")
            if turn_idx["n"] == 1:
                return tool_call("mcp_search_restaurants", cuisine="Desserts", result_limit=3)
            if turn_idx["n"] == 2:
                return tool_call("mcp_search_restaurants", paginate_previous=True)
            if turn_idx["n"] == 3:
                return tool_call(
                    "mcp_search_restaurants", paginate_previous=True, result_limit=5
                )
            if turn_idx["n"] == 4:
                return tool_call(
                    "mcp_search_restaurants",
                    query="Rasmalai",
                    max_total_inr=130,
                    result_limit=15,
                )
            return tool_call("mcp_search_restaurants", paginate_previous=True)
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Pune", diet="veg", allergens=[], budget=1000))
        first = send(text="Suggest something sweet")
        first_ids = [d["id"] for d in first["reply"]["choices"]]
        first_stores = [r["id"] for r in (first["reply"].get("restaurants") or [])]
        assert len(first_ids) == 3
        assert len(first_stores) == 3
        assert first["reply"].get("has_more") is True

        second = send(text="Show more options")
        second_ids = [d["id"] for d in second["reply"]["choices"]]
        second_stores = [r["id"] for r in (second["reply"].get("restaurants") or [])]
        assert len(second_ids) == 3
        assert not (set(first_ids) & set(second_ids))
        assert len(second_stores) == 1
        assert not (set(first_stores) & set(second_stores))
        assert second["reply"]["is_continuation"] is True

        third = send(text="Suggest me 5 more options")
        third_ids = [d["id"] for d in third["reply"]["choices"]]
        assert len(third_ids) == 5
        assert not (set(first_ids + second_ids) & set(third_ids))
        assert not (third["reply"].get("restaurants") or [])

        # Narrow search (`Rasmalai`) fits within 15 items; calling Show more immediately stops cleanly.
        fourth = send(text="Show Rasmalai options")
        assert fourth["reply"].get("has_more") is False
        done = send(text="Show more options")
        assert seen_pages[-1]["count"] == 0
        assert seen_pages[-1]["has_more"] is False
        assert "choices" not in done["reply"] or not done["reply"]["choices"]
    finally:
        reset_test_model(tok)
