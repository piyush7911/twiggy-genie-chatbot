# Twiggy Genie — System Architecture & Technical Specification

> **Design Scope:** Technical architecture, trust boundaries, data model, hierarchical multi-agent runtime, hybrid retrieval pipeline, ordering state machine, and engineering trade-offs for **Twiggy Genie** (`moonshotai.kimi-k2.5` / OpenAI-compatible + `text-embedding-3-small`, FastAPI, Streamable HTTP MCP, PostgreSQL, React 19).  
> Setup and CLI reproduction live in [README.md](README.md); endpoint and payload contracts live in [backend/README.md](backend/README.md).

---

## 1. Executive Summary & System Invariants

Twiggy Genie solves safe natural-language commerce across three decoupled planes sharing a single transactional core:
1. **Twiggy Commerce Engine** — Catalog discovery, delivery ETA estimation, scoped budget rules, versioned carts, multi-diner optimization, and an asynchronous order lifecycle simulator over PostgreSQL.
2. **Authenticated Remote MCP Server (`/mcp`)** — Stateless Streamable HTTP Model Context Protocol server exposing 8 schema-validated tools with per-user Bearer isolation plus a progressive single-file **MCP Apps** UI resource (`ui://twiggy-genie/app.html`, `text/html;profile=mcp-app`) for interactive cards inside Claude, ChatGPT, VS Code, and Cursor.
3. **Genie Multi-Agent Web App** — Lock-free OpenAI Agents SDK coordinator streaming live SSE traces, interactive dish/restaurant cards, review prompts, adaptive taste memory, voice input/TTS output, and `#invite=` group drafts.

### Non-Negotiable Architectural Invariants

- **Credential-Derived Identity:** Authenticated principals resolve exclusively from Argon2-backed `HttpOnly` cookie sessions (`X-CSRF-Token` + `Origin` enforced) or SHA-256 digested Bearer tokens (`/api/eval/token`, personal API tokens, and short-lived per-turn loopback credentials). Natural-language chat never switches users.
- **Safety & Financial Authority in Code:** Prompts and `.md` skills steer language interpretation; transactional PostgreSQL code inside [`commerce/service.py`](backend/app/commerce/service.py), [`commerce/cart.py`](backend/app/commerce/cart.py), and [`commerce/orders.py`](backend/app/commerce/orders.py) strictly enforces dietary compatibility, canonical allergens, closed restaurants, scoped/overall budget caps, and confirmation/challenge tokens.
- **Zero Direct Model Mutability:** Genie possesses zero repository imports to mutate carts or orders—every action passes through real Streamable HTTP `/mcp`.
- **Lock-Free Inference:** Database transactions commit immediately after reading turn state; LLM inference, subagent delegation, and HTTP MCP calls execute without holding PostgreSQL row locks; database locks re-acquire solely inside atomic MCP/REST writes.
- **Two-Stage Data Sanitization:** Untrusted restaurant `description` fields are scanned on seed and discarded from runtime responses, while [`sanitize_tool_payload`](backend/app/genie/hooks.py) recursively strips `description`, `confirmation_id`, and `challenge_id` before any payload reaches LLM context.

---

## 2. Single-Origin Deployment & Trust Topology

