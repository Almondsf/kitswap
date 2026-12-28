"""Log redaction: tokens and phone numbers never reach log output.

Uvicorn's access log prints request paths, and /u/{token} paths carry the token.
The filter rewrites each record's final message, so it covers format args too.
"""

import logging
import re

TOKEN_PATH = re.compile(r"/u/[A-Za-z0-9_-]+")
# E.164 (+234...), international without +, and local 0-prefixed Nigerian numbers.
PHONE = re.compile(r"(?<!\d)(?:\+?\d{12,15}|0\d{10})(?!\d)")
LOGGERS_TO_GUARD = ("", "uvicorn", "uvicorn.access", "uvicorn.error", "fastapi")


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = PHONE.sub("<phone>", TOKEN_PATH.sub("/u/<redacted>", message))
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
