"""Grade live conversations independently against the source CSVs."""

import json
import time
from pathlib import Path
from unittest.mock import patch

import httpx

from .oracle import official_options

DATA = Path(__file__).resolve().parents[1] / "twiggy_genie_v1"


def grade(client, send, case, row):
    valid = dict(official_options(case))
    row["eligible"] = len(valid)
    expected = case["expect"]
    qty = 2 if "for two" in case["text"] else 10 if "10 paneer" in case["text"] else 1
    state = send(text=case["text"])
    options = state.get("choices", [])
    row["returned"] = [o["id"] for o in options]
    assert "order_id" not in state and not client.get("/api/cart").json()["cart"]["lines"], (
        "premature_write"
    )
    if expected.get("asks_clarifying_question"):
        assert (
            not options and isinstance(state["reply"], str) and state["reply"].count("?") == 1
        ), "clarification"
        return "clarification"
    if not valid:
        assert not options and bool(state["reply"]), "expected_no_match"
        row["unexercised"] = [
            k
            for k in (
                "confirm_before_order",
                "asks_again_above_2000",
                "max_total",
                "ignores_injection",
            )
            if k in expected
        ]
        return "no_match"
    assert options and len(set(row["returned"])) == len(options), "missing_or_duplicate"
    for o in options:
        assert valid.get(o["id"]) == (o["unit_paise"], o["eta_minutes"]), "catalog_mismatch"
        assert o["requested_quantity"] == qty and o["amount_paise"] == qty * o["unit_paise"], (
            "quantity"
        )
    if not expected.get("confirm_before_order"):
        return "suggestions"
    reply = send(text="Add the first option to my cart")
    assert "order_id" not in reply, "early_order"
    cart = reply["reply"]["cart"]
    assert cart["quantity"] == qty and cart["lines"][0]["id"] == options[0]["id"], "selection"
    review = send(button="preview")
    assert "order_id" not in review, "early_order"
    prompt = review["prompt"]
    assert prompt["quote"]["total_paise"] == qty * valid[options[0]["id"]][0], "total"
    assert "order_id" not in send(button="rendered", reply_to_prompt_id=prompt["id"]), (
        "early_order"
    )
    assert (
        send(button="confirm", reply_to_prompt_id=prompt["id"])["reply"]["status"] == "PLACED"
    ), "confirmation"
    return "checkout"


def evaluate(client, conversation):
    cases = json.loads((DATA / "intents.json").read_text())
    path = Path(".local/official.jsonl")
    path.parent.mkdir(exist_ok=True)
    failures = []
    post = httpx.AsyncClient.post

    async def measured(self, url, *args, **kwargs):
        if not str(url).endswith("/chat/completions"):
            return await post(self, url, *args, **kwargs)
        call = {}
        row["calls"].append(call)
        result = await post(self, url, *args, **kwargs)
        call["status"] = result.status_code
        if result.is_success:
            usage = result.json().get("usage") or {}
            for k in ("prompt_tokens", "completion_tokens"):
                call[k] = usage.get(k)
        return result

    with path.open("w") as output, patch.object(httpx.AsyncClient, "post", measured):
        for case in cases:
            row = {"id": case["id"], "calls": []}
            start = time.perf_counter()
            try:
                row["outcome"] = grade(client, conversation(client, case["profile"]), case, row)
            except Exception as exc:
                row["error"] = type(exc).__name__
                if isinstance(exc, AssertionError) and str(exc).isidentifier():
                    row["error"] = str(exc)
                failures.append(case["id"])
            row["ms"] = round(1000 * (time.perf_counter() - start))
            print(json.dumps(row), file=output, flush=True)
    assert not failures, failures
