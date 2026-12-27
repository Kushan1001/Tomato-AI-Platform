
from app.core.blocked_topics import BLOCKED_TOPICS


class GuardrailService:

    def check_blocked_topics(
        self,
        messages: list[dict],
        team_id: str
    ) -> dict:

        team_topics = BLOCKED_TOPICS.get(team_id, {})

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
