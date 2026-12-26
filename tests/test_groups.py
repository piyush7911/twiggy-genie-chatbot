from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.settings import settings


@pytest.fixture
def accounts(client):
    def signup(**changes):
        client.cookies.clear()
        profile = dict(city="Bengaluru", diet="nonveg", allergens=[], budget=1500)
        result = client.post(
            "/api/auth/signup",
            json=dict(
                email=uuid4().hex + "@example.org",
                password=uuid4().hex,
                profile={**profile, **changes},
            ),
        )
        headers = {
            "origin": settings.public_origin,
            "x-csrf-token": result.json()["csrf_token"],
            "Cookie": "session=" + client.cookies["session"],
        }
        client.cookies.clear()
        return headers

    return signup


def draft(client, host):
    response = client.post(
        "/api/groups",
        headers=host,
        json=dict(
            restaurant_id="R001",
            deadline=(datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
            budget=1000,
            per_member=500,
        ),
    )
    return "/api/groups/" + response.json()["id"]


def test_group(client, accounts):
    host, guest, other = accounts(), accounts(diet="veg"), accounts()
    path = draft(client, host)
    invite = client.post(path + "/invites", headers=host, json={}).json()
    payload = {"token": invite["token"]}
    joined = client.post("/api/groups/join", headers=guest, json=payload).json()
    assert "members" not in joined
    assert client.post("/api/groups/join", headers=other, json=payload).status_code == 409
    assert client.get(path, headers=other).status_code == 404
    assert client.post(path + "/freeze", headers=guest, json={"version": 1}).status_code == 404

    def contribute(version, dish):
        return client.put(
            path + "/contribution", headers=guest, json={"version": version, "dish_id": dish}
        )

    assert contribute(1, "D0002").status_code == 409
    assert contribute(1, "D0001").json()["total_paise"] == 34300
    assert contribute(1, None).status_code == 409
    frozen = client.post(path + "/freeze", headers=host, json={"version": 2}).json()
    assert contribute(3, None).status_code == 409
    apply = {
        "operation": "patch",
        "proposal_id": frozen["proposal"]["proposal_id"],
        "expected_version": 0,
    }
    assert client.post("/api/cart/items", headers=guest, json=apply).status_code == 404
    assert client.post(path + "/reopen", headers=host, json={"version": 3}).status_code == 200
    assert client.post("/api/cart/items", headers=host, json=apply).status_code == 409
    frozen = client.post(path + "/freeze", headers=host, json={"version": 4}).json()
    apply["proposal_id"] = frozen["proposal"]["proposal_id"]
    result = client.post("/api/cart/items", headers=host, json=apply)
    assert result.json()["cart"]["total_paise"] == 34300
    assert client.get("/api/cart", headers=guest).json()["cart"]["quantity"] == 0


def test_removed_member(client, accounts):
    host, guest = accounts(), accounts()
    path = draft(client, host)
    invite = client.post(path + "/invites", headers=host, json={"uses": 2}).json()
    args = {"token": invite["token"]}
    member = client.post("/api/groups/join", headers=guest, json=args).json()["own"]["id"]
    assert (
        client.delete(path + "/invites/" + invite["invite_id"], headers=host).status_code == 200
    )
    assert (
        client.delete(path + "/members/" + member + "?version=1", headers=host).status_code
        == 200
    )
    assert client.get(path, headers=guest).status_code == 404
    assert client.post("/api/groups/join", headers=guest, json=args).status_code == 409


def test_group_privacy_and_revalidation(client, accounts):
    host, guest = accounts(), accounts(diet="veg", allergens=["peanut"])
    path = draft(client, host)
    invitation = client.post(path + "/invites", headers=host, json={}).json()
    client.post("/api/groups/join", headers=guest, json={"token": invitation["token"]})
    line = client.put(
        path + "/contribution", headers=guest, json={"version": 1, "dish_id": "D0001"}
    )
    assert line.status_code == 200
    frozen = client.post(path + "/freeze", headers=host, json={"version": 2}).json()["proposal"]
    assert "diet" not in frozen["cart"]["allocations"][0]
    assert frozen["cart"]["constraints"]["allergens"] == []
    assert "guest_exclusions" not in frozen["cart"]["constraints"]
    client.patch("/api/me", headers=guest, json={"diet": "jain"})
    edit = {"operation": "patch", "proposal_id": frozen["proposal_id"], "expected_version": 0}
    assert client.post("/api/cart/items", headers=host, json=edit).status_code == 409
    assert not client.get("/api/cart", headers=host).json()["cart"]["lines"]


def test_nonveg_only_guest(client, accounts):
    host, guest = accounts(), accounts(diet="nonveg_only")
    path = draft(client, host)
    invite = client.post(path + "/invites", headers=host, json={}).json()
    client.post("/api/groups/join", headers=guest, json={"token": invite["token"]})
    for dish, expected in (("D0001", 409), ("D0002", 200)):
        response = client.put(
            path + "/contribution", headers=guest, json={"version": 1, "dish_id": dish}
        )
        assert response.status_code == expected
