"""Core chat lifecycle, approval prompts, abort recovery, OpenAI config, and clear-cart tests."""

import json
from uuid import uuid4

from agent_helpers import ScriptedAgentModel, agent_role, conversation, text_msg, tool_call
from app.genie.llm import get_agent_model, reset_test_model, set_test_model
from app.settings import settings
from pydantic import SecretStr


def test_chat(client, loopback):
    client.cookies.clear()
    account = {
        "email": "demo@example.com",
        "password": "testing-only-123",
        "profile": {"city": "Mumbai", "diet": "veg", "allergens": []},
    }
    response = client.post("/api/auth/signup", json=account)
    headers = {
        "origin": settings.public_origin,
        "x-csrf-token": response.json()["csrf_token"],
    }
    assert client.post("/api/me/tokens").status_code == 403
    assert (
        client.patch("/api/me", headers=headers, json={"city": "Bengaluru"}).status_code == 200
    )
    assert (
        client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001"}).status_code
        == 200
    )
    state = {"revision": 0}

    def turn(button):
        payload = dict(
            conversation_id=state.get("id"),
            client_turn_id=uuid4().hex,
            expected_revision=state["revision"],
            button=button,
            reply_to_prompt_id=state.get("prompt", {}).get("id"),
        )
        res = client.post("/api/chat/turns", headers=headers, json=payload)
        assert res.status_code == 200, res.text
        events = [json.loads(s[6:]) for s in res.text.splitlines() if s.startswith("data: ")]
        cid = events[0]["payload"]["conversation_id"]
        state.clear()
        state.update(client.get("/api/chat/" + cid, headers=headers).json())
        assert [e["sequence"] for e in events] == list(range(1, len(events) + 1))
        assert events[-1]["type"] == "turn.finished"
        assert [e["payload"]["reply"] for e in events if e["type"] == "reply.delta"] == [
            state["reply"]
        ]
        assert "running_turn" not in state
        assert "TURN_UNAVAILABLE" not in res.text, res.text
        assert "confirmation_id" not in res.text

    turn("preview")
    assert state["prompt"]["stage"] == 1
    turn("rendered")
    turn("confirm")
    assert state["reply"]["status"] == "PLACED"
    turn("track")
    turn("cancel")
    turn("rendered")
    turn("confirm")
    assert state["reply"]["status"] == "CANCELLED"
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/me").status_code == 401


def test_double_approval(client, loopback):
    client.cookies.clear()
    account = dict(
        email=uuid4().hex + "@example.org",
        password=uuid4().hex,
        profile=dict(city="Bengaluru", diet="veg", allergens=[], budget=3000),
    )
    signup = client.post("/api/auth/signup", json=account)
    headers = {"origin": settings.public_origin, "x-csrf-token": signup.json()["csrf_token"]}
    add = client.post(
        "/api/cart/items", json=dict(dish_id="D0001", quantity=6), headers=headers
    )
    assert add.status_code == 200
    state = {}

    def send(button, expected=200, prompt_id=None):
        data = dict(
            client_turn_id=uuid4().hex,
            expected_revision=state.get("revision", 0),
            conversation_id=state.get("id"),
            button=button,
            reply_to_prompt_id=prompt_id or state.get("prompt", {}).get("id"),
        )
        res = client.post("/api/chat/turns", headers=headers, json=data)
        assert res.status_code == expected, res.text
        if expected != 200:
            return
        cid = client.get("/api/me").json()["conversation_id"]
        state.clear()
        state.update(client.get("/api/chat/" + cid).json())
        assert "challenge_id" not in res.text

    send("preview")
    first = state["prompt"]["id"]
    send("confirm", 409)
    send("rendered")
    send("confirm")
    assert "order_id" not in state and state["prompt"]["stage"] == 2
    assert state["prompt"]["id"] != first
    send("confirm", 409, first)
    send("confirm", 409)
    send("rendered")
    send("confirm")
    assert state["reply"]["status"] == "PLACED"
    client.cookies.clear()


