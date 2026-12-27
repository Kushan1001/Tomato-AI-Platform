import json
import hashlib
import time
import uuid
from functools import partial
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone

from fastapi import (
    APIRouter,
    HTTPException,
    Depends,
    Header,
    Query,
    Request,
    Response
)
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import func, case

from app.core.database import get_db
from app.core.redis import redis_client, async_redis_client

from app.gateway.schemas import ChatRequest
from app.gateway.auth import verify_api_key
from app.gateway.ownership import (
    owned_prompt,
    owned_dataset,
    owned_run,
    require_eval_inputs
)

from app.gateway.router import is_provider_fault, resolve_model

from app.gateway.execution import call_provider, execute_with_fallback

from app.models.team import Team
from app.models.trace import Trace
from app.models.budget_reservation import BudgetReservation
from app.models.prompt import Prompt
from app.models.prompt_version import PromptVersion
from app.models.eval_dataset import EvalDataset
from app.models.eval_case import EvalCase
from app.models.eval_run import EvalRun

from app.services.rate_limit_service import check_rate_limit
from app.services.token_service import estimate_input_tokens

from app.services.budget_service import (
    reserve_budget,
    release_reservation
)

from app.services.pricing_service import calculate_cost

from app.services.usage_service import (
    extract_usage,
    record_usage
)

from app.services.cache_policy import is_cacheable
from app.services.embedding_service import embedding_service
from app.services.semantic_cache import semantic_cache
from app.services.trace_service import publish_trace

# M5 services
from app.services.pii_service import pii_service
from app.services.guardrail_service import guardrail_service
from app.services.json_schema_service import json_schema_service, strip_fences

# M6 schemas
from app.gateway.prompt_schemas import (
    PromptCreate,
    PromptVersionCreate,
    PromptRenderRequest,
    EvalDatasetCreate,
    EvalCasesCreate,
    EvalRunCreate,
    EvalComparisonRequest
)

# M6 services
from app.services.prompt_registry_service import (
    prompt_registry_service
)

from app.services.eval_dataset_service import (
    eval_dataset_service
)

from app.services.evaluation_service import EVAL_QUEUE, evaluation_service

from app.services.evaluation_result_service import (
    evaluation_result_service
)


# M8 - Refund agent
from app.gateway.refund_schemas import RefundChatRequest, RefundSettingsUpdate
from app.services.refund_order_service import run_refund_agent
from app.services import agent_run_service, shadow_service
from app.services.agent_prompt_service import get_agent_prompt
import os


router = APIRouter()

# Reserved for the reply when the caller sets no max_tokens. The real count replaces it.
DEFAULT_OUTPUT_TOKENS = 256


async def send_trace_safely(trace_data: dict):
    """Publish a trace without allowing tracing failures to break /chat."""

    try:
        await publish_trace(trace_data)
    except Exception as error:
        print("TRACE PUBLISH ERROR:", repr(error), flush=True)


def build_trace_data(
    request_id,
    requested_model,
    team_id,
    api_key_id,
    provider,
    model,
    input_tokens,
    output_tokens,
    total_tokens,
    cost_inr,
    request_start,
    cache_hit,
    fallback_used,
    status_code,
    error_type=None,
    route="/v1/chat/completions"
):
    """Build a trace event without including prompts or customer content."""

    return {
        "request_id": request_id,
        "route": route,
        "requested_model": requested_model[:100],
        "team_id": team_id,
        "api_key_id": api_key_id,
        "provider": provider,
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "cost_inr": float(cost_inr or 0),
        "latency_ms": (time.perf_counter() - request_start) * 1000,
        "cache_hit": cache_hit,
        "fallback_used": fallback_used,
        "status_code": status_code,
        "error_type": error_type
    }

async def record_cache_metric(team_id: str, metric: str):

    key = f"semantic_cache:metrics:{team_id}:{metric}"

    await async_redis_client.incr(key)