```mermaid
flowchart TD
    subgraph Clients["Client Planes"]
        SPA["React 19 SPA (SSE Chat, Voice In + TTS Out, Cart, Master-Detail Orders)"]
        EXT["External MCP Clients (Claude Desktop, Cursor, Gemini, Inspector, Eval)"]
    end

    subgraph Edge["Single-Origin FastAPI Edge (main.py)"]
        HOST["TrustedHostMiddleware + Security Headers"]
        CSRF["Origin + X-CSRF-Token Cookie Gate"]
        BEARER["Bearer Digest Auth Gate (/mcp)"]
    end

    subgraph AgentPlane["Lock-Free Agent Runtime (genie/)"]
        CTRL["Turn Controller (controller.py)"]
        ORCH["Main Orchestrator (parallel_tool_calls=False)"]
        SUB["4 Subagents: Catalog · Cart · Order · Safety"]
        HOOKS["GenieRunHooks (Turn/Tool Caps + Telemetry)"]
        SKILLS["Progressive Markdown Skills (skills/*.md)"]
        CTRL --> ORCH --> SUB
        ORCH -.-> HOOKS
        ORCH -.-> SKILLS
    end

    subgraph CorePlane["Shared Domain & Retrieval Core (commerce/)"]
        SVC["Command Dispatcher (service.py)"]
        HYB["Hybrid Ranker: BM25 + OpenAI Embeddings + RRF"]
        SOLV["Multi-Diner Branch & Bound Solver (meals.py)"]
        ENG["Cart, Scoped Rules & Order Engine (cart.py, orders.py)"]
        SVC --> HYB
        SVC --> SOLV
        SVC --> ENG
    end

    subgraph DataPlane["Persistence & Background Workers"]
        DB[("PostgreSQL (Neon / PgBouncer + Row Locks)")]
        VEC["Catalog Vectors JSON + SQLite Query Cache"]
        SIM["Order Simulator Task (20s Stage Cadence)"]
        SSE["Ordered User Event Stream (/api/events)"]
        TRACE["TurnTrace & Zero-LLM Faithfulness"]
    end

    SPA -->|"HTTPS Cookie + CSRF"| HOST --> CSRF --> CTRL
    CSRF --> SVC
    EXT -->|"HTTPS Bearer"| HOST --> BEARER --> SVC
    SUB -->|"Loopback Ephemeral Bearer"| BEARER
    HYB --> VEC
    ENG --> DB
    CTRL --> TRACE --> DB
    SIM --> DB --> SSE --> SPA
```

### Routing & Lifecycle Ordering ([`main.py`](backend/app/main.py))

- Explicit health (`/healthz`, `/readyz`), REST (`/api/*`), and static bundle (`/assets`, `/`, `/app/*` when `web/dist` exists) routes register ahead of the trailing `/mcp` ASGI mount (`stateless_http=True`, `json_response=True`).
- `server.session_manager.run()` and background `simulator()` share FastAPI’s `lifespan` context manager for clean startup and cancellation on shutdown.
- `TrustedHostMiddleware` and MCP `TransportSecuritySettings` restrict `Host` headers to `localhost`, `127.0.0.1`, and `settings.public_origin`. Non-browser MCP clients omit `Origin` and authenticate strictly via Bearer headers (`ApiKey` / `eval` credentials reject cookie auth).

---

## 3. Data Model & Concurrency Architecture

```mermaid
erDiagram
    users ||--o{ credentials : "issues"
    users ||--o{ orders : "owns"
    users ||--o{ receipts : "idempotency keys"
    users ||--o{ events : "SSE stream"
    users ||--o{ proposals : "meal snapshots"
    users ||--o{ group_drafts : "hosts"
    users ||--o{ chat_messages : "turns"
    users ||--o{ turn_traces : "observability"
    restaurants ||--o{ dishes : "serves"
    restaurants ||--o{ group_drafts : "targeted by"
    group_drafts ||--o{ invites : "mints"
```

### Storage & Isolation Specifications ([`db/models.py`](backend/app/db/models.py), [`db/session.py`](backend/app/db/session.py))

