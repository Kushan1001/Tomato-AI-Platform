import asyncio
import json
from datetime import datetime

from app.core.redis import async_redis_client
from app.core.database import SessionLocal
from app.models.trace import Trace


TRACE_QUEUE = "tomato:trace_queue"

PROCESSING_QUEUE = "tomato:trace_processing"

MAX_RETRIES = 3


def parse_created_at(value):
    if isinstance(value, datetime):
        return value

    return datetime.fromisoformat(value)


async def process_trace(event):
    db = SessionLocal()

    try:
        # Avoid duplicate records if the worker crashes
        # after committing but before acknowledging Redis.
        existing_trace = (
            db.query(Trace)
            .filter(
                Trace.request_id == event["request_id"]
            )
            .first()
        )

        if existing_trace:
            print(
                f"TRACE ALREADY SAVED: {event['request_id']}",
                flush=True
            )
            return

        trace = Trace(
            request_id=event["request_id"],
            team_id=event["team_id"],
            api_key_id=event.get("api_key_id"),
            route=event.get("route"),
            requested_model=event.get("requested_model"),
            provider=event.get("provider"),
            model=event.get("model"),
            input_tokens=event.get("input_tokens", 0),
            output_tokens=event.get("output_tokens", 0),
            total_tokens=event.get("total_tokens", 0),
            cost_inr=event.get("cost_inr", 0),
            latency_ms=event["latency_ms"],
            cache_hit=event.get("cache_hit", False),
            fallback_used=event.get("fallback_used", False),
            status_code=event["status_code"],
            error_type=event.get("error_type"),
            created_at=parse_created_at(event["created_at"])
        )

        db.add(trace)
        db.commit()

        print(
            f"TRACE SAVED: {event['request_id']}",
            flush=True
        )

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


async def acknowledge_trace(event_data):
    """Remove a successfully processed event from the processing queue."""

    await async_redis_client.lrem(
        PROCESSING_QUEUE,
        1,
        event_data
    )


async def recover_processing_queue():
    """
    Move unfinished events back to the main queue
    when the worker starts.
    """

    recovered = 0

    while True:

        event_data = await async_redis_client.rpoplpush(
            PROCESSING_QUEUE,
            TRACE_QUEUE
        )

        if event_data is None:
            break

        recovered += 1

    if recovered:
        print(
            f"RECOVERED {recovered} UNFINISHED TRACE EVENTS",
            flush=True
        )


async def process_event(event_data):
    """Process an event and acknowledge it only after success."""

    try:
        event = json.loads(event_data)

        for attempt in range(1, MAX_RETRIES + 1):

            try:
                await process_trace(event)

                # Acknowledge only after the database commit succeeds.
                await acknowledge_trace(event_data)

                return

            except Exception as error:

                print(
                    f"TRACE RETRY {attempt}/{MAX_RETRIES}: "
                    f"{repr(error)}",
                    flush=True
                )

                if attempt < MAX_RETRIES:
                    await asyncio.sleep(2 * attempt)

        # Leave unsuccessful events in the processing queue.
        # They can be recovered when the worker restarts.
        print(
            f"TRACE NOT SAVED AFTER {MAX_RETRIES} ATTEMPTS: "
            f"{event.get('request_id')}",
            flush=True
        )

    except Exception as error:

        print(
            "INVALID TRACE EVENT:",
            repr(error),
            flush=True
        )

        # Invalid events are deliberately not acknowledged.
        # They remain available for investigation.


async def run_worker():

    print("Tomato Trace Worker Started", flush=True)

    # Recover unfinished events from an earlier worker session.
    await recover_processing_queue()

    while True:

        try:
            # Atomically move an event from the main queue
            # into the processing queue.
            result = await async_redis_client.brpoplpush(
                TRACE_QUEUE,
                PROCESSING_QUEUE,
                timeout=5
            )

            if result is None:
                continue

            await process_event(result)

        except asyncio.CancelledError:
            raise

        except Exception as error:

            print(
                "WORKER ERROR:",
                repr(error),
                flush=True
            )

            await asyncio.sleep(2)


if __name__ == "__main__":
    try:
        asyncio.run(run_worker())

    except KeyboardInterrupt:
        print("Tomato Trace Worker Stopped", flush=True)
