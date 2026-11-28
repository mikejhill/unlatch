"""Tests for the mutation score gate script."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.mutation_report import (
    EXIT_BELOW_FLOOR,
    EXIT_INVALID,
    EXIT_PASS,
    MutationScore,
    Report,
)


class TestMutationScore:
    """Tests for MutationScore.parse."""

    def test_counts_and_score(self) -> None:
        """Killed and timed-out mutants count as detected; survivors do not."""
        text = "\n".join(
            [
                "    a.f__mutmut_1: killed",
                "    a.f__mutmut_2: killed",
                "    a.f__mutmut_3: timeout",
                "    a.f__mutmut_4: survived",
                "noise line",
            ]
        )

        score = MutationScore.parse(text)

        assert score.counts == {"killed": 2, "timeout": 1, "survived": 1}
        assert score.percent == 75.0
        assert score.survivors == ["a.f__mutmut_4 (survived)"]

    def test_empty_results_score_zero(self) -> None:
        """No mutants means nothing was scored."""
        score = MutationScore.parse("")

        assert (score.scored, score.percent) == (0, 0.0)


class TestReport:
    """Tests for Report.main exit codes and outputs."""

    @staticmethod
    def run(tmp_path: Path, text: str, *extra: str) -> tuple[int, str]:
        """Write results, run the report, and return the code and verdict."""
        source = tmp_path / "results.txt"
        source.write_text(text, encoding="utf-8")
        out = tmp_path / "score.json"
        code = Report.main([str(source), "--json", str(out), *extra])
        data = json.loads(out.read_text(encoding="utf-8"))
        return code, str(data["verdict"])

    def test_equal_to_floor_passes(self, tmp_path: Path) -> None:
        """A score exactly at the floor passes."""
        text = "a.f__mutmut_1: killed\na.f__mutmut_2: survived"

        code, verdict = self.run(tmp_path, text, "--floor", "50")

        assert (code, verdict) == (EXIT_PASS, "pass")

    def test_below_floor_fails(self, tmp_path: Path) -> None:
        """A score under the floor fails with its own exit code."""
        text = "a.f__mutmut_1: killed\na.f__mutmut_2: survived"

        code, verdict = self.run(tmp_path, text, "--floor", "50.1")

        assert (code, verdict) == (EXIT_BELOW_FLOOR, "below floor")

    @pytest.mark.parametrize(
        "text",
        ["", "a.f__mutmut_1: killed\na.f__mutmut_2: not checked"],
        ids=["no-mutants", "unchecked"],
    )
    def test_incomplete_run_is_not_scored(self, tmp_path: Path, text: str) -> None:
        """An empty or partial run is an execution failure, not a score."""
        code, verdict = self.run(tmp_path, text, "--floor", "0")

        assert (code, verdict) == (EXIT_INVALID, "incomplete")

    def test_missing_file_is_invalid(self, tmp_path: Path) -> None:
        """A missing results file is an execution failure."""
        assert Report.main([str(tmp_path / "absent.txt")]) == EXIT_INVALID

    def test_writes_markdown_summary(self, tmp_path: Path) -> None:
        """The summary lists the score, statuses, and survivors."""
        source = tmp_path / "r.txt"
        source.write_text("a.f__mutmut_1: survived\n", encoding="utf-8")
        summary = tmp_path / "summary.md"

        Report.main([str(source), "--floor", "0", "--summary", str(summary)])

        text = summary.read_text(encoding="utf-8")
        assert "Score: **0.0%**" in text
        assert "| survived | 1 |" in text
        assert "- `a.f__mutmut_1 (survived)`" in text
