from typing import Optional

from hanky.report import LoadReport


class HankyError(Exception):
    """Base class for errors Hanky raises for expected, user-facing conditions."""


class ConfigError(HankyError):
    """Raised when hanky configuration cannot be loaded or is invalid."""


class CollectionInUseError(HankyError):
    """Raised when another process holds a handle to the anki collection."""


class CollectionNotFoundError(HankyError):
    """Raised when the configured anki collection path is missing or not a file."""


class SessionNotSupportedError(HankyError):
    """Raised when a session is requested from a pipeline whose loader doesn't
    open the anki collection itself."""


class ModelNotFoundError(HankyError):
    """Raised when the requested anki model does not exist in the collection."""


class InvalidCardError(HankyError):
    """Raised when a card's content is almost certainly a mistake, such as a
    blank first field."""


class LoadInterruptedError(HankyError):
    """Raised when hanky loses its connection to Anki partway through a load,
    so the rest of the cards were not tried.

    Attributes:
        report: what happened to the cards up to that point
    """

    def __init__(self, message: str, report: LoadReport):
        super().__init__(message)
        self.report = report


class AnkiConnectError(HankyError):
    """Raised when AnkiConnect doesn't do what was asked of it.

    Attributes:
        error_type: the type AnkiConnect gave the error, if it gave one
    """

    def __init__(self, message: str, error_type: Optional[str] = None):
        super().__init__(message)
        self.error_type = error_type


class AnkiConnectUnreachableError(AnkiConnectError):
    """Raised when there is no reply from AnkiConnect, such as when Anki isn't
    running or the add-on isn't installed."""


class AnkiConnectOutdatedError(AnkiConnectError):
    """Raised when the AnkiConnect add-on is too old for hanky to use."""


class AnkiConnectAuthenticationError(AnkiConnectError):
    """Raised when AnkiConnect rejects the API key, or needs one."""


class UnsupportedFileTypeError(HankyError):
    """Raised when no extractor is registered for a file's extension."""
