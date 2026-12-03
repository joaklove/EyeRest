"""Single-instance guard backed by a local named pipe.

Qt's QLocalServer maps to a named pipe on Windows. A second launch connects to
the primary instance, asks it to raise its window, and exits without touching
the camera -- two processes opening the same device is the classic cause of
"camera read failed" in the floating preview.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtNetwork import QLocalServer, QLocalSocket

SERVER_NAME = "EyeRest-SingleInstance-v1"


class SingleInstanceGuard:
    """Ensure only one EyeRest process owns the camera at a time."""

    def __init__(self, name: str = SERVER_NAME) -> None:
        self._name = str(name)
        self._server: QLocalServer | None = None
        self._on_activate: Callable[[], None] | None = None
        self._probe: QLocalSocket | None = None

    def set_activate_callback(self, callback: Callable[[], None] | None) -> None:
        self._on_activate = callback

    def acquire(self) -> bool:
        """Return True if this process is primary; False if another owns it."""
        probe = QLocalSocket()
        probe.connectToServer(self._name)
        if probe.waitForConnected(300):
            probe.write(b"activate")
            probe.waitForBytesWritten(300)
            # Keep the socket alive until the peer's readyRead fires.
            self._probe = probe
            return False

        # Stale pipe left by a crashed process can block listen() forever.
        QLocalServer.removeServer(self._name)
        server = QLocalServer()
        if not server.listen(self._name):
            # Degrade rather than block the user when the pipe is unavailable.
            return True
        server.newConnection.connect(self._on_new_connection)
        self._server = server
        return True

    def _on_new_connection(self) -> None:
        server = self._server
        if server is None:
            return
        while server.hasPendingConnections():
            socket = server.nextPendingConnection()
            if socket is None:
                continue
            socket.readyRead.connect(lambda s=socket: self._read_request(s))

    def _read_request(self, socket: QLocalSocket) -> None:
        try:
            payload = bytes(socket.readAll())
        finally:
            socket.disconnectFromServer()
        if b"activate" in payload and self._on_activate is not None:
            self._on_activate()

    def release(self) -> None:
        server, self._server = self._server, None
        self._probe = None
        if server is not None:
            server.close()
            QLocalServer.removeServer(self._name)
