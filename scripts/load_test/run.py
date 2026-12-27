"""Measure gateway overhead with many concurrent streams.

    .venv/bin/python -m scripts.load_test.run

Starts the real gateway against a fake model server, a temporary database and
a spare Redis index, then removes them. Your own data is not touched and no
paid model is called.

Overhead is measured from outside, for every request:

    overhead = time seen by the client - time the model server really took

It therefore includes everything the gateway adds: authentication, rate limit,
topic and PII checks, budget reservation, stream forwarding, queueing and the
network hops on this machine.
"""

import argparse
import asyncio
import json
import os
import platform
import random
import subprocess
import sys
import time
from pathlib import Path

import httpx
import psycopg
import redis
from dotenv import load_dotenv
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]
TEST_DATABASE = "tomato_load_test"
TEST_REDIS_INDEX = 14
GATEWAY_PORT, PROVIDER_PORT = 8020, 8021
GATEWAY = f"http://127.0.0.1:{GATEWAY_PORT}"

QUESTIONS = [
    "Hi, my name is Asha Verma. Where is my order ORD1001? You can reach me at asha@example.com.",
    "Summarise the return policy for a customer whose headphones arrived with a broken cable.",
    "Write a short, friendly reply telling the customer that the smart watch ships on Monday.",
    "What is the difference between a refund and a store credit? Explain in three sentences.",
]


def percentile(values, share):
    ordered = sorted(values)
    position = (len(ordered) - 1) * share
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


async def one_request(client, key):
    started = time.perf_counter()
    first = None
    text = ""
    body = {
        "model": "openai:gpt-4o-mini",
        "stream": True,
        "messages": [
            {"role": "system", "content": "You are a helpful support assistant for an online store."},
            # Unique, so that the gateway cannot reuse an earlier privacy scan.
            {"role": "user", "content": f"{random.choice(QUESTIONS)} Ticket {random.randrange(10**9)}."},
        ],
    }
    async with client.stream("POST", f"{GATEWAY}/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {key}"}) as response:
        if response.status_code != 200:
            return {"error": f"HTTP {response.status_code}: {(await response.aread())[:200]!r}"}
        async for line in response.aiter_lines():
            if not line.startswith("data: {"):
                continue
            for choice in json.loads(line[6:])["choices"]:
                first = first or time.perf_counter()
                text += choice["delta"].get("content") or ""
                last = time.perf_counter()
    _, model_first, model_total = text.split("|")
    return {
        "first_token": (first - started) * 1000 - float(model_first),
        "total": (last - started) * 1000 - float(model_total),
    }


async def measure(key, streams, requests_per_stream):
    limits = httpx.Limits(max_connections=streams, max_keepalive_connections=streams)
    async with httpx.AsyncClient(timeout=60, limits=limits) as client:

        async def user(count):
            results = []
            for _ in range(count):
                # A short pause, as real users do not all send at the same instant.
                await asyncio.sleep(random.uniform(0, 1))
                try:
                    results.append(await one_request(client, key))
                except Exception as error:
                    results.append({"error": repr(error)})
            return results

        # Not measured: opens the connections of every stream and gateway process.
        await asyncio.gather(*(user(1) for _ in range(streams)))
        started = time.perf_counter()
        batches = await asyncio.gather(*(user(requests_per_stream) for _ in range(streams)))
    return [r for batch in batches for r in batch], time.perf_counter() - started


def admin_connection(url):
    return psycopg.connect(
        url.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False),
        autocommit=True,
    )


