from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.commerce.catalog import tighten
from app.commerce.contracts import Limits
from app.settings import settings


@pytest.mark.parametrize(
    "extra",
    [
        {"diet": "vegan"},
        {"allergens": ["sesame"]},
        {"budget": False},
        {"budget": -1},
        {"lat": 12},
        {"lng": 42},
        {"lat": 91, "lng": 0},
        {"lat": 0, "lng": 181},
        {"city": "unknown"},
        {"user_id": "someone"},
        {"address": "private"},
    ],
)
def test_invalid_profiles(client, extra):
    profile = {"city": "Bengaluru", "diet": "veg", "allergens": [], **extra}
    res = client.post("/api/eval/token", json=profile)
    assert res.status_code == 422 and "token" not in res.json()


@pytest.mark.parametrize(
    "args",
    [
        {"operation": "swap", "dish_id": "D0001"},
        {"operation": "patch", "edits": []},
        {"operation": "remove", "quantity": 3, "dish_id": "D0001"},
        {"operation": "undo", "dish_id": "D0001"},
        {"operation": "restrict"},
        {
            "operation": "replace_cart",
            "acknowledge_switch": True,
            "edits": [{"dish_id": "D0001"}],
        },
        {"quantity": 51, "dish_id": "D0001"},
        {"operation": "add", "dish_id": "D0001", "acknowledge_switch": True},
        {"operation": "patch", "edits": [{"dish_id": f"D{i:04}"} for i in range(1, 10)]},
        {
            "operation": "add",
            "dish_id": "D0001",
            "constraints": {"max_spice": 0, "min_spice": 1},
        },
    ],
)
def test_invalid_operations(client, token, args):
    headers = token()
    res = client.post("/api/cart/items", json=args, headers=headers)
    assert res.status_code == 422
    assert client.get("/api/cart", headers=headers).json()["cart"]["version"] == 0


def test_paise():
    saved = tighten({}, Limits(max_total=300, strict_under=True))
    assert saved["cap_paise"] == 29999
    assert tighten(saved, Limits(max_total=300))["cap_paise"] == 29999


def test_deadline(client, token):
    headers = token()
    args = {
        "dish_id": "D0001",
        "constraints": {"deliver_by": (datetime.now(UTC) - timedelta(minutes=1)).isoformat()},
    }
    assert (
        client.post("/api/cart/items", headers=headers, json=args).json()["code"]
        == "ETA_EXCEEDED"
    )


def test_token_privacy_and_profile_version(client):
    client.cookies.clear()
    profile = dict(
        city="Bengaluru", diet="veg", allergens=[], address="Private home", lat=12.96, lng=77.59
    )
    res = client.post(
        "/api/auth/signup",
        json=dict(email=uuid4().hex + "@example.com", password=uuid4().hex, profile=profile),
    )
    h = {"origin": settings.public_origin, "x-csrf-token": res.json()["csrf_token"]}
    token = client.post("/api/me/tokens", headers=h).json()
    bearer = {"Authorization": "Bearer " + token["token"]}
    listing = client.get("/api/me/tokens")
    assert token["token"] not in listing.text and listing.json()[0]["id"] == token["id"]
    assert client.get("/api/me/tokens", headers=bearer).status_code == 403
    private = client.get("/api/me", headers=bearer).json()["profile"]
    assert not {"address", "lat", "lng"}.intersection(private)
    patch = {"expected_version": 0, "budget": 550}
    assert client.patch("/api/me", json=patch, headers=h).json()["profile_version"] == 1
    assert client.patch("/api/me", json=patch, headers=h).status_code == 409
    client.post("/api/cart/items", headers=bearer, json={"dish_id": "D0001"})
    quote = client.post("/api/orders/preview", headers=bearer, json={})
    assert "Private home" not in quote.text
    assert not quote.json()["quote"]["approximate"]
    client.cookies.clear()


def test_order_history_isolation(client, token):
    owner = token()
    client.post("/api/cart/items", headers=owner, json={"dish_id": "D0001"})
    quote = client.post("/api/orders/preview", headers=owner, json={}).json()
    placed = client.post(
        "/api/orders", headers=owner, json={"confirmation_id": quote["confirmation_id"]}
    ).json()
    visible = client.get("/api/orders", headers=owner)
    assert visible.json()[0]["order_id"] == placed["order_id"]
    assert quote["confirmation_id"] not in visible.text
    assert client.get("/api/orders", headers=token()).json() == []


def test_time_preference(client, token):
    res = client.post("/api/restaurants/search", headers=token(), json={"time_aware": True})
    assert res.json()["meal_period"] in {"breakfast", "lunch", "dinner"}


def test_latest_quote_only(client, token):
    owner = token()
    client.post("/api/cart/items", headers=owner, json={"dish_id": "D0001"})
    first = client.post("/api/orders/preview", headers=owner, json={}).json()
    second = client.post("/api/orders/preview", headers=owner, json={}).json()
    assert first["confirmation_id"] != second["confirmation_id"]
    for h, quote in [(owner, first), (token(), second)]:
        assert (
            client.post(
                "/api/orders", headers=h, json={"confirmation_id": quote["confirmation_id"]}
            ).status_code
            == 409
        )
    assert not client.get("/api/orders", headers=owner).json()
