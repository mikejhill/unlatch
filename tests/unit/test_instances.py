"""Tests for launch grouping and the single-instance message format."""

from __future__ import annotations

import pytest

from unlatch.core.instances import BurstPolicy, LaunchRequest


class FakeClock:
    """A clock the test advances by hand."""

    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        """Return the current time."""
        return self.now


class TestBurstPolicy:
    """Tests for BurstPolicy."""

    def test_launch_within_window_joins(self) -> None:
        """A launch inside the window joins the current burst."""
        clock = FakeClock()
        policy = BurstPolicy(window=1.5, clock=clock)
        clock.now += 1.5

        assert policy.should_join() is True

    def test_launch_after_window_starts_new_burst(self) -> None:
        """A launch just after the window does not join."""
        clock = FakeClock()
        policy = BurstPolicy(window=1.5, clock=clock)
        clock.now += 1.51

        assert policy.should_join() is False

    def test_each_launch_extends_the_window(self) -> None:
        """A steady trickle of launches keeps joining one burst."""
        clock = FakeClock()
        policy = BurstPolicy(window=1.0, clock=clock)

        joins = []
        for _ in range(5):
            clock.now += 0.9
            joins.append(policy.should_join())

        assert joins == [True] * 5

    def test_late_launch_starts_a_burst_that_followers_join(self) -> None:
        """After a quiet period, the next launch opens anew and its siblings join."""
        clock = FakeClock()
        policy = BurstPolicy(window=1.0, clock=clock)
        clock.now += 60

        first = policy.should_join()
        clock.now += 0.2
        second = policy.should_join()

        assert (first, second) == (False, True)

    @pytest.mark.parametrize("window", [0, -1])
    def test_rejects_non_positive_window(self, window: float) -> None:
        """The window must be positive."""
        with pytest.raises(ValueError, match="must be positive"):
            BurstPolicy(window=window)


class TestLaunchRequest:
    """Tests for LaunchRequest."""

    def test_round_trip(self) -> None:
        """Encoded paths decode to the same request, including non-ASCII names."""
        request = LaunchRequest.of([r"C:\a b\c.txt", r"D:\Résumé.docx"])

        encoded = request.encode()

        assert encoded.endswith(b"\n")
        assert LaunchRequest.decode(encoded) == request

    def test_empty_paths(self) -> None:
        """A launch without paths is valid."""
        assert LaunchRequest.decode(LaunchRequest.of([]).encode()) == LaunchRequest(())

    @pytest.mark.parametrize(
        "data",
        [
            pytest.param(b"\xff\xfe", id="not-utf8"),
            pytest.param(b"{not json", id="not-json"),
            pytest.param(b"[1, 2]", id="not-object"),
            pytest.param(b'{"paths": "C:\\\\a"}', id="paths-not-list"),
            pytest.param(b'{"paths": ["C:\\\\a", 3]}', id="non-string-path"),
            pytest.param(b"{}", id="missing-paths"),
        ],
    )
    def test_decode_rejects_malformed(self, data: bytes) -> None:
        """Malformed messages decode to None instead of raising."""
        assert LaunchRequest.decode(data) is None
