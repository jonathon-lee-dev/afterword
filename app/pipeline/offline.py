"""Keep the pipeline process off the network (plan.md sections 7 and 10: F10, N1).

The models load from the local folder and the libraries are told to stay
offline. This goes one step further: any attempt by Python code in this process
to look up or connect to another computer fails, and is counted. Connections
to this computer itself are allowed, because Python uses them internally.

It guards Python's own sockets, which is what every library here would use. It
is not a firewall; the Wi-Fi-off run is still the final proof.
"""

import socket

# Every address something tried to reach, as text. Empty after a clean run.
blocked: list[str] = []

_LOCAL_HOSTS = ("localhost", "::1", "")
_originals: dict[str, object] = {}


def _is_local(host) -> bool:
    if host is None:
        return True
    host = host.decode() if isinstance(host, bytes) else str(host)
    return host in _LOCAL_HOSTS or host.startswith("127.")


def _refuse(target) -> OSError:
    blocked.append(str(target))
    return OSError(f"Afterword processes recordings offline; a connection to {target} was refused")


def block_network() -> list[str]:
    """Refuse every connection that leaves this computer. Returns the list the attempts are recorded in."""
    if _originals:
        return blocked
    _originals.update(
        connect=socket.socket.connect, connect_ex=socket.socket.connect_ex, getaddrinfo=socket.getaddrinfo
    )

    def allowed(sock: socket.socket, address) -> bool:
        if sock.family not in (socket.AF_INET, socket.AF_INET6):
            return True  # local pipes, not the network
        return isinstance(address, tuple) and _is_local(address[0])

    def connect(self, address):
        if not allowed(self, address):
            raise _refuse(address)
        return _originals["connect"](self, address)

    def connect_ex(self, address):
        if not allowed(self, address):
            raise _refuse(address)
        return _originals["connect_ex"](self, address)

    def getaddrinfo(host, *args, **kwargs):
        if not _is_local(host):
            raise _refuse(host)
        return _originals["getaddrinfo"](host, *args, **kwargs)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    socket.getaddrinfo = getaddrinfo
    return blocked


def unblock_network() -> None:
    """Undo block_network (the tests use this)."""
    if _originals:
        socket.socket.connect = _originals["connect"]
        socket.socket.connect_ex = _originals["connect_ex"]
        socket.getaddrinfo = _originals["getaddrinfo"]
        _originals.clear()
