# Architecture

Tomato is one FastAPI gateway between a company's teams and their AI providers. PostgreSQL holds the lasting data, Redis holds the fast data, and two background workers do everything a caller should not wait for.

```mermaid
flowchart LR
    App[Team apps] --> GW
    Agent[Refund agent] --> GW
    UI[Web console] --> CP
    subgraph Web process
      GW[Gateway<br/>/v1/chat/completions]
      CP[Control plane<br/>teams, keys, budgets, prompts]
    end
    GW --> OpenAI
    GW --> Gemini
    GW <--> R[(Redis<br/>rate limits, cache, queues)]
    GW <--> PG[(PostgreSQL<br/>teams, usage, traces, prompts)]
    CP --> PG
    R -->|trace queue| TW[Trace worker] --> PG
    CP -->|evaluation queue| R
    R --> EW[Evaluation worker] --> GW
    EW --> PG
```

| Part | Job | Code |
|---|---|---|
| Gateway | Checks, routes and records every model call | `app/gateway/routes.py`, `execution.py`, `router.py` |
| Control plane | Teams, keys, budgets, policies, prompts and the dashboard | `app/gateway/admin_routes.py`, `routes.py`, `tomato-frontend/` |
| Trace worker | Moves traces from Redis to PostgreSQL | `app/workers/trace_worker.py` |
| Evaluation worker | Runs prompt versions against a dataset in the background | `app/workers/eval_worker.py` |
| Refund agent | A sample product. It reaches models only through the gateway | `app/services/agent_run_service.py` |

On the live deployment, one container runs the web processes and both workers (`scripts/start.sh`). PostgreSQL and Redis are separate services.

## Data model

```mermaid
erDiagram
    teams ||--o{ api_keys : has
    teams ||--o{ budget_reservations : reserves
    teams ||--o{ usage_logs : spends
    teams ||--o{ traces : produces
    teams ||--o{ agent_runs : runs
    teams ||--o{ shadow_results : compares
    teams ||--o{ prompts : owns
    teams ||--o{ eval_datasets : owns
    prompts ||--o{ prompt_versions : has
    eval_datasets ||--o{ eval_cases : has
    eval_datasets ||--o{ eval_runs : "tested in"
    prompt_versions ||--o{ eval_runs : "scored by"
    eval_runs ||--o{ eval_results : has
    eval_cases ||--o{ eval_results : "checked in"
    orders ||--o{ refunds : has
```

| Table | What it holds |
|---|---|
| `teams` | Budgets, rate limit, routing policy, blocked topics and shadow settings |
| `api_keys` | Key hashes only, never the keys |
| `budget_reservations` | Money and tokens held while a call is running |
| `usage_logs` | The real tokens and cost of each call |
| `traces` | Provider, model, latency, cost, cache hit and failover for each request, with no message text |
| `prompts`, `prompt_versions` | Templates and variables. `prompts.active_version_id` is the live version, so promoting one only changes that value |
| `eval_datasets`, `eval_cases` | Test inputs and expected answers |
| `eval_runs`, `eval_results` | Scores for each run and each case |
| `agent_runs` | Every step of a refund conversation |
| `shadow_results` | Live and candidate models compared |
| `orders`, `refunds` | The sample shop |

Traces, usage, agent runs and shadow results store the team ID without a database foreign key. Redis holds only short-lived data: rate limits, cached answers and queues.

## The hot path, and where it ends

The hot path is the work a caller waits for:

1. Check the API key, then the rate limit.
2. Check blocked topics, then replace personal data.
3. Choose a model from the request or the team's policy.
4. Look for a cached answer. Streams, tool calls and JSON-schema requests skip this.
5. Reserve the estimated cost from the team's budget.
6. Call the provider, with retries and failover.
7. Record the real cost and release the rest of the reservation.
8. Push one trace event to a Redis list.

**The hot path ends at step 8.** The trace worker writes to PostgreSQL later. If Redis refuses the trace, the reply still goes out and that trace is lost.

Cost is recorded on the hot path on purpose. If it were delayed, a team could overspend before the numbers caught up.

