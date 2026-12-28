"""Log redaction: reset tokens, phone numbers and email addresses never reach log output.

Uvicorn's access log prints request paths, and reset links carry `?token=`. The
filter rewrites each record's final message, so it covers format args too.
"""

import logging
import re

TOKEN_PARAM = re.compile(r"(token=)[^&\s\"']+")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# E.164 (+234...), international without +, and local 0-prefixed Nigerian numbers.
PHONE = re.compile(r"(?<!\d)(?:\+?\d{12,15}|0\d{10})(?!\d)")
LOGGERS_TO_GUARD = ("", "uvicorn", "uvicorn.access", "uvicorn.error", "fastapi")


def redact(message: str) -> str:
    message = TOKEN_PARAM.sub(r"\1<redacted>", message)
    message = EMAIL.sub("<email>", message)
    return PHONE.sub("<phone>", message)


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = redact(message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def install_redaction() -> None:
    """Attach the filter to the loggers and handlers that emit our output.

    A logger-level filter only sees records logged on that logger, while a
    handler-level filter also sees records propagated from child loggers, so
    both are covered. Call after uvicorn has configured logging (app startup).
    """
    redacting_filter = RedactingFilter()
    for name in LOGGERS_TO_GUARD:
        logger = logging.getLogger(name)
        logger.addFilter(redacting_filter)
        for handler in logger.handlers:
            handler.addFilter(redacting_filter)
