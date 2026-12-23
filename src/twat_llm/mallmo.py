#!/usr/bin/env python3
# this_file: src/twat_llm/mallmo.py
"""mallmo: Minimal LLM helper built on Simon Willison's ``llm`` library.

``llm`` (https://llm.datasette.io) is a CLI and Python library that talks to
dozens of language models — OpenAI, Anthropic, Google, local models via
Ollama, and many more — through a common interface.  Install model plugins
with ``llm install llm-claude`` etc.

This module wraps ``llm`` with three useful additions:

:func:`ask`
    Send a prompt to one model, with automatic fallback to the next model in
    ``model_ids`` only after a known rejection.  Optionally attach image files (JPEG, PNG,
    GIF, WebP, BMP, TIFF) for multimodal prompts — images are resized to
    512 x 512 before sending to keep token usage reasonable.

:func:`ask_chain`
    Pipe data through a sequence of steps where each step is either a string
    prompt (fed to :func:`ask`) or a plain Python function.  The output of
    each step becomes the input to the next.

:func:`ask_batch`
    Process a list of prompts in parallel using :class:`ProcessPoolExecutor`.
    Useful for bulk summarisation or classification tasks.  Media attachments
    are not supported in batch mode.

Default fallback models (tried in order when no ``model_ids`` is given):
``gpt-4o-mini``, ``openrouter/google/gemini-flash-1.5``,
``openrouter/openai/gpt-4o-mini``, ``claude-3-haiku-20240307``.
"""

from __future__ import annotations

import io
import os
import socket
import sys
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from copy import copy
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import llm
from llm.errors import NeedsKeyException
from PIL import Image, ImageOps
from PIL.Image import Resampling
from twat.common.cli import run_cli
from twat.common.files import atomic_output, check_output

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence


IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tiff"})
MAX_STEP_TUPLE_LENGTH: int = 2
DEFAULT_MAX_PROCESSES: int = 4


DEFAULT_FALLBACK_MODELS: list[str] = [
    "gpt-4o-mini",  # Default OpenAI model
    "openrouter/google/gemini-flash-1.5",
    "openrouter/openai/gpt-4o-mini",
    "claude-3-haiku-20240307",  # Updated Claude Haiku model ID
]


class LLMError(RuntimeError):
    """Base exception class for LLM errors."""


class MediaProcessingError(LLMError):
    """Exception for errors during media processing."""


class ModelInvocationError(LLMError):
    """Exception for errors when invoking an LLM model."""


class BatchProcessingError(LLMError):
    """Exception for errors during batch processing."""


def _resize_image(image: Image.Image, max_size: tuple[int, int] = (512, 512)) -> bytes:
    """Turn an image upright and resize it while maintaining aspect ratio."""
    try:
        image = ImageOps.exif_transpose(image)
        # Ensure image is in RGB mode for JPEG saving
        if image.mode != "RGB":
            image = image.convert("RGB")
        image.thumbnail(max_size, Resampling.LANCZOS)
        img_byte_arr = io.BytesIO()
        image.save(img_byte_arr, format="JPEG")
        return img_byte_arr.getvalue()
    except Exception as e:
        msg = f"Failed to resize image: {e!s}"
        raise MediaProcessingError(msg) from e


# def _extract_middle_frame(video_path: Path) -> Image.Image:
#     """Extract the middle frame from a video file. (Removed for MVP - cv2 dependency)"""
#     # cap = cv2.VideoCapture(str(video_path))
#     # if not cap.isOpened():
#     #     raise MediaProcessingError(f"Unable to open video file: {video_path}")
#     # try:
#     #     total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
#     #     if total_frames == 0:
#     #         raise MediaProcessingError(f"Video file has no frames: {video_path}")
#     #     middle_frame_index = total_frames // 2
#     #     cap.set(cv2.CAP_PROP_POS_FRAMES, middle_frame_index)
#     #     ret, frame = cap.read()
#     #     if not ret or frame is None:
#     #         raise MediaProcessingError(
#     #             f"Unable to read frame at index {middle_frame_index} from video: {video_path}"
#     #         )
#     #     return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)) # Requires cv2
#     # except Exception as e:
#     #     raise MediaProcessingError(f"Failed to extract frame from video {video_path}: {e!s}") from e
#     # finally:
#     #     cap.release()
#     raise NotImplementedError("Video processing was removed for MVP streamlining.")


