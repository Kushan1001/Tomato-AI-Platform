
from sqlalchemy.orm import Session

from app.services.evaluation_service import evaluation_service


class EvaluationComparisonService:

    async def compare_prompt_versions(
        self,
        db: Session,
        prompt_version_ids,
        dataset_id,
        models
    ):

        if len(prompt_version_ids) < 2:
            raise ValueError(
                "At least two prompt versions are required"
            )

        if len(models) < 2:
            raise ValueError(
                "At least two models are required"
            )

        if len(prompt_version_ids) != len(set(prompt_version_ids)):
            raise ValueError("Duplicate prompt versions provided")

        if len(models) != len(set(models)):
            raise ValueError("Duplicate models provided")

        results = []

        for version_id in prompt_version_ids:

            for model in models:

                eval_run = await evaluation_service.run_evaluation(
                    db=db,
                    prompt_version_id=version_id,
                    dataset_id=dataset_id,
                    model=model
                )

                results.append({
                    "prompt_version_id": version_id,
                    "run_id": eval_run.id,
                    "model": eval_run.model,

                    "accuracy": (
                        float(eval_run.accuracy)
                        if eval_run.accuracy is not None else None
                    ),

                    "decision_accuracy": (
                        float(eval_run.decision_accuracy)
                        if eval_run.decision_accuracy is not None
                        else None
                    ),

                    "semantic_accuracy": (
                        float(eval_run.semantic_accuracy)
                        if eval_run.semantic_accuracy is not None
                        else None
                    ),

                    "average_latency_ms": (
                        float(eval_run.average_latency_ms)
                        if eval_run.average_latency_ms is not None
                        else None
                    ),

                    "total_cost_inr": float(
                        eval_run.total_cost_inr or 0
                    ),

                    "status": eval_run.status
                })

        return results


evaluation_comparison_service = EvaluationComparisonService()
