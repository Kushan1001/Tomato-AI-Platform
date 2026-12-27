
import json
import hashlib

from fastapi import (
    APIRouter,
    HTTPException,
    Depends,
    Header
)
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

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

# M5 services
from app.services.pii_service import pii_service
from app.services.guardrail_service import guardrail_service
from app.services.json_schema_service import json_schema_service


router = APIRouter()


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
        # Structured JSON requests bypass cache.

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

        # Capture initial provider usage

        usage_to_record = extract_usage(response)

        # Helper: record usage and settle reservation

        def save_usage_and_settle(usage):

            if not usage["available"]:
                return False

            actual_cost = calculate_cost(
                model=actual_model,
                input_tokens=usage["input_tokens"],
                output_tokens=usage["output_tokens"]
            )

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
                    print("JSON SCHEMA REPAIR ATTEMPTED", flush=True)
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

                # Use repaired response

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

                except Exception:

                    db.rollback()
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

        return response_data

    except HTTPException:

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
