import json
import hashlib
import time
import uuid
import os
from datetime import datetime, timedelta, timezone

from fastapi import (
    APIRouter,
    HTTPException,
    Depends,
    Header
)
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import func, case
from pydantic import BaseModel, Field

from app.core.database import get_db
from app.core.redis import redis_client, async_redis_client

from app.gateway.schemas import ChatRequest
from app.gateway.auth import verify_api_key

from app.gateway.router import (
    select_model,
    MODEL_CATALOGUE,
    get_fallback_models
)

from app.gateway.execution import (
    execute_with_fallback,
    providers
)

from app.models.team import Team
from app.models.api_key import APIKey
from app.models.trace import Trace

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
from app.services.api_key_service import create_api_key

# M5 services
from app.services.pii_service import pii_service
from app.services.guardrail_service import guardrail_service
from app.services.json_schema_service import json_schema_service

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

from app.services.evaluation_service import (
    evaluation_service
)

from app.services.evaluation_result_service import (
    evaluation_result_service
)

from app.services.evaluation_comparison_service import (
    evaluation_comparison_service
)


router = APIRouter()


async def send_trace_safely(trace_data: dict):
    """Publish a trace without allowing tracing failures to break /chat."""

    try:
        await publish_trace(trace_data)
    except Exception as error:
        print("TRACE PUBLISH ERROR:", repr(error), flush=True)


