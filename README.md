# Twiggy Genie

A full-stack simulated food discovery and ordering assistant built with **FastAPI**, **PostgreSQL**, **Streamable HTTP MCP**, the **OpenAI Agents SDK** (`moonshotai.kimi-k2.5` / OpenAI-compatible + `text-embedding-3-small`), and **React 19**. REST endpoints and all eight Model Context Protocol (MCP) tools share the same transactional PostgreSQL dispatcher, enforced by code-level dietary, allergen, closed-store, budget, and confirmation guardrails.

> See [`ARCHITECTURE.md`](ARCHITECTURE.md) for system diagrams, data model, multi-agent topology, hybrid BM25+Cosine+RRF search design, trade-offs, and walkthrough notes, and [`backend/README.md`](backend/README.md) for API/MCP contracts.

---

## Repository Layout

```text
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI routers (identity, commerce, chat SSE, preferences, groups, observability, health)
│   │   ├── auth/           # Argon2 password hashing, HttpOnly cookie sessions, CSRF, /api/eval/token bearers
│   │   ├── commerce/       # Catalog, hybrid search/RRF, meal solver, orders simulator, faithfulness
│   │   ├── db/             # SQLAlchemy models, session row locks, catalog seed & injection quarantine
│   │   ├── genie/          # Orchestrator, 4 specialist subagents, skills/*.md, RunHooks, working/episodic memory
│   │   └── mcp_server/     # Authenticated Streamable HTTP /mcp server (8 schema-validated tools)
│   ├── migrations/         # Alembic migrations
│   └── README.md           # Backend endpoints, MCP, solver, group drafts & telemetry reference
├── evals/
│   ├── official.py         # Independent grader against twiggy_genie_v1/*.csv
│   ├── oracle.py           # Ground-truth dietary, allergen, ETA & budget oracle
│   ├── suite.py            # 65-case live M6 evaluation runner (--only, --unseen, --limit-official)
│   ├── mcp-schema.json     # Snapshot of the 8 MCP tool input/output schemas
│   └── RESULTS.md          # Complete 65-case live benchmark & per-case report
├── scripts/
│   ├── build_embeddings.py # Precompute OpenAI text-embedding-3-small vectors (catalog_embeddings.json)
│   ├── benchmark.py        # Local HTTP load check
│   ├── smoke.py            # End-to-end 8-tool MCP smoke test
│   └── web_test.py         # Disposable Playwright E2E server runner
├── tests/                  # Offline pytest suite (127 tests with temporary PostgreSQL & scripted SDK runs)
├── twiggy_genie_v1/        # Source dataset (120 restaurants, 3,000 dishes, 40 sample intents)
├── web/                    # React 19 + TypeScript + Vite SPA + 22 Playwright E2E tests
├── ARCHITECTURE.md         # System design, diagrams, schema, hybrid search & trade-offs
└── pyproject.toml          # uv workspace dependencies, ruff & pytest configuration
```

---

## Quick Start (Local Development)

### 1. Environment Setup

Copy [`.env.example`](.env.example) to `.env` and add your PostgreSQL URLs (e.g., Neon pooled `DATABASE_URL` and unpooled `DIRECT_DATABASE_URL`) plus your OpenAI-compatible API key (required for live Genie inference and query embeddings; REST/MCP filters, `/api/eval/token`, browser Web Speech voice I/O, and UI cart/order actions also work without LLM credentials):

```sh
cp .env.example .env
```

```ini
DATABASE_URL=postgresql://...
DIRECT_DATABASE_URL=postgresql://...
OPENAI_API_KEY=sk-...
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4.1-mini
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
PUBLIC_ORIGIN=http://localhost:5173
PORT=8000
MODEL_CALLS_PER_DAY=500
```

### 2. Migrate, Seed & Start Backend API + MCP Server