def create_cache_namespace(provider: str, model: str, messages: list, params: dict):
    """Everything except the last question must match exactly to share an answer."""

    context = json.dumps([messages[:-1], params], sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(context.encode("utf-8")).hexdigest()[:24]

    return f"{provider}:{model}:{digest}"


def prepare_request(db, team_id, api_key_id, request):
    """Checks that run before a model is chosen.

    Everything here blocks, so /chat runs it in a thread. That keeps the
    event loop free to forward the other streams.
    """

    team = (
        db.query(Team)
        .filter(Team.team_id == team_id)
        .first()
    )

    if not team:
        raise HTTPException(
            status_code=404,
            detail="Team not found"
        )


    rate_result = check_rate_limit(
        redis_client=redis_client,
        api_key_id=api_key_id,
        rpm_limit=team.rpm_limit
    )

    if not rate_result["allowed"]:

        raise HTTPException(
            status_code=429,
            detail={
                "error": "rate_limit_exceeded",
                "message": "Requests per minute limit exceeded"
            },
            headers={
                "Retry-After": str(
                    max(1, rate_result["retry_after"])
                )
            }
        )

    # Convert messages

    messages = [
        message.model_dump(exclude_none=True)
        for message in request.messages
    ]

    guardrail_result = guardrail_service.check_blocked_topics(
        messages=messages,
        team_id=team_id,
        blocked_categories=team.blocked_categories
    )

    if not guardrail_result["allowed"]:

        raise HTTPException(
            status_code=403,
            detail={
                "error": "blocked_topic",
                "message": "This topic is not allowed for your team",
                "category": guardrail_result["category"]
            }
        )


    original = messages
    messages = pii_service.redact_messages(messages)

    settings = SimpleNamespace(
        had_personal_data=messages != original,
        routing_policy=team.routing_policy,
        shadow_model=team.shadow_model,
        shadow_percent=team.shadow_percent
    )

    # Return the connection to the pool; the model call can take seconds.
    db.rollback()

    return settings, messages


def reserve_request_budget(db, team_id, tokens, cost):

    reservation_id, error = reserve_budget(
        db=db,
        team_id=team_id,
        estimated_tokens=tokens,
        estimated_cost=cost
    )

    # Frees the connection, and the team row lock when the budget is exceeded.
    db.rollback()

    return reservation_id, error


@router.post("/v1/chat/completions")
@router.post("/chat", include_in_schema=False)
async def chat_completions(
    request: ChatRequest,
    http_request: Request,
    http_response: Response,
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db),
    chaos_header: str | None = Header(
        default=None,
        alias="X-Tomato-Chaos"
    )
):

    request_id = str(uuid.uuid4())
    # Lets callers, such as the refund agent, find this request's trace.
    trace_headers = {"X-Request-ID": request_id}
    http_response.headers.update(trace_headers)
    request_start = time.perf_counter()
    trace_data = partial(build_trace_data, route=http_request.url.path)
    params = request.provider_params()

    team_id = None
    api_key_id = None
    actual_provider = None
    actual_model = None

    input_tokens = 0
    output_tokens = 0
    total_tokens = 0
    cost_inr = 0.0

    cache_hit = False
    fallback_used = False

    reservation_id = None
    provider_succeeded = False

    try:


        team_id = auth_context["team_id"]
        api_key_id = auth_context["api_key_id"]

        team, messages = await run_in_threadpool(
            prepare_request, db, team_id, api_key_id, request
        )

        tools = (
            [
                tool.model_dump(exclude_none=True)
                for tool in request.tools
            ]
            if request.tools else None
        )




        response_schema = None

        if request.response_format and request.response_format.get("type") != "text":

            if request.stream:
                raise HTTPException(
                    status_code=400,
                    detail="JSON-schema responses do not support streaming"
                )

            if request.response_format.get("type") not in ("json_schema", "json_object"):
                raise HTTPException(
                    status_code=400,
                    detail="Unsupported response format"
                )

            json_schema_config = request.response_format.get(
                "json_schema", {}
            )

            response_schema = json_schema_config.get("schema")

            if request.response_format["type"] == "json_object":
                response_schema = {"type": "object"}

            if not isinstance(response_schema, dict):
                raise HTTPException(
                    status_code=400,
                    detail="A valid JSON Schema is required"
                )

            schema_instruction = (
                "Return only valid JSON matching the supplied JSON Schema. "
                "Use the information provided in the conversation exactly. "
                "Do not invent, replace, or modify user-provided values. "
                "If a required value is not provided, use a reasonable value "
                "only if the task explicitly permits it. "
                "Do not include Markdown fences or additional explanations.\n"
                + json.dumps(response_schema)
            )

            messages.insert(
                0,
                {
                    "role": "system",
                    "content": schema_instruction
                }
            )


        selected_model = resolve_model(request.model, team_id, team.routing_policy)

        cache_embedding = None
        cache_namespace = None

        # Text that held personal data is never cached: two customers' questions
        # look the same once their phone numbers are removed.
        cache_allowed = (
            not request.stream
            and response_schema is None
            and not team.had_personal_data
            and is_cacheable(messages, tools)
        )

        if cache_allowed:

            try:

                cache_namespace = create_cache_namespace(
                    provider=selected_model.provider,
                    model=selected_model.model,
                    messages=messages,
                    params=params
                )

                cache_text = messages[-1]["content"]

                cache_embedding = (
                    await embedding_service.create_embedding(
                        cache_text
                    )
                )

                cached_response = await semantic_cache.get(
                    team_id=team_id,
                    cache_namespace=cache_namespace,
                    embedding=cache_embedding,
                    question=cache_text
                )

                if cached_response is not None:

                    await record_cache_metric(
                        team_id,
                        "hits"
                    )

                    cache_hit = True

                    await send_trace_safely(
                        trace_data(
                            request_id=request_id,
                            requested_model=request.model,
                            team_id=team_id,
                            api_key_id=api_key_id,
                            provider=selected_model.provider,
                            model=selected_model.model,
                            input_tokens=0,
                            output_tokens=0,
                            total_tokens=0,
                            cost_inr=0,
                            request_start=request_start,
                            cache_hit=True,
                            fallback_used=False,
                            status_code=200
                        )
                    )

                    http_response.headers.update({
                        "X-Tomato-Cache": "HIT",
                        "X-Tomato-Provider": selected_model.provider
                    })

                    return cached_response

                await record_cache_metric(
                    team_id,
                    "misses"
                )

            except Exception as cache_error:

                print(
                    "CACHE LOOKUP ERROR:",
                    repr(cache_error),
                    flush=True
                )

                cache_embedding = None
                cache_namespace = None


        estimated_input_tokens = await run_in_threadpool(
            estimate_input_tokens,
            messages,
            model=selected_model.model
        )

        estimated_output_tokens = (
            request.max_completion_tokens or request.max_tokens or DEFAULT_OUTPUT_TOKENS
        )

        estimated_total_tokens = (
            estimated_input_tokens + estimated_output_tokens
        )

        estimated_cost = calculate_cost(
            model=selected_model.model,
            input_tokens=estimated_input_tokens,
            output_tokens=estimated_output_tokens
        )

        reservation_id, budget_error = await run_in_threadpool(
            reserve_request_budget,
            db, team_id, estimated_total_tokens, estimated_cost
        )

        if budget_error:

            raise HTTPException(
                status_code=429,
                detail={
                    "error": budget_error,
                    "message": "Team budget limit exceeded"
                }
            )


        failed_provider = None

        if chaos_header and chaos_header.startswith(
            "fail-provider="
        ):

            failed_provider = chaos_header.split("=", 1)[1]

        # Requests with tools are skipped: their answers depend on tool results.
        shadow_model = (
            team.shadow_model
            if not tools and shadow_service.should_shadow(
                team.shadow_model, team.shadow_percent
            )
            else None
        )

        # 13. Execute provider with fallback

        provider_start = time.perf_counter()

        result = await execute_with_fallback(
            selected_model=selected_model,
            messages=messages,
            stream=request.stream,
            tools=tools,
            tool_choice=request.tool_choice,
            failed_provider=failed_provider,
            params=params
        )

        provider_succeeded = True

        response = result.response
        actual_provider = result.provider
        actual_model = result.model
        fallback_used = (
            actual_provider != selected_model.provider
        )

        trace_headers.update({
            "X-Tomato-Provider": actual_provider,
            "X-Tomato-Fallback": str(fallback_used).lower(),
            "X-Tomato-Cache": "MISS"
        })
        http_response.headers.update(trace_headers)

        # Capture initial provider usage

        usage_to_record = extract_usage(response)

        def start_shadow(answer, finished_at):

            if shadow_model is None:
                return

            shadow_service.start(
                shadow_model,
                request_id=request_id,
                team_id=team_id,
                api_key_id=api_key_id,
                messages=messages,
                primary_model=actual_model,
                primary_answer=answer or "",
                primary_latency_ms=(finished_at - provider_start) * 1000,
                primary_output_tokens=output_tokens,
                primary_cost_inr=cost_inr
            )

        # Helper: record usage and settle reservation

        def save_usage_and_settle(usage):

            nonlocal input_tokens, output_tokens, total_tokens, cost_inr

            if not usage["available"]:
                return False

            actual_cost = calculate_cost(
                model=actual_model,
                input_tokens=usage["input_tokens"],
                output_tokens=usage["output_tokens"]
            )

            input_tokens = usage["input_tokens"]
            output_tokens = usage["output_tokens"]
            total_tokens = usage["total_tokens"]
            cost_inr = float(actual_cost)

            try:

                record_usage(
                    db=db,
                    team_id=team_id,
                    api_key_id=api_key_id,
                    provider=actual_provider,
                    model=actual_model,
                    usage=usage,
                    cost_inr=actual_cost
                )

                db.query(BudgetReservation).filter(
                    BudgetReservation.reservation_id == reservation_id
                ).update({"status": "settled"})

                db.commit()

                return True

            except Exception:

                db.rollback()
                raise

        if response_schema is not None:

            response_content = (
                response.choices[0].message.content
            )

            validation_result = (
                json_schema_service.validate_response(
                    response_text=response_content or "",
                    schema=response_schema
                )
            )

            if not validation_result["valid"]:

                repair_messages = messages + [
                    {
                        "role": "assistant",
                        "content": response_content or ""
                    },
                    {
                        "role": "user",
                        "content": (
                            "Your previous response did not match "
                            "the required JSON Schema.\n"
                            f"Validation error: "
                            f"{validation_result['error']}\n"
                            "Please correct the response and return "
                            "only valid JSON."
                        )
                    }
                ]

                try:

                    print(
                        "JSON SCHEMA REPAIR ATTEMPTED",
                        flush=True
                    )

                    repair_response = await call_provider(
                        actual_provider,
                        actual_model,
                        messages=repair_messages,
                        stream=False,
                        params=params
                    )

                except Exception as repair_error:

                    await run_in_threadpool(save_usage_and_settle, usage_to_record)

                    print(
                        "JSON REPAIR ERROR:",
                        repr(repair_error),
                        flush=True
                    )

                    raise HTTPException(
                        status_code=502,
                        detail="JSON response repair failed"
                    )

                repair_content = (
                    repair_response.choices[0].message.content
                )

                second_validation = (
                    json_schema_service.validate_response(
                        response_text=repair_content or "",
                        schema=response_schema
                    )
                )

                # Combine usage from both provider calls

                repair_usage = extract_usage(repair_response)

                if (
                    usage_to_record["available"]
                    and repair_usage["available"]
                ):

                    usage_to_record = {
                        "available": True,
                        "input_tokens": (
                            usage_to_record["input_tokens"]
                            + repair_usage["input_tokens"]
                        ),
                        "output_tokens": (
                            usage_to_record["output_tokens"]
                            + repair_usage["output_tokens"]
                        ),
                        "total_tokens": (
                            usage_to_record["total_tokens"]
                            + repair_usage["total_tokens"]
                        )
                    }

                elif repair_usage["available"]:

                    usage_to_record = repair_usage

                if not second_validation["valid"]:

                    await run_in_threadpool(save_usage_and_settle, usage_to_record)

                    raise HTTPException(
                        status_code=502,
                        detail={
                            "error": "json_validation_failed",
                            "message": (
                                "Response remained invalid after "
                                "one repair attempt"
                            ),
                            "validation_error": (
                                second_validation["error"]
                            )
                        }
                    )

                response = repair_response

        if request.stream:

            async def generate():

                final_usage = None
                settled = False
                answer_parts = []

                try:

                    async for chunk in response:

                        chunk_usage = extract_usage(chunk)

                        if chunk_usage["available"]:
                            final_usage = chunk_usage

                        if shadow_model and chunk.choices:
                            answer_parts.append(
                                chunk.choices[0].delta.content or ""
                            )

                        yield (
                            f"data: {chunk.model_dump_json()}\n\n"
                        )

                    provider_end = time.perf_counter()

                    yield "data: [DONE]\n\n"

                    if final_usage is not None:
                        settled = await run_in_threadpool(save_usage_and_settle, final_usage)

                    start_shadow("".join(answer_parts), provider_end)

                    await send_trace_safely(
                        trace_data(
                            request_id=request_id,
                            requested_model=request.model,
                            team_id=team_id,
                            api_key_id=api_key_id,
                            provider=actual_provider,
                            model=actual_model,
                            input_tokens=input_tokens,
                            output_tokens=output_tokens,
                            total_tokens=total_tokens,
                            cost_inr=cost_inr,
                            request_start=request_start,
                            cache_hit=False,
                            fallback_used=fallback_used,
                            status_code=200
                        )
                    )

                except Exception as stream_error:

                    db.rollback()

                    await send_trace_safely(
                        trace_data(
                            request_id=request_id,
                            requested_model=request.model,
                            team_id=team_id,
                            api_key_id=api_key_id,
                            provider=actual_provider,
                            model=actual_model,
                            input_tokens=input_tokens,
                            output_tokens=output_tokens,
                            total_tokens=total_tokens,
                            cost_inr=cost_inr,
                            request_start=request_start,
                            cache_hit=False,
                            fallback_used=fallback_used,
                            status_code=502,
                            error_type=type(stream_error).__name__
                        )
                    )
                    raise

                finally:

                    # The reply had no usage or the client left. Without this
                    # the reserved budget would stay locked until the end of
                    # the month. Not awaited: a cancelled request cannot wait.
                    if not settled:
                        release_reservation(
                            db=db,
                            reservation_id=reservation_id
                        )
                        db.rollback()

            return StreamingResponse(
                generate(),
                media_type="text/event-stream",
                headers=trace_headers
            )

        provider_end = time.perf_counter()

        usage = usage_to_record

        if usage["available"]:
            await run_in_threadpool(save_usage_and_settle, usage)

        response_data = response.model_dump(exclude_unset=True)

        if response_schema is not None:
            message = response_data["choices"][0]["message"]
            message["content"] = strip_fences(message["content"])

        start_shadow(response.choices[0].message.content, provider_end)

        # 17. M4: Store successful response in semantic cache

        if (
            cache_allowed
            and cache_embedding is not None
            and cache_namespace is not None
        ):

            try:

                actual_namespace = create_cache_namespace(
                    provider=actual_provider,
                    model=actual_model,
                    messages=messages,
                    params=params
                )

                await semantic_cache.set(
                    team_id=team_id,
                    cache_namespace=actual_namespace,
                    embedding=cache_embedding,
                    question=messages[-1]["content"],
                    response=response_data
                )

            except Exception as cache_error:

                print(
                    "CACHE STORAGE ERROR:",
                    repr(cache_error),
                    flush=True
                )

        await send_trace_safely(
            trace_data(
                request_id=request_id,
                requested_model=request.model,
                team_id=team_id,
                api_key_id=api_key_id,
                provider=actual_provider,
                model=actual_model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                cost_inr=cost_inr,
                request_start=request_start,
                cache_hit=False,
                fallback_used=fallback_used,
                status_code=200
            )
        )

        return response_data

    except HTTPException as http_error:

        http_error.headers = {**(http_error.headers or {}), **trace_headers}

        if team_id is not None:
            await send_trace_safely(
                trace_data(
                    request_id=request_id,
                    requested_model=request.model,
                    team_id=team_id,
                    api_key_id=api_key_id,
                    provider=actual_provider,
                    model=actual_model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=total_tokens,
                    cost_inr=cost_inr,
                    request_start=request_start,
                    cache_hit=cache_hit,
                    fallback_used=fallback_used,
                    status_code=http_error.status_code,
                    error_type=type(http_error).__name__
                )
            )

        if reservation_id is not None and not provider_succeeded:

            release_reservation(
                db=db,
                reservation_id=reservation_id
            )

        raise

    except Exception as error:

        # The provider rejected the request itself: tell the caller why.
        bad_request = not is_provider_fault(error)
        status_code = 400 if bad_request else 503

        print(
            "GATEWAY ERROR:",
            type(error).__name__,
            flush=True
        )

        if team_id is not None:
            await send_trace_safely(
                trace_data(
                    request_id=request_id,
                    requested_model=request.model,
                    team_id=team_id,
                    api_key_id=api_key_id,
                    provider=actual_provider,
                    model=actual_model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=total_tokens,
                    cost_inr=cost_inr,
                    request_start=request_start,
                    cache_hit=cache_hit,
                    fallback_used=fallback_used,
                    status_code=status_code,
                    error_type=type(error).__name__
                )
            )

        db.rollback()

        if reservation_id is not None and not provider_succeeded:

            release_reservation(
                db=db,
                reservation_id=reservation_id
            )

        if bad_request:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "provider_rejected_request",
                    "message": pii_service.redact_text(str(getattr(error, "message", error)))[:500]
                },
                headers=trace_headers
            )

        raise HTTPException(
            status_code=503,
            detail={
                "error": "providers_unavailable",
                "message": "No AI provider could answer. Try again shortly."
            },
            headers={**trace_headers, "Retry-After": "5"}
        )

