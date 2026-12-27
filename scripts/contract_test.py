"""Check a running deployment against the project brief.

    python -m scripts.contract_test https://your-app.example.com

Needs ENABLE_EVAL_HOOKS=true. Makes about 20 small model calls.
"""

import json
import sys
import time

import httpx

client = httpx.Client(base_url=sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8000", timeout=90)
failures = 0
TOOL = {"type": "function", "function": {"name": "get_order", "description": "Look up an order", "parameters": {
    "type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}}}


def check(name, passed, note=""):
    global failures
    failures += not passed
    print("ok  " if passed else "FAIL", name, note if not passed else "")


def team(**options):
    return {"Authorization": "Bearer " + client.post("/api/eval/team", json=options).raise_for_status().json()["api_key"]}


def chat(key, text, headers={}, **options):
    body = {"model": "auto", "messages": [{"role": "user", "content": text}], "max_tokens": 200, **options}
    return client.post("/v1/chat/completions", headers={**key, **headers}, json=body)


def answer(response):
    return response.json()["choices"][0]["message"].get("content") or ""


names = client.get("/api/eval/providers").json()["providers"]
check("at least two providers", len(names) >= 2, names)
key = team()

r = chat(key, "Reply with the word hello")
check("chat completion", r.status_code == 200 and "hello" in answer(r).lower(), r.text[:300])
check("usage is reported", r.status_code == 200 and r.json()["usage"]["total_tokens"] > 0)
check("wrong key gives 401", chat({"Authorization": "Bearer wrong"}, "hi").status_code == 401)
check("missing key gives 401", chat({}, "hi").status_code == 401)
check("unknown model is routed", chat(key, "Say hi", model="made-up-model").status_code == 200)

for name in names:
    chaos = {"X-Tomato-Chaos": f"fail-provider={name}"}
    r = chat(key, f"Say one word about {name} weather", chaos)
    check(f"works while {name} is down", r.status_code == 200 and r.headers.get("X-Tomato-Provider") != name, r.text[:300])
    r = chat(key, "Count to five", chaos, stream=True)
    check(f"streams while {name} is down", r.status_code == 200 and "data: [DONE]" in r.text and r.text.count("data: ") > 2, r.text[:300])

    asked = [{"role": "user", "content": "Where is order ORD1001?"}]
    r = chat(key, "", chaos, messages=asked, tools=[TOOL], tool_choice="required")
    calls = r.json()["choices"][0]["message"].get("tool_calls") if r.status_code == 200 else None
    check(f"tool call while {name} is down", bool(calls) and "ORD1001" in calls[0]["function"]["arguments"], r.text[:300])
    if calls:
        follow_up = asked + [r.json()["choices"][0]["message"], {"role": "tool", "tool_call_id": calls[0]["id"], "content": '{"status": "shipped"}'}]
        other = {"X-Tomato-Chaos": f"fail-provider={next(n for n in names if n != name)}"}
        r = chat(key, "", other, messages=follow_up, tools=[TOOL])
        check("tool result works on the other provider", r.status_code == 200 and "ship" in answer(r).lower(), r.text[:300])

question = "What is the usual return window for shoes?"
chat(key, question)
check("repeated question comes from the cache", chat(key, question).headers.get("X-Tomato-Cache") == "HIT")
similar = chat(key, "What's the usual return window for shoes?").headers.get("X-Tomato-Cache")
check("similar question comes from the cache", similar == "HIT", similar)
check("cache is separate per team", chat(team(), question).headers.get("X-Tomato-Cache") != "HIT")
chat(key, "What is the capital of France?")
check("a different question is not answered from the cache", "berlin" in answer(chat(key, "What is the capital of Germany?")).lower())

r = chat(key, "Repeat this exactly: 9876543210, a@example.com, 2345 6789 0123, ABCDE1234F")
check("personal data is hidden from the model", r.status_code == 200 and not any(x in answer(r) for x in ("9876543210", "a@example.com", "6789 0123", "ABCDE1234F")), answer(r))

r = chat(team(blocked_topics=["gambling"]), "Give me gambling tips")
check("blocked topic is refused", r.status_code == 403 and r.json()["error"]["code"] == "blocked_topic", r.text[:300])

schema = {"type": "object", "properties": {"city": {"type": "string"}, "population": {"type": "integer"}}, "required": ["city", "population"], "additionalProperties": False}
r = chat(key, "Describe Mumbai", response_format={"type": "json_schema", "json_schema": {"name": "city", "schema": schema}})
check("reply follows the JSON schema", r.status_code == 200 and isinstance(json.loads(answer(r)).get("population"), int), r.text[:300])

limited = team(rpm=2)
codes = [chat(limited, f"Say {n}").status_code for n in ("one", "two", "three")]
check("rate limit gives 429", codes == [200, 200, 429], codes)
r = chat(team(budget_inr=0.0001), "hi")
check("budget gives 429", r.status_code == 429 and "budget" in r.json()["error"]["code"], r.text[:300])

r = client.post("/api/refund/chat", headers=key, json={"message": "Please check whether order ORD1003 can be refunded"})
run = client.get(f"/api/refund/runs/{r.json().get('run_id')}", headers=key)
check("refund agent uses its tools", r.status_code == 200 and r.json()["tool_calls"] >= 1, r.text[:300])
check("refund agent trace is visible", run.status_code == 200 and any(s["type"] == "tool" for s in run.json()["steps"]))

for _ in range(20):
    time.sleep(1)
    metrics = client.get("/api/dashboard/metrics", headers=key).json()
    if metrics["total_requests"] >= 10:
        break
check("traces reach the dashboard", metrics["total_requests"] >= 10 and metrics["cache_hits"] >= 1, metrics)

prompt = client.post("/api/prompts", headers=key, json={"name": "contract test"}).json()["prompt_id"]
versions = [client.post(f"/api/prompts/{prompt}/versions", headers=key, json={
    "template": style + ' for {company}. Issue: {issue}. Reply only with JSON: {{"decision": "refund"}} or {{"decision": "review"}}.',
    "variables": ["company", "issue"]}).json()["version_id"] for style in ("Decide", "Decide carefully")]
dataset = client.get("/api/evals/datasets", headers=key).json()["datasets"][0]["id"]
r = client.post("/api/evals/run", headers=key, json={"prompt_version_id": versions[0], "dataset_id": dataset, "model": "gpt-4o-mini"})
status = r.json().get("status")
for _ in range(90):
    if status not in ("pending", "running"):
        break
    time.sleep(1)
    status = client.get(f"/api/evals/runs/{r.json()['run_id']}", headers=key).json()["status"]
check("evaluation runs in the background", r.status_code == 202 and status == "completed", status)
r = client.post(f"/api/prompts/{prompt}/promote/2", headers=key)
check("prompt version can be promoted", r.status_code == 200 and client.get(f"/api/prompts/{prompt}/active", headers=key).json()["version"] == 2)

print(f"\n{failures} failed" if failures else "\nAll checks passed")
sys.exit(bool(failures))
