# Tomato AI Platform

One gateway between a company's teams and the AI models they use (OpenAI and Gemini).

**The problem:** when every team calls AI providers directly, nobody controls the cost, personal data leaks into prompts, one provider outage breaks every product, and prompts change without testing.

**The solution:** every request goes through Tomato, which checks it, routes it, records what it cost, and keeps working when a provider fails. Prompts are versioned and tested before they go live. A refund agent runs through the same gateway to prove that it works for a real product.

## What it does

| | Feature | How it works |
|---|---|---|
| M1 | Chat gateway | One `/chat` endpoint for both providers, with OpenAI-style replies, streaming, tool calls and an API key per team |
| M2 | Routing and failover | Picks the cheapest, fastest or best model for each team. If a provider fails, the other one answers. A circuit breaker pauses a provider for 30 seconds after 3 failures |
| M3 | Limits and budgets | Requests per minute, plus monthly token and rupee budgets. Budget is reserved before each call, so parallel requests cannot overspend it |
| M4 | Semantic cache | Reuses the answer to a very similar question. Each team has its own cache |
| M5 | Guardrails | Replaces personal data before a model sees it, blocks 12 topic groups, and checks JSON replies against a schema with one repair attempt |
| M6 | Prompts and evaluations | Versioned prompts with variables, datasets, and comparisons on accuracy, latency and cost. Making a version active needs no deploy |
| M7 | Observability | A trace for every signed-in gateway request, and a dashboard with p50 and p95 latency, error rate, cache hits and spend by team |
| M8 | Refund agent | Looks up orders, checks the rules and issues refunds with tools. Every step of a run is visible |