- **PostgreSQL Pool Configuration:** `create_async_engine` rewrites `postgresql://` → `postgresql+psycopg://`, sets `pool_pre_ping=True`, `pool_timeout=5`, `connect_timeout=5`, `hide_parameters=True`, and `prepare_threshold=None` for full Neon / PgBouncer transaction-pooler compatibility; Alembic runs via `DIRECT_DATABASE_URL`.
- **Serialized Per-User Row Locks:** Mutations acquire `SELECT ... FOR UPDATE` on the owning `users` row (`authenticate(..., lock=True)`), eliminating cross-line deadlocks and race conditions across simultaneous browser clicks, SSE turns, and `/mcp` retries. Always follows `users` → `orders` lock ordering (`with_for_update(skip_locked=True)` in the simulator).
- **JSONB Snapshot Entities:**
  - `users`: `profile` (`city`, `diet`, `allergens`, `budget`, optional `address`, `lat`, `lng`, `likes`, `dislikes`, `liked_cuisines`, `favorite_restaurants`), `cart` (`cart_id`, `version`, `restaurant_id`, `lines`, `limits`, `override_budget`, `undo_until`, `change_id`), `preview` (5-min `confirmation_id`, `challenge_id`, `quote`), `preferences` (`opt_in`, `since`, `rank_by`, `preferred_spice_max`, `time_aware`, `memory_sources`), `conversation`, and monotonic `cursor`.
  - `orders` + `receipts`: Unique index on `orders.confirmation` guarantees at-most-once placement across retries; `receipts` `(owner, key, fingerprint, result)` makes `POST` mutations idempotent on identical `request_id` + payload and returns `409` on payload mismatch.
  - `proposals` & `group_drafts`: Time-bounded (5 min) multi-diner/group cart snapshots validated against `expected_version` and stale restaurant switches (`acknowledge_switch=true`).
  - `chat_messages` & `turn_traces`: Thread revisions guarded optimistically (`expected_revision`) alongside per-turn observability records (`latency_ms`, `llm_calls`, token counts, USD cost, `tool_failures`, `cutoff_hit`, `feedback`, and `faithfulness_score`).

---

## 4. Hierarchical Multi-Agent Runtime & Memory

```mermaid
flowchart TB
    USR["User Input (English, Hinglish, Typos, Multi-Intent)"] --> ORCH["Main Orchestrator (OpenAI-compatible / kimi-k2.5, temp=0, parallel_tool_calls=False)"]

    ORCH -->|"Identity / Off-Topic / Working Memory Q&A"| DIRECT["Direct Grounded Reply (0 Subagent Calls)"]
    ORCH -->|"Ambiguous Intent / Missing Target"| CLARIFY["Single '?' Clarification (0 Tools Called)"]

    ORCH -->|"1. Allergies, Diets, Impossible Removals"| SAF["safety_agent (safety-and-allergens)"]
    ORCH -->|"2. Food Search, Menus, Pagination, Multi-Diner"| CAT["catalog_agent (catalog-search, meal-planning, safety-and-allergens)"]
    ORCH -->|"3. Limits, Add/Edit/Swap/Clear, Chat Override, Taste Write"| CART["cart_agent (cart-and-edits, safety-and-allergens)"]
    ORCH -->|"4. Preview, Track, Cancel, Usual History"| ORD["order_agent (checkout-and-orders)"]
```

### Orchestration Controls & Skill Architecture

- **Role Discrimination via Progressive `.md` Skills ([`skills/`](backend/app/genie/skills)):** Skills are loaded without regexes via [`skills.py`](backend/app/genie/skills.py). Static persona and skill rules sit at the prompt prefix ahead of dynamic JSON `working_memory` and episodic history to maximize OpenAI prompt-prefix cache hits.
- **Sequential Tool Execution (`parallel_tool_calls=False`):** Orchestrator enforces sequential execution across delegations so compound turns (such as `delegate_safety_agent` or `delegate_cart_agent(set_session_limits)` → `delegate_catalog_agent`) commit restrictions/scoped rules to PostgreSQL before catalog queries execute.
- **Execution Bounds & Resilient Fallback ([`hooks.py`](backend/app/genie/hooks.py)):**

| Control Constant | Value | Enforcement Behavior |
| --- | ---: | --- |
| `MAX_ORCHESTRATOR_TURNS` | `10` | Bounds top-level coordination loops |
| `MAX_SUBAGENT_TURNS` | `5` | Bounds per-specialist reasoning steps (`as_tool`) |
| `MAX_SUBAGENT_DELEGATIONS` | `6` | Allows multi-domain chains while halting cyclic delegation |
| `MAX_MCP_CALLS_PER_TURN` | `16` | Raises `BudgetCutoffError` cleanly, setting `TurnTrace.cutoff_hit` |
| `ORCHESTRATOR_WALL_TIMEOUT_S` | `50.0 s` | Hard wall-clock turn timeout with safe partial-state summary |
| `SUBAGENT_WALL_TIMEOUT_S` | `22.0 s` | Per-subagent timeout wrapper inside `_bounded_tool` |

