
from sqlalchemy.orm import Session

from app.models.eval_run import EvalRun
from app.models.eval_result import EvalResult


class EvaluationResultService:

    def get_run(self, db: Session, run_id: int):

        run = (
            db.query(EvalRun)
            .filter(EvalRun.id == run_id)
            .first()
        )

        if not run:
            raise ValueError("Evaluation run not found")

        return run

    def get_run_results(self, db: Session, run_id: int):

        run = self.get_run(db, run_id)

        results = (
            db.query(EvalResult)
            .filter(EvalResult.eval_run_id == run_id)
            .order_by(EvalResult.id)
            .all()
        )

        return {
            "run_id": run.id,
            "prompt_version_id": run.prompt_version_id,
            "dataset_id": run.dataset_id,
            "model": run.model,
            "status": run.status,
            "total_cases": run.total_cases,

            "accuracy": (
                float(run.accuracy)
                if run.accuracy is not None else None
            ),

            "decision_accuracy": (
                float(run.decision_accuracy)
                if run.decision_accuracy is not None else None
            ),

            "semantic_accuracy": (
                float(run.semantic_accuracy)
                if run.semantic_accuracy is not None else None
            ),

            "average_latency_ms": (
                float(run.average_latency_ms)
                if run.average_latency_ms is not None else None
            ),

            "total_cost_inr": float(run.total_cost_inr or 0),

            "results": [
                {
                    "case_id": result.eval_case_id,
                    "generated_output": result.generated_output,

                    "is_correct": result.is_correct,
                    "accuracy_score": (
                        float(result.accuracy_score)
                        if result.accuracy_score is not None else None
                    ),

                    "decision_correct": result.decision_correct,
                    "decision_accuracy_score": (
                        float(result.decision_accuracy_score)
                        if result.decision_accuracy_score is not None
                        else None
                    ),

                    "semantic_score": (
                        float(result.semantic_score)
                        if result.semantic_score is not None else None
                    ),

                    "semantic_reason": result.semantic_reason,

                    "latency_ms": (
                        float(result.latency_ms)
                        if result.latency_ms is not None else None
                    ),

                    "cost_inr": (
                        float(result.cost_inr)
                        if result.cost_inr is not None else None
                    ),

                    "error": result.error
                }
                for result in results
            ]
        }


evaluation_result_service = EvaluationResultService()