@router.post("/api/prompts")
def create_prompt(
    request: PromptCreate,
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db)
):

    try:

        prompt = prompt_registry_service.create_prompt(
            db=db,
            team_id=auth_context["team_id"],
            name=request.name,
            description=request.description
        )

        return {
            "message": "Prompt created successfully",
            "prompt_id": prompt.id,
            "name": prompt.name
        }

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )


@router.get("/api/prompts")
def list_prompts(auth_context: dict = Depends(verify_api_key), db: Session = Depends(get_db)):

    team_id = auth_context["team_id"]

    prompts = (
        db.query(Prompt)
        .filter(Prompt.team_id == team_id)
        .order_by(Prompt.id.desc())
        .all()
    )

    versions = (
        db.query(PromptVersion)
        .join(Prompt, Prompt.id == PromptVersion.prompt_id)
        .filter(Prompt.team_id == team_id)
        .order_by(PromptVersion.version)
    )

    versions_by_prompt = {}

    for version in versions:
        versions_by_prompt.setdefault(version.prompt_id, []).append({
            "version_id": version.id,
            "version": version.version,
            "template": version.template
        })

    return {
        "prompts": [
            {
                "id": prompt.id,
                "name": prompt.name,
                "description": prompt.description,
                "active_version_id": prompt.active_version_id,
                "versions": versions_by_prompt.get(prompt.id, [])
            }
            for prompt in prompts
        ]
    }