The database connection is returned before the model is called, because a stream can last many seconds and would otherwise hold it.

## Failover and the circuit breaker

Each provider gets up to 3 attempts, with a pause that starts at 0.25 seconds, doubles, and has a random extra so that callers do not retry together. If the provider still fails, the next one is tried. If none can answer, the caller gets a 503.

Only provider faults count: 429, 5xx, timeouts and similar errors. A bad request from the caller does not trigger failover or open the breaker.

| State | What happens | What changes it |
|---|---|---|
| Closed | Requests go through | 5 failed attempts in a row **open** it (retries count). Any success resets the count |
| Open | The provider is skipped at once, with no waiting | After 30 seconds it becomes half-open |
| Half-open | One trial request is sent | Success **closes** it. Failure opens it for another 30 seconds |

If a trial never reports back, another is allowed 30 seconds later, so a provider cannot be blocked for good.

`X-Tomato-Chaos: fail-provider=openai` skips that provider for one request. It does not touch the breaker, so a test cannot affect other users.

Failover works until the first part of a reply is sent. After that, switching models would join two different answers, so the caller gets an error.

## Stopping the cache from serving a wrong answer

Similar wording is not enough. "Refund order 12" and "Refund order 13" look almost the same to an embedding model. A stored answer is used only if all of these are true:

- It belongs to the same team, provider and model.
- The earlier messages, system prompt and settings match exactly. Only the last question may differ.
- The last question has a similarity of at least 0.90 (`CACHE_SIMILARITY_THRESHOLD`).
- Both questions contain the same numbers, the same names, and agree on words such as "not" and "never".
- It is less than an hour old (`CACHE_TTL_SECONDS`).

Some requests are never cached: those with tools, tool results, streaming, a JSON schema or personal data. Personal data matters because two customers' questions become identical once their phone numbers are removed.

What can still go wrong: a name written in lowercase is not recognised as a name, so the similarity score is the only protection there.

## Budgets under parallel load

Checking a budget and then spending it lets parallel requests all pass the check. The gateway instead locks the team's row, reserves the estimated cost, and unlocks it. When the model replies, the real cost replaces the estimate. A failed call releases its reservation.

## Privacy

Phone numbers (including Hindi digits), emails, Aadhaar, PAN, card numbers, passports and IFSC codes are replaced before the cache, the provider or anything else sees the text. Traces store no message text at all.

This uses patterns rather than a language model. It is faster, needs far less memory, and does not hide words such as cities and dates that the model needs. The cost is that names and addresses are not removed.

## What breaks first at 10x traffic

In the order I expect:

1. **Gateway processes.** Each one uses a single CPU core for Python work. In the load test, 50 streams on one process had a p95 overhead of 324 ms, against 53 ms on four. *Fix:* more processes, then more containers. They share state through Redis and PostgreSQL.
2. **Cache lookup.** It reads the team's stored answers one at a time, so it slows down as the cache grows. *Fix:* a vector index, in Redis or pgvector.
3. **The budget lock.** One busy team's requests queue for the same row. Other teams are not affected. *Fix:* keep live counters in Redis and settle them to PostgreSQL.
4. **The trace worker.** One worker writes one trace at a time. Replies stay fast, but the dashboard falls behind. *Fix:* batch the writes and run more workers.
5. **PostgreSQL.** The dashboard reads the same tables the gateway writes. *Fix:* hourly summary tables and a read replica.

## Trade-offs

| Choice | Why | What it costs |
|---|---|---|
| One container for the web and worker processes | Simple to deploy and run | They share CPU and restart together |
| Redis lists as queues | Redis is already needed. A trace waits in a second list until it is saved, so a worker crash does not lose it | Traces still in Redis are lost if Redis itself loses its data |
| A breaker in each process | No network call per request | Each process has to discover an outage itself |
| Refund rules in code, not in the prompt | A model can be talked into things | Changing a rule needs a deploy |
| A person promotes prompts | Scores on a small dataset can mislead | Slower than automatic promotion |
