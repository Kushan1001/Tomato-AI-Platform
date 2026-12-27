import json
import re
import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.prompt_version import PromptVersion
from app.models.eval_dataset import EvalDataset
from app.models.eval_case import EvalCase
from app.models.eval_run import EvalRun
from app.models.eval_result import EvalResult

from app.gateway.router import MODEL_CATALOGUE
from app.gateway.execution import call_provider

from app.services.prompt_registry_service import prompt_registry_service
from app.services.usage_service import extract_usage
from app.services.pricing_service import calculate_cost


JUDGE_MODEL = "gpt-4o-mini"

EVAL_QUEUE = "tomato:eval_queue"

ALLOWED_DECISIONS = {"refund", "review", "reject"}


class EvaluationService:

    def parse_output(self, response_text):

        try:
            return json.loads(response_text)

        except (json.JSONDecodeError, TypeError):

            # Handle JSON inside Markdown code fences.
            if isinstance(response_text, str):

                match = re.search(
                    r"```(?:json)?\s*(.*?)```",
                    response_text,
                    re.DOTALL | re.IGNORECASE
                )

                if match:
                    try:
                        return json.loads(match.group(1))
                    except json.JSONDecodeError:
                        pass

            return {
                "text": response_text
            }

    # ---------------------------------------------------------
    # 2. Exact-match evaluation
    # ---------------------------------------------------------

    def compare_output(
        self,
        generated_output,
        expected_output
    ):

        return generated_output == expected_output

    # ---------------------------------------------------------
    # 3. Extract business decision
    # ---------------------------------------------------------

    def extract_decision(self, output):

        if output is None:
            return None

        # Case 1: JSON object containing decision.
        if isinstance(output, dict):

            decision = output.get("decision")

            if isinstance(decision, str):

                decision = decision.strip().lower()

                if decision in ALLOWED_DECISIONS:
                    return decision

            # Check nested text or other fields.
            text_parts = []

            for value in output.values():

                if isinstance(value, str):
                    text_parts.append(value)

            output = " ".join(text_parts)

        # Case 2: String response.
        if isinstance(output, str):

            text = output.lower()

            # Prefer explicit JSON-like decision fields.
            match = re.search(
                r'"decision"\s*:\s*"(refund|review|reject)"',
                text
            )

            if match:
                return match.group(1)

            # Check explicit decision phrases.
            refund_patterns = [
                r"\bdecision\s*[:\-]\s*refund\b",
                r"\brecommend(?:ation)?\s*[:\-]\s*refund\b",
                r"\bdecision is refund\b",
                r"\bthe appropriate decision is refund\b",
                r"\bissue a full refund\b",
                r"\bapprove the refund\b"
            ]

            review_patterns = [
                r"\bdecision\s*[:\-]\s*review\b",
                r"\brecommend(?:ation)?\s*[:\-]\s*review\b",
                r"\bdecision is review\b",
                r"\bthe appropriate decision is review\b",
                r"\brequires further review\b",
                r"\bescalate for review\b"
            ]

            reject_patterns = [
                r"\bdecision\s*[:\-]\s*reject\b",
                r"\brecommend(?:ation)?\s*[:\-]\s*reject\b",
                r"\bdecision is reject\b",
                r"\bthe appropriate decision is reject\b",
                r"\b(?:reject|deny) the refund\b"
            ]

            for pattern in refund_patterns:

                if re.search(pattern, text):
                    return "refund"

            for pattern in review_patterns:

                if re.search(pattern, text):
                    return "review"

            for pattern in reject_patterns:

                if re.search(pattern, text):
                    return "reject"

            # Last resort: a standalone decision word.
            # If both appear, do not guess.
            found = set()

            for word in ALLOWED_DECISIONS:

                if re.search(rf"\b{word}\b", text):
                    found.add(word)

            if len(found) == 1:
                return next(iter(found))

        return None

    # ---------------------------------------------------------
    # 4. Compare business decisions
    # ---------------------------------------------------------

    def compare_decisions(
        self,
        generated_output,
        expected_output
    ):

        generated_decision = self.extract_decision(
            generated_output
        )

        expected_decision = self.extract_decision(
            expected_output
        )

        if generated_decision is None or expected_decision is None:
            return {
                "correct": False,
                "generated_decision": generated_decision,
                "expected_decision": expected_decision
            }

        return {
            "correct": generated_decision == expected_decision,
            "generated_decision": generated_decision,
            "expected_decision": expected_decision
        }

    # ---------------------------------------------------------
    # 5. Semantic evaluation
    # ---------------------------------------------------------

    async def evaluate_semantic_similarity(
        self,
        generated_output,
        expected_output
    ):

        judge_prompt = f"""
You are an impartial evaluator of AI-generated answers.

Compare the generated answer with the expected answer.

Evaluate whether the generated answer communicates the
same meaning and reaches the same business decision.

Do not require identical wording or JSON formatting.

Scoring:

100 = Completely correct and equivalent in meaning.
75 = Mostly correct, with a minor omission.
50 = Partially correct.
25 = Mostly incorrect.
0 = Completely incorrect or contradictory.

Return ONLY valid JSON in this exact structure:

{{
    "score": 0,
    "reason": "Brief explanation"
}}

Expected answer:
{json.dumps(expected_output, ensure_ascii=False)}

Generated answer:
{json.dumps(generated_output, ensure_ascii=False)}
"""

        response = await call_provider(
            "openai",
            JUDGE_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a careful and consistent "
                        "evaluation judge."
                    )
                },
                {
                    "role": "user",
                    "content": judge_prompt
                }
            ],
            stream=False
        )

        judge_text = response.choices[0].message.content

        try:

            judgement = json.loads(judge_text)

            score = float(judgement["score"])
            reason = str(judgement["reason"])

            if not 0 <= score <= 100:
                raise ValueError(
                    "Judge score must be between 0 and 100"
                )

        except (
            json.JSONDecodeError,
            KeyError,
            TypeError,
            ValueError
        ) as error:

            raise ValueError(
                f"Invalid semantic judge response: {error}"
            )

        usage = extract_usage(response)

        judge_cost = 0

        if usage["available"]:

            judge_cost = calculate_cost(
                model=JUDGE_MODEL,
                input_tokens=usage["input_tokens"],
                output_tokens=usage["output_tokens"]
            )

        return {
            "score": score,
            "reason": reason,
            "cost_inr": judge_cost
        }

    # ---------------------------------------------------------
    # 6. Calculate aggregate decision accuracy
    # ---------------------------------------------------------

    def calculate_decision_accuracy(
        self,
        correct_decisions,
        total_cases
    ):

        if total_cases == 0:
            return None

        return (
            correct_decisions / total_cases
        ) * 100

    # ---------------------------------------------------------
    # 7. Run evaluation
    # ---------------------------------------------------------

    def create_run(
        self,
        db: Session,
        prompt_version_id: int,
        dataset_id: int,
        model: str
    ):

        # Find prompt version.
        prompt_version = (
            db.query(PromptVersion)
            .filter(PromptVersion.id == prompt_version_id)
            .first()
        )

        if not prompt_version:
            raise ValueError("Prompt version not found")

        # Find evaluation dataset.
        dataset = (
            db.query(EvalDataset)
            .filter(EvalDataset.id == dataset_id)
            .first()
        )

        if not dataset:
            raise ValueError("Evaluation dataset not found")

        # Fetch evaluation cases.
        cases = (
            db.query(EvalCase)
            .filter(EvalCase.dataset_id == dataset_id)
            .order_by(EvalCase.id)
            .all()
        )

        if not cases:
            raise ValueError("Evaluation dataset has no cases")

        # Find requested model.
        selected_model = next(
            (
                item for item in MODEL_CATALOGUE
                if item.model == model and item.enabled
            ),
            None
        )

        if not selected_model:
            raise ValueError(
                f"Model not available: {model}"
            )

        run = EvalRun(
            prompt_version_id=prompt_version_id,
            dataset_id=dataset_id,
            model=model,
            status="pending",
            total_cases=len(cases)
        )
        db.add(run)
        db.flush()

        return run

    async def execute_run(self, db: Session, run_id: int):
        """Do the work for a queued run. Called by the evaluation worker."""

        eval_run = db.query(EvalRun).filter(EvalRun.id == run_id).first()

        if eval_run is None or eval_run.status not in ("pending", "running"):
            return

        # A worker that stopped half-way left results behind. Start again.
        db.query(EvalResult).filter(EvalResult.eval_run_id == run_id).delete()
        eval_run.status = "running"
        eval_run.started_at = datetime.now(timezone.utc)
        db.commit()

        model = eval_run.model
        provider_name = next(m.provider for m in MODEL_CATALOGUE if m.model == model)
        prompt_version = (
            db.query(PromptVersion)
            .filter(PromptVersion.id == eval_run.prompt_version_id)
            .one()
        )
        cases = (
            db.query(EvalCase)
            .filter(EvalCase.dataset_id == eval_run.dataset_id)
            .order_by(EvalCase.id)
            .all()
        )

        correct_cases = 0
        correct_decisions = 0

        total_latency = 0
        total_cost = 0

        semantic_scores = []
        failed_cases = 0

        try:

            # Process each evaluation case.
            for case in cases:

                start_time = time.perf_counter()

                generated_output = None

                is_correct = False
                accuracy_score = 0

                decision_correct = False
                decision_accuracy_score = 0

                semantic_score = None
                semantic_reason = None

                case_cost = 0
                case_error = None

                try:

                    # Render prompt variables.
                    rendered_prompt = (
                        prompt_registry_service.render_prompt(
                            version=prompt_version,
                            values=case.input_data
                        )
                    )

                    # Generate answer.
                    response = await call_provider(
                        provider_name,
                        model,
                        messages=[
                            {
                                "role": "system",
                                "content": rendered_prompt
                            },
                            {
                                "role": "user",
                                "content": (
                                    "Evaluate the customer issue "
                                    "and return the appropriate "
                                    "business decision."
                                )
                            }
                        ],
                        stream=False
                    )

                    generated_text = (
                        response.choices[0].message.content
                    )

                    if not generated_text:
                        raise ValueError(
                            "Provider returned an empty response"
                        )

                    generated_output = self.parse_output(
                        generated_text
                    )

                    # Extract generation token usage.
                    generation_usage = extract_usage(response)

                    if generation_usage["available"]:

                        case_cost += calculate_cost(
                            model=model,
                            input_tokens=generation_usage["input_tokens"],
                            output_tokens=generation_usage["output_tokens"]
                        )

                    # Exact-match evaluation.
                    is_correct = self.compare_output(
                        generated_output,
                        case.expected_output
                    )

                    accuracy_score = (
                        100 if is_correct else 0
                    )

                    if is_correct:
                        correct_cases += 1

                    # Decision-level evaluation.
                    decision_result = self.compare_decisions(
                        generated_output,
                        case.expected_output
                    )

                    decision_correct = decision_result["correct"]

                    decision_accuracy_score = (
                        100 if decision_correct else 0
                    )

                    if decision_correct:
                        correct_decisions += 1

                    # Semantic evaluation.
                    try:

                        judgement = (
                            await self.evaluate_semantic_similarity(
                                generated_output=generated_output,
                                expected_output=case.expected_output
                            )
                        )

                        semantic_score = judgement["score"]
                        semantic_reason = judgement["reason"]

                        case_cost += judgement["cost_inr"]

                        semantic_scores.append(semantic_score)

                    except Exception as judge_error:

                        semantic_reason = (
                            "Semantic evaluation failed: "
                            f"{type(judge_error).__name__}: "
                            f"{str(judge_error)}"
                        )

                        print(
                            "SEMANTIC JUDGE ERROR:",
                            repr(judge_error),
                            flush=True
                        )

                except Exception as error:

                    failed_cases += 1

                    case_error = (
                        f"{type(error).__name__}: {str(error)}"
                    )

                    print(
                        "EVALUATION CASE ERROR:",
                        repr(error),
                        flush=True
                    )

                # Calculate case latency.
                latency_ms = (
                    time.perf_counter() - start_time
                ) * 1000

                total_latency += latency_ms
                total_cost += case_cost

                # Store individual result.
                result = EvalResult(
                    eval_run_id=eval_run.id,
                    eval_case_id=case.id,
                    generated_output=generated_output,

                    is_correct=is_correct,
                    accuracy_score=accuracy_score,

                    decision_correct=decision_correct,
                    decision_accuracy_score=decision_accuracy_score,

                    semantic_score=semantic_score,
                    semantic_reason=semantic_reason,

                    latency_ms=latency_ms,
                    cost_inr=case_cost,
                    error=case_error
                )

                db.add(result)
                db.commit()

            # Calculate aggregate metrics.
            exact_accuracy = (
                correct_cases / len(cases)
            ) * 100

            decision_accuracy = (
                self.calculate_decision_accuracy(
                    correct_decisions=correct_decisions,
                    total_cases=len(cases)
                )
            )

            semantic_accuracy = (
                sum(semantic_scores) / len(semantic_scores)
                if semantic_scores
                else None
            )

            average_latency = (
                total_latency / len(cases)
            )

            # Set final evaluation status.
            if failed_cases == len(cases):

                eval_run.status = "failed"

            elif failed_cases > 0:

                eval_run.status = "partially_completed"

            elif len(semantic_scores) < len(cases):

                eval_run.status = "partially_completed"

            else:

                eval_run.status = "completed"

            eval_run.accuracy = exact_accuracy
            eval_run.decision_accuracy = decision_accuracy
            eval_run.semantic_accuracy = semantic_accuracy

            eval_run.average_latency_ms = average_latency
            eval_run.total_cost_inr = total_cost

            eval_run.completed_at = datetime.now(timezone.utc)

            db.commit()
            db.refresh(eval_run)

            return eval_run

        except Exception:

            db.rollback()

            eval_run.status = "failed"
            eval_run.completed_at = datetime.now(timezone.utc)

            db.commit()

            raise


evaluation_service = EvaluationService()