def test_failed_commit_never_streams_an_answer(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from app.api import chat

    async def fail(*args):
        raise RuntimeError("turn invalidated")

    monkeypatch.setattr(chat, "finish", fail)

    async def fake_respond(*args):
        return "uncommitted"

    monkeypatch.setattr(chat, "respond", fake_respond)

    async def _run():
        queue = asyncio.Queue()
        turn = SimpleNamespace(client_turn_id="abc", text=None, button="view")
        await chat.run_turn("key", turn, "tok", {"id": "thread"}, queue)
        # Verify failure prevents reply.delta / turn.finished from streaming.
        drained = []
        while True:
            item = await queue.get()
            if item is None:
                break
            drained.append(item)
        assert drained[0].startswith("event: turn.started")
        assert drained[-1].startswith("event: turn.failed")
        assert not any("reply.delta" in chunk for chunk in drained)

    asyncio.run(_run())


def test_recover_and_stop_running_turn(client, loopback, monkeypatch):
    import asyncio
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from app.api import chat

    started, release = threading.Event(), threading.Event()

    async def delayed_reply(turn, state, invoke):
        started.set()
        await asyncio.to_thread(release.wait, 5)
        return "late answer"

    monkeypatch.setattr(chat, "respond", delayed_reply)
    client.cookies.clear()
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": uuid4().hex + "@example.org",
            "password": uuid4().hex,
            "profile": {"city": "Mumbai", "diet": "veg", "allergens": []},
        },
    ).json()
    headers = {"origin": settings.public_origin, "x-csrf-token": signup["csrf_token"]}
    turn = uuid4().hex
    with ThreadPoolExecutor(max_workers=1) as pool:
        request = pool.submit(
            client.post,
            "/api/chat/turns",
            headers=headers,
            json={"text": "dosa", "client_turn_id": turn, "expected_revision": 0},
        )
        try:
            assert started.wait(4)
            path = "/api/chat/" + client.get("/api/me").json()["conversation_id"]
            assert client.get(path).json()["running_turn"] == turn
            assert client.post(f"{path}/turns/{turn}/stop", headers=headers).is_success
        finally:
            release.set()
        result = request.result(timeout=5)
    assert "turn.failed" in result.text
    assert "late answer" not in result.text
    assert "running_turn" not in client.get(path).json()
    assert client.get(path + "/history").json() == []
    client.cookies.clear()


def test_openai_agent_model_uses_configured_model(monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", SecretStr("sk-test"))
    monkeypatch.setattr(settings, "openai_base_url", "https://api.openai.com/v1")
    monkeypatch.setattr(settings, "openai_model", "gpt-4.1-mini")
    model = get_agent_model()
    assert model.model == "gpt-4.1-mini"


def test_security_headers(client):
    res = client.get("/healthz")
    assert res.headers.get("x-frame-options") == "DENY"
    assert res.headers.get("x-content-type-options") == "nosniff"


def test_clear_cart_and_undo_via_cart_agent(client, loopback):
    mode = {"undo": False}

    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        has_out = any(
            isinstance(i, dict) and i.get("type") == "function_call_output" for i in items
        )
        if role == "orchestrator":
            if has_out:
                return text_msg(
                    "Undid your last cart change." if mode["undo"] else "Cleared your cart."
                )
            return tool_call(
                "delegate_cart_agent",
                input="Undo last cart change" if mode["undo"] else "Clear cart",
            )
        if role == "cart":
            if has_out:
                return text_msg("Done.")
            return tool_call("mcp_undo_cart") if mode["undo"] else tool_call("mcp_clear_cart")
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(
            client, dict(city="Bengaluru", diet="nonveg", budget=2000, allergens=[])
        )
        headers = {
            "origin": settings.public_origin,
            "x-csrf-token": client.get("/api/me").json()["csrf_token"],
        }
        assert (
            client.post(
                "/api/cart/items", headers=headers, json={"dish_id": "D0001"}
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/cart/items", headers=headers, json={"dish_id": "D0002"}
            ).status_code
            == 200
        )
        cleared = send(text="clear my cart")
        assert cleared["reply"]["cart"]["quantity"] == 0
        assert client.get("/api/cart").json()["cart"]["quantity"] == 0
        mode["undo"] = True
        restored = send(text="undo")
        assert restored["reply"]["cart"]["quantity"] == 2
        assert client.get("/api/cart").json()["cart"]["quantity"] == 2
    finally:
        reset_test_model(tok)
