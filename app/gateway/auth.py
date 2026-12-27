import hashlib
import hmac

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.api_key import APIKey


def verify_api_key(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    """Authenticate Bearer keys against hashes stored in PostgreSQL."""
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing API key")

    scheme, separator, raw_key = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not raw_key.strip():
        raise HTTPException(
            status_code=401,
            detail="Invalid authorization format",
        )

    key_hash = hashlib.sha256(raw_key.strip().encode("utf-8")).hexdigest()
    record = (
        db.query(APIKey)
        .filter(APIKey.key_hash == key_hash)
        .first()
    )

    if record is None or not record.is_active:
        # Constant-time comparison also avoids accidentally introducing
        # a different comparison path if hash verification changes later.
        hmac.compare_digest(key_hash, "0" * 64)
        raise HTTPException(status_code=401, detail="Invalid API key")

    return {
        "team_id": record.team_id,
        "api_key_id": record.api_key_id,
    }
