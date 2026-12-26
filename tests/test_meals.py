import pytest


@pytest.mark.parametrize("allergens,price,eta", [([], 912, 27), (["peanut"], 970, 19)])
def test_pune_meal(client, token, allergens, price, eta):
    headers = token(city="Pune", diet="nonveg", budget=1200)
    slots = [
        {"diet": "veg"},
        {"diet": "veg"},
        {"diet": "jain", "exclude_allergens": allergens},
        {"require_type": "nonveg"},
    ]
    response = client.post(
        "/api/restaurants/search",
        headers=headers,
        json={
            "meal": {"slots": slots, "distinct": True},
            "constraints": {"max_eta_minutes": 35},
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["exhaustive"]
    proposal = result["proposals"][0]
    assert proposal["cart"]["total_paise"] == price * 100
    assert proposal["cart"]["eta_minutes"] == eta
    payload = {
        "operation": "patch",
        "proposal_id": proposal["proposal_id"],
        "expected_version": 0,
    }
    assert client.post("/api/cart/items", headers=token(), json=payload).status_code == 404
    applied = client.post("/api/cart/items", headers=headers, json=payload)
    assert applied.status_code == 200, applied.text
    assert len(applied.json()["cart"]["allocations"]) == 4
    assert client.post("/api/cart/items", headers=headers, json=payload).status_code == 409


def test_switch(client, token):
    headers = token(budget=1000)
    path = "/api/cart/items"
    assert client.post(path, headers=headers, json={"dish_id": "D0001"}).status_code == 200
    r = client.post(
        "/api/restaurants/search",
        headers=headers,
        json={"propose": {"slots": [{"dish_id": "D2114"}]}},
    )
    proposal = r.json()["proposals"][0]
    assert proposal["requires_switch"]
    payload = {
        "operation": "patch",
        "proposal_id": proposal["proposal_id"],
        "expected_version": 1,
    }
    assert client.post(path, headers=headers, json=payload).status_code == 409
    payload.update(operation="replace_cart", acknowledge_switch=True)
    assert client.post(path, headers=headers, json=payload).status_code == 200
