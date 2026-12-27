import re

from app.core.blocked_topics import BLOCKED_TOPICS, MASTER_BLOCKED_TOPICS



def mentions(text: str, topic: str) -> bool:
    """Match a topic and its close forms: "gambling" also finds "gamble"."""

    def words(value):
        return re.findall(r"[^\W_]+", value.lower())

    def stem(word):
        for ending in ("ing", "ics", "ies", "ed", "es", "s", "e", "y"):
            if word.endswith(ending) and len(word) - len(ending) >= 4:
                return word[:-len(ending)]
        return word

    wanted = [stem(word) for word in words(topic)]
    found = words(text)

    return bool(wanted) and any(
        all(word.startswith(stem_) for word, stem_ in zip(found[i:], wanted))
        for i in range(len(found) - len(wanted) + 1)
    )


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

        if not team_topics and not blocked_categories:
            return {
                "allowed": True,
                "blocked_topic": None,
                "category": None
            }

        # Free-text topics, such as "politics", next to the built-in categories.
        custom_topics = [
            topic for topic in blocked_categories or []
            if topic not in MASTER_BLOCKED_TOPICS
        ]

        # Collect user messages only
        user_text = " ".join(
            message.get("content", "")
            for message in messages
            if message.get("role") == "user"
            and isinstance(message.get("content"), str)
        ).lower()

        for topic in custom_topics:

            if mentions(user_text, topic):

                return {
                    "allowed": False,
                    "blocked_topic": topic,
                    "category": topic
                }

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
