"""WhatsApp contact links. Pure: string building only."""

from urllib.parse import quote


def contact_message(item_name: str, my_actual_label: str, my_received_label: str) -> str:
    return (
        f"Hi! I found you on KitSwap. I was given {item_name.lower()} size "
        f"{my_received_label}, but I wear {my_actual_label}. It looks like we can swap. "
        "Still interested?"
    )


def wa_me_url(e164_phone: str, message: str) -> str:
    """https://wa.me/<digits>?text=<urlencoded message>; wa.me takes digits only."""
    digits = "".join(char for char in e164_phone if char.isdigit())
    return f"https://wa.me/{digits}?text={quote(message)}"
