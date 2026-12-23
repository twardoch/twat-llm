# this_file: tests/test_flags.py
"""CLI booleans and output paths, through the real Fire parser."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from twat_llm.__main__ import main


def _cli(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    monkeypatch.setattr(sys, "argv", ["twat-llm", *args])
    main()


@pytest.mark.parametrize(
    ("flag", "debug"),
    [("--verbose=false", False), ("--verbose=FALSE", False), ("--verbose=True", True), ("--verbose", True)],
)
def test_ask_when_verbose_given_then_parsed_as_boolean(flag: str, debug: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    with patch("twat_llm.mallmo.ask", return_value="ok"), patch("loguru.logger.add") as add:
        _cli(monkeypatch, "ask", "hello", flag)
    assert add.called is debug


@pytest.mark.parametrize(
    "command",
    [["ask", "hi"], ["complete", "hi"], ["ask-batch", "p.txt"], ["ask-chain", "x", "--steps=['a']"], ["list-models"]],
)
def test_command_when_flag_is_not_boolean_then_refused_before_work(
    command: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    with patch("twat_llm.mallmo.ask") as ask, pytest.raises(SystemExit, match="must be true or false"):
        _cli(monkeypatch, *command, "--verbose=nope")
    ask.assert_not_called()


def test_ask_batch_when_output_is_the_prompts_file_then_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts = tmp_path / "prompts.txt"
    prompts.write_text("hello\n")
    link = tmp_path / "out.txt"
    link.symlink_to(prompts)
    with pytest.raises(SystemExit, match="prompts file"):
        _cli(monkeypatch, "ask-batch", str(prompts), f"--output_file={link}")
    assert prompts.read_text() == "hello\n"
