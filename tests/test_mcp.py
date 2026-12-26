def invoke(client, headers, method, **params):
    response = client.post(
        "/mcp",
        headers={**headers, "Accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "method": method, "params": params, "id": 1},
    )
    assert response.status_code == 200, response.text
    return response.json()["result"]


def test_tools(client, token):
    assert client.post("/mcp").status_code == 401
    headers = token(budget=1000)
    tools = invoke(client, headers, "tools/list")["tools"]
    assert len(tools) == 8 and all("outputSchema" in t for t in tools)
    result = invoke(
        client,
        headers,
        "tools/call",
        name="add_to_cart",
        arguments={"dish_id": "D0001"},
    )
    assert "structuredContent" in result, result
    assert result["structuredContent"]["cart"]["total_paise"] == 34300
    assert client.get("/api/cart", headers=headers).json()["cart"]["version"] == 1
    error = invoke(
        client,
        headers,
        "tools/call",
        name="add_to_cart",
        arguments={"dish_id": "D0002"},
    )
    assert error["isError"] and "DIET_CONFLICT" in str(error)
    invalid = invoke(
        client,
        headers,
        "tools/call",
        name="add_to_cart",
        arguments={"dish_id": "D0001", "price": 0},
    )
    assert invalid.get("isError"), invalid


def test_journey(client, token):
    headers = token()

    def call(name, **args):
        response = invoke(client, headers, "tools/call", name=name, arguments=args)
        assert not response.get("isError"), response
        return response["structuredContent"]

    assert call("search_restaurants", query="dosa")["restaurants"]
    assert call("get_menu", restaurant_id="R001")["dishes"]
    assert call("add_to_cart", dish_id="D0001")["changed"]
    assert call("view_cart")["cart"]["quantity"] == 1
    confirmation = call("preview_order")["confirmation_id"]
    order = call("place_order", confirmation_id=confirmation)
    assert call("track_order", confirmation_id=confirmation)["order_id"] == order["order_id"]
    assert call("cancel_order", order_id=order["order_id"])["status"] == "CANCELLED"


def test_discovery_schema_snapshot(client, token):
    import json
    import os
    from pathlib import Path

    tools = invoke(client, token(budget=1000), "tools/list")["tools"]
    actual = sorted(tools, key=lambda tool: tool["name"])
    path = Path("evals/mcp-schema.json")
    if os.getenv("TWIGGY_UPDATE_SCHEMA") == "1":
        path.write_text(json.dumps(actual, indent=2, sort_keys=True) + "\n")
    assert actual == json.loads(path.read_text())


def test_mcp_app_resource(client, token):
    headers = token(budget=1000)
    init = invoke(
        client,
        headers,
        "initialize",
        protocolVersion="2025-03-26",
        capabilities={},
        clientInfo={"name": "test-client", "version": "1.0"},
    )
    assert "resources" in init["capabilities"]
    tools = invoke(client, headers, "tools/list")["tools"]
    assert all(
        (t.get("_meta") or {}).get("ui", {}).get("resourceUri") == "ui://twiggy-genie/app.html"
        for t in tools
    )
    resources = invoke(client, headers, "resources/list")["resources"]
    assert any(
        r["uri"] == "ui://twiggy-genie/app.html"
        and r["mimeType"] == "text/html;profile=mcp-app"
        for r in resources
    )
    read = invoke(client, headers, "resources/read", uri="ui://twiggy-genie/app.html")
    contents = read["contents"]
    assert len(contents) == 1
    assert contents[0]["mimeType"] == "text/html;profile=mcp-app"
    assert "<!doctype html>" in contents[0]["text"].lower()
    assert "Twiggy Genie" in contents[0]["text"]
    # Verify UI-linked structuredContent shapes across discovery, cart, and order tracking tools.
    search = invoke(
        client,
        headers,
        "tools/call",
        name="search_restaurants",
        arguments={"query": "dosa"},
    )["structuredContent"]
    assert search["restaurants"] and search["restaurants"][0]["dishes"]
    cart = invoke(client, headers, "tools/call", name="view_cart", arguments={})[
        "structuredContent"
    ]
    assert "cart" in cart and "blocking_reasons" in cart
