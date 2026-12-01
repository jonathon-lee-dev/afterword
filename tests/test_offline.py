import socket

import pytest

from app.pipeline.offline import block_network, blocked, unblock_network


@pytest.fixture
def offline():
    blocked.clear()
    block_network()
    yield blocked
    unblock_network()
    blocked.clear()


def test_connections_that_leave_this_computer_are_refused_and_counted(offline):
    with pytest.raises(OSError, match="offline"):
        socket.create_connection(("huggingface.co", 443), timeout=1)
    with pytest.raises(OSError, match="offline"):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect(("93.184.216.34", 80))
    assert offline == ["huggingface.co", "('93.184.216.34', 80)"]


def test_connections_to_this_computer_still_work(offline):
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    client = socket.create_connection(server.getsockname(), timeout=2)
    client.close()
    server.close()
    assert offline == []


def test_the_block_can_be_lifted():
    block_network()
    unblock_network()
    assert socket.socket.connect.__qualname__ == "socket.connect"
