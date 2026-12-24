"""Error categories. They decide what the user is told to do."""
import re


class ClientError(Exception):
    """Base error whose text is never empty."""


class Transient(ClientError):
    """Apple 5xx, timeouts, no network. Try again later."""


class AuthError(ClientError):
    """Apple no longer accepts the saved session."""


class NotTester(ClientError):
    """The app is missing from this account's TestFlight list."""


class JobError(ClientError):
    """Download, decryption or dump of one build failed."""


class CredentialError(JobError):
    """credential.bin is missing or does not open this IPA. Retrying soon is useless."""


def describe(ex: BaseException) -> str:
    text = " ".join(str(ex).split())
    return text[:600] if text else type(ex).__name__


def classify(stderr: str) -> ClientError:
    """Turn apple-auth-testflight stderr into an error category."""
    text = " ".join(stderr.split())[-500:] or "TestFlight client failed without a message"
    match = re.search(r"HTTP (\d{3})", text)
    status = int(match.group(1)) if match else None
    if status in (401, 403):
        return AuthError(text)
    if "session creation rejected" in text and status and 400 <= status < 500 and status != 429:
        return AuthError(text)
    if "missing credentials" in text or "cookies are missing" in text:
        return AuthError(text)
    return Transient(text)