Install dependencies with [`uv`](https://docs.astral.sh/uv/), run Alembic migrations, seed the 120-restaurant / 3,000-dish catalog, and launch FastAPI:

```sh
uv sync --locked
uv run alembic upgrade head
PYTHONPATH=backend uv run python -m app.db.seed
PYTHONPATH=backend uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

This connects to your configured PostgreSQL database and serves FastAPI at `http://127.0.0.1:8000`:

- **Swagger / OpenAPI Docs:** `http://localhost:8000/docs`
- **Health Probes:** `http://localhost:8000/healthz` and `http://localhost:8000/readyz`
- **Streamable HTTP MCP:** `http://127.0.0.1:8000/mcp`

### 3. Start React Frontend (Second Terminal, Node.js 22+)

```sh
cd web
npm ci
npm run dev
```

Open **`http://localhost:5173/`** and sign up with any email/password (`10–128` chars), city, diet, and allergens.

*(Optional: regenerate catalog vectors from `OPENAI_EMBEDDING_MODEL`: `PYTHONPATH=backend uv run python -m scripts.build_embeddings`.)*

---

## Evaluation Token & MCP Quick Check (`/api/eval/token`)

Create an isolated evaluation user and 24-hour bearer token usable against `/mcp` or REST commerce endpoints:

```sh
curl -fsS http://127.0.0.1:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":500}'
```

Pass `Authorization: Bearer <token>` on requests to `http://127.0.0.1:8000/mcp` (supports Claude, ChatGPT, Cursor, and MCP Inspector; eval tokens cannot invoke paid browser chat). The eight exposed MCP tools match the REST commerce surface (`search_restaurants`, `get_menu`, `view_cart`, `add_to_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`) and advertise interactive **MCP Apps** cards via `_meta.ui.resourceUri` (`ui://twiggy-genie/app.html`, `text/html;profile=mcp-app`); see [`backend/README.md`](backend/README.md) for payload rules.

---

## Verification & Live Benchmark Results

### Offline Checks (Zero LLM Cost)

```sh
uv run ruff check backend scripts tests evals
uv run ruff format --check backend scripts tests evals
uv run pytest -q
cd web && npm test
```

- **`ruff check` & `ruff format --check`:** Clean across all 82 Python files.
- **Backend, Agent & MCP Suite (`pytest`):** **127 passed** (isolated temporary PostgreSQL clusters, scripted SDK runs).
- **Frontend E2E (`Playwright`):** **22 passed** (TypeScript + Vite production build + headless Chromium specs).

*(If you intentionally update MCP schemas, regenerate [`evals/mcp-schema.json`](evals/mcp-schema.json) with `TWIGGY_UPDATE_SCHEMA=1 uv run pytest tests/test_mcp.py -k discovery`.)*

### Live 65-Case M6 Evaluation (`moonshotai.kimi-k2.5` via OpenAI Agents SDK)

Runs all **40 official sample intents** from `twiggy_genie_v1/intents.json` plus **25 unique behavioral/unseen scenarios** (Hinglish constraints, messy typos, hybrid semantic cravings, scoped dual-category budgets, menu pagination, taste-memory recall/updates, safety traps, prompt-injection resistance, and >₹2,000 double confirmation), alongside the MCP confirmation guardrail verification:

```sh
# Full 65-case evaluation (updates evals/results/suite.json & evals/RESULTS.md)
uv run python -m evals.suite

# Targeted re-run merged into existing results (conserves tokens)
uv run python -m evals.suite --only official-8,high_value_double_confirmation
```

Latest verified results recorded in [`evals/RESULTS.md`](evals/RESULTS.md):

| Metric | Verified Result |
| --- | --- |
| Overall task success | **65 / 65 (100.0%)** (`40/40` official + `25/25` behavioral) |
| Constraint violations | **0** (verified independently against CSVs via `evals/oracle.py`) |
| Faithfulness rate | **100.00%** (zero-LLM grounding check) |
| MCP confirmation guardrail | **Pass (`27 ms`)** |
| Average tool calls / case | **5.83** |
| Latency (mean / median / p95) | **10,106.6 ms / 10,064 ms / 21,131 ms** |

---

## Production Deployment & Docker

Configure `DATABASE_URL` (pooled) and `DIRECT_DATABASE_URL` (direct for migrations) in `.env` or host environment variables, and set `PUBLIC_ORIGIN` to your public HTTPS origin (exact match without trailing slash so host and MCP origin validation succeed):

```sh
uv run alembic upgrade head
PYTHONPATH=backend uv run python -m app.db.seed
cd web && npm run build && cd ..
PYTHONPATH=backend uv run uvicorn app.main:app --host 0.0.0.0 --port 8000
```

A multi-stage [`Dockerfile`](Dockerfile) builds `web/` into the backend image (expects runtime env vars and a migrated/seeded database). Additional verification helpers: `uv run python -m scripts.benchmark` (local HTTP load) and `PYTHONPATH=backend uv run python -m scripts.smoke` (live 8-tool MCP smoke test).

---

## Test Logins, Feature Status & AI Usage Log

- **Web Account:** Sign up at `http://localhost:5173/` with any email, password (`10–128` chars), city (`Bengaluru`, `Chennai`, `Delhi`, `Hyderabad`, `Mumbai`, `Pune`), dietary rule (`veg`, `eggetarian`, `jain`, `nonveg`, `nonveg_only`), allergens, and default budget.
- **Automated Eval Token:** `POST /api/eval/token` mints isolated 24-hour bearer accounts.

| Requirement | Status | Summary |
| --- | --- | --- |
| M1 · Auth & profile | Implemented | Argon2 auth, `HttpOnly` cookie sessions, CSRF, address/city/diet/allergens/budget isolation |
| M2 · Commerce API | Implemented | Multi-filter catalog, Haversine + parallel-prep ETA, closed-store rules, `PLACED→DELIVERED` simulator |
| M3 · MCP server (`/mcp`) | Implemented | 8 schema-validated tools on Streamable HTTP, 5-min quote expiry, >₹2,000 challenge |
| M4 · Multi-agent Genie | Implemented | Zero-regex Orchestrator + 4 subagents, `.md` skills, `RunHooks`, clarifying `?`, explicit UI confirmation |
| M5 · Code guardrails | Implemented | Allergen, diet, closed-store, scoped/order budget, challenge, and prompt-injection quarantine enforced in code |
| M6 · Live evaluations | Implemented | **65 / 65** reproducible end-to-end suite with **0** violations & **100%** faithfulness |
| G1–G3 · Streaming, memory & live chat tracking | Implemented | SSE `Activity` trace, 2+ order preference promotion with provenance, `ChatTracking` pushed via SSE `order.updated` |
| Bonus · Voice, Hinglish, Groups & Time/Weather | Implemented | **100% client-side voice speech-in (`SpeechRecognition` Web Speech API) + speech-out (`speechSynthesis` TTS)**, Hinglish, `#invite=` group drafts, time/weather suggestions |

### AI Usage Log

Built with assistance from the Antigravity coding assistant for scaffolding, React UI work, evaluation harnesses, documentation sync, and Playwright/pytest authoring. All endpoints, database transactions, MCP schemas, skills, hybrid search vectors, and all 65 live evaluations were locally executed and verified against source CSVs.
