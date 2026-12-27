# Tomato AI Platform frontend

A React console for the Tomato gateway: metrics, chat playground, prompt versions, evaluations, shadow tests, the refund agent, and team, key and budget management.

## Run it

From `Tomato-AI-Platform/`, start the backend, the trace worker (fills the Overview metrics) and the evaluation worker:

```bash
.venv/bin/uvicorn app.main:app --reload
.venv/bin/python -m app.workers.trace_worker
.venv/bin/python -m app.workers.eval_worker
```

Then from `tomato-frontend/`:

```bash
npm install
npm run dev
```

Open `http://localhost:5173`. The dev server forwards `/api`, `/v1` and `/health` to `http://127.0.0.1:8000`, so the backend needs no CORS setup. To use another address, copy `.env.example` to `.env` and set `VITE_PROXY_TARGET`.

## First use

1. Open **Teams and keys**.
2. Create a team and copy its API key. It is shown once.
3. Choose **Use this team here**, then try the Playground.

For the refund agent's sample orders, run `.venv/bin/python -m scripts.seed_refund_data` from `Tomato-AI-Platform/`.

## Team settings and shadow tests

- **Budgets and policies**, under each team on **Teams and keys**, sets its rate limit, monthly budgets, routing, blocked topics and shadow test.
- **Shadow test** compares the live model with the candidate. Copies are paid calls.
- On **Refund agent**, **Agent instructions** picks the prompt the agent follows. It always uses that prompt's active version, so making another version active changes the agent on the next message. The only variable allowed there is `{team_name}`.

## Good to know

- The dev server reads `TOMATO_ADMIN_KEY` from `../.env` and adds it to admin requests from this app on this computer. Restart it after changing the key. A production build asks for the admin key on **Teams and keys** instead.
- The team API key stays in memory only. Reloading the page clears it.
- Every page except **Teams and keys** needs a team API key. Each team sees only its own prompts, datasets and evaluation runs.
- Prompt templates use Python format syntax: `{name}` is a variable, `{{` and `}}` are literal braces.
- The model list in `src/api.js` mirrors `MODEL_CATALOGUE` in `app/gateway/router.py`. Update both together.
- For a production build on a different origin, set `VITE_API_BASE_URL` and allow that origin in the backend with CORS.
