import threading
from pathlib import Path

import pytest
from python_runner.offline import FETCHED, StillOnline, go_offline, interfaces


def network(tmp_path: Path, *names: str) -> Path:
    path = tmp_path / "net"
    path.mkdir()
    for name in ("lo", *names):
        (path / name).mkdir()
    return path


def test_loopback_is_not_an_interface(tmp_path: Path) -> None:
    assert interfaces(network(tmp_path, "eth0")) == {"eth0"}
    assert interfaces(tmp_path / "missing") == set()


def test_the_run_goes_on_once_moved_to_another_network(tmp_path: Path) -> None:
    path = network(tmp_path, "eth0")
    said: list[str] = []

    def move(line: str) -> None:
        said.append(line)

        def orchestrator() -> None:
            # As Docker does: the new network first, then the old one goes.
            (path / "eth1").mkdir()
            (path / "eth0").rmdir()

        threading.Timer(0.3, orchestrator).start()

    go_offline(move, path=path, timeout=5)

    assert said == [FETCHED]


@pytest.mark.parametrize("names", [("eth0",), ()])
def test_a_run_left_online_fails(tmp_path: Path, names: tuple[str, ...]) -> None:
    path = network(tmp_path, *names)

    with pytest.raises(StillOnline, match="not taken off the internet"):
        go_offline(lambda _: None, path=path, timeout=0.5)


def test_joining_a_network_is_not_enough(tmp_path: Path) -> None:
    path = network(tmp_path, "eth0")

    def join(_: str) -> None:
        (path / "eth1").mkdir()

    with pytest.raises(StillOnline):
        go_offline(join, path=path, timeout=0.5)