def wait_until_up(url, process, seconds=60):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if process.poll() is not None:
            sys.exit("A test server stopped while starting. See the output above.")
        try:
            httpx.get(url, timeout=1)
            return
        except httpx.HTTPError:
            time.sleep(0.3)
    sys.exit(f"{url} did not start in time.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--streams", type=int, default=50)
    parser.add_argument("--requests", type=int, default=10, help="requests per stream")
    parser.add_argument("--workers", type=int, default=1, help="gateway processes")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    database = make_url(os.environ["DATABASE_URL"])
    redis_url = os.environ["REDIS_URL"].rsplit("/", 1)[0] + f"/{TEST_REDIS_INDEX}"
    test_redis = redis.Redis.from_url(redis_url)
    if test_redis.dbsize():
        sys.exit(f"Redis index {TEST_REDIS_INDEX} is not empty, so it was left alone. Clear it or change TEST_REDIS_INDEX.")

    env = {
        **os.environ,
        "DATABASE_URL": database.set(database=TEST_DATABASE).render_as_string(hide_password=False),
        "REDIS_URL": redis_url,
        "OPENAI_BASE_URL": f"http://127.0.0.1:{PROVIDER_PORT}/v1",
        "OPENAI_API_KEY": "fake",
        "GEMINI_API_KEY": "fake",
        "TOMATO_ADMIN_KEY": "load-test",
    }

    def server(app, port, *extra):
        command = [sys.executable, "-m", "uvicorn", app, "--port", str(port), "--log-level", "warning", "--no-access-log", *extra]
        processes.append(subprocess.Popen(command, cwd=ROOT, env=env))
        return processes[-1]

    with admin_connection(database) as connection:
        if connection.execute("select 1 from pg_database where datname = %s", (TEST_DATABASE,)).fetchone():
            sys.exit(f"A database named {TEST_DATABASE} already exists, so it was left alone. Remove it and run again.")
        connection.execute(f"create database {TEST_DATABASE}")

    processes = []
    try:
        subprocess.run(
            [sys.executable, "-c", (
                "import app.main, app.models.api_key, app.models.agent_run, app.models.order, app.models.shadow_result\n"
                "from app.core.database import Base, engine\n"
                "Base.metadata.create_all(engine)"
            )],
            cwd=ROOT, env=env, check=True,
        )
        provider = server("scripts.load_test.fake_provider:app", PROVIDER_PORT)
        gateway = server("app.main:app", GATEWAY_PORT, "--workers", str(args.workers))
        wait_until_up(f"http://127.0.0.1:{PROVIDER_PORT}/docs", provider)
        wait_until_up(f"{GATEWAY}/health", gateway)

        team = httpx.post(
            f"{GATEWAY}/api/admin/teams",
            headers={"X-Admin-Key": "load-test"},
            json={"team_name": "Load test", "rpm_limit": 1_000_000, "monthly_token_budget": 2_000_000_000, "monthly_budget_inr": 2_000_000_000},
        ).raise_for_status().json()

        results, seconds = asyncio.run(measure(team["api_key"], args.streams, args.requests))
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            process.wait(timeout=20)
        test_redis.flushdb()
        with admin_connection(database) as connection:
            connection.execute(f"drop database {TEST_DATABASE} with (force)")

    good = [r for r in results if "error" not in r]
    errors = [r["error"] for r in results if "error" in r]
    print(f"\n{args.streams} concurrent streams, {len(results)} requests, {len(errors)} failed, "
          f"{len(results) / seconds:.1f} requests per second, {args.workers} gateway process(es)")
    print(f"{platform.system()} {platform.machine()}, {os.cpu_count()} CPU cores, Python {platform.python_version()}\n")
    for error in sorted(set(errors))[:3]:
        print("Failed:", error)
    if not good:
        sys.exit(1)
    print("| Gateway overhead | p50 | p95 | p99 |\n|---|---|---|---|")
    for name, field in (("Until the first token", "first_token"), ("Whole request", "total")):
        values = [r[field] for r in good]
        print(f"| {name} | " + " | ".join(f"{percentile(values, s):.1f} ms" for s in (0.5, 0.95, 0.99)) + " |")
    worst = max(percentile([r[f] for r in good], 0.95) for f in ("first_token", "total"))
    passed = worst < 50 and not errors
    print(f"\nTarget (p95 under 50 ms, no failures): {'PASSED' if passed else 'MISSED'}")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