def _prepare_media(path: Path) -> bytes:
    """Process image file and return resized image bytes. Video support removed for MVP."""
    file_ext = path.suffix.lower()

    try:
        if file_ext in IMAGE_SUFFIXES:
            image = Image.open(path)
        elif file_ext in {".mp4", ".avi", ".mov", ".mkv"}:
            # If video processing is to be re-added, it would go here.
            # For now, explicitly state it's not supported.
            msg = (
                f"Video file type ({file_ext}) processing is not supported in this version. "
                "Please provide an image file."
            )
            raise MediaProcessingError(msg)
        else:
            msg = f"Unsupported media file type: {file_ext} for {path}. Only images are supported."
            raise MediaProcessingError(msg)
        return _resize_image(image)
    except FileNotFoundError as e:
        msg = f"Media file not found: {path}"
        raise MediaProcessingError(msg) from e
    except MediaProcessingError:  # Re-raise specific media errors
        raise
    except Exception as e:
        msg = f"Error processing media file {path}: {e!s}"
        raise MediaProcessingError(msg) from e


class _RejectedError(ModelInvocationError):
    """The provider could not have accepted this prompt."""


def _rejection_reason(exc: BaseException, model_id: str, *, single_post: bool) -> str | None:
    """Only a failure of the submission itself can justify fallback."""
    if isinstance(exc, llm.UnknownModelError):
        return f"Unknown model: {model_id}"
    if isinstance(exc, NeedsKeyException):
        return f"Cannot submit to {model_id}: {type(exc).__name__}"
    if not single_post:
        # Other plugins may be polling an already accepted job, even on POST.
        return None

    # The SDK, HTTPX and httpcore each wrap connection failures.
    while type(exc).__name__ in {"APIConnectionError", "ConnectError"} and exc.__cause__ is not None:
        exc = exc.__cause__
    response = getattr(exc, "response", None)
    status = getattr(exc, "status_code", None) or getattr(response, "status_code", None)
    if status in (401, 429):
        return f"Model {model_id} rejected the request (HTTP {status})"
    if isinstance(exc, (ConnectionRefusedError, socket.gaierror)):
        return f"Cannot submit to {model_id}: {type(exc).__name__}"
    return None


def _try_model(prompt: str, model_id: str, attachments: list[llm.Attachment] | None = None) -> str:
    """Submit once. llm may defer key lookup and submission until iteration."""
    from llm.default_plugins.openai_models import _Shared as OpenAIModel

    received = False
    single_post = False
    try:
        model = llm.get_model(model_id)
        if attachments and any(item.type not in model.attachment_types for item in attachments):
            msg = f"Model {model_id} does not support multimodal inputs of this type."
            raise _RejectedError(msg)
        if isinstance(model, OpenAIModel):
            # A subclass with its own execute may poll an accepted job.
            single_post = type(model).execute.__module__ == OpenAIModel.__module__
            # The bundled OpenAI client retries timeouts by default. Keep the registry instance intact.
            get_client = model.get_client
            model = copy(model)
            model.get_client = lambda *args, **kwargs: get_client(*args, **kwargs).with_options(max_retries=0)
        response = model.prompt(prompt, attachments=attachments)
        # llm caches the text during iteration. Tool calls also prove acceptance.
        events = getattr(response, "stream_events", None)
        for _ in events() if events else response:
            received = True
        text = response.text()
        if text is None:
            msg = "Empty response"
            raise ValueError(msg)
        return text
    except _RejectedError:
        raise
    except Exception as exc:
        if not received and (reason := _rejection_reason(exc, model_id, single_post=single_post)):
            raise _RejectedError(reason) from None
        msg = f"Error invoking model {model_id} ({type(exc).__name__}). The request may have been billed."
        raise ModelInvocationError(msg) from None


