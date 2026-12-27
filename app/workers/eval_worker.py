"""Runs queued evaluations, so a long comparison never holds a web request open."""

import asyncio

from app.core.database import SessionLocal
from app.core.redis import async_redis_client
from app.models.eval_run import EvalRun
from app.services.evaluation_service import EVAL_QUEUE, evaluation_service


async def run_one(run_id: int):
    db = SessionLocal()
    try:
        await evaluation_service.execute_run(db, run_id)
    except Exception as error:
        print(f"EVALUATION {run_id} FAILED: {type(error).__name__}", flush=True)
    finally:
        db.close()


def unfinished_runs():
    with SessionLocal() as db:
        rows = db.query(EvalRun.id).filter(EvalRun.status.in_(["pending", "running"])).order_by(EvalRun.id)
        return [run_id for (run_id,) in rows]


async def run_worker():
    print("Tomato Evaluation Worker Started", flush=True)

    # Finish what an earlier worker left behind. The database is the record;
    # the queue only says that there is work. A run done twice is skipped.
    for run_id in unfinished_runs():
        await run_one(run_id)

    while True:
        try:
            item = await async_redis_client.brpop(EVAL_QUEUE, timeout=5)
            if item:
                await run_one(int(item[1]))
        except Exception as error:
            print("EVALUATION WORKER ERROR:", type(error).__name__, flush=True)
            await asyncio.sleep(2)


if __name__ == "__main__":
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        print("Tomato Evaluation Worker Stopped", flush=True)
