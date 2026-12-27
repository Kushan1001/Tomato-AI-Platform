# Tomato AI Platform

One gateway between a company's teams and the AI models they use (OpenAI and Gemini). Each team gets its own API key, limits, budget, prompts and reports.

## What it does

- **Chat gateway:** one `/chat` endpoint for all models, with streaming, tools and JSON-schema replies. If a provider fails, the next one takes over.
- **Protection:** per-team rate limits, monthly budgets and blocked topics. Personal data is removed before a message reaches a model.
- **Admin UI:** create teams and keys, and change budgets, limits, routing and blocked topics.
- **Prompts:** versioned per team. Making a version active changes the refund agent's instructions on its next message, without a deploy.
- **Evaluations:** run prompt versions against a dataset and compare their scores.
- **Shadow testing:** send a copy of live traffic to a candidate model and compare similarity, speed and cost. Users only ever see the live model's reply.
- **Tracing:** cost, tokens and latency for every request, and each step of every refund agent run.

## Run it

You need Python 3.14, [uv](https://docs.astral.sh/uv/), Node.js, PostgreSQL and Redis. Create `.env` with at least `DATABASE_URL`, `REDIS_URL`, `OPENAI_API_KEY`, `GEMINI_API_KEY` and `TOMATO_ADMIN_KEY`.

```bash
uv sync
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m scripts.seed_refund_data   # sample orders for the refund agent
```

Then start each of these in its own terminal:

```bash
.venv/bin/uvicorn app.main:app --reload
.venv/bin/python -m app.workers.trace_worker
cd tomato-frontend && npm install && npm run dev
```

Open `http://localhost:5173`. The [frontend README](tomato-frontend/README.md) explains the first steps.

To serve many users, run several processes instead of `--reload`:

```bash
.venv/bin/uvicorn app.main:app --workers 8
```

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

**The target is not reliably met on this machine.** Results move with its temperature: 8 processes also gave a p95 of 46.2 ms in a 350-request run, and 87.4 ms while the laptop was hot. The machine was a laptop on battery power (Intel i7-9750H, 6 cores, macOS), which also ran the test client, the fake model, PostgreSQL and Redis.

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
