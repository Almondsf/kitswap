"""Token hashing and token lookup shared by the identity-related services."""

from sqlmodel import Session, select

from app.config import get_settings
from app.domain.credentials import keyed_hash
from app.domain.errors import UnknownToken
from app.models import User


def hash_secret(value: str) -> str:
    """HMAC a token or normalised recovery code with the app's SECRET_KEY."""
    key = get_settings().secret_key.get_secret_value().encode("utf-8")
    return keyed_hash(key, value)


def find_user_by_token(session: Session, token: str) -> User:
    user = session.exec(select(User).where(User.token_hash == hash_secret(token))).first()
    if user is None:
        raise UnknownToken()
    return user
