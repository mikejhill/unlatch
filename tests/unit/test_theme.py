"""Tests that both palettes keep text readable."""

from __future__ import annotations

import math

import pytest

from unlatch.gui.theme import DARK, LIGHT, Palette

AA_NORMAL_TEXT = 4.5


class Contrast:
    """WCAG 2 contrast ratio."""

    @staticmethod
    def luminance(color: str) -> float:
        """Relative luminance of a #RRGGBB color."""
        channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [
            c / 12.92 if c <= 0.03928 else math.pow((c + 0.055) / 1.055, 2.4)
            for c in channels
        ]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    @classmethod
    def ratio(cls, first: str, second: str) -> float:
        """Contrast ratio between two colors."""
        high, low = sorted((cls.luminance(first), cls.luminance(second)), reverse=True)
        return (high + 0.05) / (low + 0.05)


PAIRS = [
    ("text", "surface"),
    ("text", "window"),
    ("muted", "surface"),
    ("muted", "window"),
    ("muted", "raised"),
    ("accent", "raised"),
    ("accent", "surface"),
    ("accent_text", "accent"),
    ("danger_text", "danger"),
    ("warning", "surface"),
    ("success", "window"),
]


class TestPalettes:
    """Every foreground/background pair the style sheet uses meets WCAG AA."""

    @pytest.mark.parametrize("palette", [LIGHT, DARK], ids=["light", "dark"])
    @pytest.mark.parametrize(("foreground", "background"), PAIRS)
    def test_pair_meets_aa(
        self, palette: Palette, foreground: str, background: str
    ) -> None:
        """Text colors reach 4.5:1 against the surfaces they are drawn on."""
        ratio = Contrast.ratio(
            getattr(palette, foreground), getattr(palette, background)
        )

        assert ratio >= AA_NORMAL_TEXT, f"{foreground} on {background}: {ratio:.2f}"
