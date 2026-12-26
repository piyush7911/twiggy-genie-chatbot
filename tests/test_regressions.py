from datetime import timedelta

import pytest
from app.commerce import orders


@pytest.mark.parametrize(
    "city,diet,dish,allergens,allowed",
    [
        ("Bengaluru", "veg", "D0010", ["peanut"], False),
        ("Bengaluru", "jain", "D0001", [], False),
        ("Delhi", "eggetarian", "D0056", [], True),
        ("Delhi", "eggetarian", "D0056", ["egg"], False),
        ("Delhi", "eggetarian", "D0056", ["soy"], False),
        ("Bengaluru", "nonveg", "D0301", [], False),
    ],
)
def test_policy(client, token, city, diet, dish, allergens, allowed):
    headers = token(city=city, diet=diet, allergens=allergens, budget=2000)
    result = client.post("/api/cart/items", headers=headers, json={"dish_id": dish})
    assert (result.status_code == 200) == allowed


@pytest.mark.parametrize("qty,needs_second", [(20, False), (21, True)])
def test_exact_threshold(client, token, qty, needs_second):
    headers = token(city="Pune", budget=3000)
    res = client.post(
        "/api/cart/items", headers=headers, json=dict(dish_id="D0559", quantity=qty)
    )
    assert res.json()["cart"]["total_paise"] == qty * 10000
    quote = client.post("/api/orders/preview", headers=headers, json={}).json()
    assert quote["requires_second_confirmation"] == needs_second
    response = client.post(
        "/api/orders", headers=headers, json={"confirmation_id": quote["confirmation_id"]}
    )
    assert ("order_id" not in response.json()) == needs_second


def test_first_intent(client, token):
    headers = token(allergens=["peanut"])
    limits = dict(max_total=300, strict_under=True, max_eta_minutes=30, min_spice=4)
    res = client.post(
        "/api/restaurants/search", headers=headers, json={"constraints": limits}
    ).json()
    rows = [d for r in res["restaurants"] for d in r["dishes"]]
    assert len(rows) == 5 and rows[0]["id"] == "D2114"

    def edit(**args):
        return client.post("/api/cart/items", headers=headers, json=args)

    assert edit(dish_id="D2114", operation="set", constraints=limits).status_code == 200
    assert edit(dish_id="D2114", operation="set", quantity=2).status_code == 409
    assert edit(dish_id="D2101", operation="swap", replace_dish_id="D2114").status_code == 200
    assert edit(dish_id="D0002", operation="swap", replace_dish_id="D2101").status_code == 409
    cart = client.get("/api/cart", headers=headers).json()["cart"]
    assert cart["lines"][0]["id"] == "D2101" and cart["quantity"] == 1


def test_swap_qty(client, token):
    headers = token(budget=2000)

    def edit(**args):
        return client.post("/api/cart/items", headers=headers, json=args)

    edit(dish_id="D2114", quantity=3)
    assert (
        edit(dish_id="D2101", operation="swap", replace_dish_id="D2114").json()["cart"][
            "quantity"
        ]
        == 3
    )
    assert (
        edit(operation="patch", edits=[{"dish_id": "D2101"}, {"dish_id": "D2101"}]).status_code
        == 422
    )


def test_memory(client, monkeypatch):
    from uuid import uuid4

    from app.settings import settings

    client.cookies.clear()
    signup = client.post(
        "/api/auth/signup",
        json=dict(
            email=uuid4().hex + "@example.org",
            password=uuid4().hex,
            profile=dict(city="Bengaluru", diet="veg", allergens=[]),
        ),
    )
    headers = {"origin": settings.public_origin, "x-csrf-token": signup.json()["csrf_token"]}
    bearer = {
        "Authorization": "Bearer "
        + client.post("/api/me/tokens", headers=headers).json()["token"]
    }
    start = orders.now() - timedelta(hours=2)
    for index in (1, 2):
        monkeypatch.setattr(orders, "now", lambda: start)
        client.post("/api/cart/items", headers=bearer, json=dict(dish_id="D0001"))
        quote = client.post("/api/orders/preview", headers=bearer, json={}).json()
        receipt = client.post(
            "/api/orders", headers=bearer, json={"confirmation_id": quote["confirmation_id"]}
        ).json()
        start += timedelta(minutes=5)
        assert (
            client.get("/api/orders/" + receipt["order_id"], headers=bearer).json()["status"]
            == "DELIVERED"
        )

    def usual():
        return client.get("/api/cart?include_usual=true", headers=bearer).json()["usual"]

    assert not usual()
    me = client.get("/api/me", headers=headers).json()["profile"]
    assert not me["likes"] and not me["favorite_restaurants"] and not me["liked_cuisines"]
    path = "/api/me/preferences"
    assert client.patch(path, headers=headers, json={"opt_in": True}).json()["version"] == 1
    assert usual()[0]["evidence"] == "usual"
    for _ in (1, 2):
        monkeypatch.setattr(orders, "now", lambda: start)
        client.post("/api/cart/items", headers=bearer, json=dict(dish_id="D0001"))
        quote = client.post("/api/orders/preview", headers=bearer, json={}).json()
        receipt = client.post(
            "/api/orders", headers=bearer, json={"confirmation_id": quote["confirmation_id"]}
        ).json()
        start += timedelta(minutes=5)
        assert (
            client.get("/api/orders/" + receipt["order_id"], headers=bearer).json()["status"]
            == "DELIVERED"
        )
    me = client.get("/api/me", headers=headers).json()["profile"]
    assert me["likes"] and me["favorite_restaurants"] and me["liked_cuisines"]
    assert client.patch(path, headers=headers, json={"opt_in": False}).status_code == 409
    assert client.delete(path, headers=headers).json()["version"] == 2
    me = client.get("/api/me", headers=headers).json()["profile"]
    assert not me["likes"] and not me["favorite_restaurants"] and not me["liked_cuisines"]
    client.patch(path, headers=headers, json={"version": 2, "opt_in": True})
    assert not usual()
    client.cookies.clear()