@router.post("/api/prompts/{prompt_id}/versions", dependencies=[Depends(owned_prompt)])
def create_prompt_version(
    prompt_id: int,
    request: PromptVersionCreate,
    db: Session = Depends(get_db)
):

    try:

        version = prompt_registry_service.create_version(
            db=db,
            prompt_id=prompt_id,
            template=request.template,
            variables=request.variables
        )

        return {
            "message": "Prompt version created",
            "prompt_id": prompt_id,
            "version_id": version.id,
            "version": version.version,
            "template": version.template,
            "variables": version.variables
        }

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )


@router.get("/api/prompts/{prompt_id}/versions", dependencies=[Depends(owned_prompt)])
def get_prompt_versions(
    prompt_id: int,
    db: Session = Depends(get_db)
):

    try:

        versions = prompt_registry_service.get_all_versions(
            db=db,
            prompt_id=prompt_id
        )

        return {
            "prompt_id": prompt_id,
            "versions": [
                {
                    "version_id": version.id,
                    "version": version.version,
                    "template": version.template,
                    "variables": version.variables
                }
                for version in versions
            ]
        }

    except ValueError as error:

        raise HTTPException(
            status_code=404,
            detail=str(error)
        )


@router.get("/api/prompts/{prompt_id}/versions/{version_number}", dependencies=[Depends(owned_prompt)])
def get_prompt_version(
    prompt_id: int,
    version_number: int,
    db: Session = Depends(get_db)
):

    try:

        version = prompt_registry_service.get_version(
            db=db,
            prompt_id=prompt_id,
            version_number=version_number
        )

        return {
            "prompt_id": prompt_id,
            "version_id": version.id,
            "version": version.version,
            "template": version.template,
            "variables": version.variables
        }

    except ValueError as error:

        raise HTTPException(
            status_code=404,
            detail=str(error)
        )


