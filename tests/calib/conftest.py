# tests/calib/conftest.py
import socket
import pytest
@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any socket connection or name lookup from a calibration test fails loudly: these tests never touch the network."""
    def refuse(self, *args, **kwargs):
        raise RuntimeError("a calibration test tried to open a network connection")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    def no_lookup(*args, **kwargs):
        raise RuntimeError("a calibration test tried to look up a host name")
    monkeypatch.setattr(socket, "getaddrinfo", no_lookup)
