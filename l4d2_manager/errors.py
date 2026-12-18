"""Domain error types."""
from __future__ import annotations


class ManagerError(Exception):
    """Base error with a user-readable Chinese message."""


class ConflictError(ManagerError):
    """Raised when a deployment conflicts with an already enabled mod."""