@router.post("/api/prompts/{prompt_id}/render/{version_number}", dependencies=[Depends(owned_prompt)])
def render_prompt(
    prompt_id: int,
    version_number: int,
    request: PromptRenderRequest,
    db: Session = Depends(get_db)
):

    try:

        version = prompt_registry_service.get_version(
            db=db,
            prompt_id=prompt_id,
            version_number=version_number
        )

        rendered = prompt_registry_service.render_prompt(
            version=version,
            values=request.values
        )

        return {
            "prompt_id": prompt_id,
            "version": version_number,
            "rendered_prompt": rendered
        }

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )


@router.post("/api/prompts/{prompt_id}/promote/{version_number}", dependencies=[Depends(owned_prompt)])
def promote_prompt_version(
    prompt_id: int,
    version_number: int,
    db: Session = Depends(get_db)
):

    try:

        prompt = prompt_registry_service.promote_version(
            db=db,
            prompt_id=prompt_id,
            version_number=version_number
        )

        return {
            "message": "Prompt version promoted successfully",
            "prompt_id": prompt.id,
            "active_version_id": prompt.active_version_id
        }

    except ValueError as error:

        raise HTTPException(
            status_code=404,
            detail=str(error)
        )


@router.post("/api/prompts/{prompt_id}/deactivate", dependencies=[Depends(owned_prompt)])
def deactivate_prompt(
    prompt_id: int,
    db: Session = Depends(get_db)
):

    try:

        prompt = prompt_registry_service.deactivate_prompt(
            db=db,
            prompt_id=prompt_id
        )

        return {
            "message": "Prompt deactivated",
            "prompt_id": prompt.id,
            "active_version_id": prompt.active_version_id
        }

    except ValueError as error:

        raise HTTPException(
            status_code=404,
            detail=str(error)
        )


