
from app.core.blocked_topics import BLOCKED_TOPICS, MASTER_BLOCKED_TOPICS


class GuardrailService:

    def check_blocked_topics(
        self,
        messages: list[dict],
        team_id: str,
        blocked_categories: list[str] | None = None
    ) -> dict:

        # Teams without their own entry get the full list.
        # Map a team to {} in BLOCKED_TOPICS to exempt it.
        team_topics = BLOCKED_TOPICS.get(team_id, MASTER_BLOCKED_TOPICS)

        # Categories chosen in the admin UI; None means all of them.
        if blocked_categories is not None:
            team_topics = {
                category: topics
                for category, topics in team_topics.items()
                if category in blocked_categories
            }

        if not team_topics:
            return {
                "allowed": True,
                "blocked_topic": None,
                "category": None
            }

        # Collect user messages only
        user_text = " ".join(
            message.get("content", "")
            for message in messages
            if message.get("role") == "user"
            and isinstance(message.get("content"), str)
        ).lower()

        # Check topics category by category
        for category, topics in team_topics.items():

            for topic in topics:

                if topic.lower() in user_text:

                    return {
                        "allowed": False,
                        "blocked_topic": topic,
                        "category": category
                    }

        return {
            "allowed": True,
            "blocked_topic": None,
            "category": None
        }


guardrail_service = GuardrailService()
