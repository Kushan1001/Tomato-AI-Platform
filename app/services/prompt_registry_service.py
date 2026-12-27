from sqlalchemy.orm import Session

from app.models.prompt import Prompt
from app.models.prompt_version import PromptVersion


class PromptRegistryService:

    def create_prompt(
        self,
        db: Session,
        team_id: str,
        name: str,
        description: str | None = None
    ):

        existing_prompt = (
            db.query(Prompt)
            .filter(Prompt.team_id == team_id, Prompt.name == name)
            .first()
        )

        if existing_prompt:
            raise ValueError("Prompt already exists")

        prompt = Prompt(
            team_id=team_id,
            name=name,
            description=description
        )

        db.add(prompt)
        db.commit()
        db.refresh(prompt)

        return prompt

    def create_version(
        self,
        db: Session,
        prompt_id: int,
        template: str,
        variables: list[str]
    ):

        prompt = (
            db.query(Prompt)
            .filter(Prompt.id == prompt_id)
            .first()
        )

        if not prompt:
            raise ValueError("Prompt not found")

        if not template.strip():
            raise ValueError("Prompt template cannot be empty")

        if len(variables) != len(set(variables)):
            raise ValueError("Duplicate variables are not allowed")

        for variable in variables:
            if not variable.isidentifier():
                raise ValueError(
                    f"Invalid variable name: {variable}"
                )

        version_number = (
            db.query(PromptVersion)
            .filter(PromptVersion.prompt_id == prompt_id)
            .count()
            + 1
        )

        version = PromptVersion(
            prompt_id=prompt_id,
            version=version_number,
            template=template,
            variables=variables
        )

        db.add(version)
        db.commit()
        db.refresh(version)

        return version

    def get_version(
        self,
        db: Session,
        prompt_id: int,
        version_number: int
    ):

        version = (
            db.query(PromptVersion)
            .filter(
                PromptVersion.prompt_id == prompt_id,
                PromptVersion.version == version_number
            )
            .first()
        )

        if not version:
            raise ValueError("Prompt version not found")

        return version

    def get_all_versions(
        self,
        db: Session,
        prompt_id: int
    ):

        prompt = (
            db.query(Prompt)
            .filter(Prompt.id == prompt_id)
            .first()
        )

        if not prompt:
            raise ValueError("Prompt not found")

        return (
            db.query(PromptVersion)
            .filter(PromptVersion.prompt_id == prompt_id)
            .order_by(PromptVersion.version)
            .all()
        )

    def render_prompt(
        self,
        version: PromptVersion,
        values: dict
    ):

        expected_variables = set(version.variables or [])
        supplied_variables = set(values.keys())

        missing_variables = expected_variables - supplied_variables
        extra_variables = supplied_variables - expected_variables

        if missing_variables:
            raise ValueError(
                f"Missing variables: {missing_variables}"
            )

        if extra_variables:
            raise ValueError(
                f"Unexpected variables: {extra_variables}"
            )

        return version.template.format(**values)

    def promote_version(
        self,
        db: Session,
        prompt_id: int,
        version_number: int
    ):

        prompt = (
            db.query(Prompt)
            .filter(Prompt.id == prompt_id)
            .first()
        )

        if not prompt:
            raise ValueError("Prompt not found")

        version = self.get_version(
            db=db,
            prompt_id=prompt_id,
            version_number=version_number
        )

        prompt.active_version_id = version.id

        db.commit()
        db.refresh(prompt)

        return prompt

    def deactivate_prompt(self, db: Session, prompt_id: int):
        """Leave the prompt with no active version. Its versions are kept."""

        prompt = (
            db.query(Prompt)
            .filter(Prompt.id == prompt_id)
            .first()
        )

        if not prompt:
            raise ValueError("Prompt not found")

        prompt.active_version_id = None

        db.commit()
        db.refresh(prompt)

        return prompt

    def get_active_prompt(
        self,
        db: Session,
        prompt_id: int
    ):

        prompt = (
            db.query(Prompt)
            .filter(Prompt.id == prompt_id)
            .first()
        )

        if not prompt:
            raise ValueError("Prompt not found")

        if prompt.active_version_id is None:
            raise ValueError("No active prompt version")

        version = (
            db.query(PromptVersion)
            .filter(
                PromptVersion.id == prompt.active_version_id,
                PromptVersion.prompt_id == prompt_id
            )
            .first()
        )

        if not version:
            raise ValueError("Active prompt version not found")

        return version


prompt_registry_service = PromptRegistryService()
