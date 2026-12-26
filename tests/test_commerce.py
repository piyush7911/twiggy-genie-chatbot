from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from app.commerce import orders


def add(client, headers, **kwargs):
    return client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", **kwargs})


def preview(client, headers):
    response = client.post("/api/orders/preview", headers=headers, json={})
    assert response.status_code == 200, response.text
    return {"confirmation_id": response.json()["confirmation_id"]}


def test_order(client, token):
    headers = token()
    assert add(client, headers, request_id="a").status_code == 200
    assert add(client, headers, request_id="a").json()["cart"]["quantity"] == 1
    assert add(client, headers, request_id="a", quantity=2).status_code == 409
    args = preview(client, headers)

    def place(_):
        return client.post("/api/orders", headers=headers, json=args).json()["order_id"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(place, range(6)))
    assert len(set(ids)) == 1
    path = "/api/orders/" + ids[0]
    assert client.get(path, headers=token()).status_code == 404
    assert client.post(path + "/cancel", headers=token()).status_code == 404
    assert client.post(path + "/cancel", headers=headers).json()["changed"]
    assert not client.post(path + "/cancel", headers=headers).json()["changed"]
    assert client.get(path, headers=headers).json()["status"] == "CANCELLED"
    assert client.get("/api/cart", headers=headers).json()["cart"]["lines"] == []


def test_approval(client, token):
    headers = token(budget=2500)
    assert add(client, headers, quantity=6).status_code == 200
    args = preview(client, headers)

    def place(**extra):
        return client.post("/api/orders", headers=headers, json={**args, **extra})

    challenge = place().json()["challenge_id"]
    assert place().json()["challenge_id"] == challenge
    assert place(challenge_id="x").status_code == 409
    assert place(challenge_id=challenge).json()["total_paise"] == 205800


def test_stale(client, token, monkeypatch):
    headers = token(budget=2000)
    add(client, headers)
    args = preview(client, headers)
    assert add(client, headers, expected_version=0).status_code == 409
    assert add(client, headers, expected_version=1).status_code == 200
    assert client.post("/api/orders", json=args, headers=headers).status_code == 409
    args = preview(client, headers)
    at = orders.now()
    monkeypatch.setattr(orders, "now", lambda: at + timedelta(seconds=301))
    assert (
        client.post("/api/orders", json=args, headers=headers).json()["code"] == "EXPIRED_QUOTE"
    )


def test_cutoff(client, token, monkeypatch):
    headers = token()
    add(client, headers)
    path = (
        "/api/orders/"
        + client.post("/api/orders", headers=headers, json=preview(client, headers)).json()[
            "order_id"
        ]
    )
    at = orders.now()
    monkeypatch.setattr(orders, "now", lambda: at + timedelta(seconds=40))
    assert client.post(path + "/cancel", headers=headers).status_code == 409
    assert client.get(path, headers=headers).json()["status"] == "PREPARING"
    monkeypatch.setattr(orders, "now", lambda: at + timedelta(seconds=81))
    assert len(client.get(path, headers=headers).json()["timeline"]) == 5


@pytest.mark.parametrize(
    "profile,edit,code",
    [
        ({"budget": 0}, {}, "BUDGET_EXCEEDED"),
        ({"diet": "jain"}, {}, "DIET_CONFLICT"),
        ({"city": "Mumbai"}, {}, "CITY_MISMATCH"),
        ({}, {"dish_id": "D0002"}, "DIET_CONFLICT"),
        (
            {},
            {"constraints": {"max_total": 343, "strict_under": True}},
            "BUDGET_EXCEEDED",
        ),
        ({}, {"constraints": {"max_eta_minutes": 1}}, "ETA_EXCEEDED"),
        ({}, {"quantity": True}, "INVALID_REQUEST"),
        ({}, {"price": 2}, "INVALID_REQUEST"),
    ],
)
def test_rejected(client, token, profile, edit, code):
    headers = token(**profile)
    assert add(client, headers, **edit).json()["code"] == code
    assert client.get("/api/cart", headers=headers).json()["cart"]["quantity"] == 0


def test_discovery(client, token):
    headers = token(city="Bangalore", allergens=["groundnuts"])
    response = client.get("/api/restaurants?query=dosa&limit=2", headers=headers)
    assert response.status_code == 200, response.text
    assert len(response.json()["restaurants"]) == 2
    menu = client.get("/api/restaurants/R001/menu", headers=headers).json()
    assert "description" not in menu["restaurant"]
    assert all(
        d["veg_type"] == "veg" and "peanut" not in d["allergens"] for d in menu["dishes"]
    )


def test_restrict(client, token):
    headers = token()
    add(client, headers)
    args = preview(client, headers)
    result = client.post(
        "/api/cart/items",
        headers=headers,
        json={"operation": "restrict", "constraints": {"diet": "jain"}},
    )
    assert result.json()["blocking_reasons"] == ["DIET_CONFLICT"]
    assert client.post("/api/orders", headers=headers, json=args).status_code == 409
    assert client.post("/api/orders/preview", headers=headers, json={}).status_code == 409
    assert add(client, headers, operation="remove").status_code == 200


def test_query_limits(client, token):
    response = client.get(
        "/api/restaurants",
        headers=token(),
        params={"constraints": '{"min_spice":4,"max_total":300,"strict_under":true}'},
    )
    rows = [d for r in response.json()["restaurants"] for d in r["dishes"]]
    assert rows and all(d["spice_level"] >= 4 and d["unit_paise"] < 30000 for d in rows)


def test_atomic_changes(client, token):
    headers = token(budget=1500)
    first = add(client, headers).json()
    path = "/api/cart/items"

    def edit(**args):
        return client.post(path, json=args, headers=headers)

    assert (
        edit(operation="patch", edits=[{"dish_id": "D0001"}, {"dish_id": "D0002"}]).status_code
        == 409
    )
    assert client.get("/api/cart", headers=headers).json()["cart"] == first["cart"]
    second = add(client, headers, quantity=3, operation="set").json()
    restored = edit(operation="undo", expected_version=2, change_id=second["change_id"])
    assert restored.json()["cart"]["quantity"] == 1
    assert (
        edit(operation="undo", expected_version=2, change_id=second["change_id"]).status_code
        == 409
    )


def test_racing_edits(client, token):
    headers = token(budget=2000)
    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(
            pool.map(lambda _: add(client, headers, expected_version=0).status_code, range(4))
        )
    assert sorted(codes) == [200, 409, 409, 409]


def test_aliases(client, token):
    profile = client.get("/api/me", headers=token(allergens=["nuts", "moongphali"])).json()[
        "profile"
    ]
    assert profile["allergens"] == ["peanut", "tree_nut"]
    assert (
        client.post("/api/eval/token", json={**profile, "allergens": ["unlisted"]}).status_code
        == 422
    )


def test_no_cross_field_match(client, token):
    headers = token(city="Delhi", diet="nonveg", budget=2000)
    results = client.get(
        "/api/restaurants", params={"query": "chicken biryani"}, headers=headers
    ).json()
    assert results["restaurants"] == [] and results["empty_reason"] == "NO_ELIGIBLE_DISH"


def test_menu_excludes_raw_descriptions(client, token):
    headers = token(budget=5000, diet="nonveg")
    menu = client.get("/api/restaurants/R007/menu", headers=headers).json()
    assert "description" not in menu["restaurant"]
