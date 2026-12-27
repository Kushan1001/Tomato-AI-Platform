from sqlalchemy.orm import Session

from app.models.eval_dataset import EvalDataset
from app.models.eval_case import EvalCase


class EvalDatasetService:

    def create_dataset(
        self,
        db: Session,
        team_id: str,
        name: str,
        description: str | None = None
    ):

        dataset = EvalDataset(
            team_id=team_id,
            name=name,
            description=description
        )

        db.add(dataset)
        db.commit()
        db.refresh(dataset)

        return dataset

    def add_cases(
        self,
        db: Session,
        dataset_id: int,
        cases: list
    ):

        dataset = (
            db.query(EvalDataset)
            .filter(EvalDataset.id == dataset_id)
            .first()
        )

        if not dataset:
            raise ValueError("Evaluation dataset not found")

        if not cases:
            raise ValueError("At least one evaluation case is required")

        eval_cases = []

        for case in cases:

            eval_case = EvalCase(
                dataset_id=dataset_id,
                input_data=case.input_data,
                expected_output=case.expected_output
            )

            db.add(eval_case)
            eval_cases.append(eval_case)

        db.commit()

        for case in eval_cases:
            db.refresh(case)

        return eval_cases

    def get_dataset_cases(
        self,
        db: Session,
        dataset_id: int
    ):

        dataset = (
            db.query(EvalDataset)
            .filter(EvalDataset.id == dataset_id)
            .first()
        )

        if not dataset:
            raise ValueError("Evaluation dataset not found")

        return (
            db.query(EvalCase)
            .filter(EvalCase.dataset_id == dataset_id)
            .order_by(EvalCase.id)
            .all()
        )


eval_dataset_service = EvalDatasetService()