@router.get("/api/prompts/{prompt_id}/active", dependencies=[Depends(owned_prompt)])
def get_active_prompt(
    prompt_id: int,
    db: Session = Depends(get_db)
):

    try:

        version = prompt_registry_service.get_active_prompt(
            db=db,
            prompt_id=prompt_id
        )

        return {
            "prompt_id": prompt_id,
            "version_id": version.id,
            "version": version.version,
            "template": version.template,
            "variables": version.variables
        }

    except ValueError as error:

        raise HTTPException(
            status_code=404,
            detail=str(error)
        )



@router.post("/api/evals/datasets")
def create_eval_dataset(
    request: EvalDatasetCreate,
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db)
):

    dataset = eval_dataset_service.create_dataset(
        db=db,
        team_id=auth_context["team_id"],
        name=request.name,
        description=request.description
    )

    return {
        "message": "Evaluation dataset created",
        "dataset_id": dataset.id,
        "name": dataset.name
    }


@router.get("/api/evals/datasets")
def list_eval_datasets(auth_context: dict = Depends(verify_api_key), db: Session = Depends(get_db)):

    rows = (
        db.query(EvalDataset, func.count(EvalCase.id))
        .outerjoin(EvalCase, EvalCase.dataset_id == EvalDataset.id)
        .filter(EvalDataset.team_id == auth_context["team_id"])
        .group_by(EvalDataset.id)
        .order_by(EvalDataset.id.desc())
        .all()
    )

    return {
        "datasets": [
            {
                "id": dataset.id,
                "name": dataset.name,
                "description": dataset.description,
                "case_count": case_count
            }
            for dataset, case_count in rows
        ]
    }


@router.post("/api/evals/datasets/{dataset_id}/cases", dependencies=[Depends(owned_dataset)])
def add_eval_cases(
    dataset_id: int,
    request: EvalCasesCreate,
    db: Session = Depends(get_db)
):

    try:

        cases = eval_dataset_service.add_cases(
            db=db,
            dataset_id=dataset_id,
            cases=request.cases
        )

        return {
            "message": "Evaluation cases added",
            "dataset_id": dataset_id,
            "total_cases_added": len(cases),
            "case_ids": [case.id for case in cases]
        }

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )


async def queue_evaluations(db, team_id, version_ids, dataset_id, models):

    require_eval_inputs(db, team_id, version_ids, dataset_id)

    if len(set(version_ids)) != len(version_ids) or len(set(models)) != len(models):
        raise HTTPException(status_code=400, detail="Duplicate versions or models")

    try:
        runs = [
            evaluation_service.create_run(db, version_id, dataset_id, model)
            for version_id in version_ids
            for model in models
        ]
        db.commit()
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error))

    await async_redis_client.lpush(EVAL_QUEUE, *[run.id for run in runs])

    return [
        {
            "run_id": run.id,
            "prompt_version_id": run.prompt_version_id,
            "model": run.model,
            "status": run.status
        }
        for run in runs
    ]


@router.post("/api/evals/run", status_code=202)
async def run_evaluation(
    request: EvalRunCreate,
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db)
):
    """Queue one run. The evaluation worker does the work."""

    return (await queue_evaluations(
        db, auth_context["team_id"], [request.prompt_version_id], request.dataset_id, [request.model]
    ))[0]


