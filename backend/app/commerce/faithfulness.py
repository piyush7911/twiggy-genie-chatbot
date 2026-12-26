"""Zero-LLM groundedness checks and retrieval evaluation metrics."""

from __future__ import annotations

import re
from typing import Any

DISH_ID_RE = re.compile(r"\bD\d{4}\b")
STORE_ID_RE = re.compile(r"\bR\d{3}\b")
RUPEE_RE = re.compile(r"₹\s?([0-9][0-9,]*)")


def verify_faithfulness(
    text: str,
    *,
    allowed_dish_ids: set[str],
    allowed_store_ids: set[str],
    allowed_rupees: set[int],
    check_prices: bool = False,
) -> dict[str, Any]:
    """Verify cited dish IDs, restaurant IDs, and prices against verified turn context."""
    cited_dishes = DISH_ID_RE.findall(text or "")
    cited_stores = STORE_ID_RE.findall(text or "")
    hallucinated: list[str] = []
    checks = 0

    for did in cited_dishes:
        checks += 1
        if did not in allowed_dish_ids:
            hallucinated.append(f"ungrounded_dish:{did}")

    for rid in cited_stores:
        checks += 1
        if rid not in allowed_store_ids:
            hallucinated.append(f"ungrounded_restaurant:{rid}")

    if check_prices and allowed_rupees:
        for raw_num in RUPEE_RE.findall(text or ""):
            val = int(raw_num.replace(",", ""))
            checks += 1
            if val not in allowed_rupees:
                hallucinated.append(f"ungrounded_price:₹{val}")

    if checks == 0:
        return {"faithfulness_score": 1.0, "hallucinated_claims": [], "hallucination_count": 0}
    score = round(max(0.0, (checks - len(hallucinated)) / checks), 4)
    return {
        "faithfulness_score": score,
        "hallucinated_claims": hallucinated,
        "hallucination_count": len(hallucinated),
    }


def retrieval_metrics(
    retrieved_ids: list[str],
    relevant_ids: set[str],
    k: int = 3,
) -> dict[str, float]:
    """Compute Precision@K, Recall@K, MRR, and Hit Rate@K for a search result list."""
    if not relevant_ids:
        return {"precision_at_k": 1.0, "recall_at_k": 1.0, "mrr": 1.0, "hit_rate_at_k": 1.0}
    top_k = retrieved_ids[:k]
    hits = sum(1 for item in top_k if item in relevant_ids)
    mrr = 0.0
    for idx, item in enumerate(retrieved_ids, start=1):
        if item in relevant_ids:
            mrr = round(1.0 / idx, 4)
            break
    return {
        "precision_at_k": round(hits / max(1, len(top_k)), 4),
        "recall_at_k": round(hits / len(relevant_ids), 4),
        "mrr": mrr,
        "hit_rate_at_k": 1.0 if hits > 0 else 0.0,
    }