- **Subagent Token Budgets (`max_tokens`):** `Orchestrator` (`550`), `Catalog Agent` (`550`), `Cart Agent` (`450`), `Order Agent` (`400`), `Safety Agent` (`350`).

### Three-Layer Memory Model ([`memory.py`](backend/app/genie/memory.py))

1. **Live Session Working Memory:** Rebuilt from verified DB state every turn (`user_profile`, `taste_memory`, `effective_session_limits`, `cart`, `displayed_options[:25]` preserving 1-based ordinals and `requested_quantity`, `last_search`, `pending_budget_override`, and `active_order_id`).
2. **Sliding-Window Episodic History:** Fetches up to `24` recent turns—keeping the last `8` verbatim (including compact dish/restaurant summaries in `_summarize_reply`) and condensing older turns into an upfront context summary line.
3. **Adaptive Long-Term Taste Memory:** When `opt_in=true`, placing orders 2+ times auto-promotes recurring cuisines, dishes, and restaurants into `user.profile` (`orders.py`) with provenance labels (`"ordered Nx"`, `"saved in chat"`, `"edited in preferences"`), all wipeable via `Forget order memory`.
4. **Chat-Only Over-Budget Overrides (`apply_chat_budget_override`):** When adding an item crosses the user's budget (`BUDGET_EXCEEDED`), `pending_budget_override` persists across turns. Explicit user confirmation raises `user.cart["limits"]["override_budget"]` **strictly for that chat session**, leaving `user.profile["budget"]` untouched.

---

## 5. Hybrid Retrieval, Enrichment & Caching Pipeline

```mermaid
flowchart LR
    SEED["Catalog Seed (seed.py)"] --> SCAN["Injection Scan & Discard Description"] --> TAG["Structured Metadata Tags (course, meal_slots, flavor, weather)"]
    TAG --> POOL["Stage 1: SQL & Policy Filter (City, Open, Diet, 7 Allergens, Scoped Rules, ETA, Cap)"]

    POOL --> EX{"Exact Token Match Found?"}
    EX -->|"Yes (or REST compact=False)"| S2["Stage 2: Personalized Reranker"]
    EX -->|"No & Genie compact=True"| HYB["Hybrid Scoring: BM25 + 1536D Cosine + RRF (k=60)"] --> S2

    S2 --> OUT{"Non-Empty?"}
    OUT -->|"Yes"| RES["Return Dishes & Restaurants + Cursor"]
    OUT -->|"No"| DIAG["diagnose_empty_search(): unavailable_in_city vs exceeds_budget_or_eta"]
```

### Technical Retrieval & Caching Specs ([`catalog.py`](backend/app/commerce/catalog.py), [`enrichment.py`](backend/app/commerce/enrichment.py))

- **ETA & Monetary Precision:** `travel_minutes()` applies spherical Haversine distance at `20 km/h` from user coordinates (or city-centre medians) plus parallel dish `prep_minutes`. All amounts store integer paise (`strict_under=true` yields `X * 100 - 1`).
- **Precomputed & Non-Blocking Query Embeddings:** [`scripts/build_embeddings.py`](scripts/build_embeddings.py) precomputes `230` deduplicated `text-embedding-3-small` (`1536D`) vectors covering all `3,000` catalog dishes (`catalog_embeddings.json`). Live query embeddings run inside `await asyncio.to_thread(_fetch_embedding_sync, ...)` (`5.0s` HTTP timeout, `1` retry) so `uvicorn`'s asyncio loop never stalls.
- **Hybrid Fusion Formula:** Fuses **BM25** (`k1=1.5`, `b=0.75`) over dish names, cuisines, and enriched tags with dense **Cosine Similarity** (`sim >= 0.34`, dense-only keep `>= 0.38`) using Reciprocal Rank Fusion (`k_rrf = 60.0`):

$$\text{RRF}(d) = \frac{1}{60 + \text{rank}_{\text{BM25}}(d)} + \frac{1}{60 + \text{rank}_{\text{dense}}(d)}$$

