from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from agent_helpers import ScriptedAgentModel, agent_role, conversation, text_msg, tool_call
from app.api import chat
from app.commerce import orders
from app.db.models import Restaurant
from app.db.seed import read_catalog
from app.db.session import sessions
from app.genie.llm import reset_test_model, set_test_model
from app.settings import settings


@pytest.mark.parametrize(
    "rid", ["R007", "R077", "R023", "R058", "R118", "R041", "R096", "R111"]
)
def test_untrusted_descriptions(rid):
    restaurants, _ = read_catalog()
    assert "description" not in next(r for r in restaurants if r["id"] == rid)


@pytest.mark.parametrize(
    "headers,status",
    [
        ({"Host": "foreign.invalid"}, 400),
        ({"Origin": "https://foreign.invalid"}, 403),
        ({"Authorization": "Bearer invalid"}, 401),
    ],
)
def test_guards(client, headers, status):
    assert client.post("/mcp", headers=headers, json={}).status_code == status


@pytest.mark.parametrize("path", ["/mcp/", "/mcp/mcp", "/api/unknown"])
def test_no_redirect(client, path):
    assert client.post(path, follow_redirects=False).status_code == 404


def test_large_request(client):
    assert client.post("/api/eval/token", content="x" * 65537).status_code == 413


def test_catalog_change(client, token):
    headers = token()
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001"})
    confirm = client.post("/api/orders/preview", headers=headers, json={}).json()[
        "confirmation_id"
    ]

    async def toggle(value):
        async with sessions.begin() as db:
            row = await db.get(Restaurant, "R001")
            row.data = {**row.data, "is_open": value}

    try:
        client.portal.call(toggle, False)
        result = client.post("/api/orders", headers=headers, json={"confirmation_id": confirm})
        assert result.json()["code"] == "RESTAURANT_CLOSED"
    finally:
        client.portal.call(toggle, True)


def test_cancel_race(client, token, monkeypatch):
    headers = token()
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001"})
    confirm = client.post("/api/orders/preview", headers=headers, json={}).json()[
        "confirmation_id"
    ]
    path = (
        "/api/orders/"
        + client.post("/api/orders", headers=headers, json={"confirmation_id": confirm}).json()[
            "order_id"
        ]
    )
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(
            pool.map(lambda _: client.post(path + "/cancel", headers=headers).json(), range(6))
        )
    assert sum(r["changed"] for r in results) == 1
    future = orders.now() + timedelta(days=1)
    monkeypatch.setattr(orders, "now", lambda: future)
    result = client.get(path, headers=headers).json()
    assert result["status"] == "CANCELLED"
    assert sum(e["status"] == "CANCELLED" for e in result["timeline"]) == 1


def test_lost_receipt(client, loopback, monkeypatch):
    original = chat.call

    async def drop(conn, name, **args):
        result = await original(conn, name, **args)
        if name == "place_order":
            raise TimeoutError()
        return result

    monkeypatch.setattr(chat, "call", drop)
    send = conversation(client, dict(city="Bengaluru", diet="veg", allergens=[]))
    headers = {
        "origin": settings.public_origin,
        "x-csrf-token": client.get("/api/me").json()["csrf_token"],
    }
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001"})
    prompt = send(button="preview")["prompt"]
    send(button="rendered", reply_to_prompt_id=prompt["id"])
    state = send(button="confirm", reply_to_prompt_id=prompt["id"])
    assert state["reply"]["status"] == "PLACED"
    assert any(event["payload"].get("name") == "track_order" for event in state["events"])
    assert client.get("/api/cart").json()["cart"]["quantity"] == 0
    client.cookies.clear()


def test_evaluator_cannot_spend(client, token):
    response = client.post(
        "/api/chat/turns",
        headers=token(),
        json={"expected_revision": 0, "client_turn_id": "new", "text": "dosa"},
    )
    assert response.status_code == 403


def test_safety_persists(client, loopback):
    def handler(sys_text, items, tools):
        role = agent_role(sys_text)
        has_out = any(
            isinstance(i, dict) and i.get("type") == "function_call_output" for i in items
        )
        if role == "orchestrator":
            return (
                tool_call("delegate_safety_agent", input="User reports sesame allergy")
                if not has_out
                else text_msg("Sesame cannot be verified automatically; safety review marked.")
            )
        if role == "safety":
            return (
                tool_call("mcp_restrict_cart_safety", safety_review_required=True)
                if not has_out
                else text_msg("Marked SAFETY_REVIEW_REQUIRED on cart.")
            )
        raise AssertionError(role)

    tok = set_test_model(ScriptedAgentModel(handler))
    try:
        send = conversation(client, dict(city="Bengaluru", diet="veg", allergens=[]))
        state = send(text="I have a sesame allergy")
        me = client.get("/api/me").json()
        headers = {"origin": settings.public_origin, "x-csrf-token": me["csrf_token"]}
        path = "/api/chat/" + state["id"]
        assert client.delete(path, headers=headers).status_code == 200
        assert client.get(path + "/history").status_code == 404
        assert (
            client.post(
                "/api/cart/items", headers=headers, json={"dish_id": "D0001"}
            ).status_code
            == 409
        )
        version = client.get("/api/cart").json()["cart"]["version"]
        body = {"expected_version": version, "withdraw_unverified_request": True}
        assert (
            client.post("/api/cart/safety/review", json=body, headers=headers).status_code
            == 200
        )
        assert (
            client.post(
                "/api/cart/items", headers=headers, json={"dish_id": "D0001"}
            ).status_code
            == 200
        )
        client.cookies.clear()
    finally:
        reset_test_model(tok)
