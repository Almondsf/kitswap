"""Phone number normalisation to E.164. Pure: no I/O."""

import phonenumbers

from app.domain.errors import InvalidPhone

DEFAULT_REGION = "NG"


def normalize_phone(raw: str) -> str:
    """Return the number in E.164 (e.g. +2348031234567) or raise InvalidPhone.

    Numbers without a country code are read as Nigerian.
    """
    if not raw.strip():
        raise InvalidPhone()
    try:
        parsed = phonenumbers.parse(raw, DEFAULT_REGION)
    except phonenumbers.NumberParseException as error:
        raise InvalidPhone() from error
    if not phonenumbers.is_valid_number(parsed):
        raise InvalidPhone()
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