def _process_step(
    step: str | Callable[..., Any] | tuple[str | Callable[..., Any], dict[str, Any]],
    current_data: str,
    model_ids: Sequence[str] | None = None,
) -> str:
    """Process a single step in the chain and return the result."""
    processor: str | Callable[..., Any]
    kwargs: dict[str, Any] = {}

    if isinstance(step, str) or callable(step):
        processor = step
    elif isinstance(step, tuple) and 1 <= len(step) <= MAX_STEP_TUPLE_LENGTH:
        processor = step[0]
        if len(step) == MAX_STEP_TUPLE_LENGTH:
            if not isinstance(step[1], dict):
                msg = f"Optional second element in step tuple must be a dictionary, got {type(step[1])}"
                raise TypeError(msg)
            kwargs = cast(dict[str, Any], step[1])  # Cast for type checker
    else:
        msg = "Step must be a string, function, or a 1-2 element tuple (processor, kwargs_dict)."
        raise TypeError(msg)

    if callable(processor):
        result = processor(current_data, **kwargs)
    elif isinstance(processor, str):
        if model_ids is not None:
            kwargs = {**kwargs, "model_ids": model_ids}
        result = ask(prompt=processor, data=current_data, **kwargs)
    else:
        msg = f"Step processor must be either a function or string, got {type(processor)}"
        raise TypeError(  # Should be unreachable due to earlier checks
            msg
        )

    return str(result)


def ask_chain(
    data: str,
    steps: Iterable[str | Callable[..., Any] | tuple[str | Callable[..., Any], dict[str, Any]]],
    model_ids: Sequence[str] | None = None,
) -> str:
    """
    Process a chain of steps where each step is either a function call or a prompt.

    Args:
        data: The initial input string to process.
        model_ids: Models to use for every prompt step.
        steps: Iterable of steps. Each step can be:
            - A string (prompt).
            - A function (Callable[[str, ...], Any]).
            - A tuple: (processor: str | Callable, kwargs: dict[str, Any]).

    Returns:
        The final processed output as a string.

    Raises:
        TypeError: If step format is invalid.
        LLMError: If any LLM-related error occurs during processing.
    """
    current_data = data
    for step_item in steps:  # Renamed to avoid conflict with outer 'step' if this were nested
        current_data = _process_step(step_item, current_data, model_ids)
    return current_data


def ask(
    prompt: str,
    data: str | None = None,
    model_ids: Sequence[str] | None = None,
    media_paths: Sequence[Path | str] | None = None,
) -> str:
    """
    Send a prompt to LLM with optional media attachments and fallback models.

    Args:
        prompt: The text prompt to send.
        data: Optional input data to be incorporated into the prompt.
        model_ids: List of model IDs to try in order. Defaults to DEFAULT_FALLBACK_MODELS.
        media_paths: Optional list of paths to image files to attach.

    Returns:
        String response from the LLM.

    Raises:
        LLMError: If all models fail or media processing fails.
        MediaProcessingError: If there's an issue with a media file.
        ModelInvocationError: If a model fails to process the request.
    """
    if data:
        prompt = prompt.replace("$input", data) if "$input" in prompt else f"{prompt}:\n\n<input>{data}</input>"

    models = DEFAULT_FALLBACK_MODELS if model_ids is None else model_ids
    if not models:
        msg = "No model_ids provided and no default models configured."
        raise ValueError(msg)

    attachments = [
        llm.Attachment(type="image/jpeg", content=_prepare_media(Path(path).expanduser())) for path in media_paths or ()
    ]
    for model_id in models:
        try:
            return _try_model(prompt, model_id, attachments or None)
        except _RejectedError as exc:
            last_error = exc
    msg = f"All models failed. Last error: {last_error}"
    raise LLMError(msg) from last_error


