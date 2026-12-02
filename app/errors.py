"""Custom exception types shared across blueprints."""

from __future__ import annotations


class LinkoraError(Exception):
    """Base class for expected, user-facing application errors."""


class ValidationError(LinkoraError):
    """Raised when user input fails validation.

    Carries an optional ``field`` so templates can highlight the offending
    input.
    """

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field


class AliasTakenError(ValidationError):
    """Raised when a custom alias already exists."""

    def __init__(self, message: str = "Alias tersebut sudah digunakan.") -> None:
        super().__init__(message, field="alias")


class UnsafeURLError(ValidationError):
    """Raised when a URL is malformed or points somewhere unsafe."""

    def __init__(self, message: str = "URL tidak valid atau tidak diizinkan.") -> None:
        super().__init__(message, field="original_url")
