# this_file: tests/test_cli.py
"""Run the module, plugin and registered script targets in the offline test process."""

import runpy
import sys
import tomllib
from importlib.metadata import EntryPoint
from pathlib import Path
from unittest.mock import patch

import pytest

import twat_llm
from twat_llm.__main__ import COMMANDS


def _module(*args: str) -> int:
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.delitem(sys.modules, "twat_llm.__main__", raising=False)
        monkeypatch.setattr(sys, "argv", ["twat-llm", *args])
        try:
            runpy.run_module("twat_llm", run_name="__main__")
        except SystemExit as exc:
            return exc.code if isinstance(exc.code, int) else 1
    return 0


@pytest.mark.parametrize("args", [(), ("--help",)])
def test_module_help(args: tuple[str, ...], capsys: pytest.CaptureFixture[str]) -> None:
    assert _module(*args) == 0
    assert "ask" in capsys.readouterr().out


def test_module_separator_requires_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert _module("--", "--version") == 2
    assert "Select a command before --" in capsys.readouterr().err


def test_version_prints_once(capsys: pytest.CaptureFixture[str]) -> None:
    assert _module("version") == 0
    assert capsys.readouterr().out == f"{twat_llm.__version__}\n"


@pytest.mark.parametrize(
    ("verb", "topic"),
    [
        ("ask", "prompt"),
        ("complete", "prompt"),
        ("ask-batch", "prompts_file"),
        ("ask-chain", "steps"),
        ("describe", "middle frame"),
        ("rename", "reuses the reply"),
        ("list-models", "models"),
        ("version", "version"),
    ],
)
def test_command_help(verb: str, topic: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert _module(verb, "--help") == 0
    help_text = capsys.readouterr().out
    assert f"twat-llm {verb}" in help_text
    assert topic in help_text.lower()


def test_registered_scripts(capsys: pytest.CaptureFixture[str]) -> None:
    scripts = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]["scripts"]
    assert set(COMMANDS) == {
        "ask",
        "complete",
        "ask-batch",
        "ask-chain",
        "describe",
        "rename",
        "list-models",
        "version",
    }
    assert set(scripts) == {"twat-llm", *(f"twat-llm-{verb}" for verb in COMMANDS)}
    for name, target in scripts.items():
        with patch.object(sys, "argv", [name, "--help"]):
            EntryPoint(name=name, value=target, group="console_scripts").load()()
        assert name in capsys.readouterr().out


def test_list_models_runs(capsys: pytest.CaptureFixture[str]) -> None:
    with patch("llm.plugins.LLM_LOAD_PLUGINS", ""):
        assert _module("list-models") == 0
    assert "gpt-4o-mini" in capsys.readouterr().out.splitlines()


def test_legacy_module_preserves_prompt(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delitem(sys.modules, "twat_llm.mallmo")
    monkeypatch.setattr(sys, "argv", ["mallmo", "123", "--model=42", "--overwrite=false"])
    with patch("llm.get_model") as get_model:
        get_model.return_value.prompt.return_value.text.return_value = "reply"
        runpy.run_module("twat_llm.mallmo", run_name="__main__")
    get_model.assert_called_once_with("42")
    get_model.return_value.prompt.assert_called_once_with("123", attachments=None)
    assert capsys.readouterr().out == "reply\n"


@pytest.mark.parametrize("option", ["--verbsoe=false", "-m=other", "--help"])
def test_full_command_does_not_run_on_invalid_option_or_help(option: str) -> None:
    with patch("twat_llm.mallmo.ask", return_value="reply") as ask:
        assert _module("ask", "hello", option) == (0 if option == "--help" else 2)
        ask.assert_not_called()


def test_plugin_preserves_text_and_prints_once(capsys: pytest.CaptureFixture[str]) -> None:
    with patch.object(sys, "argv", ["twat.llm", "ask", "123", "--data=001", "--model=42", "--media=[123]"]):
        with patch("twat_llm.mallmo.ask", return_value="reply") as ask:
            twat_llm.main()
    ask.assert_called_once_with(prompt="123", data="001", model_ids=["42"], media_paths=[Path("123")])
    assert capsys.readouterr().out == "reply\n"


def test_chain_uses_chosen_model_for_each_prompt(capsys: pytest.CaptureFixture[str]) -> None:
    with patch("twat_llm.mallmo.ask", side_effect=["first", "last"]) as ask:
        assert _module("ask-chain", "foo", '--steps=["summary","translate"]', "--model=chosen") == 0
    assert [call.kwargs["model_ids"] for call in ask.call_args_list] == [["chosen"], ["chosen"]]
    assert capsys.readouterr().out == "last\n"