Also included: an admin UI for teams, keys, budgets and policies, a [load test](#load-test) and [shadow testing](#shadow-testing).

## How a request flows

```mermaid
flowchart TD
    A[Team's app or the web console] -->|API key| B[Check key and rate limit]
    B --> C[Check blocked topics, remove personal data]
    C --> D[Choose a model]
    D --> E{Similar answer cached?}
    E -->|Yes| K[Reply]
    E -->|No| F[Reserve budget]
    F --> G[Call the model]
    G -->|Fails| H[Call the other provider]
    G --> I[Record real cost, free the rest]
    H --> I
    I --> K
    K -.-> L[(Redis queue)]
    L --> M[Trace worker] --> N[(PostgreSQL)]
    N --> O[Dashboard]
```

Streaming replies and requests with tools skip the cache.

**Built with:** FastAPI, SQLAlchemy, PostgreSQL, Redis, Presidio and spaCy, React and Vite.

## Run it

You need Python 3.14, [uv](https://docs.astral.sh/uv/), Node.js, PostgreSQL and Redis. The privacy scanner needs about 800 MB of memory, and downloads its language model on first use if it is missing.

1. Create an empty PostgreSQL database.
2. Create `.env` in this folder:

   ```bash
   DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/tomato_ai
   REDIS_URL=redis://localhost:6379/0
   OPENAI_API_KEY=...
   GEMINI_API_KEY=...
   TOMATO_ADMIN_KEY=choose-a-long-random-value
   ```

3. Install and set up:

   ```bash
   uv sync
   .venv/bin/python -m alembic upgrade head
   .venv/bin/python -m scripts.seed_refund_data   # sample orders for the refund agent
   ```

4. Start each of these in its own terminal:

   ```bash
   .venv/bin/uvicorn app.main:app --reload
   .venv/bin/python -m app.workers.trace_worker
   cd tomato-frontend && npm install && npm run dev
   ```

5. Open `http://localhost:5173`.

To serve many users, run several gateway processes instead of `--reload`: `.venv/bin/uvicorn app.main:app --workers 8`.

## Try it in five minutes

1. **Teams and keys:** create a team, save its key and choose **Use this team here**. The team starts with a sample dataset.
2. **Playground:** send a message, then choose **Simulate an outage** for OpenAI and send another. Gemini answers.
3. **Prompts:** create a prompt with two versions that use `{company}` and `{issue}`.
4. **Evaluations:** compare both versions on **Refund tests**, then make the better one active.
5. **Refund agent:** send `Please refund ORD1001` and open the trace. Then try `ORD1003`, which is refused because it was delivered more than 30 days ago.
6. **Overview:** see the cost, latency and provider of every request.

## Use the API

```bash
curl http://localhost:8000/chat \
  -H "Authorization: Bearer YOUR_TEAM_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model": "auto", "messages": [{"role": "user", "content": "What is a refund?"}]}'
```

`model` is `auto`, `openai:gpt-4o-mini` or `gemini:gemini-3.5-flash-lite`. Add `"stream": true` to stream the reply. All endpoints are listed at `http://localhost:8000/docs`.

## Refund agent tools

The agent runs through the gateway and works on a sample orders database. The model chooses which tool to call, the backend runs it, and the result goes back to the model.

| Tool | What it does |
|---|---|
| `get_order` | Looks up an order by its ID |
| `check_refund_eligibility` | Checks whether the order can be refunded |
| `process_refund` | Checks the rules again, then issues the refund |
| `get_refund_status` | Shows the latest refund status of an order |

An order can be refunded once, after delivery and within 30 days of it. Each run's trace shows the instructions used, every model call, every tool call and its result.

## Design choices

- **Reserve the budget first.** Checking the budget only after a call lets parallel requests all pass. The gateway reserves an estimate under a database lock, then records the real cost.
- **The model does not decide refunds.** The agent can ask for a refund, but code rechecks the delivery date, status and earlier refunds before paying.
- **Traces never slow a reply.** They go to a Redis queue, and a separate worker saves them.
- **Teams are kept apart.** Prompts, datasets, runs, traces and cached answers belong to one team. Another team gets "not found".
- **Keys are stored as hashes.** A key is shown once and cannot be read back.

## Load test

Target: 50 concurrent streams with a p95 gateway overhead under 50 ms, not counting the provider's time.

```bash
.venv/bin/python -m scripts.load_test.run --streams 50 --requests 10 --workers 8
```

Results on 27 December 2026, 500 requests per run, none failed:

| Gateway processes | Overhead p50 | Overhead p95 | Overhead p99 | p95 under 50 ms |
|---|---|---|---|---|
| 8 | 29.2 ms | 53.4 ms | 81.2 ms | Narrowly missed |
| 4 | 30.5 ms | 63.5 ms | 77.5 ms | Missed |

The first version of the gateway had a p95 of 9,092 ms with one process. The main fixes were to:

- return the database connection before waiting for the model
- keep database and privacy-scan work from blocking the streams
- check the budget with one query
- load the language model at startup

**How it is measured.** The real gateway runs against a fake model server that streams 40 chunks over about two seconds and reports how long it really took. Overhead is the time the client saw minus that time, so it includes authentication, limits, the privacy scan, budget checks, queueing and local network hops. Each stream sends one unmeasured request first to warm up. The test uses a temporary database and a spare Redis index, removes both afterwards, and calls no paid model.

The largest single cost is the privacy scan, about 8 to 10 ms per new message. Repeated text, such as system prompts, is scanned once.

## Shadow testing

Under **Teams and keys → Budgets and policies**, choose a candidate model and the share of requests to copy. Results appear on the **Shadow test** page.

- Copies are real, paid calls and count towards the team's budget.
- A copy is skipped if it would exceed the budget, if the request uses tools, or if the reply came from the cache.
- Similarity compares meaning, not correctness. Use **Evaluations** to judge quality.

## Known limits

- The load test target of 50 ms is narrowly missed. See [Load test](#load-test).
- Failover works until a reply starts. If a provider fails halfway through a stream, the user sees an error.
- Each gateway process has its own circuit breaker.
- Personal data detection is automatic and can miss or over-match some text.
- Model prices and the dollar rate are fixed in `app/services/pricing_service.py`.
- Creating teams from the web console works only on the computer that runs it. A public deployment needs an admin sign-in.

## Project structure

| Path | Contents |
|---|---|
| `app/gateway/` | Endpoints, sign-in, routing, failover and circuit breaker |
| `app/services/` | Budgets, cache, guardrails, prompts, evaluations, refund agent and shadow tests |
| `app/providers/` | OpenAI and Gemini clients |
| `app/workers/` | Trace worker |
| `migrations/` | Database changes |
| `scripts/` | Sample orders and load test |
| `tomato-frontend/` | Web console ([README](tomato-frontend/README.md)) |
