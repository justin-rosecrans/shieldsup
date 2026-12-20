import sys

import pytest

from shieldsup import __main__ as main_module


@pytest.mark.parametrize(("arguments", "port"), [([], "8081"), (["--port", "8082"], "8082")])
def test_dashboard_port(monkeypatch, arguments, port) -> None:
    monkeypatch.setattr(sys, "argv", ["shieldsup", *arguments])
    calls = []
    monkeypatch.setattr(main_module.subprocess, "call", lambda command, **kwargs: calls.append(command) or 0)

    assert main_module.main() == 0
    assert len(calls) == 1
    command = calls[0]
    assert command[command.index("--server.port") + 1] == port
