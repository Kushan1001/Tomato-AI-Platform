"""The sample evaluation dataset that every new team starts with."""

from app.models.eval_case import EvalCase
from app.models.eval_dataset import EvalDataset

COMPANY = "Tomato Store"

CASES = [
    ("My headphones arrived broken and won't turn on.", "refund"),
    ("I ordered a black watch but received a white one.", "refund"),
    ("The keyboard came with three keys missing and a cracked case.", "refund"),
    ("You sent me a phone case instead of the speaker I ordered.", "refund"),
    ("I want my money back but I won't say why.", "review"),
    ("The box was empty. This is the third empty box I have reported this month.", "review"),
    ("Something is not right with my order. Please sort it out.", "review"),
]


def add_starter_dataset(db, team_id):
    """Give the team its own copy. The caller commits."""

    dataset = EvalDataset(
        team_id=team_id,
        name="Refund tests",
        description="Sample customer complaints with the correct decision",
    )
    db.add(dataset)
    db.flush()

    for issue, decision in CASES:
        db.add(EvalCase(
            dataset_id=dataset.id,
            input_data={"issue": issue, "company": COMPANY},
            expected_output={"decision": decision},
        ))
        db.flush()  # Keeps the cases in this order.
