"""End-to-end tests: the ``unlatch`` command in a real process."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.holder import Holder


def unlatch(*args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    """Run the CLI as a separate process."""
    return subprocess.run(
        [sys.executable, "-m", "unlatch", *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.fixture
def held_file(tmp_path: Path) -> Path:
    """A file the test can hold and later delete."""
    path = tmp_path / "locked.txt"
    path.write_text("content", encoding="utf-8")
    return path


class TestCliEndToEnd:
    """The CLI against real processes."""

    def test_scan_json_lists_holder(self, held_file: Path) -> None:
        """Scan --json reports the holding process and its handle."""
        with Holder(open_files=(held_file,)) as holder:
            result = unlatch("scan", "--json", str(held_file))

        data = json.loads(result.stdout)
        assert result.returncode == 0, result.stderr
        assert [p["pid"] for p in data["processes"]] == [holder.pid]
        assert data["processes"][0]["holds"][0]["kind"] == "handle"

    def test_check_exit_codes(self, held_file: Path) -> None:
        """Check exits 3 while held and 0 once free."""
        with Holder(open_files=(held_file,)):
            held = unlatch("check", str(held_file))
        free = unlatch("check", str(held_file))

        assert (held.returncode, free.returncode) == (3, 0)
        assert free.stdout.startswith("Nothing is holding")

    def test_kill_frees_the_file(self, held_file: Path) -> None:
        """Kill --yes ends the holder so the file can be deleted."""
        with Holder(open_files=(held_file,)) as holder:
            result = unlatch("kill", "--yes", str(held_file))

            assert result.returncode == 0, result.stdout + result.stderr
            assert holder.process.wait(timeout=10) is not None
            held_file.unlink()

        assert "Nothing is holding" in result.stdout.splitlines()[-1]

    def test_kill_declined_keeps_process(self, held_file: Path) -> None:
        """Answering no leaves the holder running."""
        with Holder(open_files=(held_file,)) as holder:
            result = unlatch("kill", str(held_file), stdin="n\n")

            assert result.returncode == 1
            assert holder.process.poll() is None
            assert "Nothing was changed." in result.stdout

    def test_release_frees_file_and_keeps_process(self, held_file: Path) -> None:
        """Release --yes closes the handle; the program keeps running."""
        with Holder(open_files=(held_file,)) as holder:
            result = unlatch("release", "--yes", str(held_file))

            assert result.returncode == 0, result.stdout + result.stderr
            held_file.unlink()
            assert holder.process.poll() is None

    def test_folder_held_by_working_directory(self, tmp_path: Path) -> None:
        """A program whose current folder is inside the target holds it."""
        with Holder(cwd=tmp_path) as holder:
            result = unlatch("scan", "--json", str(tmp_path))

        pids = [p["pid"] for p in json.loads(result.stdout)["processes"]]
        assert holder.pid in pids

    def test_missing_path_is_an_error(self, tmp_path: Path) -> None:
        """A missing path exits 1 with the reason on stderr."""
        result = unlatch("scan", str(tmp_path / "absent.txt"))

        assert result.returncode == 1
        assert "No such file or folder" in result.stderr
        assert result.stdout == ""

    def test_usage_error_exit_code(self) -> None:
        """A missing argument is a usage error with exit code 2."""
        assert unlatch("scan").returncode == 2

    def test_version(self) -> None:
        """--version prints the installed version."""
        result = unlatch("--version")

        assert result.returncode == 0
        assert result.stdout.startswith("unlatch ")


class TestWindowedInterpreter:
    """Regression: the Explorer menu runs Unlatch under pythonw.exe (no console)."""

    def test_pythonw_runs_commands(self, held_file: Path, tmp_path: Path) -> None:
        """pythonw.exe has no stdout or stderr, and commands still succeed."""
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        env = {**os.environ, "LOCALAPPDATA": str(tmp_path)}

        result = subprocess.run(
            [str(pythonw), "-m", "unlatch", "check", str(held_file)],
            capture_output=True,
            timeout=60,
            check=False,
            env=env,
        )

        assert result.returncode == 0, tmp_path / "Unlatch" / "unlatch.log"
