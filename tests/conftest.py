import os
import socket

import pytest


@pytest.fixture(autouse=True)
def isolate_tests(monkeypatch):
    for name in list(os.environ):
        if name.upper().startswith(("GOOGLE_", "BLOGGER_", "MCP_")):
            monkeypatch.delenv(name)

    def offline(*args, **kwargs):
        pytest.fail("Unexpected network connection")

    monkeypatch.setattr(socket.socket, "connect", offline)
