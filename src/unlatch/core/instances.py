"""Group the separate launches Explorer makes for a multi-item selection.

Explorer starts one ``unlatch-gui`` process per selected item. The first
process becomes the primary instance and listens for the others. A later
launch joins the newest window only while the selection burst is still
arriving; after a quiet period, a launch opens a new window in the primary.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

ACCEPTED = b"accepted\n"


class BurstPolicy:
    """Decide whether a launch belongs to the burst of the previous launches."""

    def __init__(
        self, window: float = 1.5, clock: Callable[[], float] = time.monotonic
    ) -> None:
        if window <= 0:
            raise ValueError("The burst window must be positive")
        self._window = window
        self._clock = clock
        self._last = clock()

    def should_join(self) -> bool:
        """True if a launch arriving now joins the current burst.

        Every launch, joining or not, restarts the window, so a late launch
        starts a new burst that the launches right after it join.
        """
        now = self._clock()
        joins = now - self._last <= self._window
        self._last = now
        return joins


@dataclass(frozen=True, slots=True)
class LaunchRequest:
    """Paths one launch wants to inspect."""

    paths: tuple[str, ...]

    def encode(self) -> bytes:
        """Serialize as one JSON line."""
        return json.dumps({"paths": list(self.paths)}).encode("utf-8") + b"\n"

    @classmethod
    def decode(cls, data: bytes) -> LaunchRequest | None:
        """Parse one JSON line, or return None if it is malformed."""
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(payload, dict):
            return None
        paths = payload.get("paths")
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            return None
        return cls(tuple(paths))

    @classmethod
    def of(cls, paths: Sequence[str]) -> LaunchRequest:
        """Build a request from any sequence of paths."""
        return cls(tuple(paths))
