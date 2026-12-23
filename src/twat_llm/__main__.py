# this_file: src/twat_llm/__main__.py
"""CLI entry points for twat-llm."""

from __future__ import annotations

import sys
from pathlib import Path

from twat.common.cli import run_cli

from twat_llm import __version__, mallmo, media


def _configure_logging(verbose: bool) -> None:
    if verbose:
        from loguru import logger

        logger.remove()
        logger.add(sys.stderr, level="DEBUG", diagnose=False)


def _ask(
    prompt: str,
    data: str | None = None,
    model: str | None = None,
    media: list[Path] | None = None,
    verbose: bool = False,
) -> str:
    """Send a prompt to an LLM and print the response.

    Args:
        prompt: The text prompt to send.
        data: Optional input data appended/interpolated into the prompt.
        model: Model ID to use (default: gpt-4o-mini with fallbacks).
        media: Optional image file paths to attach (JPEG/PNG/GIF/WebP).
        verbose: Enable debug logging.
    """
    _configure_logging(verbose)
    return mallmo.ask(prompt=prompt, data=data, model_ids=[model] if model else None, media_paths=media)


def _complete(
    prompt: str,
    data: str | None = None,
    model: str | None = None,
    verbose: bool = False,
) -> str:
    """Complete a prompt using an LLM (alias for ask without media).

    Args:
        prompt: The text prompt to complete.
        data: Optional input data appended/interpolated into the prompt.
        model: Model ID to use (default: gpt-4o-mini with fallbacks).
        verbose: Enable debug logging.
    """
    return _ask(prompt=prompt, data=data, model=model, verbose=verbose)


def _ask_batch(
    prompts_file: str,
    output_file: str | None = None,
    model: str | None = None,
    processes: int | None = None,
    verbose: bool = False,
    *,
    overwrite: bool = False,
) -> None:
    """Process multiple prompts from a file in parallel.

    Args:
        prompts_file: Path to file with one prompt per line.
        output_file: Optional path to write responses (one per line).
        model: Model ID to use.
        processes: Number of parallel processes (default: CPU count).
        verbose: Enable debug logging.
        overwrite: Allow replacing an existing output file.
    """
    _configure_logging(verbose)
    mallmo._batch_file(prompts_file, output_file, model, processes, overwrite=overwrite)


def _ask_chain(
    data: str,
    steps: list[str],
    model: str | None = None,
    verbose: bool = False,
) -> str:
    """Pipe data through a sequence of prompt steps.

    Args:
        data: Initial input string.
        steps: Ordered list of prompt strings (each receives previous output).
        model: Model ID to use for all steps.
        verbose: Enable debug logging.
    """
    _configure_logging(verbose)
    return mallmo.ask_chain(data=data, steps=steps, model_ids=[model] if model else None)


def _describe(
    path: str,  # Path would turn an empty argument into the current folder
    prompt: str = media.DESCRIBE_PROMPT,
    model: str | None = None,
    verbose: bool = False,
) -> str:
    """Describe an image, or a video by its middle frame.

    Args:
        path: Image or video file. Videos need the `video` extra and FFmpeg.
        prompt: What to ask about the picture.
        model: Model ID to use (default: gpt-4o-mini with fallbacks).
        verbose: Enable debug logging.
    """
    _configure_logging(verbose)
    return media.describe_media(path, prompt, model_ids=[model] if model else None)


def _rename(*paths: str, model: str | None = None, apply: bool = False, verbose: bool = False) -> None:
    """Name images and videos after what they show. Prints old -> new unless --apply is given.

    The preview asks the model about every file, which can cost money, and saves the replies.
    A following --apply with the same model reuses the reply for each file that has not changed
    and asks only about the others. Running the preview again asks again. Existing files are
    never replaced: a taken name gets a number.

    Args:
        paths: Files, or folders to scan without their subfolders, hidden files, symbolic links
            and files that already have such a name.
        model: Model ID to use (default: gpt-4o-mini with fallbacks).
        apply: Rename the files instead of only showing the new names.
        verbose: Enable debug logging.
    """
    _configure_logging(verbose)
    media.rename_media(paths, model_ids=[model] if model else None, apply=apply)


def _list_models(verbose: bool = False) -> None:
    """List all available LLM models installed via the llm library."""
    import llm

    _configure_logging(verbose)
    for model in llm.get_models():
        print(model.model_id)


def _version() -> str:
    """Print the twat-llm package version."""
    return __version__


COMMANDS = {
    "ask": _ask,
    "complete": _complete,
    "ask-batch": _ask_batch,
    "ask-chain": _ask_chain,
    "describe": _describe,
    "rename": _rename,
    "list-models": _list_models,
    "version": _version,
}


def main() -> None:
    """Dispatch a twat-llm command."""
    run_cli(COMMANDS, name="twat-llm")


def cmd_ask() -> None:
    """Entry point for twat-llm-ask."""
    run_cli(_ask, name="twat-llm-ask")


def cmd_complete() -> None:
    """Entry point for twat-llm-complete."""
    run_cli(_complete, name="twat-llm-complete")


def cmd_ask_batch() -> None:
    """Entry point for twat-llm-ask-batch."""
    run_cli(_ask_batch, name="twat-llm-ask-batch")


def cmd_ask_chain() -> None:
    """Entry point for twat-llm-ask-chain."""
    run_cli(_ask_chain, name="twat-llm-ask-chain")


def cmd_describe() -> None:
    """Entry point for twat-llm-describe."""
    run_cli(_describe, name="twat-llm-describe")


def cmd_rename() -> None:
    """Entry point for twat-llm-rename."""
    run_cli(_rename, name="twat-llm-rename")


def cmd_list_models() -> None:
    """Entry point for twat-llm-list-models."""
    run_cli(_list_models, name="twat-llm-list-models")


def cmd_version() -> None:
    """Entry point for twat-llm-version."""
    run_cli(_version, name="twat-llm-version")


if __name__ == "__main__":
    main()
