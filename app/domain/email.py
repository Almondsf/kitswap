"""Email address normalisation. Pure: syntax only, no DNS lookups."""

from email_validator import EmailNotValidError, validate_email

from app.domain.errors import InvalidEmail

MAX_EMAIL_LENGTH = 254


def normalize_email(raw: str) -> str:
    """Lower-cased, validated address, or raise InvalidEmail.

    The whole address is lower-cased so 'Ada@Gmail.com' and 'ada@gmail.com' are one
    account. Strictly the local part is case-sensitive, but no real provider treats
    it so, and case-insensitive matching avoids duplicate accounts.
    """
    candidate = raw.strip()
    if not candidate or len(candidate) > MAX_EMAIL_LENGTH:
        raise InvalidEmail()
    try:
        result = validate_email(candidate, check_deliverability=False)
    except EmailNotValidError as error:
        raise InvalidEmail() from error
    return result.normalized.lower()
