# this_file: tests/conftest.py
"""Keep the suite offline: no model, key or socket is ever real."""

import os
import socket
from pathlib import Path
from typing import NoReturn

import llm
import pytest

from twat_llm import mallmo


def _no_network(*_args: object, **_kwargs: object) -> NoReturn:
    msg = "network access is disabled in tests"
    raise OSError(msg)


def _no_model(model_id: str | None = None, **_kwargs: object) -> NoReturn:
    msg = f"no real model in tests: {model_id}"
    raise llm.UnknownModelError(msg)


@pytest.fixture(autouse=True)
def offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Block sockets and models here; strip keys and plugins for subprocesses."""
    for name in list(os.environ):
        if name.endswith(("_API_KEY", "_TOKEN")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("LLM_USER_PATH", str(tmp_path / "llm"))
    monkeypatch.setenv("LLM_LOAD_PLUGINS", "")
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.setattr(socket.socket, "connect", _no_network)
    monkeypatch.setattr(llm, "get_model", _no_model)
    # Retries keep their count but do not wait.
    monkeypatch.setattr(mallmo._try_model.retry, "sleep", lambda _seconds: None)
