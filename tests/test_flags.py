# this_file: tests/test_flags.py
"""CLI booleans and batch file safety through the public entry points."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from twat_llm.__main__ import cmd_ask_batch, main


@pytest.mark.parametrize(
    ("flag", "debug"),
    [("--verbose=false", False), ("--verbose=FALSE", False), ("--verbose=True", True), ("--verbose", True)],
)
def test_ask_when_verbose_given_then_parsed_as_boolean(flag: str, debug: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["twat-llm", "ask", "hello", flag])
    with patch("twat_llm.mallmo.ask", return_value="ok"), patch("loguru.logger") as logger:
        main()
    assert logger.add.called is debug


@pytest.mark.parametrize(
    "command",
    [
        ["ask", "hi"],
        ["complete", "hi"],
        ["ask-batch", "p.txt"],
        ["ask-chain", "x", "--steps=['a']"],
        ["describe", "a.jpg"],
        ["rename", "a.jpg"],
        ["list-models"],
    ],
)
def test_command_when_flag_is_not_boolean_then_refused_before_work(
    command: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["twat-llm", *command, "--verbose=nope"])
    with patch("twat_llm.mallmo.ask") as ask, pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    ask.assert_not_called()


@pytest.mark.parametrize("target", ["~/prompts.txt", "hard", "sym"])
def test_batch_refuses_input_even_with_overwrite(target: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows expands ~ from this
    prompts = tmp_path / "prompts.txt"
    prompts.write_text("hello\n")
    Path("hard").hardlink_to(prompts)
    Path("sym").symlink_to(prompts)
    monkeypatch.setattr(sys, "argv", ["twat-llm", "ask-batch", str(prompts), f"--output_file={target}", "--overwrite"])
    with patch("twat_llm.mallmo.ask_batch") as batch, pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    batch.assert_not_called()
    assert prompts.read_text() == "hello\n"


def test_batch_numeric_paths_and_overwrite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    Path("123").write_text("hello\n")
    output = Path("2024_01")
    output.write_text("original")
    args = ["twat-llm-ask-batch", "123", "--output-file=2024_01"]
    with patch("twat_llm.mallmo.ask_batch", return_value=["reply"]) as batch:
        for flags in ([], ["--overwrite=false"]):
            monkeypatch.setattr(sys, "argv", args + flags)
            with pytest.raises(SystemExit) as exc:
                cmd_ask_batch()
            assert exc.value.code == 1
            batch.assert_not_called()
            assert output.read_text() == "original"

        monkeypatch.setattr(sys, "argv", [*args, "--overwrite"])
        cmd_ask_batch()
        batch.assert_called_once_with(["hello"], model_ids=None, num_processes=None)
    assert output.read_text() == "reply\n"


def test_batch_preserves_file_created_during_processing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    Path("prompts").write_text("hello")
    monkeypatch.setattr(sys, "argv", ["twat-llm-ask-batch", "prompts", "--output-file=out"])

    def competing_writer(*args: object, **kwargs: object) -> list[str]:
        Path("out").write_text("other")
        return ["reply"]

    with patch("twat_llm.mallmo.ask_batch", competing_writer), pytest.raises(SystemExit) as exc:
        cmd_ask_batch()
    assert exc.value.code == 1
    assert Path("out").read_text() == "other"
    assert not list(tmp_path.glob(".twat-*"))
