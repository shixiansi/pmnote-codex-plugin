"""Error types for PMNote."""

from __future__ import annotations


class PmnoteError(Exception):
    """Base error for PMNote operations."""


class NotInitializedError(PmnoteError):
    """Raised when the PMNote sidecar has not been initialized."""


class RevisionConflictError(PmnoteError):
    """Raised when a write uses an outdated revision token."""


class ValidationError(PmnoteError):
    """Raised when payloads or files violate the PMNote protocol."""
