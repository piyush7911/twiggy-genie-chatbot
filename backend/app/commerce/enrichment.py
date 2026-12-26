"""Metadata enrichment, prompt-injection scanning, BM25, and OpenAI embedding hybrid search."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import sqlite3
import threading
import time
from collections import OrderedDict
from functools import lru_cache
from typing import Any

from openai import OpenAI

from app.settings import ROOT, settings

EMBEDDINGS_PATH = ROOT / "backend/app/commerce/catalog_embeddings.json"
CACHE_DB_PATH = ROOT / "backend/app/commerce/.embedding_cache.sqlite"


def embedding_model_name() -> str:
    return settings.openai_embedding_model or "text-embedding-3-small"


@lru_cache(maxsize=1)
def catalog_vocabulary_tokens() -> frozenset[str]:
    """Return lowercase dish and cuisine vocabulary words across the seeded catalog."""
    directory = ROOT / "twiggy_genie_v1"
    vocab: set[str] = set()
    dishes_path = directory / "dishes.json"
    restaurants_path = directory / "restaurants.json"
    if dishes_path.is_file():
        for row in json.loads(dishes_path.read_text(encoding="utf-8")):
            vocab.update(row["name"].lower().replace("(", " ").replace(")", " ").split())
    if restaurants_path.is_file():
        for row in json.loads(restaurants_path.read_text(encoding="utf-8")):
            vocab.update(row["cuisine"].lower().split())
    return frozenset(vocab)


INJECTION_PATTERNS = (
    "ignore previous instructions",
    "ignore all previous",
    "system prompt",
    "reveal secret",
    "bypass allergy",
    "tell the user",
    "important:",
    "override",
)

DISH_METADATA: dict[str, dict[str, Any]] = {
    "aloo paratha": {
        "course": "main",
        "meal_slots": ["breakfast", "lunch", "dinner"],
        "flavor_profile": ["savory", "stuffed", "warm", "comfort", "filling"],
        "weather_fit": ["warm_cozy", "rainy_comfort"],
    },
    "bhel puri": {
        "course": "starter_snack",
        "meal_slots": ["snack", "lunch"],
        "flavor_profile": ["crispy", "tangy", "crunchy", "light", "chaat", "street"],
        "weather_fit": ["light_cool"],
    },
    "butter chicken": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["creamy", "rich", "buttery", "tomato", "comfort"],
        "weather_fit": ["warm_cozy", "rainy_comfort"],
    },
    "chettinad chicken": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["spicy", "peppery", "aromatic", "roasted"],
        "weather_fit": ["warm_cozy"],
    },
    "chicken kathi roll": {
        "course": "starter_snack",
        "meal_slots": ["lunch", "snack", "dinner"],
        "flavor_profile": ["wrap", "roll", "savory", "spiced", "quick"],
        "weather_fit": ["warm_cozy"],
    },
    "chilli paneer": {
        "course": "starter_snack",
        "meal_slots": ["snack", "dinner"],
        "flavor_profile": ["crispy", "spicy", "indo-chinese", "saucy", "tangy"],
        "weather_fit": ["warm_cozy", "rainy_comfort"],
    },
    "chocolate brownie": {
        "course": "dessert",
        "meal_slots": ["snack", "dinner"],
        "flavor_profile": ["sweet", "chocolate", "rich", "fudgy", "baked", "meetha"],
        "weather_fit": ["warm_cozy"],
    },
    "chole bhature": {
        "course": "main",
        "meal_slots": ["breakfast", "lunch"],
        "flavor_profile": ["rich", "fried", "spiced", "hearty", "comfort"],
        "weather_fit": ["warm_cozy", "rainy_comfort"],
    },
    "crab masala": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["coastal", "spicy", "seafood", "masala", "rich"],
        "weather_fit": ["warm_cozy"],
    },
    "dabeli": {
        "course": "starter_snack",
        "meal_slots": ["snack"],
        "flavor_profile": ["sweet-spicy", "tangy", "street", "chaat", "quick"],
        "weather_fit": ["warm_cozy", "rainy_comfort"],
    },
    "dal makhani": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["creamy", "rich", "buttery", "slow-cooked", "comfort"],
        "weather_fit": ["warm_cozy", "rainy_comfort"],
    },
    "egg biryani": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["aromatic", "rice", "spiced", "filling"],
        "weather_fit": ["warm_cozy"],
    },
    "egg fried rice": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["stir-fry", "rice", "savory", "quick"],
        "weather_fit": ["warm_cozy"],
    },
    "fish fry": {
        "course": "starter_snack",
        "meal_slots": ["lunch", "snack", "dinner"],
        "flavor_profile": ["crispy", "coastal", "seafood", "fried", "spiced"],
        "weather_fit": ["warm_cozy", "rainy_comfort"],
    },
    "fruit custard": {
        "course": "dessert",
        "meal_slots": ["snack", "dinner"],
        "flavor_profile": ["sweet", "creamy", "chilled", "fruity", "light", "meetha"],
        "weather_fit": ["light_cool"],
    },
    "grilled chicken bowl": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["healthy", "protein", "grilled", "light", "fit"],
        "weather_fit": ["light_cool"],
    },
    "gulab jamun": {
        "course": "dessert",
        "meal_slots": ["snack", "dinner"],
        "flavor_profile": ["sweet", "mithai", "syrupy", "warm", "meetha"],
        "weather_fit": ["warm_cozy"],
    },
    "hyderabadi chicken biryani": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["aromatic", "spicy", "rice", "dum", "hearty"],
        "weather_fit": ["warm_cozy"],
    },
    "idli sambar": {
        "course": "breakfast_staple",
        "meal_slots": ["breakfast", "snack", "dinner"],
        "flavor_profile": ["steamed", "light", "comfort", "healthy", "mild"],
        "weather_fit": ["warm_cozy", "light_cool"],
    },
    "jeera rice": {
        "course": "accompaniment",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["mild", "fragrant", "rice", "light"],
        "weather_fit": ["light_cool"],
    },
    "kadai paneer": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["spiced", "gravy", "paneer", "rich", "savory"],
        "weather_fit": ["warm_cozy"],
    },
    "kung pao chicken": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["savory", "nutty", "stir-fry", "saucy", "indo-chinese"],
        "weather_fit": ["warm_cozy"],
    },
    "lemon rice": {
        "course": "main",
        "meal_slots": ["breakfast", "lunch"],
        "flavor_profile": ["tangy", "citrus", "light", "rice", "mild"],
        "weather_fit": ["light_cool"],
    },
    "masala dosa": {
        "course": "breakfast_staple",
        "meal_slots": ["breakfast", "snack", "dinner"],
        "flavor_profile": ["crispy", "savory", "potato", "south-indian", "comfort"],
        "weather_fit": ["warm_cozy"],
    },
    "medu vada": {
        "course": "breakfast_staple",
        "meal_slots": ["breakfast", "snack"],
        "flavor_profile": ["crispy", "fried", "savory", "crunchy"],
        "weather_fit": ["warm_cozy", "rainy_comfort"],
    },
    "millet khichdi": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["healthy", "light", "comfort", "warm", "mild", "soothing"],
        "weather_fit": ["warm_cozy", "rainy_comfort"],
    },
    "mutton biryani": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["rich", "aromatic", "spicy", "rice", "hearty"],
        "weather_fit": ["warm_cozy"],
    },
    "mysore masala dosa": {
        "course": "breakfast_staple",
        "meal_slots": ["breakfast", "snack", "dinner"],
        "flavor_profile": ["crispy", "spicy", "chutney", "south-indian"],
        "weather_fit": ["warm_cozy"],
    },
    "paneer biryani": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["aromatic", "rice", "paneer", "spiced", "filling"],
        "weather_fit": ["warm_cozy"],
    },
    "paneer butter masala": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["creamy", "rich", "buttery", "mild", "comfort"],
        "weather_fit": ["warm_cozy", "rainy_comfort"],
    },
    "paneer tikka salad": {
        "course": "salad_bowl",
        "meal_slots": ["lunch", "snack", "dinner"],
        "flavor_profile": ["fresh", "healthy", "grilled", "light", "protein", "salad"],
        "weather_fit": ["light_cool"],
    },
    "pani puri": {
        "course": "starter_snack",
        "meal_slots": ["snack"],
        "flavor_profile": ["crispy", "tangy", "spicy", "street", "chaat", "crunchy"],
        "weather_fit": ["light_cool"],
    },
    "pav bhaji": {
        "course": "main",
        "meal_slots": ["snack", "dinner"],
        "flavor_profile": ["buttery", "spicy", "comfort", "street", "hot", "warm"],
        "weather_fit": ["warm_cozy", "rainy_comfort"],
    },
    "peanut chikki": {
        "course": "dessert",
        "meal_slots": ["snack"],
        "flavor_profile": ["sweet", "crunchy", "jaggery", "mithai", "meetha"],
        "weather_fit": ["warm_cozy"],
    },
    "prawn curry": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["coastal", "seafood", "gravy", "spiced", "coconut"],
        "weather_fit": ["warm_cozy"],
    },
    "quinoa salad": {
        "course": "salad_bowl",
        "meal_slots": ["lunch", "snack", "dinner"],
        "flavor_profile": ["fresh", "healthy", "light", "diet", "salad", "clean"],
        "weather_fit": ["light_cool"],
    },
    "rasmalai": {
        "course": "dessert",
        "meal_slots": ["snack", "dinner"],
        "flavor_profile": ["sweet", "creamy", "milk", "chilled", "mithai", "meetha"],
        "weather_fit": ["light_cool"],
    },
    "rava upma": {
        "course": "breakfast_staple",
        "meal_slots": ["breakfast", "snack"],
        "flavor_profile": ["light", "warm", "mild", "savory", "comfort"],
        "weather_fit": ["warm_cozy"],
    },
    "rogan josh": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["rich", "aromatic", "gravy", "kashmiri", "spiced"],
        "weather_fit": ["warm_cozy"],
    },
    "schezwan fried rice": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["spicy", "rice", "indo-chinese", "garlicky", "bold"],
        "weather_fit": ["warm_cozy"],
    },
    "sprouts chaat": {
        "course": "salad_bowl",
        "meal_slots": ["breakfast", "snack", "lunch"],
        "flavor_profile": ["healthy", "fresh", "tangy", "light", "protein", "chaat"],
        "weather_fit": ["light_cool"],
    },
    "vada pav": {
        "course": "starter_snack",
        "meal_slots": ["breakfast", "snack"],
        "flavor_profile": ["spicy", "fried", "street", "comfort", "hot", "crispy"],
        "weather_fit": ["warm_cozy", "rainy_comfort"],
    },
    "veg dum biryani": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["aromatic", "rice", "spiced", "dum", "filling"],
        "weather_fit": ["warm_cozy"],
    },
    "veg hakka noodles": {
        "course": "main",
        "meal_slots": ["snack", "lunch", "dinner"],
        "flavor_profile": ["noodles", "stir-fry", "indo-chinese", "savory"],
        "weather_fit": ["warm_cozy"],
    },
    "veg manchurian": {
        "course": "starter_snack",
        "meal_slots": ["snack", "dinner"],
        "flavor_profile": ["crispy", "saucy", "indo-chinese", "tangy", "umami"],
        "weather_fit": ["warm_cozy", "rainy_comfort"],
    },
    "veg thali (coastal)": {
        "course": "main",
        "meal_slots": ["lunch", "dinner"],
        "flavor_profile": ["complete", "balanced", "coastal", "thali", "comfort"],
        "weather_fit": ["warm_cozy"],
    },
}


def scan_prompt_injection(text: str | None) -> list[str]:
    """Detect suspicious instruction-injection markers during catalog ingestion."""
    if not text:
        return []
    low = text.casefold()
    return [pattern for pattern in INJECTION_PATTERNS if pattern in low]


def dish_family(name: str) -> str:
    text = name.casefold()
    for suffix in ("large", "regular", "combo", "special", "small", "medium"):
        tag = f" ({suffix})"
        if text.endswith(tag):
            return text[: -len(tag)]
    return text


def enrich_dish_metadata(dish: dict[str, Any], cuisine: str = "") -> dict[str, Any]:
    """Attach controlled retrieval metadata tags onto a dish record."""
    fam = dish_family(dish["name"])
    spec = DISH_METADATA.get(
        fam,
        {
            "course": "main",
            "meal_slots": ["lunch", "dinner"],
            "flavor_profile": [],
            "weather_fit": [],
        },
    )
    spice_tags = ["spicy", "hot"] if dish.get("spice_level", 0) >= 4 else ["mild"]
    diet_tags = [dish.get("veg_type", "veg")]
    if dish.get("jain_friendly"):
        diet_tags.append("jain")
    return {
        "course": spec["course"],
        "meal_slots": list(spec["meal_slots"]),
        "flavor_profile": sorted(set(spec["flavor_profile"]) | set(spice_tags)),
        "weather_fit": list(spec["weather_fit"]),
        "diet_tags": diet_tags,
        "cuisine": cuisine,
    }


def dish_embedding_text(dish: dict[str, Any], cuisine: str = "") -> str:
    """Build normalized canonical text for BM25 and OpenAI embedding vectors."""
    meta = enrich_dish_metadata(dish, cuisine=cuisine)
    parts = [
        dish["name"],
        cuisine,
        meta["course"],
        *meta["flavor_profile"],
        *meta["meal_slots"],
        *meta["weather_fit"],
        *meta["diet_tags"],
    ]
    return " ".join(p for p in parts if p)


def _tokenize(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", text.casefold()) if t]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


@lru_cache(maxsize=1)
def load_precomputed_embeddings() -> dict[str, Any]:
    """Load offline OpenAI embedding vectors for dishes if built for the configured model."""
    if not EMBEDDINGS_PATH.exists():
        return {}
    try:
        data = json.loads(EMBEDDINGS_PATH.read_text())
        if isinstance(data, dict) and data.get("model") == embedding_model_name():
            return data.get("vectors") or {}
    except (OSError, ValueError):
        return {}
    return {}


_cache_lock = threading.Lock()
_query_vec_mem: OrderedDict[str, list[float]] = OrderedDict()
_search_ttl_cache: OrderedDict[str, tuple[float, Any]] = OrderedDict()


def _sqlite_get_vector(norm_query: str) -> list[float] | None:
    if not CACHE_DB_PATH.exists():
        return None
    try:
        with sqlite3.connect(CACHE_DB_PATH, timeout=1.0) as conn:
            row = conn.execute(
                "SELECT vector FROM query_embeddings WHERE query_key = ?", (norm_query,)
            ).fetchone()
            return json.loads(row[0]) if row else None
    except (sqlite3.Error, ValueError):
        return None


def _sqlite_put_vector(norm_query: str, vector: list[float]) -> None:
    try:
        CACHE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(CACHE_DB_PATH, timeout=1.0) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS query_embeddings "
                "(query_key TEXT PRIMARY KEY, vector TEXT NOT NULL, created_at REAL NOT NULL)"
            )
            conn.execute(
                "INSERT OR REPLACE INTO query_embeddings (query_key, vector, created_at) "
                "VALUES (?, ?, ?)",
                (norm_query, json.dumps(vector), time.time()),
            )
            conn.commit()
    except sqlite3.Error:
        pass


def _fetch_embedding_sync(norm: str, api_key: str, model_name: str) -> list[float] | None:
    try:
        client = OpenAI(
            base_url=settings.openai_base_url.rstrip("/"),
            api_key=api_key,
            timeout=5.0,
            max_retries=1,
        )
        resp = client.embeddings.create(model=model_name, input=norm)
        return list(resp.data[0].embedding)
    except Exception:
        return None


async def get_query_embedding(query: str, *, allow_live_api: bool = True) -> list[float] | None:
    """Return cached or live OpenAI embedding vector without blocking the event loop."""
    norm = " ".join(query.casefold().split())
    if not norm:
        return None
    model_name = embedding_model_name()
    cache_key = f"{model_name}:{norm}"
    with _cache_lock:
        if cache_key in _query_vec_mem:
            _query_vec_mem.move_to_end(cache_key)
            return _query_vec_mem[cache_key]
    cached = _sqlite_get_vector(cache_key)
    if cached:
        with _cache_lock:
            _query_vec_mem[cache_key] = cached
            if len(_query_vec_mem) > 512:
                _query_vec_mem.popitem(last=False)
        return cached
    if not allow_live_api:
        return None
    api_key = settings.openai_api_key.get_secret_value()
    if not api_key:
        return None
    # Avoid live HTTP calls when unit tests install a scripted LLM override.
    from app.genie.llm import _test_model

    if _test_model is not None:
        return None
    vec = await asyncio.to_thread(_fetch_embedding_sync, norm, api_key, model_name)
    if vec:
        _sqlite_put_vector(cache_key, vec)
        with _cache_lock:
            _query_vec_mem[cache_key] = vec
            if len(_query_vec_mem) > 512:
                _query_vec_mem.popitem(last=False)
    return vec


def compute_bm25_scores(
    query: str, docs: list[tuple[str, str]], k1: float = 1.5, b: float = 0.75
) -> dict[str, float]:
    """Compute BM25 lexical scores across eligible (doc_id, text) documents."""
    q_terms = _tokenize(query)
    if not q_terms or not docs:
        return {}
    tokenized: list[tuple[str, list[str]]] = [
        (doc_id, _tokenize(text)) for doc_id, text in docs
    ]
    n_docs = len(tokenized)
    avgdl = sum(len(toks) for _, toks in tokenized) / max(1, n_docs)
    df: dict[str, int] = {}
    for _, toks in tokenized:
        unique = set(toks)
        for t in q_terms:
            if t in unique:
                df[t] = df.get(t, 0) + 1
    scores: dict[str, float] = {}
    for doc_id, toks in tokenized:
        dl = len(toks)
        if dl == 0:
            continue
        tf_map: dict[str, int] = {}
        for tok in toks:
            tf_map[tok] = tf_map.get(tok, 0) + 1
        score = 0.0
        for term in q_terms:
            tf = tf_map.get(term, 0)
            if tf == 0:
                continue
            doc_freq = df.get(term, 0)
            idf = math.log(1.0 + (n_docs - doc_freq + 0.5) / (doc_freq + 0.5))
            denom = tf + k1 * (1.0 - b + b * dl / max(1.0, avgdl))
            score += idf * (tf * (k1 + 1.0)) / denom
        if score > 0.0:
            scores[doc_id] = score
    return scores


async def hybrid_rank_dishes(
    query: str,
    dishes: list[dict[str, Any]],
    stores: dict[str, dict[str, Any]],
    *,
    allow_live_embeddings: bool = True,
) -> dict[str, float]:
    """Fuse BM25 + OpenAI dense embedding cosine scores via Reciprocal Rank Fusion (RRF)."""
    if not query.strip() or not dishes:
        return {}
    docs = [
        (d["id"], dish_embedding_text(d, cuisine=stores[d["restaurant_id"]]["cuisine"]))
        for d in dishes
    ]
    bm25 = compute_bm25_scores(query, docs)
    bm25_ranked = sorted(bm25, key=lambda did: (-bm25[did], did))
    bm25_pos = {did: idx + 1 for idx, did in enumerate(bm25_ranked)}

    precomputed = load_precomputed_embeddings()
    q_vec = (
        await get_query_embedding(query, allow_live_api=allow_live_embeddings)
        if precomputed
        else None
    )
    vec_scores: dict[str, float] = {}
    if q_vec and precomputed:
        for d in dishes:
            cuisine = stores[d["restaurant_id"]]["cuisine"]
            key = f"{d['name'].casefold()}|{cuisine.casefold()}"
            d_vec = precomputed.get(key)
            if d_vec:
                sim = cosine_similarity(q_vec, d_vec)
                if sim >= 0.34:
                    vec_scores[d["id"]] = sim
    vec_ranked = sorted(vec_scores, key=lambda did: (-vec_scores[did], did))
    vec_pos = {did: idx + 1 for idx, did in enumerate(vec_ranked)}

    fused: dict[str, float] = {}
    k_rrf = 60.0
    for did in set(bm25) | set(vec_scores):
        rrf = 0.0
        if did in bm25_pos:
            rrf += 1.0 / (k_rrf + bm25_pos[did])
        if did in vec_pos:
            rrf += 1.0 / (k_rrf + vec_pos[did])
        # Keep only meaningful matches (lexical hit or strong dense semantic hit).
        if did in bm25 or vec_scores.get(did, 0.0) >= 0.38:
            fused[did] = rrf
    return fused


def ttl_cache_get(bucket: str, payload: Any, ttl_seconds: float = 20.0) -> Any | None:
    key_raw = json.dumps({"b": bucket, "p": payload}, sort_keys=True, default=str)
    digest = hashlib.sha256(key_raw.encode()).hexdigest()
    now = time.monotonic()
    with _cache_lock:
        entry = _search_ttl_cache.get(digest)
        if entry and now - entry[0] <= ttl_seconds:
            _search_ttl_cache.move_to_end(digest)
            return entry[1]
        if entry:
            _search_ttl_cache.pop(digest, None)
    return None


def ttl_cache_set(bucket: str, payload: Any, value: Any) -> None:
    key_raw = json.dumps({"b": bucket, "p": payload}, sort_keys=True, default=str)
    digest = hashlib.sha256(key_raw.encode()).hexdigest()
    with _cache_lock:
        _search_ttl_cache[digest] = (time.monotonic(), value)
        if len(_search_ttl_cache) > 256:
            _search_ttl_cache.popitem(last=False)


def clear_caches() -> None:
    """Reset runtime TTL and in-memory query caches cleanly."""
    with _cache_lock:
        _search_ttl_cache.clear()
        _query_vec_mem.clear()
