"""Exercise all eight tools against a running simulated service."""

import argparse
import asyncio
from urllib.parse import urlsplit

import httpx
from app.genie.client import Bearer, call
from mcp.client import Client


async def smoke(base_url: str):
    address = urlsplit(base_url)
    if address.scheme != "https" and address.hostname not in ("localhost", "127.0.0.1"):
        raise ValueError("Use HTTPS for remote evaluation")
    async with httpx.AsyncClient(timeout=15) as api:
        response = await api.post(
            base_url + "/api/eval/token",
            json=dict(city="Bengaluru", diet="veg", allergens=["peanut"], budget=500),
        )
        response.raise_for_status()
        auth = Bearer(response.json()["token"])
    async with Client(base_url + "/mcp", auth=auth) as client:
        listing = await client.list_tools()
        if len(listing.tools) != 8:
            raise RuntimeError("Unexpected tool count")
        matches = await call(client, "search_restaurants", query="dosa")
        if not matches["restaurants"]:
            raise RuntimeError("Expected dosa matches in v1")
        menu = await call(client, "get_menu", restaurant_id="R001")
        if not any(d["id"] == "D0001" for d in menu["dishes"]):
            raise RuntimeError("Missing fixture")
        await call(client, "add_to_cart", dish_id="D0001", request_id="smoke-add")
        cart = (await call(client, "view_cart"))["cart"]
        quote = await call(client, "preview_order", expected_version=cart["version"])
        if quote["quote"]["total_paise"] != 34300 or quote["requires_second_confirmation"]:
            raise RuntimeError("Unexpected simulated quote")
        order = await call(client, "place_order", confirmation_id=quote["confirmation_id"])
        tracked = await call(client, "track_order", order_id=order["order_id"])
        cancelled = await call(client, "cancel_order", order_id=tracked["order_id"])
        if cancelled["status"] != "CANCELLED":
            raise RuntimeError("Cancellation failed")
        print("All eight tools succeeded. The simulated order was cancelled.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    asyncio.run(smoke(args.base_url.rstrip("/")))
