"""Precompute offline OpenAI text-embedding-3-small vectors for the Twiggy Genie catalog."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from openai import OpenAI

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.commerce.enrichment import EMBEDDINGS_PATH, dish_embedding_text
from app.settings import ROOT, settings


def build_embeddings() -> Path:
    embedding_model = settings.openai_embedding_model
    api_key = settings.openai_api_key.get_secret_value()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY must be set in .env to precompute embeddings.")
    folder = ROOT / "twiggy_genie_v1"
    stores = {s["id"]: s for s in json.loads((folder / "restaurants.json").read_text())}
    dishes = json.loads((folder / "dishes.json").read_text())

    unique_texts: dict[str, str] = {}
    for dish in dishes:
        cuisine = stores[dish["restaurant_id"]]["cuisine"]
        key = f"{dish['name'].casefold()}|{cuisine.casefold()}"
        if key not in unique_texts:
            unique_texts[key] = dish_embedding_text(dish, cuisine=cuisine)

    keys = sorted(unique_texts)
    texts = [unique_texts[k] for k in keys]
    client = OpenAI(
        base_url=settings.openai_base_url.rstrip("/"),
        api_key=api_key,
        timeout=30.0,
    )
    vectors: dict[str, list[float]] = {}
    batch_size = 128
    for idx in range(0, len(texts), batch_size):
        batch_keys = keys[idx : idx + batch_size]
        batch_texts = texts[idx : idx + batch_size]
        resp = client.embeddings.create(model=embedding_model, input=batch_texts)
        for key, item in zip(batch_keys, resp.data, strict=True):
            # Round to 5 decimals to keep index compact while preserving cosine ranking precision.
            vectors[key] = [round(v, 5) for v in item.embedding]

    payload = {
        "model": embedding_model,
        "count": len(vectors),
        "vectors": vectors,
    }
    EMBEDDINGS_PATH.write_text(json.dumps(payload))
    print(f"Saved {len(vectors)} {embedding_model} dish-cuisine vectors to {EMBEDDINGS_PATH}")
    return EMBEDDINGS_PATH


if __name__ == "__main__":
    build_embeddings()
