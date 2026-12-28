from app.domain.whatsapp import contact_message, wa_me_url


def test_wa_me_url_uses_digits_only_and_encodes_the_message() -> None:
    url = wa_me_url("+2348031234567", "Hi & bye?")
    assert url == "https://wa.me/2348031234567?text=Hi%20%26%20bye%3F"


def test_contact_message_mentions_the_item_and_both_sizes() -> None:
    message = contact_message("Jungle boots", "42", "44")
    assert "jungle boots size 44" in message
    assert "I wear 42" in message
