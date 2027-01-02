"""Domain exceptions. Services raise these; the HTTP layer maps them to responses.

`message` is shown to the user, so it is plain language and never echoes input
(which could be a phone number, email or password). `field` names the form field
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
    message = "This number is already signed up for this batch. Log in instead."


class InvalidEmail(DomainError):
    field = "email"
    message = "Enter a valid email address, e.g. name@gmail.com."


class EmailAlreadyRegistered(DomainError):
    field = "email"
    message = "This email already has an account. Log in instead."


class WeakPassword(DomainError):
    field = "password"
    message = "Use a password of at least 8 characters."


class UnknownCamp(DomainError):
    field = "camp_id"
    message = "Pick your camp."


class UnknownCohort(DomainError):
    field = "cohort_id"
    message = "Pick your batch and stream."


class CohortClosed(DomainError):
    field = "cohort_id"
    message = "Sign-ups for this batch have closed."


class InvalidSize(DomainError):
    field = "sizes"
    message = "One of the sizes isn't valid. Pick sizes from the lists."


class NoItemsGiven(DomainError):
    field = "sizes"
    message = "Pick your size for at least one item."


class LoginFailed(DomainError):
    # Deliberately identical whether the email is unknown or the password is wrong.
    message = "That email and password don't match."


class LoginLocked(DomainError):
    message = "Too many wrong attempts. Try again in 15 minutes, or reset your password."


class InvalidResetLink(DomainError):
    message = "This reset link has expired or was already used. Request a new one."


class NotLoggedIn(DomainError):
    message = "Please log in."


class ItemNotFound(DomainError):
    message = "That item isn't on your list."


class ItemAlreadyAdded(DomainError):
    field = "item"
    message = "That item is already on your list."


class ItemAlreadySwapped(DomainError):
    message = "You've already swapped this item. Reopen it first if the swap fell through."


class NoLongerAMatch(DomainError):
    message = "This match isn't available any more. They may have swapped with someone else."


class CampEnded(DomainError):
    message = "Camp has ended for your batch, so matching is closed."


class NotSwapped(DomainError):
    message = "That item isn't marked as swapped."


class ContactLimitReached(DomainError):
    message = (
        "You've opened chats with 10 different people today. That's the daily limit, "
        "to protect everyone's numbers. Try again tomorrow."
    )


class AlreadyReported(DomainError):
    message = "You've already reported this person. Thanks, we'll take it from here."


class PaymentRequired(DomainError):
    message = "Pay once to get matched and chat with people who can swap with you."


class AlreadyPaid(DomainError):
    message = "You've already paid. You're all set to get matched."


class PaymentUnavailable(DomainError):
    message = "We couldn't start the payment just now. Please try again in a minute."


class PaymentNotConfirmed(DomainError):
    message = (
        "We couldn't confirm that payment. If you were charged, it will show up "
        "shortly; refresh this page in a minute."
    )


class AdminInputError(DomainError):
    """Bad input on an admin form; the message says what to fix."""
