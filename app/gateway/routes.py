
from fastapi import (
    APIRouter,
    HTTPException,
    Depends,
    Header
)
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.redis import redis_client

from app.gateway.schemas import ChatRequest
from app.gateway.auth import verify_api_key

from app.gateway.router import (
    select_model,
    MODEL_CATALOGUE,
    get_fallback_models
)

from app.gateway.execution import execute_with_fallback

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


router = APIRouter()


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

        # 4. Select model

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

        # 5. Estimate input tokens

        estimated_input_tokens = estimate_input_tokens(
            messages,
            model=selected_model.model
        )

        estimated_output_tokens = 1000

        estimated_total_tokens = (
            estimated_input_tokens + estimated_output_tokens
        )

        # 6. Estimate cost across possible fallback models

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

        # Reserve the highest estimated cost so that
        # a more expensive fallback is also covered.

        estimated_cost = max(estimated_costs)

        # 7. Reserve team budget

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

        # 8. Parse chaos header

        failed_provider = None

        if chaos_header and chaos_header.startswith(
            "fail-provider="
        ):

            failed_provider = chaos_header.split("=", 1)[1]

        # 9. Execute provider with fallback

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

        # Helper: record usage and settle reservation
        # in the same database transaction.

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

        # 10. Handle streaming response

        if request.stream:

            async def generate():

                final_usage = None

                try:

                    async for chunk in response:

                        chunk_usage = extract_usage(chunk)

                        # Provider usage may be cumulative.
                        # Keep the latest usage, don't add chunks.

                        if chunk_usage["available"]:
                            final_usage = chunk_usage

                        yield (
                            f"data: {chunk.model_dump_json()}\n\n"
                        )

                    yield "data: [DONE]\n\n"

                    # Save actual usage after stream completes.

                    if final_usage is not None:
                        save_usage_and_settle(final_usage)

                    # If usage is unavailable, reservation
                    # remains active for reconciliation.

                except Exception:

                    db.rollback()

                    # Do not release automatically here:
                    # provider execution may already have incurred cost.

                    raise

            return StreamingResponse(
                generate(),
                media_type="text/event-stream"
            )

        # 11. Handle non-streaming response

        usage = extract_usage(response)

        if usage["available"]:
            save_usage_and_settle(usage)

        # If usage is unavailable, reservation stays active
        # for reconciliation.

        return response.model_dump()

    except HTTPException:

        if reservation is not None and not provider_succeeded:

            release_reservation(
                db=db,
                reservation_id=reservation.reservation_id
            )

        raise

    except Exception as error:
        print("GATEWAY ERROR:", repr(error), flush=True)

        db.rollback()

        if reservation is not None and not provider_succeeded:
            release_reservation(
                db=db,
                reservation_id=reservation.reservation_id
            )

        raise HTTPException(
            status_code=502,
            detail=str(error)
        )
