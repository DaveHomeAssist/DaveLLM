"""DLQ-81: a test stays on the test machine.

`hold_to_this_machine` makes a look up of another machine's name, and a connection or a datagram to
another address, fail as it would with no network, and writes it down. The fixture in conftest.py
then fails the test that did it, also when the code under test swallowed the error. It also takes a
shell's proxy settings away, because a request through a proxy on this machine would leave through
it. A program a test starts is not covered.
"""

from __future__ import annotations

import ipaddress
import os
import socket


def on_this_machine(host: object) -> bool:
    if host in (None, "", b""):
        return True
    text = host.decode("ascii", "replace") if isinstance(host, bytes) else str(host)
    if text.lower() in {"localhost", "ip6-localhost", socket.gethostname().lower()}:
        return True
    try:
        address = ipaddress.ip_address(text.split("%", 1)[0])
    except ValueError:
        return False
    address = getattr(address, "ipv4_mapped", None) or address
    return address.is_loopback or address.is_unspecified


def hold_to_this_machine(monkeypatch) -> list[str]:
    """Patch the socket calls for one test and return the list of what was refused."""
    refused: list[str] = []
    for name in [name for name in os.environ if name.lower().endswith("_proxy")]:
        monkeypatch.delenv(name)

    def stop(what: str, host: object) -> None:
        refused.append(f"{what} {host}")
        raise OSError(f"a test may not reach another machine: {what} {host}")

    real_lookup, real_connect, real_connect_ex, real_sendto = (
        socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto)

    def getaddrinfo(host, *args, **kwargs):
        if not on_this_machine(host):
            stop("look up", host)
        return real_lookup(host, *args, **kwargs)

    def check(sock, what: str, address) -> None:
        if sock.family in (socket.AF_INET, socket.AF_INET6) and not on_this_machine(address[0]):
            stop(what, address[0])

    def connect(self, address):
        check(self, "connect to", address)
        return real_connect(self, address)

    def connect_ex(self, address):
        check(self, "connect to", address)
        return real_connect_ex(self, address)

    def sendto(self, data, *args):
        check(self, "send to", args[-1])
        return real_sendto(self, data, *args)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket.socket, "sendto", sendto)
    return refused
