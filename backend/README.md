# Backend API & MCP Contracts

Developer contract reference for `backend/app/`. For setup and benchmark runs, see [README.md](../README.md); for system diagrams, data model, hybrid BM25+Cosine+RRF search design, agent skills, and architectural trade-offs, see [ARCHITECTURE.md](../ARCHITECTURE.md). Live OpenAPI schemas are published at `http://localhost:8000/docs`.

---

## API & MCP Endpoint Surface

| Domain | Endpoints | Auth Mode | Source |
| --- | --- | --- | --- |
| Health | `GET /healthz`, `GET /readyz` | Public | [`health.py`](app/api/health.py) |
| Identity & Eval | `POST /api/eval/token`, `POST /api/auth/signup`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/me`, `POST /api/me/tokens`, `GET /api/me/tokens`, `DELETE /api/me/tokens/{token_id}` | Public (signup/login/eval) · Session | [`identity.py`](app/api/identity.py) |
| Commerce | `GET /api/restaurants`, `POST /api/restaurants/search`, `GET /api/restaurants/{id}/menu`, `GET /api/cart`, `POST /api/cart/items`, `POST /api/orders/preview`, `POST /api/orders`, `GET /api/orders`, `GET /api/orders/{id}`, `POST /api/orders/{id}/cancel` | Session or Bearer | [`commerce.py`](app/api/commerce.py) |
| Preferences & Limits | `GET /api/me/preferences`, `DELETE /api/me/preferences`, `POST /api/cart/limits/review`, `POST /api/cart/limits/confirm`, `POST /api/cart/safety/review` | Session | [`preferences.py`](app/api/preferences.py) |
| Chat & SSE | `POST /api/chat/turns`, `GET /api/chat/{id}`, `GET /api/chat/{id}/history`, `POST /api/chat/{id}/turns/{tid}/stop`, `DELETE /api/chat/{id}`, `GET /api/events` | Session | [`chat.py`](app/api/chat.py) |
| Group Drafts | `POST /api/groups`, `POST /api/groups/{id}/invites`, `DELETE /api/groups/{id}/invites/{iid}`, `POST /api/groups/join`, `GET /api/groups/{id}`, `DELETE /api/groups/{id}/members/{mid}`, `PUT /api/groups/{id}/contribution`, `POST /api/groups/{id}/freeze`, `POST /api/groups/{id}/reopen` | Session | [`groups.py`](app/api/groups.py) |
| Observability | `GET /api/metrics`, `POST /api/chat/{cid}/turns/{tid}/feedback` | Session | [`observability.py`](app/api/observability.py) |
| Streamable MCP | `POST /mcp` (`search_restaurants`, `get_menu`, `view_cart`, `add_to_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order` + `ui://twiggy-genie/app.html` MCP App resource) | Bearer (`TransportSecuritySettings`) | [`server.py`](app/mcp_server/server.py) |

---

## Commerce & Scoped Rule Contracts

REST and `/mcp` invoke the same command dispatcher in [`app/commerce/service.py`](app/commerce/service.py) under a per-user database lock:

- **Units, Coordinates & Allergens:** Pass INR budgets as integers (`under ₹300` -> `cap_paise=29999` via `strict_under`); stored prices/totals use integer paise. Provide both `lat`/`lng` for exact Haversine distance travel at 20 km/h + max parallel dish `prep_minutes`, or omit both for city-centre median ETAs. Canonical allergens (`egg`, `soy`, `shellfish`, `gluten`, `peanut`, `dairy`, `tree_nut`) and diets (`veg`, `eggetarian`, `jain`, `nonveg`, `nonveg_only`) are enforced on every read and write.
- **Cart Mutations (`POST /api/cart/items` / `add_to_cart`):**
  - Call `GET /api/cart` or `view_cart` first to obtain `cart_id` and `expected_version`, passing a fresh `request_id` per logical write (reuse only for safe idempotent retries).
  - Supported operations: `add`, `set`, `remove`, `swap` (preserves outgoing quantity when `quantity` is omitted), `patch` (up to 8 non-overlapping edits), `restrict`, `replace_cart`, and `undo` (reverts by `change_id` within 15 minutes).
