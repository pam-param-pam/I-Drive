from json import JSONDecodeError
from dataclasses import dataclass

from httpx import Response

class IDriveException(Exception):
    """A base class for all I Drive exceptions."""

class MalformedDatabaseState(IDriveException):
    """Raised when data is malformed in the database."""

class ResourceNotFoundError(IDriveException):
    """Raised when resource can't be found in the database"""

class ResourcePermissionError(IDriveException):
    """Raised when user has not enough privilege to access a resource"""

class TwoFactorConfigurationError(IDriveException):
    """Raised when the stored two-factor secret cannot be decrypted."""

class BadRequestError(IDriveException):
    """Raised when user's request has some bad/missing data in it"""

class TwoFactorRequiredError(IDriveException):
    """Raised when a protected action needs an authentication code."""

class InvalidCredentialsError(BadRequestError):
    """The supplied login credentials are incorrect."""

class InvalidTwoFactorCodeError(BadRequestError):
    """Raised when an authentication or recovery code is incorrect."""

class ConcurrentModificationError(IDriveException):
    """Resource state changed during a command; retry in a fresh transaction."""

class NoBotsError(IDriveException):
    """Raised when user's has no bots and tries to fetch files"""

class RootPermissionError(IDriveException):
    """Raised when user tries to manage 'root' folder"""

class HttpxError(IDriveException):
    """Raised when httpx fails"""

class CannotProcessDiscordRequestError(IDriveException):
    """Raised when we are unable to make requests to discord due to being overloaded"""

class NoAvailableDiscordCredentialError(CannotProcessDiscordRequestError):
    """Raised when no Discord credential can serve the request right now."""
    def __init__(self, message, retry_after=None):
        self.retry_after = retry_after
        super().__init__(message)

class RangeNotSatisfiable(IDriveException):
    """Raised when the supplied header range is not satisfiable"""

class UsernameTakenError(IDriveException):
    """Raised on register, when a user with this username already exists"""

class URLInvalidOrExpired(IDriveException):
    """Raised when signed url is not valid or expired"""

class RootFolderError(IDriveException):
    """Raised when user has no root folder or has multiple root"""

class FailedToParseRawImage(IDriveException):
    """Raised when metadata extraction fails for a raw image"""

class LockedFolderWrongIpError(IDriveException):
    """Raised when locked folder is trying to be accessed from wrong IP"""
    def __init__(self, ip):
        self.ip = ip

class DiscordBlockError(IDriveException):
    """Raised when discord blocks us for whatever reason"""
    def __init__(self, message, retry_after):
        self.message = message
        self.retry_after = retry_after
        super().__init__(self.message)

class DiscordTextError(IDriveException):
    def __init__(self, message, status):
        self.status = status
        self.message = message
        super().__init__(self.message)

    def __str__(self):
        return f'Discord error-> {self.status}: {self.message}'

class DiscordError(IDriveException):
    def __init__(self, response: Response):
        self.status = response.status_code
        self.response = response
        self.code = None
        headers = response.headers

        try:
            self._json_error = response.json()
            self.message = self._json_error.get('message') or self._json_error
            self.code = self._json_error.get('code')
        except JSONDecodeError:
            self.message = self.response.text[:200]
            pass

        self.retry_after = self._parse_float(headers.get("X-RateLimit-Reset-After")) or 5
        super().__init__(self.message)

    @staticmethod
    def _parse_float(v):
        try:
            return float(v) if v is not None else None
        except Exception:
            return None

    def __str__(self):
        return f'Discord error-> {self.status}: {self.message}\ncode={self.code}'

class DiscordErrorMaxRetries(IDriveException):
    def __init__(self, errors: list[Exception]):
        self.errors = errors
        super().__init__(self.__str__())

    def __str__(self):
        return "\n".join(
            f"Attempt {idx}: {type(error).__name__}: {error}"
            for idx, error in enumerate(self.errors, start=1)
        )

@dataclass(frozen=True)
class PasswordChallenge:
    id: str
    name: str


class PermissionPasswordError(IDriveException):
    def __init__(self, challenges: tuple[PasswordChallenge, ...], message: str = "Resource password is missing or incorrect"):
        self.challenges = challenges
        super().__init__(message)