def _process_single_prompt_for_batch(
    prompt_tuple: tuple[str, Sequence[str] | None],
) -> str:
    """
    Helper function for parallel processing, takes a tuple of (prompt, model_ids).
    Media paths are not supported in this batch version for simplicity.
    """
    prompt, model_ids = prompt_tuple
    return ask(prompt=prompt, model_ids=model_ids, media_paths=None)


def ask_batch(
    prompts: Sequence[str],
    model_ids: Sequence[str] | None = None,
    num_processes: int | None = None,
) -> list[str]:
    """
    Process multiple prompts in parallel using concurrent.futures.ProcessPoolExecutor.
    Note: This batch version does not support media attachments per prompt.

    Args:
        prompts: List of text prompts to process.
        model_ids: Optional list of model IDs to try for each prompt.
        num_processes: Optional number of processes to use (defaults to CPU count).

    Returns:
        List of responses corresponding to the input prompts.

    Raises:
        BatchProcessingError: If parallel processing fails or any prompt processing fails.
    """
    if not prompts:
        return []

    actual_num_processes = num_processes if num_processes is not None else os.cpu_count()
    if actual_num_processes is None:  # os.cpu_count() can return None
        actual_num_processes = 1  # Default to 1 if cpu_count is not available

    # Prepare arguments for map: list of (prompt, model_ids) tuples
    args_for_map = [(prompt, model_ids) for prompt in prompts]

    results: list[str]
    try:
        with ProcessPoolExecutor(max_workers=actual_num_processes) as executor:
            # executor.map processes items in order and collects results
            # It will raise the first exception encountered in a worker.
            results = list(executor.map(_process_single_prompt_for_batch, args_for_map))
        return results
    except Exception as e:
        msg = f"Batch processing failed: {e!s}"
        raise BatchProcessingError(msg) from e


def _batch_file(
    prompts_file: str | Path,
    output_file: str | Path | None,
    model: str | None,
    processes: int | None,
    *,
    overwrite: bool,
    legacy: bool = False,
) -> None:
    """Preflight both paths and stage the destination before submitting prompts."""
    source = Path(prompts_file).expanduser()
    output = Path(output_file).expanduser() if output_file is not None else None
    if output is not None:
        check_output(output, [source], overwrite=overwrite)
        if output.is_dir():
            raise IsADirectoryError(str(output))
    try:
        prompts = [line.strip() for line in source.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, UnicodeError) as exc:
        msg = f"Error reading batch prompts file: {exc}"
        raise ValueError(msg) from exc
    if not prompts:
        print("No prompts found in batch file." if legacy else "No prompts found.", file=sys.stderr)
        if legacy:
            sys.exit(0)
        return

    stage = atomic_output(output, inputs=[source], overwrite=overwrite) if output is not None else nullcontext()
    with stage as temp:
        if legacy:
            print(f"Processing {len(prompts)} prompts in batch mode...")
        results = ask_batch(prompts, model_ids=[model] if model else None, num_processes=processes)
        if temp is not None:
            temp.write_text("\n".join(results) + "\n", encoding="utf-8")
    if output is not None:
        print(f"Batch output written to {output}" if legacy else f"Wrote {len(results)} responses to {output}")
    else:
        for index, result in enumerate(results, 1):
            print(f"Response for prompt {index}:\n{result}" if legacy else result)


def cli(  # noqa: PLR0917
    prompt: str | None = None,
    model: str | None = None,
    media: list[Path] | None = None,
    batch_prompts_file: str | None = None,
    output_file: str | None = None,
    processes: int | None = None,
    *,
    overwrite: bool = False,
) -> None:
    """Send a prompt, or process one prompt per line from a batch file."""
    try:
        if batch_prompts_file is not None:
            _batch_file(batch_prompts_file, output_file, model, processes, overwrite=overwrite, legacy=True)
        elif prompt:
            print(ask(prompt, data=None, model_ids=[model] if model else None, media_paths=media))
        else:
            print("Error: You must provide a 'prompt' or use '--batch_prompts_file'.", file=sys.stderr)
            sys.exit(1)
    except LLMError as exc:
        print(f"LLM Error: {exc}", file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    run_cli(cli, name="python -m twat_llm.mallmo")
