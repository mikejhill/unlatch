"""End-to-end tests: the window and single-instance channel with real Windows."""

from __future__ import annotations

import subprocess
import sys
import uuid
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget
from pytestqt.qtbot import QtBot

from tests.holder import Holder
from unlatch.core.instances import BurstPolicy
from unlatch.engine import Engine
from unlatch.gui.app import DeferredEngine, GuiApplication, WindowManager
from unlatch.gui.instance import InstanceChannel, InstanceServer
from unlatch.gui.window import MainWindow, Page, WindowServices


class AlwaysYes:
    """Prompts that confirm everything and record errors and details."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.details_shown: list[str] = []

    def confirm(self, parent: QWidget, title: str, text: str, action: str) -> bool:
        """Confirm."""
        del parent, title, text, action
        return True

    def error(self, parent: QWidget, title: str, text: str) -> None:
        """Record the error."""
        del parent, title
        self.errors.append(text)

    def details(
        self, parent: QWidget, title: str, rows: Sequence[tuple[str, str]]
    ) -> None:
        """Record the details title."""
        del parent, rows
        self.details_shown.append(title)


@pytest.fixture(scope="module")
def engine() -> Engine:
    """The real engine."""
    return Engine.create()


@pytest.fixture
def services(engine: Engine) -> WindowServices:
    """Real services with auto-confirming prompts and no relaunch."""
    real = GuiApplication.services(
        DeferredEngine(lambda: engine), elevated=engine.is_elevated()
    )
    return WindowServices(
        scan=real.scan,
        actions=real.actions,
        resolve=real.resolve,
        elevated=real.elevated,
        prompts=AlwaysYes(),
    )


class TestWindowEndToEnd:
    """A real scan and a real End process from the window."""

    def test_end_process_frees_file(
        self, qtbot: QtBot, services: WindowServices, tmp_path: Path
    ) -> None:
        """Selecting the holder and pressing Delete ends it and shows free."""
        file = tmp_path / "doc.txt"
        file.write_text("x", encoding="utf-8")
        window = MainWindow(services)
        qtbot.addWidget(window)
        window.show()

        with Holder(open_files=(file,)) as holder:
            with qtbot.waitSignal(window.report_shown, timeout=30_000):
                window.add_paths([str(file)])
            assert window.current_page() == Page.RESULTS
            item = window.tree.topLevelItem(0)
            assert item is not None
            assert item.text(1) == str(holder.pid)
            window.tree.setCurrentItem(item)
            with qtbot.waitSignal(window.report_shown, timeout=30_000):
                qtbot.keyClick(window, Qt.Key.Key_Delete)

            assert holder.process.wait(timeout=10) is not None
        assert window.current_page() == Page.FREE
        file.unlink()


@pytest.fixture
def channel_name() -> Iterator[InstanceChannel]:
    """A channel with a unique user name, so tests never meet a real instance."""
    channel = InstanceChannel(elevated=False, user=f"test-{uuid.uuid4().hex}")
    yield channel
    channel.release()


class TestSingleInstance:
    """Later launches reach the primary through a real local socket."""

    def test_second_launch_is_forwarded(
        self, qtbot: QtBot, channel_name: InstanceChannel
    ) -> None:
        """A second launch's paths arrive at the primary's server."""
        assert channel_name.try_become_primary() is True
        server = InstanceServer(channel_name.name)
        assert server.listen() is True
        received: list[list[str]] = []
        server.received.connect(received.append)
        user = channel_name.name[len("unlatch-") : -len("-standard")]
        script = (
            "import sys; from PySide6.QtCore import QCoreApplication; "
            "from unlatch.gui.instance import InstanceChannel; "
            "app = QCoreApplication([]); "
            f"channel = InstanceChannel(elevated=False, user={user!r}); "
            "ok = channel.forward([sys.argv[1]]); "
            "sys.stdout.write(str(ok))"
        )

        try:
            with qtbot.waitSignal(server.received, timeout=15_000):
                client = subprocess.Popen(
                    [sys.executable, "-c", script, r"C:\a.txt"],
                    stdout=subprocess.PIPE,
                    text=True,
                )
            qtbot.waitUntil(lambda: client.poll() is not None, timeout=15_000)
            output, _ = client.communicate(timeout=5)
        finally:
            server.close()

        assert output == "True"
        assert received == [[r"C:\a.txt"]]

    def test_no_primary_means_no_forward(self, channel_name: InstanceChannel) -> None:
        """Without a listening primary, forwarding reports failure quickly."""
        assert channel_name.forward([r"C:\a.txt"]) is False

    def test_elect_becomes_primary_when_alone(
        self, channel_name: InstanceChannel
    ) -> None:
        """The first launch wins the election instead of forwarding."""
        assert channel_name.elect([r"C:\a.txt"]) is False

    def test_lock_excludes_a_second_primary(
        self, channel_name: InstanceChannel
    ) -> None:
        """Only one launch can hold the primary lock."""
        rival = InstanceChannel(
            elevated=False, user=channel_name.name[len("unlatch-") : -len("-standard")]
        )

        assert channel_name.try_become_primary() is True
        assert rival.try_become_primary() is False

    def test_channels_differ_by_privilege(self) -> None:
        """Elevated and standard launches never join each other."""
        standard = InstanceChannel(elevated=False, user="me")
        admin = InstanceChannel(elevated=True, user="me")

        assert standard.name != admin.name

    def test_window_manager_groups_a_burst(
        self, qtbot: QtBot, services: WindowServices, tmp_path: Path
    ) -> None:
        """Launches inside the burst window share one window; later ones do not."""
        clock = [0.0]
        manager = WindowManager(
            lambda: services, BurstPolicy(window=1.0, clock=lambda: clock[0])
        )
        first = manager.open([])
        qtbot.addWidget(first)

        clock[0] = 0.5
        joined = manager.receive([str(tmp_path)])
        clock[0] = 10.0
        separate = manager.receive([str(tmp_path)])
        qtbot.addWidget(separate)

        assert joined is first
        assert separate is not first
        assert len(manager.windows) == 2
        assert first.targets == (str(tmp_path),)
