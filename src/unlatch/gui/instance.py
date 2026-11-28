"""Single-instance channel: later launches hand their paths to the first one."""

from __future__ import annotations

import getpass
import logging
import re
import sys
import time
from collections.abc import Sequence

from PySide6.QtCore import QDir, QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from unlatch.core.instances import ACCEPTED, LaunchRequest

logger = logging.getLogger(__name__)

_CONNECT_MS = 300
_REPLY_MS = 2_000
_ELECTION_ATTEMPTS = 30
_ELECTION_PAUSE = 0.1


class InstanceChannel:
    """Names the channel shared by launches of one user at one privilege level."""

    def __init__(self, *, elevated: bool, user: str | None = None) -> None:
        raw_user = user if user is not None else getpass.getuser()
        safe_user = re.sub(r"[^A-Za-z0-9_.-]", "_", raw_user) or "user"
        level = "admin" if elevated else "standard"
        self.name = f"unlatch-{safe_user}-{level}"
        self._lock = QLockFile(QDir.temp().filePath(f"{self.name}.lock"))

    def forward(self, paths: Sequence[str]) -> bool:
        """Send ``paths`` to a running primary; True if it accepted them."""
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if not socket.waitForConnected(_CONNECT_MS):
            return False
        self._allow_foreground()
        socket.write(LaunchRequest.of(paths).encode())
        socket.waitForBytesWritten(_REPLY_MS)
        accepted = socket.waitForReadyRead(_REPLY_MS) and (
            bytes(socket.readLine().data()) == ACCEPTED
        )
        socket.disconnectFromServer()
        return accepted

    def try_become_primary(self) -> bool:
        """Take the primary lock; False if another live process holds it."""
        return self._lock.tryLock(0)

    def elect(self, paths: Sequence[str]) -> bool:
        """Forward to a primary, or become it. Returns True if forwarded.

        Simultaneous launches race for the lock; losers retry forwarding
        until the winner is listening.
        """
        for _ in range(_ELECTION_ATTEMPTS):
            if self.forward(paths):
                return True
            if self.try_become_primary():
                return False
            time.sleep(_ELECTION_PAUSE)
        logger.warning("No primary instance answered; opening a separate window")
        return False

    def release(self) -> None:
        """Give up the primary lock."""
        self._lock.unlock()

    @staticmethod
    def _allow_foreground() -> None:
        """Let the primary bring its window to the front."""
        if sys.platform == "win32":
            from unlatch.native.win32 import ASFW_ANY, Win32  # noqa: PLC0415

            Win32.AllowSetForegroundWindow(ASFW_ANY)


class InstanceServer(QObject):
    """Receives paths from later launches."""

    received = Signal(list)  # list[str]

    def __init__(self, name: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._name = name
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._accept)

    def listen(self) -> bool:
        """Start listening; False if the name is unavailable."""
        QLocalServer.removeServer(self._name)
        if self._server.listen(self._name):
            return True
        logger.warning(
            "Cannot listen on %s: %s", self._name, self._server.errorString()
        )
        return False

    def close(self) -> None:
        """Stop listening."""
        self._server.close()

    def _accept(self) -> None:
        """Read each pending connection's request."""
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(socket.deleteLater)

    def _read(self, socket: QLocalSocket) -> None:
        """Answer one request and announce its paths."""
        if not socket.canReadLine():
            return
        request = LaunchRequest.decode(bytes(socket.readLine().data()))
        if request is None:
            socket.disconnectFromServer()
            return
        socket.write(ACCEPTED)
        socket.flush()
        self.received.emit(list(request.paths))
