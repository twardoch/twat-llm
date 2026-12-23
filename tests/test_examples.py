# this_file: tests/test_examples.py
"""Exercise the examples' real entry points without starting external actions."""

import runpy
import sys
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.mark.parametrize(
    "script",
    ["example_people_script.py", "example_serp_script.py", "run_action_config_example.py", "funchain_example.py"],
)
@pytest.mark.parametrize("arg", ["--help", "--unknown", "unexpected"])
def test_example_does_not_run_on_help_or_unknown_argument(
    script: str, arg: str, capsys: pytest.CaptureFixture[str]
) -> None:
    path = Path(__file__).parents[1] / "examples" / script
    target = "twat_llm.mallmo.ask_chain" if script == "funchain_example.py" else "twat_llm.process_data"
    with patch.object(sys, "argv", [script, arg]), patch(target) as action:
        if arg == "--help":
            runpy.run_path(str(path), run_name="__main__")
            assert script in capsys.readouterr().out
        else:
            with pytest.raises(SystemExit) as exc:
                runpy.run_path(str(path), run_name="__main__")
            assert exc.value.code == 2
        action.assert_not_called()