def build_trace_data(
    request_id,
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
    error_type=None
):
    """Build a trace event without including prompts or customer content."""

    return {
        "request_id": request_id,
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


# ============================================================
# M4 - CACHE METRICS AND NAMESPACE
# ============================================================

async def record_cache_metric(team_id: str, metric: str):

    key = f"semantic_cache:metrics:{team_id}:{metric}"

    await async_redis_client.incr(key)


def create_cache_namespace(
    provider: str,
    model: str,
    messages: list
):

    system_messages = [
        message for message in messages
        if message.get("role") == "system"
    ]

    system_text = json.dumps(
        system_messages,
        sort_keys=True,
        ensure_ascii=False
    )

    system_hash = hashlib.sha256(
        system_text.encode("utf-8")
    ).hexdigest()[:16]

    return f"{provider}:{model}:{system_hash}"


# ============================================================
# M1-M5 - EXISTING CHAT ENDPOINT
# ============================================================

@router.post("/chat")
async def chat_completions(
    request: ChatRequest,
    auth_context: dict = Depends(verify_api_key),
    db: Session = Depends(get_db),
    chaos_header: str | None = Header(
        default=None,
        alias="X-Tomato-Chaos"
    )
):

    request_id = str(uuid.uuid4())
    request_start = time.perf_counter()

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

    reservation = None
    provider_succeeded = False

    try:

        # 1. Identify team and API key

        team_id = auth_context["team_id"]
        api_key_id = auth_context["api_key_id"]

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

        # 2. Enforce per-key RPM limit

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

        # 3. Convert messages and tools

        messages = [
            message.model_dump(exclude_none=True)
            for message in request.messages
        ]

        tools = (
            [
                tool.model_dump(exclude_none=True)
                for tool in request.tools
            ]
            if request.tools else None
        )

        # 4. M5: Check blocked topics

        guardrail_result = guardrail_service.check_blocked_topics(
            messages=messages,
            team_id=team_id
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

        # 5. M5: Redact PII before cache and provider calls

        messages = pii_service.redact_messages(messages)

        # 6. M5: Extract optional JSON Schema

        response_schema = None

        if request.response_format:

            if request.stream:
                raise HTTPException(
                    status_code=400,
                    detail="JSON-schema responses do not support streaming"
                )

            if request.response_format.get("type") != "json_schema":
                raise HTTPException(
                    status_code=400,
                    detail="Unsupported response format"
                )

            json_schema_config = request.response_format.get(
                "json_schema", {}
            )

            response_schema = json_schema_config.get("schema")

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

        # 7. Select model

        if request.model == "auto":

            selected_model = select_model(team_id)

        elif request.model.startswith("openai:"):

            model_name = request.model.split(":", 1)[1]

            selected_model = next(
                (
                    model for model in MODEL_CATALOGUE
                    if model.provider == "openai"
                    and model.model == model_name
                    and model.enabled
                ),
                None
            )

        elif request.model.startswith("gemini:"):

            model_name = request.model.split(":", 1)[1]

            selected_model = next(
                (
                    model for model in MODEL_CATALOGUE
                    if model.provider == "gemini"
                    and model.model == model_name
                    and model.enabled
                ),
                None
            )

        else:

            raise HTTPException(
                status_code=400,
                detail="Unknown model"
            )

        if selected_model is None:

            raise HTTPException(
                status_code=400,
                detail="Requested model is unavailable"
            )

        # 8. M4: Semantic cache lookup

        cache_embedding = None
        cache_namespace = None

        cache_allowed = (
            is_cacheable(request)
            and response_schema is None
        )

        if cache_allowed:

            try:

                cache_namespace = create_cache_namespace(
                    provider=selected_model.provider,
                    model=selected_model.model,
                    messages=messages
                )

                cache_text = json.dumps(
                    messages,
                    sort_keys=True,
                    ensure_ascii=False
                )

                cache_embedding = (
                    await embedding_service.create_embedding(
                        cache_text
                    )
                )

                cached_response = await semantic_cache.get(
                    team_id=team_id,
                    cache_namespace=cache_namespace,
                    embedding=cache_embedding
                )

                if cached_response is not None:

                    await record_cache_metric(
                        team_id,
                        "hits"
                    )

                    cache_hit = True

                    await send_trace_safely(
                        build_trace_data(
                            request_id=request_id,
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

        # 9. Estimate input tokens

        estimated_input_tokens = estimate_input_tokens(
            messages,
            model=selected_model.model
        )

        estimated_output_tokens = 1000

        estimated_total_tokens = (
            estimated_input_tokens + estimated_output_tokens
        )

        # 10. Estimate cost across possible fallback models

        fallback_models = get_fallback_models(selected_model)

        possible_models = [
            selected_model,
            *fallback_models
        ]

        estimated_costs = [
            calculate_cost(
                model=model.model,
                input_tokens=estimated_input_tokens,
                output_tokens=estimated_output_tokens
            )
            for model in possible_models
        ]

        estimated_cost = max(estimated_costs)

        # 11. Reserve team budget

        reservation, budget_error = reserve_budget(
            db=db,
            team_id=team_id,
            estimated_tokens=estimated_total_tokens,
            estimated_cost=estimated_cost
        )

        if budget_error:

            raise HTTPException(
                status_code=429,
                detail={
                    "error": budget_error,
                    "message": "Team budget limit exceeded"
                }
            )

        # 12. Parse chaos header

        failed_provider = None

        if chaos_header and chaos_header.startswith(
            "fail-provider="
        ):

            failed_provider = chaos_header.split("=", 1)[1]

        # 13. Execute provider with fallback

        result = await execute_with_fallback(
            selected_model=selected_model,
            messages=messages,
            stream=request.stream,
            tools=tools,
            tool_choice=request.tool_choice,
            failed_provider=failed_provider
        )

        provider_succeeded = True

        response = result.response
        actual_provider = result.provider
        actual_model = result.model
        fallback_used = (
            actual_provider != selected_model.provider
        )

        # Capture initial provider usage

        usage_to_record = extract_usage(response)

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

                reservation.status = "settled"

                db.commit()

                return True

            except Exception:

                db.rollback()
                raise

        # 14. M5: Validate JSON response and attempt one repair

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

                    repair_response = await providers[
                        actual_provider
                    ].chat(
                        messages=repair_messages,
                        model=actual_model,
                        stream=False
                    )

                except Exception as repair_error:

                    save_usage_and_settle(usage_to_record)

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

                    save_usage_and_settle(usage_to_record)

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

        # 15. Handle streaming response

        if request.stream:

            async def generate():

                final_usage = None

                try:

                    async for chunk in response:

                        chunk_usage = extract_usage(chunk)

                        if chunk_usage["available"]:
                            final_usage = chunk_usage

                        yield (
                            f"data: {chunk.model_dump_json()}\n\n"
                        )

                    yield "data: [DONE]\n\n"

                    if final_usage is not None:
                        save_usage_and_settle(final_usage)

                    await send_trace_safely(
                        build_trace_data(
                            request_id=request_id,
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
                        build_trace_data(
                            request_id=request_id,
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

            return StreamingResponse(
                generate(),
                media_type="text/event-stream"
            )

        # 16. Handle non-streaming response

        usage = usage_to_record

        if usage["available"]:
            save_usage_and_settle(usage)

        response_data = response.model_dump()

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
                    messages=messages
                )

                await semantic_cache.set(
                    team_id=team_id,
                    cache_namespace=actual_namespace,
                    embedding=cache_embedding,
                    response=response_data
                )

            except Exception as cache_error:

                print(
                    "CACHE STORAGE ERROR:",
                    repr(cache_error),
                    flush=True
                )

        await send_trace_safely(
            build_trace_data(
                request_id=request_id,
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

        if team_id is not None:
            await send_trace_safely(
                build_trace_data(
                    request_id=request_id,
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

        if reservation is not None and not provider_succeeded:

            release_reservation(
                db=db,
                reservation_id=reservation.reservation_id
            )

        raise

    except Exception as error:

        print(
            "GATEWAY ERROR:",
            repr(error),
            flush=True
        )

        if team_id is not None:
            await send_trace_safely(
                build_trace_data(
                    request_id=request_id,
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
                    status_code=502,
                    error_type=type(error).__name__
                )
            )

        db.rollback()

        if reservation is not None and not provider_succeeded:

            release_reservation(
                db=db,
                reservation_id=reservation.reservation_id
            )

        raise HTTPException(
            status_code=502,
            detail="Gateway provider execution failed"
        )


# ============================================================
# M6 - PROMPT REGISTRY ENDPOINTS
# ============================================================

@router.post("/api/prompts")
def create_prompt(
    request: PromptCreate,
    db: Session = Depends(get_db)
):

    try:

        prompt = prompt_registry_service.create_prompt(
            db=db,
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


@router.post("/api/prompts/{prompt_id}/versions")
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


@router.get("/api/prompts/{prompt_id}/versions")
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


@router.get("/api/prompts/{prompt_id}/versions/{version_number}")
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


@router.post("/api/prompts/{prompt_id}/render/{version_number}")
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


@router.post("/api/prompts/{prompt_id}/promote/{version_number}")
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


@router.get("/api/prompts/{prompt_id}/active")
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


# ============================================================
# M6 - EVALUATION DATASET ENDPOINTS
# ============================================================

@router.post("/api/evals/datasets")
def create_eval_dataset(
    request: EvalDatasetCreate,
    db: Session = Depends(get_db)
):

    dataset = eval_dataset_service.create_dataset(
        db=db,
        name=request.name,
        description=request.description
    )

    return {
        "message": "Evaluation dataset created",
        "dataset_id": dataset.id,
        "name": dataset.name
    }


@router.post("/api/evals/datasets/{dataset_id}/cases")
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


# ============================================================
# M6 - EVALUATION RUN ENDPOINTS
# ============================================================

@router.post("/api/evals/run")
async def run_evaluation(
    request: EvalRunCreate,
    db: Session = Depends(get_db)
):

    try:

        eval_run = await evaluation_service.run_evaluation(
            db=db,
            prompt_version_id=request.prompt_version_id,
            dataset_id=request.dataset_id,
            model=request.model
        )

        return {
            "message": "Evaluation completed",
            "run_id": eval_run.id,
            "prompt_version_id": eval_run.prompt_version_id,
            "model": eval_run.model,

            # Exact-match accuracy
            "accuracy": (
                float(eval_run.accuracy)
                if eval_run.accuracy is not None else None
            ),

            # Business decision accuracy
            "decision_accuracy": (
                float(eval_run.decision_accuracy)
                if eval_run.decision_accuracy is not None else None
            ),

            # Semantic accuracy
            "semantic_accuracy": (
                float(eval_run.semantic_accuracy)
                if eval_run.semantic_accuracy is not None else None
            ),

            "average_latency_ms": (
                float(eval_run.average_latency_ms)
                if eval_run.average_latency_ms is not None else None
            ),

            "total_cost_inr": float(
                eval_run.total_cost_inr or 0
            ),

            "status": eval_run.status
        }

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )


@router.get("/api/evals/runs/{run_id}")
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


@router.post("/api/evals/compare")
async def compare_prompt_versions(
    request: EvalComparisonRequest,
    db: Session = Depends(get_db)
):

    try:

        results = (
            await evaluation_comparison_service.compare_prompt_versions(
                db=db,
                prompt_version_ids=request.prompt_version_ids,
                dataset_id=request.dataset_id,
                models=request.models
            )
        )

        return {
            "message": "Prompt comparison completed",
            "total_runs": len(results),
            "results": results
        }

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )



# ============================================================
# EVALUATION / TEST HOOKS
# ============================================================

class EvalTeamCreate(BaseModel):
    team_name: str = "Evaluation Team"
    rpm: int | None = Field(default=None, ge=1, le=100000)
    budget_inr: int | None = Field(default=None, ge=1)
    blocked_topics: list[str] | None = None


def ensure_eval_hooks_enabled():
    enabled = os.getenv("ENABLE_EVAL_HOOKS", "false").strip().lower()
    if enabled not in {"1", "true", "yes", "on"}:
        raise HTTPException(
            status_code=404,
            detail="Evaluation hooks are disabled"
        )


@router.post("/api/eval/team")
def create_eval_team(
    request: EvalTeamCreate,
    db: Session = Depends(get_db)
):
    """Create a test team and issue its API key once. Enable with env flag."""
    ensure_eval_hooks_enabled()

    team_id = f"team_{uuid.uuid4().hex[:12]}"
    team = Team(
        team_id=team_id,
        team_name=request.team_name,
        monthly_token_budget=1_000_000,
        monthly_budget_inr=request.budget_inr or 10_000,
        rpm_limit=request.rpm or 60,
    )

    try:
        db.add(team)
        db.flush()
        raw_key, key_record = create_api_key(
            db=db,
            team_id=team_id,
            name="Evaluation API key"
        )
        db.commit()
        return {
            "team_id": team_id,
            "api_key_id": key_record.api_key_id,
            "api_key": raw_key,
            "message": "Store this API key securely. It will not be shown again."
        }
    except Exception:
        db.rollback()
        raise


@router.get("/api/eval/providers")
def get_eval_providers():
    ensure_eval_hooks_enabled()
    return {
        "providers": sorted({model.provider for model in MODEL_CATALOGUE if model.enabled})
    }


# ============================================================
# M7 - OBSERVABILITY DASHBOARD ENDPOINTS
# ============================================================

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
