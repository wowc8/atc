"""Port preflight must match Uvicorn reuse without admitting live listeners."""

import socket

import pytest

from atc.api.app import _check_server_port


def test_preflight_allows_orderly_shutdown_time_wait():
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen()
        with socket.create_connection(("127.0.0.1", port)) as client:
            peer, _ = listener.accept()
            with peer:
                peer.shutdown(socket.SHUT_WR)
                assert client.recv(1) == b""
    _check_server_port("127.0.0.1", port)


def test_preflight_refuses_live_listener():
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        with pytest.raises(OSError):
            _check_server_port("127.0.0.1", listener.getsockname()[1])
