# this_file: src/twat_llm/media.py
"""Describe images and videos with a model, and name files after what they show."""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from contextlib import suppress
from hashlib import sha256
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

import llm
from PIL import Image, ImageOps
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


class _OutputLostError(RuntimeError):
    """Nobody can see the new names any more."""


def _input_path(path: str | Path) -> Path:
    if not str(path):
        msg = "Empty path. Is a shell variable unset?"
        raise ValueError(msg)
    return Path(path).expanduser()


def _require_content(path: Path) -> None:
    """Opening a named pipe would wait forever, and an empty file has nothing to show."""
    status = path.stat()
    if not stat.S_ISREG(status.st_mode):
        msg = f"Not a regular file: {path}"
        raise ValueError(msg)
    if not status.st_size:
        msg = f"Empty file, perhaps left by an interrupted rename: {path}"
        raise ValueError(msg)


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
    # The frame is named after the video, so a long name would not fit.
    video = Path(folder) / f"video{path.suffix}"
    try:
        video.symlink_to(path.resolve())
    except OSError:  # Windows may not permit links
        video = path
    # One evenly spaced sample is the middle frame. It seeks, so long videos stay fast.
    frame: Path = frames.sample_frames(video, folder, count=1)[0].outputs[0]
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
    source = _input_path(path)
    _require_content(source)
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
        upright = ImageOps.exif_transpose(image)
        return f"{upright.width}x{upright.height}--", ""


def _is_named(path: Path, head: str, tail: str) -> bool:
    """Whether the file already has a name of this kind, perhaps numbered, with the right size."""
    return re.fullmatch(rf"{re.escape(head)}[a-z0-9]+(-[a-z0-9]+)*{re.escape(tail)}(-\d+)?", path.stem) is not None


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
    key = [_entry(path), status.st_ino, status.st_size, status.st_mtime_ns, list(model_ids or ()), NAMING_PROMPT]
    return llm.user_dir() / "twat-llm-names" / f"{sha256(json.dumps(key).encode()).hexdigest()}.txt"


def _naming_words(path: Path, model_ids: Sequence[str] | None, saved: Path, *, reuse: bool) -> str:
    if reuse:
        with suppress(OSError, ValueError, LLMError):  # missing or damaged
            return _words(saved.read_text(encoding="utf-8"))
    words = _words(describe_media(path, NAMING_PROMPT, model_ids=model_ids))
    try:
        saved.parent.mkdir(exist_ok=True)
        saved.touch(mode=0o600)  # atomic_output keeps the mode of the file it replaces
        saved.chmod(0o600)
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


def _entry(path: Path) -> str:
    """The location as a key that treats names differing only in letter case as one."""
    return str(_location(path)).casefold()


def _same_entry(path: Path, target: Path) -> bool:
    """Whether the existing `target` is `path` in other letter case, not a separate hard link."""
    return (
        _entry(path) == _entry(target)
        and os.path.samestat(path.lstat(), target.lstat())
        and target.name not in os.listdir(target.parent)
    )


def _announce(path: Path, target: Path) -> None:
    """Show both names, escaping what the output cannot encode."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    line = f"{path} -> {target.name}".encode(encoding, "backslashreplace").decode(encoding)
    try:
        print(line, flush=True)
    except (OSError, ValueError) as exc:
        msg = f"Standard output is closed. Stopped before {path}"
        raise _OutputLostError(msg) from exc


def _place(path: Path, stem: str, claimed: set[str], *, apply: bool) -> None:
    """Pick the first free name, show it and, with `apply`, move the file there."""
    for number in count():
        target = path.with_name(f"{stem}-{number}{path.suffix}" if number else f"{stem}{path.suffix}")
        if target.name == path.name:
            _announce(path, target)
            return
        exists = os.path.lexists(target)
        respelled = exists and _same_entry(path, target)
        taken = exists or _entry(target) in claimed - {_entry(path)}
        if taken and not respelled:
            continue
        _announce(path, target)
        if apply:
            try:
                (os.rename if respelled else _move)(path, target)
            except FileExistsError:
                print(f"Name taken in the meantime: {target}", file=sys.stderr)
                continue
        claimed.add(_entry(target))
        return


def _identity(path: Path) -> tuple[object, ...]:
    """Recognize a file named twice, also in other letter case. Links with names of their own stay apart."""
    try:
        status = path.lstat()
    except OSError:
        return (path,)
    return status.st_dev, status.st_ino, _entry(path)


def _find_media(paths: Iterable[str | Path]) -> dict[Path, bool]:
    """Expand folders, one level deep. The value tells whether the file was named explicitly."""
    found: dict[tuple[object, ...], tuple[Path, bool]] = {}
    for path in [_input_path(item) for item in paths]:
        for file in sorted(path.iterdir()) if path.is_dir() else [path]:
            if file is not path:
                if file.name.startswith(".") or file.suffix.lower() not in IMAGE_SUFFIXES | VIDEO_SUFFIXES:
                    continue
                if file.is_symlink():
                    print(f"Skipped symbolic link: {file}", file=sys.stderr)
                    continue
                if not file.is_file():
                    continue
            key = _identity(file)
            if file is path or key not in found:
                found[key] = (file, file is path)
    if not found:
        msg = "No images or videos to rename"
        raise ValueError(msg)
    return dict(found.values())


def rename_media(paths: Iterable[str | Path], *, model_ids: Sequence[str] | None = None, apply: bool = False) -> None:
    """Print a descriptive new name for each file, and rename the files with `apply`.

    Names look like `640x480--red-car-photo.jpg` or `1920x1080--red-car-photo--12s-25.00f.mp4`.
    A preview always asks the model. `apply` reuses the reply for a previewed file that has not
    changed. Existing files are never replaced. Files found in a folder that already have such a
    name are left alone. A failed file does not stop the others, but the call then ends with a
    RuntimeError.
    """
    files = _find_media(paths)
    if sys.stdout is None or sys.stdout.closed:
        msg = "Standard output is closed, so the new names cannot be shown"
        raise _OutputLostError(msg)
    # Names that become free on the way stay taken, so that `apply` gives the previewed names.
    claimed = {_entry(file) for file in files}
    failures = 0
    for path, explicit in files.items():
        try:
            _require_content(path)
            head, tail = _name_parts(path)  # an unreadable file must not cost a model call
            if not explicit and _is_named(path, head, tail):
                print(f"Already named: {path}", file=sys.stderr)
                continue
            saved = _saved_reply(path, model_ids)
            words = _naming_words(path, model_ids, saved, reuse=apply)
            _place(path, f"{head}{words}{tail}", claimed, apply=apply)
        except _OutputLostError:
            raise
        except Exception as exc:
            failures += 1
            print(f"Failed: {path}: {exc}", file=sys.stderr)
            continue
        if apply:
            with suppress(OSError):
                saved.unlink(missing_ok=True)
    if not apply:
        print("Preview only. Add --apply to rename the files.", file=sys.stderr)
    if failures:
        msg = f"{failures} of {len(files)} files failed"
        raise RuntimeError(msg)
