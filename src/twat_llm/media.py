# this_file: src/twat_llm/media.py
"""Describe images and videos with a model, and name files after what they show."""

from __future__ import annotations

import json
import os
import sys
from contextlib import suppress
from hashlib import sha256
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

import llm
from PIL import Image
from twat.common.files import atomic_output

from twat_llm.mallmo import IMAGE_SUFFIXES, LLMError, ask

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

VIDEO_SUFFIXES = frozenset({".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"})
MAX_WORDS = 6
MAX_WORDS_LENGTH = 80
DESCRIBE_PROMPT = "Describe what you see in this image."
NAMING_PROMPT = (
    "Describe this image in 6 or fewer words total, focusing on: "
    "main subject (1-2 words), color scheme (1-2 words), and style (1-2 words). "
    "Separate with commas."
)


def _twat_video() -> tuple[Any, Any]:
    try:
        from twat_video import ffmpeg, frames
    except ImportError as exc:
        msg = "Videos need twat-video: uv pip install 'twat-llm[video]'"
        raise ImportError(msg) from exc
    return ffmpeg, frames


def _middle_frame(path: Path, folder: str) -> Path:
    """Save the middle frame with square pixels, as models ignore the pixel shape."""
    _, frames = _twat_video()
    # One evenly spaced sample is the middle frame. It seeks, so long videos stay fast.
    frame: Path = frames.sample_frames(path, folder, count=1)[0].outputs[0]
    with Image.open(frame) as image:
        # FFmpeg stores the pixel shape, after any rotation, as a density without a unit.
        across, down = image.info.get("jfif_density", (1, 1)) if image.info.get("jfif_unit") == 0 else (1, 1)
        if across > 0 and down > 0 and across != down:
            # Only ever shrink, so that a bogus ratio cannot ask for a huge image.
            width = max(1, round(image.width * min(1, across / down)))
            height = max(1, round(image.height * min(1, down / across)))
            image.resize((width, height)).save(frame, quality=95)
    return frame


def describe_media(path: str | Path, prompt: str = DESCRIBE_PROMPT, *, model_ids: Sequence[str] | None = None) -> str:
    """Describe an image, or a video by its middle frame.

    :func:`ask` sends the picture and decides whether another model may be tried.
    """
    source = Path(path).expanduser()
    if source.suffix.lower() in VIDEO_SUFFIXES:
        with TemporaryDirectory() as folder:
            text = ask(prompt, model_ids=model_ids, media_paths=[_middle_frame(source, folder)])
    else:
        text = ask(prompt, model_ids=model_ids, media_paths=[source])
    if not text.strip():
        msg = f"The model returned an empty description of {source}. The request may have been billed."
        raise LLMError(msg)
    return text.strip()


def _name_parts(path: Path) -> tuple[str, str]:
    """The size before the words and, for a video, the length and frame rate after them."""
    suffix = path.suffix.lower()
    if suffix in VIDEO_SUFFIXES:
        ffmpeg, _ = _twat_video()
        info = ffmpeg.media_info(path, need_duration=True)
        tail = f"--{int(info.require_duration() + 0.5)}s-{info.fps:.2f}f" if info.fps > 0 else ""
        return f"{info.width}x{info.height}--", tail
    if suffix not in IMAGE_SUFFIXES:
        msg = f"Unsupported media file type: {suffix or 'none'}"
        raise ValueError(msg)
    with Image.open(path) as image:
        return f"{image.width}x{image.height}--", ""


def _words(text: str) -> str:
    """Reduce untrusted model text to a few ASCII words joined by hyphens."""
    from slugify import slugify

    words = "-".join(slugify(text).split("-")[:MAX_WORDS])[:MAX_WORDS_LENGTH].strip("-")
    if not words:
        msg = "The model returned no words to use in a file name. The request may have been billed."
        raise LLMError(msg)
    return words


def _saved_reply(path: Path, model_ids: Sequence[str] | None) -> Path:
    """Where the reply for this exact file, model and prompt is kept until the rename."""
    status = path.stat()
    key = [str(_location(path)), status.st_size, status.st_mtime_ns, list(model_ids or ()), NAMING_PROMPT]
    return llm.user_dir() / "twat-llm-names" / f"{sha256(json.dumps(key).encode()).hexdigest()}.txt"


