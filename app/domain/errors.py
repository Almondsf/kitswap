"""Domain exceptions. Services raise these; the HTTP layer maps them to responses.

`message` is shown to the user, so it is plain language and never echoes input
(which could be a phone number or a recovery code). `field` names the form field
it belongs to, or None for errors about the whole request.
"""


class DomainError(Exception):
    field: str | None = None
    message: str = "Something went wrong. Please try again."

    def __init__(self, message: str | None = None) -> None:
        if message is not None:
            self.message = message
        super().__init__(self.message)


class InvalidPhone(DomainError):
    field = "phone"
    message = "Enter a valid phone number, e.g. 0803 123 4567."


class PhoneAlreadyRegistered(DomainError):
    field = "phone"
    message = (
        "This number is already signed up for this cohort. "
        "Open your KitSwap link, or use 'Lost your link?'."
    )


class UnknownCamp(DomainError):
    field = "camp_id"
    message = "Pick your camp."


class UnknownCohort(DomainError):
    field = "cohort_id"
    message = "Pick your batch/stream."


class CohortClosed(DomainError):
    field = "cohort_id"
    message = "Sign-ups for this batch have closed."


class InvalidSize(DomainError):
    field = "sizes"
    message = "One of the sizes isn't valid. Pick sizes from the lists."


class NoItemsGiven(DomainError):
    field = "sizes"
    message = "Pick your size for at least one item."


class InvalidRecoveryCode(DomainError):
    field = "code"
    message = "That doesn't look like a recovery code. It looks like KS-XXXX-XXXX."


class RecoveryFailed(DomainError):
    # Deliberately identical whether the phone is unknown or the code is wrong.
    message = "That phone number and recovery code don't match."


class RecoveryLocked(DomainError):
    message = "Too many wrong attempts. Try again in an hour."


class UnknownToken(DomainError):
    message = "This link isn't valid. It may have been replaced by a recovery."