@router.get("/api/evals/runs")
def list_eval_runs(
    limit: int = Query(default=50, ge=1, le=200),
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db)
):
    """Return the most recent evaluation runs, newest first."""

    rows = (
        db.query(EvalRun, PromptVersion.version, Prompt.name, EvalDataset.name)
        .join(PromptVersion, PromptVersion.id == EvalRun.prompt_version_id)
        .join(Prompt, Prompt.id == PromptVersion.prompt_id)
        .join(EvalDataset, EvalDataset.id == EvalRun.dataset_id)
        .filter(Prompt.team_id == auth_context["team_id"])
        .order_by(EvalRun.id.desc())
        .limit(limit)
        .all()
    )

    return {
        "runs": [
            {
                "id": run.id,
                "prompt_name": prompt_name,
                "version": version,
                "dataset_name": dataset_name,
                "model": run.model,
                "status": run.status,
                "created_at": run.created_at
            }
            for run, version, prompt_name, dataset_name in rows
        ]
    }


@router.get("/api/evals/runs/{run_id}", dependencies=[Depends(owned_run)])
def get_evaluation_results(
    run_id: int,
    db: Session = Depends(get_db)
):

    try:

        return evaluation_result_service.get_run_results(
            db=db,
            run_id=run_id
        )

    except ValueError as error:

        raise HTTPException(
            status_code=404,
            detail=str(error)
        )


@router.post("/api/evals/compare", status_code=202)
async def compare_prompt_versions(
    request: EvalComparisonRequest,
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db)
):
    """Queue one run for every combination of version and model."""

    if len(request.prompt_version_ids) * len(request.models) < 2:
        raise HTTPException(
            status_code=400,
            detail="Choose at least two versions or two models to compare"
        )

    results = await queue_evaluations(
        db, auth_context["team_id"], request.prompt_version_ids, request.dataset_id, request.models
    )

    return {"message": "Comparison queued", "total_runs": len(results), "results": results}


@router.get("/api/dashboard/metrics")
def get_dashboard_metrics(
    hours: int = 24,
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db)
):
    """
    Return observability metrics for the authenticated team only.

    The API key determines team_id. One team's key cannot inspect
    another team's traces or spending.
    """

    if hours < 1 or hours > 720:
        raise HTTPException(
            status_code=400,
            detail="hours must be between 1 and 720"
        )

    team_id = auth_context["team_id"]
    start_time = datetime.now(timezone.utc) - timedelta(hours=hours)

    metrics = (
        db.query(
            func.count(Trace.id).label("total_requests"),
            func.sum(
                case((Trace.status_code >= 400, 1), else_=0)
            ).label("error_requests"),
            func.avg(Trace.latency_ms).label("average_latency_ms"),
            func.percentile_cont(0.50)
                .within_group(Trace.latency_ms)
                .label("p50_latency_ms"),
            func.percentile_cont(0.95)
                .within_group(Trace.latency_ms)
                .label("p95_latency_ms"),
            func.coalesce(func.sum(Trace.cost_inr), 0)
                .label("total_spend_inr"),
            func.sum(
                case((Trace.cache_hit.is_(True), 1), else_=0)
            ).label("cache_hits"),
            func.sum(
                case((Trace.fallback_used.is_(True), 1), else_=0)
            ).label("fallback_requests")
        )
        .filter(
            Trace.team_id == team_id,
            Trace.created_at >= start_time
        )
        .one()
    )

    total_requests = int(metrics.total_requests or 0)
    error_requests = int(metrics.error_requests or 0)
    cache_hits = int(metrics.cache_hits or 0)
    fallback_requests = int(metrics.fallback_requests or 0)

    error_rate = (
        (error_requests / total_requests) * 100
        if total_requests else 0.0
    )

    cache_hit_rate = (
        (cache_hits / total_requests) * 100
        if total_requests else 0.0
    )

    return {
        "team_id": team_id,
        "period_hours": hours,
        "total_requests": total_requests,
        "error_requests": error_requests,
        "error_rate_percent": round(error_rate, 2),
        "average_latency_ms": (
            round(float(metrics.average_latency_ms), 2)
            if metrics.average_latency_ms is not None else 0
        ),
        "p50_latency_ms": (
            round(float(metrics.p50_latency_ms), 2)
            if metrics.p50_latency_ms is not None else 0
        ),
        "p95_latency_ms": (
            round(float(metrics.p95_latency_ms), 2)
            if metrics.p95_latency_ms is not None else 0
        ),
        "total_spend_inr": round(float(metrics.total_spend_inr or 0), 6),
        "cache_hits": cache_hits,
        "cache_hit_rate_percent": round(cache_hit_rate, 2),
        "fallback_requests": fallback_requests
    }


@router.get("/api/dashboard/traces")
def list_traces(
    hours: int = Query(default=24, ge=1, le=720),
    limit: int = Query(default=50, ge=1, le=200),
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db)
):
    """The authenticated team's most recent gateway requests, newest first."""

    start_time = datetime.now(timezone.utc) - timedelta(hours=hours)

    traces = (
        db.query(Trace)
        .filter(
            Trace.team_id == auth_context["team_id"],
            Trace.created_at >= start_time
        )
        .order_by(Trace.created_at.desc(), Trace.id.desc())
        .limit(limit)
        .all()
    )

    return {
        "traces": [
            {
                "request_id": trace.request_id,
                "route": trace.route,
                "requested_model": trace.requested_model,
                "provider": trace.provider,
                "model": trace.model,
                "input_tokens": trace.input_tokens,
                "output_tokens": trace.output_tokens,
                "cost_inr": float(trace.cost_inr or 0),
                "latency_ms": trace.latency_ms,
                "cache_hit": trace.cache_hit,
                "fallback_used": trace.fallback_used,
                "status_code": trace.status_code,
                "error_type": trace.error_type,
                "created_at": trace.created_at
            }
            for trace in traces
        ]
    }


