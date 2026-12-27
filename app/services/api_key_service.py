import hashlib
import secrets
import uuid

from sqlalchemy.orm import Session

from app.models.api_key import APIKey


def hash_api_key(api_key: str) -> str:
    """Return a one-way SHA-256 hash. The raw key is never stored."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def create_api_key(
    db: Session,
    team_id: str,
    name: str = "Default API key"
) -> tuple[str, APIKey]:
    """Create a random API key; return the raw key once and its DB record."""
    raw_key = "tomato_" + secrets.token_urlsafe(32)
    record = APIKey(
        api_key_id=f"key_{uuid.uuid4().hex}",
        team_id=team_id,
        key_hash=hash_api_key(raw_key),
        name=name,
        is_active=True,
    )
    db.add(record)
    db.flush()
    return raw_key, record
