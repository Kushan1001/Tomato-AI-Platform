from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.prompt import Prompt
from app.models.prompt_version import PromptVersion
from app.models.team import Team
from app.services.prompt_registry_service import prompt_registry_service
from app.services.refund_order_service import REFUND_SYSTEM_PROMPT


def get_agent_prompt(db: Session, team_id: str) -> dict:
    """The refund agent's instructions, read on every message.

    Promoting another version therefore takes effect on the next message,
    without a restart. The built-in text is used when no prompt is connected
    or the connected prompt has no active version.
    """
    team = db.query(Team).filter(Team.team_id == team_id).one()
    prompt = (
        db.query(Prompt)
        .filter(Prompt.id == team.agent_prompt_id, Prompt.team_id == team_id)
        .first()
        if team.agent_prompt_id else None
    )
    result = {
        "prompt_id": prompt.id if prompt else None,
        "prompt_name": prompt.name if prompt else None,
        "version": None,
        "text": REFUND_SYSTEM_PROMPT,
    }
    if prompt is None or prompt.active_version_id is None:
        return result

    version = db.get(PromptVersion, prompt.active_version_id)
    values = {"team_name": team.team_name}
    unknown = sorted(set(version.variables or []) - set(values))
    if unknown:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "agent_prompt_variables",
                "message": (
                    f"Version {version.version} of \"{prompt.name}\" can't be used by the refund agent. "
                    f"It has variables the agent can't fill in: {', '.join(unknown)}. "
                    "Only {team_name} is available."
                ),
            },
        )
    result["version"] = version.version
    result["text"] = prompt_registry_service.render_prompt(
        version, {name: values[name] for name in version.variables or []}
    )
    return result