- **Multi-Layer Cache:**
  - **L1 Memory Vector Cache:** Thread-safe `OrderedDict` (512 entries).
  - **L2 Persistent Embedding Cache:** Local SQLite store (`backend/app/commerce/.embedding_cache.sqlite`) keyed by `(embedding_model, normalized_query)`.
  - **Compact Search TTL Cache:** In-memory `OrderedDict` (`20.0s` TTL, 256 entries) keyed by SHA-256 of user ID, query, filters, and profile/cart versions.
- **Stage-2 Personalized Rerank:** Sorts eligible candidates by `(is_disliked, hybrid_rank, requested_sort_key, not is_liked, exceeds_preferred_spice, not meal_slot_fit, different_cart_restaurant, rating, eta, unit_paise, id)`.

---

## 6. Checkout Security & Order Lifecycle Simulator

```mermaid
sequenceDiagram
    participant U as Browser Client
    participant G as Genie / /mcp
    participant D as PostgreSQL Lock

    U->>G: Request checkout ("Place my order")
    G->>D: preview_order(expected_version)
    D-->>D: Validate diet, 7 allergens, open restaurant, budget, scoped rules
    D-->>G: Issue 5m confirmation_id (stripped from LLM payloads)
    G-->>U: Display "Review your order" card
    U->>G: button="rendered" (acknowledges visible card)
    U->>G: Explicit confirm click or yes/confirm reply (reply_to_prompt_id)
    G->>D: place_order(confirmation_id)
    alt Cart total <= INR 2,000
        D-->>U: PLACED (creates immutable order receipt)
    else Cart total > INR 2,000
        D-->>U: SECOND_CONFIRMATION_REQUIRED + challenge card
        U->>G: Explicit Stage 2 Confirm
        G->>D: place_order(confirmation_id, challenge_id)
        D-->>U: PLACED (creates immutable order receipt)
    end
```

### Fast Simulator Cadence ([`orders.py`](backend/app/commerce/orders.py))

```mermaid
stateDiagram-v2
    [*] --> PLACED: "0s (Cancel Open)"
    PLACED --> ACCEPTED: "20s (Cancel Open)"
    ACCEPTED --> PREPARING: "40s (Cancel Closed)"
    PREPARING --> OUT_FOR_DELIVERY: "60s"
    OUT_FOR_DELIVERY --> DELIVERED: "80s"
    PLACED --> CANCELLED: "User Cancel"
    ACCEPTED --> CANCELLED: "User Cancel"
```

Active orders advance monotonically under `simulator()` (`1s` poll loop) and push real-time `order.updated` SSE events directly into both the active chat card (`ChatTracking`) and the Master-Detail Orders workspace (`Orders.tsx`).

---

### Text vs. Interactive Card UI Contract (Web UI & MCP Apps)

Both the Twiggy Genie Web SPA (`Thread.tsx`) and external MCP-Apps hosts (Claude, ChatGPT, VS Code, Cursor via `ui://twiggy-genie/app.html`) follow one shared presentation contract:

| User Intent | Response Format | Interactive Controls Rendered |
| --- | --- | --- |
| Identity, greetings, budget/diet policy, taste-memory recall, ambiguous clarification (`1` `?`), refusals/off-topic | **Plain Text Only** (`0` cards, `1–2` short sentences) | Text + 👍/👎 feedback & TTS speaker (Web UI) |
| Dish / restaurant recommendations, multi-cuisine, or pagination (`search_restaurants`) | **Restaurant &/or Dish Cards** + `1–2` sentence summary | **Restaurants:** `Show menu` (`get_menu`) · **Dishes:** `Best match`, diet/Jain badge, spice, allergens, `+ Add to cart` (`add_to_cart`) · `Show more` |
| Restaurant menu inspection (`get_menu`) | **Menu Dish Cards** + open/closed status | Open/closed guard, `+ Add to cart`, `Show more`, `← Back` (MCP App) |
| Cart view or cart mutation (`view_cart`, `add_to_cart`) | **Live Cart Card** + `1` sentence confirmation | Quantity `−` / `+` / remove controls, blocking-reason banners, `Your usuals` quick-add, `Preview Order` |
| Checkout review, cross-restaurant switch, cancellation, `> ₹2,000` challenge (`preview_order`, `place_order`) | **Approval / Review Card** | `Decline`, explicit `Yes, place order` / `Confirm`, or stage-2 `> ₹2,000` challenge confirmation (and natural yes/no/edit text replies) |
| Order placement, tracking, cancellation (`place_order`, `track_order`, `cancel_order`) | **Live Order Tracker Card** | 5-stage progress stepper (`0s→20s→40s→60s→80s`), timestamps, `Refresh Status`, `Cancel order` (first `40s`) |

