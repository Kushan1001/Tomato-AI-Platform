# Tomato AI Platform

One gateway between a company's teams and the AI models they use (OpenAI and Gemini).

**The problem:** when every team calls AI providers directly, nobody controls the cost, personal data leaks into prompts, one provider outage breaks every product, and prompts change without testing.

**The solution:** every request goes through Tomato, which checks it, routes it, records what it cost, and keeps working when a provider fails. Prompts are versioned and tested before they go live. A refund agent runs through the same gateway to prove that it works for a real product.

**Live:** https://tomato-ai-platform-production-12f2958e.up.railway.app

## Test logins

No sign-up or password is needed.

- **In the browser:** open the live link and choose **Quick login**. It creates a team with a ₹20 budget and connects you to it.
- **By API:** this returns a team API key.

  ```bash
  curl -X POST https://tomato-ai-platform-production-12f2958e.up.railway.app/api/eval/team
  ```

Sample orders for the refund agent are `ORD1001` to `ORD1004`. Changing budgets and policies under **Teams and keys** needs the admin key, which is kept private because the site is public.

## What it does

| | Feature | How it works |
|---|---|---|
| M1 | Chat gateway | One OpenAI-compatible endpoint, `/v1/chat/completions`, for both providers, with streaming, tool calls and an API key per team |
| M2 | Routing and failover | Picks the cheapest, fastest or best model for each team. A failing provider is retried, then the other one answers. A circuit breaker pauses a provider for 30 seconds after 5 failures in a row |
| M3 | Limits and budgets | Requests per minute, plus monthly token and rupee budgets. Budget is reserved before each call, so parallel requests cannot overspend it |
| M4 | Semantic cache | Reuses the answer to a very similar question, but only if the numbers and names in it match. Each team has its own cache |
| M5 | Guardrails | Replaces phone numbers, emails, Aadhaar, PAN and card numbers before a model sees them, blocks 12 topic groups and your own topics, and checks JSON replies against a schema with one repair attempt |
| M6 | Prompts and evaluations | Versioned prompts with variables, datasets, and background comparisons on accuracy, latency and cost. Making a version active needs no deploy |
| M7 | Observability | A trace for every signed-in gateway request, and a dashboard with p50 and p95 latency, error rate, cache hits and spend by team |
| M8 | Refund agent | Looks up orders, checks the rules and issues refunds with tools. Every step of a run is visible |