@router.get("/api/dashboard/spend-by-team")
def get_spend_by_team(
    hours: int = 24,
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db)
):
    """
    Return spend for the authenticated team.

    This endpoint is deliberately team-scoped. A global cross-team
    finance view should be protected by a separate admin role.
    """

    if hours < 1 or hours > 720:
        raise HTTPException(
            status_code=400,
            detail="hours must be between 1 and 720"
        )

    team_id = auth_context["team_id"]
    start_time = datetime.now(timezone.utc) - timedelta(hours=hours)

    rows = (
        db.query(
            Trace.team_id,
            func.coalesce(func.sum(Trace.cost_inr), 0).label("spend_inr"),
            func.count(Trace.id).label("request_count")
        )
        .filter(
            Trace.team_id == team_id,
            Trace.created_at >= start_time
        )
        .group_by(Trace.team_id)
        .all()
    )

    return {
        "period_hours": hours,
        "teams": [
            {
                "team_id": row.team_id,
                "spend_inr": round(float(row.spend_inr or 0), 6),
                "request_count": int(row.request_count)
            }
            for row in rows
        ]
    }



@router.post("/api/refund/chat")
async def refund_agent_chat(
    request: RefundChatRequest,
    auth_context: dict = Depends(verify_api_key),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    """Customer-facing refund agent; all LLM requests go through /chat."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Bearer API key is required")

    gateway_url = os.getenv("TOMATO_GATEWAY_URL", "http://127.0.0.1:8000")
    team_id = auth_context["team_id"]
    started = time.perf_counter()
    steps = []

    def save(**outcome):
        return agent_run_service.save_run(
            db=db,
            team_id=team_id,
            message=request.message,
            steps=steps,
            latency_ms=(time.perf_counter() - started) * 1000,
            **outcome,
        )

    try:
        prompt = get_agent_prompt(db, team_id)
        steps.append({
            "type": "prompt",
            "name": prompt["prompt_name"] if prompt["version"] else None,
            "version": prompt["version"],
        })
        result = await run_refund_agent(
            db=db,
            message=request.message,
            authorization=authorization,
            gateway_url=gateway_url,
            model=request.model,
            steps=steps,
            system_prompt=prompt["text"],
        )
    except HTTPException as error:
        save(error=f"HTTP {error.status_code}: {json.dumps(error.detail)}")
        raise
    except Exception as error:
        print("REFUND AGENT ERROR:", repr(error), flush=True)
        save(error=type(error).__name__)
        raise HTTPException(status_code=502, detail="The refund agent failed")

    return {
        "reply": result["reply"],
        "team_id": team_id,
        "tool_calls": result["tool_calls"],
        "run_id": save(reply=result["reply"]),
    }


@router.get("/api/refund/settings")
def get_refund_settings(
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db),
):
    """Which prompt and version the refund agent uses right now."""

    return get_agent_prompt(db, auth_context["team_id"])


@router.put("/api/refund/settings")
def update_refund_settings(
    request: RefundSettingsUpdate,
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db),
):
    """Connect a prompt to the refund agent, or null for the built-in text."""

    team_id = auth_context["team_id"]

    if request.prompt_id is not None:
        owned_prompt(request.prompt_id, auth_context, db)

    team = db.query(Team).filter(Team.team_id == team_id).one()
    team.agent_prompt_id = request.prompt_id
    db.flush()

    # Raises, and so saves nothing, if the active version can't be used.
    settings = get_agent_prompt(db, team_id)
    db.commit()

    return settings


@router.get("/api/dashboard/shadow")
def get_shadow_report(
    hours: int = Query(default=168, ge=1, le=720),
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db),
):
    """Live model against candidate, measured on the same requests."""

    team_id = auth_context["team_id"]
    team = db.query(Team).filter(Team.team_id == team_id).one()

    return {
        "shadow_model": team.shadow_model,
        "shadow_percent": team.shadow_percent,
        "comparisons": shadow_service.report(db, team_id, hours),
    }


@router.get("/api/refund/orders", dependencies=[Depends(verify_api_key)])
def list_refund_orders(db: Session = Depends(get_db)):
    """The mock orders database, with each order's refund eligibility."""

    return {"orders": agent_run_service.list_orders(db)}


@router.get("/api/refund/runs")
def list_refund_runs(
    limit: int = Query(default=20, ge=1, le=100),
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db),
):
    return {"runs": agent_run_service.list_runs(db, auth_context["team_id"], limit)}


@router.get("/api/refund/runs/{run_id}")
def get_refund_run(
    run_id: str,
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db),
):
    """One agent run with every step, joined to its gateway traces."""

    run = agent_run_service.get_run(db, auth_context["team_id"], run_id)

    if run is None:
        raise HTTPException(status_code=404, detail="Agent run not found")

    return run