---

## 7. Multi-Diner Solver, Group Drafts & Voice I/O

- **Multi-Diner Branch-and-Bound ([`meals.py`](backend/app/commerce/meals.py)):** Evaluates single-restaurant slot assignments (up to `6` slots, `100,000` nodes, `250 ms` CPU cap) minimizing `cheapest` or `fastest`, enforcing per-slot diet/spice/budget alongside global user allergies (`exhaustive=false` flags incomplete searches).
- **Group Drafts (`#invite=`):** Host shares opaque fragment tokens (`POST /api/groups/{id}/invites`), guests authenticate independently and contribute via `PUT /api/groups/{id}/contribution`, tokens clear from the URL hash on join, and freezing compiles a single verified meal proposal (`POST /api/groups/{id}/freeze`).
- **Voice In & TTS Out ([`Composer.tsx`](web/src/chat/Composer.tsx), [`tts.ts`](web/src/chat/tts.ts)):** Runs 100% client-side in the user's browser (zero backend audio CPU/RAM) via the **Web Speech API** (`SpeechRecognition` / `webkitSpeechRecognition`, `en-IN` live interim streaming with mandatory transcript review before sending) paired with **`window.speechSynthesis`** TTS playback.

---

## 8. Observability, Faithfulness & Evaluation

- **Live Telemetry (`TurnTrace`):** Logs end-to-end turn latency, LLM call count, prompt/completion tokens, USD cost, tool failures, cutoff hits, invoked subagents, zero-LLM `verify_faithfulness()` score (`100.00%` groundedness), and 👍/👎 UI feedback aggregated at `GET /api/metrics`.
- **65-Case Reproducible Evaluation ([`evals/suite.py`](evals/suite.py), [`evals/RESULTS.md`](evals/RESULTS.md)):** Runs all **40 official sample intents** + **25 unseen/behavioral scenarios** sequentially against temporary PostgreSQL + live `moonshotai.kimi-k2.5`: **65 / 65 (100.0%)**, **0** constraint violations, **100.00%** faithfulness, and **`27 ms`** forged-token `/mcp` guardrail verification.

---

## 9. Key Architectural Trade-Offs

| Dimension | Implemented Choice | Alternative Considered | Rationale |
| --- | --- | --- | --- |
| **Hybrid Retrieval Order** | Hard SQL/policy filter **before** in-memory BM25 + Cosine RRF (`230` vectors) | Vector similarity first in pgvector/Pinecone, then post-filter | Filtering 3,000 dishes by allergens, diet, closed stores, budget, and ETA upfront guarantees zero unsafe leaks into top-K retrieval. |
| **Agent Topology** | Hierarchical Orchestrator (`parallel_tool_calls=False`) + 4 Subagents + `.md` skills | Monolithic prompt or brittle regex intent router | Keeps domain prompts focused per role, eliminates regex brittleness across Hinglish/typos, and prevents parallel write-before-read races. |
| **Confirmation State** | Ephemeral DB tokens stripped from LLM tools + `rendered -> confirm` UI turns | Passing `confirmation_id` strings through LLM tool arguments | A prompt-injected assistant can never trigger `place_order`, bypass `> ₹2,000` challenges, or reuse expired quotes. |
| **Over-Budget Approvals** | Chat-scoped `limits["override_budget"]` leaving `user.profile["budget"]` untouched | Mutating permanent account budget on in-chat overrides | Preserves user's saved Account ceiling across sessions while allowing explicit temporary cart increases in one chat. |
| **User Cart Serialization** | Per-user `SELECT ... FOR UPDATE` over JSONB `cart`/`preview` | Multi-table foreign-key cart line joins | Eliminates partial-line locks, simplifies atomic `undo` and optimistic `expected_version`, and matches single-user serialization needs. |