Also included: an admin UI for teams, keys, budgets and policies, a [load test](#load-test) and [shadow testing](#shadow-testing).

## Feature status

| Feature | Status |
|---|---|
| M1 to M8 | Done, and checked on the live site with real OpenAI and Gemini calls |
| G1 Admin UI | Done |
| G2 Load test | Done. The 50 ms target is met until the first token and narrowly missed for the whole request ([results](#load-test)) |
| G3 Shadow traffic | Done |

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

Streaming replies, tools, JSON-schema requests and messages with personal data skip the cache. [ARCHITECTURE.md](ARCHITECTURE.md) explains the design, the circuit breaker, cache safety and what breaks first at 10x traffic.

**Built with:** FastAPI, SQLAlchemy, PostgreSQL, Redis, React, Vite and Docker.

## Run it

You need Python 3.14, [uv](https://docs.astral.sh/uv/), Node.js, PostgreSQL and Redis.

1. Create an empty PostgreSQL database.
2. Copy the example settings, then fill in `.env`:

   ```bash
   cp .env.example .env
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
   .venv/bin/python -m app.workers.eval_worker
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
curl http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer YOUR_TEAM_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model": "auto", "messages": [{"role": "user", "content": "What is a refund?"}]}'
```

Any OpenAI client also works: set its base URL to `http://localhost:8000/v1`.

`model` is `auto`, `openai:gpt-4o-mini` or `gemini:gemini-3.5-flash-lite`. Add `"stream": true` to stream the reply. All endpoints are listed at `http://localhost:8000/docs`.

To test failover on one request, add the header `X-Tomato-Chaos: fail-provider=openai`. The `X-Tomato-Provider` reply header shows who answered.

## Deploy

The `Dockerfile` builds the console and runs everything in one container: database migrations, sample orders, the gateway and both workers. `railway.json` sets it up for Railway.

1. Create a Railway project from this repository, then add PostgreSQL and Redis to it.
2. On the app service, set `DATABASE_URL`, `REDIS_URL`, `OPENAI_API_KEY`, `GEMINI_API_KEY` and `TOMATO_ADMIN_KEY`.
3. Generate a public domain. Managing teams in the console asks for the admin key. **Quick login** needs no key: it creates a small-budget team and connects to it, and appears only when `ENABLE_EVAL_HOOKS=true`.

`ENABLE_EVAL_HOOKS=true` turns on two public test endpoints, `POST /api/eval/team` and `GET /api/eval/providers`. Anyone can then create a small-budget team and spend from your provider accounts, so set spending limits there and leave it off otherwise.

## Tests

```bash
.venv/bin/python -m pytest
.venv/bin/python -m scripts.contract_test http://localhost:8000
```

The first runs unit tests for guardrails, caching, routing and the circuit breaker. The second checks a running server from outside: chat, streaming, tools, failover, cache, budgets, evaluations and the refund agent. It needs `ENABLE_EVAL_HOOKS=true` and makes small paid calls.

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
.venv/bin/python -m scripts.load_test.run --streams 50 --requests 8 --workers 4
```

Results on 27 December 2026, 400 requests per run, none failed:

| Gateway processes | Measured | p50 | p95 | p99 | p95 under 50 ms |
|---|---|---|---|---|---|
| 4 | Until the first token | 17.1 ms | 46.9 ms | 126.8 ms | Yes |
| 4 | Whole request | 17.8 ms | 52.9 ms | 126.7 ms | Narrowly missed |
| 1 | Until the first token | 76.1 ms | 332.7 ms | 423.5 ms | No |
| 1 | Whole request | 80.1 ms | 324.4 ms | 424.4 ms | No |

The first version of the gateway had a p95 of 9,092 ms with one process. The main fixes were to:

- return the database connection before waiting for the model
- keep database and privacy-scan work from blocking the streams
- check the budget with one query
- find personal data with patterns instead of a language model

**How it is measured.** The real gateway runs against a fake model server that streams 40 chunks over about two seconds and reports how long it really took. Overhead is the time the client saw minus that time, so it includes authentication, limits, the privacy scan, budget checks, queueing and local network hops. Each stream sends one unmeasured request first to warm up. The test uses a temporary database and a spare Redis index, removes both afterwards, and calls no paid model.

## Shadow testing

Under **Teams and keys → Budgets and policies**, choose a candidate model and the share of requests to copy. Results appear on the **Shadow test** page.

- Copies are real, paid calls and count towards the team's budget.
- A copy is skipped if it would exceed the budget, if the request uses tools, or if the reply came from the cache.
- Similarity compares meaning, not correctness. Use **Evaluations** to judge quality.

## Project structure

| Path | Contents |
|---|---|
| `app/gateway/` | Endpoints, sign-in, routing, failover and circuit breaker |
| `app/services/` | Budgets, cache, guardrails, prompts, evaluations, refund agent and shadow tests |
| `app/providers/` | OpenAI and Gemini clients |
| `app/workers/` | Trace and evaluation workers |
| `migrations/` | Database changes |
| `scripts/` | Sample orders, contract test, load test and container start |
| `tests/` | Unit tests |
| `tomato-frontend/` | Web console ([README](tomato-frontend/README.md)) |

## AI usage log

Claude Code (Anthropic) was used heavily as a coding assistant on this project.

| Area | What AI was used for |
|---|---|
| Web console | Wrote the React frontend |
| Gateway | Rewrote or extended failover and retries, the circuit breaker, cache safety checks, personal data removal and the OpenAI-compatible endpoint |
| Evaluations and agent | Added background evaluation runs, the starter dataset, separate prompts per team and the agent's run traces |
| Load test and shadow testing | Wrote both, and found and fixed the slow parts |
| Tests and deployment | Wrote the unit tests, the contract test, the Dockerfile and the Railway setup |
| Documentation | Drafted this README and ARCHITECTURE.md |

The running product also calls OpenAI and Gemini models to answer requests, create embeddings for the cache and score evaluations.
