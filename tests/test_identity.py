from uuid import uuid4

from app.settings import settings


def test_account(client):
    client.cookies.clear()
    profile = {"diet": "veg", "city": "Bengaluru", "allergens": []}
    account = {"email": uuid4().hex + "@example.org", "password": uuid4().hex}
    session = client.post("/api/auth/signup", json={**account, "profile": profile}).json()
    headers = {"origin": settings.public_origin, "x-csrf-token": session["csrf_token"]}
    token = client.post("/api/me/tokens", headers=headers).json()
    bearer = {"Authorization": "Bearer " + token["token"]}
    assert client.get("/api/me").json()["email"] == account["email"]
    assert "email" not in client.get("/api/me", headers=bearer).json()
    assert client.get("/api/cart", headers=bearer).status_code == 200
    assert client.delete("/api/me/tokens/" + token["id"], headers=headers).status_code == 200
    assert client.get("/api/cart", headers=bearer).status_code == 401
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    login = client.post("/api/auth/login", json=account).json()
    assert login["csrf_token"] != session["csrf_token"]
    assert client.post("/api/auth/logout", headers=headers).status_code == 403
    headers["x-csrf-token"] = login["csrf_token"]
    prefs = "/api/me/preferences"
    assert (
        client.patch(
            prefs, headers=headers, json={"opt_in": True, "rank_by": "price"}
        ).status_code
        == 200
    )
    restaurants = client.get("/api/restaurants").json()["restaurants"]
    prices = [r["dishes"][0]["unit_paise"] for r in restaurants]
    assert prices and prices == sorted(prices)
    assert not client.delete(prefs, headers=headers).json()["opt_in"]
    edit = {"dish_id": "D0001", "constraints": {"max_total": 350}}
    assert client.post("/api/cart/items", headers=headers, json=edit).status_code == 200
    path = "/api/cart/limits/"
    assert (
        client.post(
            path + "review", json={"max_total": 501, "expected_version": 1}, headers=headers
        ).status_code
        == 409
    )
    review = client.post(
        path + "review", json={"max_total": 450, "expected_version": 1}, headers=headers
    ).json()
    payload = {"review_id": review["review_id"]}
    changed = client.post(path + "confirm", json=payload, headers=headers).json()
    assert changed["cart"]["constraints"]["budget"] == 450
    assert client.post(path + "confirm", json=payload, headers=headers).status_code == 409
    client.cookies.clear()


def test_channel_binding(client):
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

    def issue():
        response = client.post("/api/me/tokens", headers=headers).json()
        return {"Authorization": "Bearer " + response["token"]}

    first, second = issue(), issue()
    client.post("/api/cart/items", headers=first, json={"dish_id": "D0001"})
    quote = client.post("/api/orders/preview", headers=first, json={}).json()
    decision = {"confirmation_id": quote["confirmation_id"]}
    assert client.post("/api/orders", headers=second, json=decision).status_code == 409
    assert client.post("/api/orders", headers=headers, json=decision).status_code == 403
    client.patch("/api/me", headers=headers, json={"diet": "jain"})
    assert client.post("/api/orders", headers=first, json=decision).status_code == 409
    client.cookies.clear()
