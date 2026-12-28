import pytest

from app.domain.errors import InvalidPhone
from app.domain.phone import normalize_phone


@pytest.mark.parametrize(
    "raw",
    ["08031234567", "0803 123 4567", "+2348031234567", "2348031234567", "0803-123-4567"],
)
def test_nigerian_formats_normalise_to_e164(raw: str) -> None:
    assert normalize_phone(raw) == "+2348031234567"


def test_foreign_number_with_country_code_is_kept() -> None:
    assert normalize_phone("+44 7911 123456") == "+447911123456"


@pytest.mark.parametrize("raw", ["", "   ", "12345", "not a phone", "0803123456789012"])
def test_invalid_numbers_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidPhone):
        normalize_phone(raw)


def test_invalid_phone_error_names_the_field() -> None:
    with pytest.raises(InvalidPhone) as caught:
        normalize_phone("nope")
    assert caught.value.field == "phone"
    # The message is shown to the user, so it must not echo what they typed.
    assert "nope" not in caught.value.message