def _naming_words(path: Path, model_ids: Sequence[str] | None, saved: Path, *, reuse: bool) -> str:
    if reuse:
        with suppress(OSError, ValueError, LLMError):  # missing or damaged
            return _words(saved.read_text(encoding="utf-8"))
    words = _words(describe_media(path, NAMING_PROMPT, model_ids=model_ids))
    try:
        with atomic_output(saved, overwrite=True) as temp:
            temp.write_text(words, encoding="utf-8")
    except OSError as exc:
        print(f"Warning: cannot save the description, so --apply will ask again: {exc}", file=sys.stderr)
    return words


def _move(source: Path, target: Path) -> None:
    """Rename without ever replacing a file that appeared in the meantime."""
    if os.name == "nt":
        os.rename(source, target)  # refuses an existing target
        return
    # POSIX rename replaces silently, so claim the name first and replace only our own empty file.
    handle = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.rename(source, target)
    except BaseException:
        with suppress(OSError):
            if os.path.samestat(os.fstat(handle), target.lstat()):
                target.unlink()
        raise
    finally:
        os.close(handle)


def _location(path: Path) -> Path:
    """One spelling per directory entry. A link stays distinct from its target."""
    return path.parent.resolve() / path.name


def _place(path: Path, stem: str, claimed: set[str], *, apply: bool) -> Path:
    """Pick the first free name and, with `apply`, move the file there."""
    for number in count():
        target = path.with_name(f"{stem}-{number}{path.suffix}" if number else f"{stem}{path.suffix}")
        if target.name == path.name:
            break
        key = str(_location(target)).casefold()
        if key in claimed or os.path.lexists(target):
            continue
        if apply:
            try:
                _move(path, target)
            except FileExistsError:
                continue
        claimed.add(key)
        break
    return target


def _find_media(paths: Iterable[str | Path]) -> list[Path]:
    """Expand folders, one level deep, and list each file once."""
    found: dict[Path, Path] = {}
    for item in paths:
        path = Path(item).expanduser()
        for file in sorted(path.iterdir()) if path.is_dir() else [path]:
            if file is not path:
                if file.name.startswith(".") or file.suffix.lower() not in IMAGE_SUFFIXES | VIDEO_SUFFIXES:
                    continue
                if file.is_symlink():
                    print(f"Skipped symbolic link: {file}", file=sys.stderr)
                    continue
                if not file.is_file():
                    continue
            found.setdefault(_location(file), file)
    if not found:
        msg = "No images or videos to rename"
        raise ValueError(msg)
    return list(found.values())


def rename_media(paths: Iterable[str | Path], *, model_ids: Sequence[str] | None = None, apply: bool = False) -> None:
    """Print a descriptive new name for each file, and rename the files with `apply`.

    Names look like `640x480--red-car-photo.jpg` or `1920x1080--red-car-photo--12s-25.00f.mp4`.
    A preview always asks the model. `apply` reuses the reply for a previewed file that has not
    changed. Existing files are never replaced. A failed file does not stop the others, but the
    call then ends with a RuntimeError.
    """
    files = _find_media(paths)
    # Names that become free on the way stay taken, so that `apply` gives the previewed names.
    claimed = {str(_location(file)).casefold() for file in files}
    failures = 0
    for path in files:
        try:
            head, tail = _name_parts(path)  # an unreadable file must not cost a model call
            saved = _saved_reply(path, model_ids)
            words = _naming_words(path, model_ids, saved, reuse=apply)
            target = _place(path, f"{head}{words}{tail}", claimed, apply=apply)
        except Exception as exc:
            failures += 1
            print(f"Failed: {path}: {exc}", file=sys.stderr)
            continue
        print(f"{path} -> {target.name}", flush=True)
        if apply:
            with suppress(OSError):
                saved.unlink(missing_ok=True)
    if not apply:
        print("Preview only. Add --apply to rename the files.", file=sys.stderr)
    if failures:
        msg = f"{failures} of {len(files)} files failed"
        raise RuntimeError(msg)
