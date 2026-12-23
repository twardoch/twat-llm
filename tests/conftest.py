# this_file: tests/conftest.py
"""Keep the suite offline: no model, key or socket is ever real."""

import os
import socket
from pathlib import Path
from typing import NoReturn

import httpx
import llm
import pytest

from twat_llm import ApiKeySettings


def _no_model(model_id: str | None = None, **_kwargs: object) -> NoReturn:
    msg = f"no real model in tests: {model_id}"
    raise llm.UnknownModelError(msg)


def _no_network(*args: object, **kwargs: object) -> NoReturn:
    pytest.fail("Network access is disabled in tests")


@pytest.fixture(autouse=True)
def offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Block network access and isolate credentials and plugins."""
    for name in list(os.environ):
        if "KEY" in name.upper() or "TOKEN" in name.upper():
            monkeypatch.delenv(name)
    monkeypatch.setitem(ApiKeySettings.model_config, "env_file", None)
    monkeypatch.setenv("LLM_USER_PATH", str(tmp_path / "llm"))
    monkeypatch.setenv("LLM_LOAD_PLUGINS", "")

    monkeypatch.setattr(httpx.Client, "send", _no_network)
    for method in ("getaddrinfo", "gethostbyname", "gethostbyname_ex"):
        monkeypatch.setattr(socket, method, _no_network)
    for method in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, method, _no_network)
    monkeypatch.setattr(llm, "get_model", _no_model)