- **Order-Wide & Scoped Session Limits (`app/commerce/rules.py`):**
  - Limits support both overall order caps (`budget_inr`, `max_eta_minutes`) and granular `scoped_rules` by `scope_type` (`dish`, `cuisine`, `veg_type`, `spice`).
  - Cart writes only tighten constraints; browser confirmations for limit changes or account-ceiling overrides use `POST /api/cart/limits/review` and `POST /api/cart/limits/confirm`.
  - Unverified dietary/allergen requests block checkout (`SAFETY_REVIEW_REQUIRED`) until explicitly cleared via `POST /api/cart/safety/review` with `expected_version` and `withdraw_unverified_request=true`.
- **Approval & Order State Rules:**
  - `preview_order` / `POST /api/orders/preview` issues a 5-minute `confirmation_id`. Above ₹2,000 (`total_paise > 200000`), `place_order` requires a second explicit step (`challenge_id`).
  - Browser checkout and cancellation always require `button="rendered"` followed by a separate decision turn (`button="confirm"` / `"decline"`, 0-LLM phrase shortcut with `reply_to_prompt_id`, or natural-language yes/no/edit resolved via Orchestrator `confirm_pending_prompt`).
  - External bearer clients handle user approval themselves and may recover uncertain writes via `track_order` by `confirmation_id`. Cancellation closes 40 seconds after placement (when `PREPARING` begins; stages advance every 20 seconds).

---

## Multi-Diner Meal Solver (`app/commerce/meals.py`)

`POST /api/restaurants/search` and MCP `search_restaurants` accept an optional `meal` specification:

```json
{
  "constraints": {"max_eta_minutes": 35},
  "meal": {
    "distinct": true,
    "objective": "cheapest",
    "slots": [
      {"diet": "veg"},
      {"diet": "veg"},
      {"diet": "jain"},
      {"require_type": "nonveg"}
    ]
  }
}
```

- Bounded branch-and-bound (`6` slots max, `100,000` nodes, `250 ms` CPU cap; `exhaustive=false` flags truncated searches) evaluates single-restaurant assignments optimizing `cheapest` or `fastest`.
- Proposals expire in 5 minutes and apply cleanly via `operation="patch"` (`proposal_id`, `expected_version`) or `operation="replace_cart"` (`acknowledge_switch=true` when `requires_switch=true`).

---

## Group Order Drafts (`#invite=` Flow)

Requires signed-in browser sessions for hosts and participants (tokens remain in URL fragments `#invite=`, clear upon `POST /api/groups/join`, and are stored only as hashes server-side):

1. Host calls `POST /api/groups` (`restaurant_id`, aware `deadline` within 24 h, `budget`, `per_member`, optional `constraints`) and mints 1–6 use invites via `POST /api/groups/{id}/invites`.
2. Guests join with `POST /api/groups/join` and update their dish via `PUT /api/groups/{id}/contribution` (`version`, `dish_id`, `quantity`; `dish_id=null` clears).
3. Host can revoke invites (`DELETE /api/groups/{id}/invites/{invite_id}`), remove members (`DELETE /api/groups/{id}/members/{mid}?version=N`), freeze into a meal proposal (`POST /api/groups/{id}/freeze`), reopen (`POST /api/groups/{id}/reopen`), and check out once finalized.

---

## Chat SSE, Recovery & Observability

- **Lock-Free Execution & Resumable SSE:** The controller releases database locks prior to model inference, emits structured progress events (`turn.started`, `tool.started`, `tool.finished`, `reply.delta`, `prompt`, `turn.finished`), exposes `running_turn` on `GET /api/chat/{conversation_id}`, cancels runs cleanly via `POST /api/chat/{conversation_id}/turns/{turn_id}/stop`, and replays missed events on `GET /api/events` via `Last-Event-ID`.
- **Telemetry & Feedback (`app/api/observability.py`):**
  - `POST /api/chat/{cid}/turns/{turn_id}/feedback` records `"up"` | `"down"` user ratings on `TurnTrace`.
  - `GET /api/metrics` summarizes P50/P95 latency, average USD cost, total tokens, tool failure rate, cutoff count, average `verify_faithfulness()` score, feedback tallies, and recent traces.
