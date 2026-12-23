# this_file: tests/conftest.py
"""Keep the suite offline: no model, key or socket is ever real."""

import os
import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NoReturn

import llm
import pytest

from twat_llm import mallmo

LOOPBACK = {"127.0.0.1", "::1", "localhost"}
DEAD_PROXY_PORT = 9


def _no_model(model_id: str | None = None, **_kwargs: object) -> NoReturn:
    msg = f"no real model in tests: {model_id}"
    raise llm.UnknownModelError(msg)


def _is_local(address: Any) -> bool:
    if not isinstance(address, tuple):
        return True  # AF_UNIX path
    return address[0] in LOOPBACK and address[1] != DEAD_PROXY_PORT


@pytest.fixture(autouse=True)
def offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fail on any connection attempt; strip keys and plugins for subprocesses."""
    for name in list(os.environ):
        if "KEY" in name.upper() or "TOKEN" in name.upper():
            monkeypatch.delenv(name)
    monkeypatch.setenv("LLM_USER_PATH", str(tmp_path / "llm"))
    monkeypatch.setenv("LLM_LOAD_PLUGINS", "")
    # Subprocesses cannot be patched: a dead proxy stops their HTTP traffic.
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, f"http://127.0.0.1:{DEAD_PROXY_PORT}")

    attempts: list[Any] = []
    for method in ("connect", "connect_ex"):
        real = getattr(socket.socket, method)

        def guarded(sock: socket.socket, address: Any, _real: Any = real) -> Any:
            if _is_local(address):
                return _real(sock, address)
            attempts.append(address)
            msg = "network access is disabled in tests"
            raise OSError(msg)

        monkeypatch.setattr(socket.socket, method, guarded)
    monkeypatch.setattr(llm, "get_model", _no_model)
    # Retries keep their count but do not wait.
    monkeypatch.setattr(mallmo._try_model.retry, "sleep", lambda _seconds: None)
    yield
    assert not attempts, f"the test tried to reach the network: {attempts}"
