"""Exception hierarchy for Unlatch."""

from __future__ import annotations


class AppError(Exception):
    """Base class for every error Unlatch reports to the user."""


class PlatformError(AppError):
    """A Windows API call failed or the platform is unsupported."""


class TargetError(AppError):
    """A requested target path is invalid."""


class ActionError(AppError):
    """An action on a holding process or handle could not be completed."""


class StaleTargetError(ActionError):
    """The process or handle changed since the scan, so the action was refused."""
