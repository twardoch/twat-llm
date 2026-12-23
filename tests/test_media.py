# this_file: tests/test_media.py
"""Describe and rename through the real command line, `ask` and FFmpeg, with a fake model."""

import io
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import llm
import pytest
from PIL import Image

from twat_llm import LLMError, describe_media, media, rename_media
from twat_llm.__main__ import main

Cli = Callable[..., tuple[int, str, str]]


class FakeModel:
    """Answer in turn from `replies`, repeating the last one. An exception is raised instead."""

    attachment_types = frozenset({"image/jpeg"})

    def __init__(self) -> None:
        self.replies: list[Any] = ["Red car, bright, photo"]
        self.prompts: list[str] = []
        self.pictures: list[tuple[int, int]] = []
        self.requested: list[str] = []

    def get(self, model_id: str) -> "FakeModel":
        self.requested.append(model_id)
        return self

    def prompt(self, prompt: str, attachments: list[llm.Attachment]) -> Any:
        self.prompts.append(prompt)
        with Image.open(io.BytesIO(attachments[0].content)) as image:
            self.pictures.append(image.size)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(stream_events=lambda: iter([reply]), text=lambda: reply)


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> FakeModel:
    fake = FakeModel()
    monkeypatch.setattr(llm, "get_model", fake.get)
    return fake


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "media"
    path.mkdir()
    return path


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Cli:
    def run(*args: object) -> tuple[int, str, str]:
        monkeypatch.setattr(sys, "argv", ["twat-llm", *map(str, args)])
        code = 0
        try:
            main()
        except SystemExit as exc:
            code = int(exc.code or 0)
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def picture(path: Path, color: str = "red", size: tuple[int, int] = (64, 48)) -> Path:
    Image.new("RGB", size, color).save(path)
    return path


def video(path: Path, *, shape: str = "1", rotate: bool = False) -> Path:
    """One second each of red, green and blue."""
    colors = [f"color={name}:s=72x56:r=10:d=1" for name in ("red", "lime", "blue")]
    inputs = [arg for color in colors for arg in ("-f", "lavfi", "-i", color)]
    encoded = path.with_name(f"flat-{path.name}") if rotate else path
    command = ["ffmpeg", "-v", "error", *inputs, "-filter_complex", f"concat=n=3,setsar={shape}"]
    subprocess.run([*command, "-c:v", "mpeg4", "-q:v", "2", str(encoded)], check=True)
    if rotate:
        turn = ["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", str(encoded), "-c", "copy", str(path)]
        subprocess.run(turn, check=True)
        encoded.unlink()
    return path


def names(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def test_describe_image_prints_reply(folder: Path, model: FakeModel, cli: Cli) -> None:
    model.replies = [" A red car.\n"]
    code, out, _ = cli("describe", picture(folder / "a.png"), "--model=chosen", "--prompt=What?")
    assert (code, out) == (0, "A red car.\n")
    assert (model.requested, model.prompts) == (["chosen"], ["What?"])


@pytest.mark.parametrize(
    ("shape", "rotate", "sent"),
    [("1", False, (72, 56)), ("2/1", False, (72, 28)), ("1/2", False, (36, 56)), ("2/1", True, (28, 72))],
)
def test_describe_video_sends_middle_frame_with_display_shape(
    *, shape: str, rotate: bool, sent: tuple[int, int], folder: Path, model: FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    colors = []

    def record(prompt: str, attachments: list[llm.Attachment]) -> Any:
        with Image.open(io.BytesIO(attachments[0].content)) as image:
            colors.append(image.getpixel((image.width // 2, image.height // 2)))
        return FakeModel.prompt(model, prompt, attachments)

    monkeypatch.setattr(model, "prompt", record)
    describe_media(video(folder / "clip.mp4", shape=shape, rotate=rotate))
    assert model.pictures == [sent]
    red, green, blue = colors[0]
    assert green > 200 > max(red, blue), "the green second is the middle one"
    assert names(folder) == ["clip.mp4"]


@pytest.mark.parametrize("command", ["describe", "rename"])
def test_no_second_model_when_first_request_may_be_billed(
    command: str, folder: Path, model: FakeModel, cli: Cli
) -> None:
    model.replies = [TimeoutError("late")]
    code, out, err = cli(command, picture(folder / "a.png"))
    assert (code, out) == (1, "")
    assert "may have been billed" in err
    assert len(model.requested) == 1
    assert names(folder) == ["a.png"]


def test_describe_when_reply_empty_then_error(folder: Path, model: FakeModel) -> None:
    model.replies = [" \n"]
    with pytest.raises(LLMError, match="empty description"):
        describe_media(picture(folder / "a.png"))


@pytest.mark.parametrize("command", ["describe", "rename"])
def test_video_without_extra_names_it(
    command: str, folder: Path, model: FakeModel, cli: Cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "twat_video", None)
    clip = folder / "clip.mp4"
    clip.touch()
    code, _, err = cli(command, clip)
    assert code == 1
    assert "uv pip install 'twat-llm[video]'" in err
    assert model.requested == []


def test_preview_then_apply_pays_once_and_keeps_names(folder: Path, model: FakeModel, cli: Cli) -> None:
    # The first file gives up the name that the others want. The preview must already allow for that.
    picture(folder / "64x48--red-car-bright-photo.png")
    for name in ("b.png", "c.PNG"):
        picture(folder / name)
    video(folder / "clip.mp4")
    before = names(folder)
    model.replies = ["Blue sky", "Red car, bright, photo"]

    code, preview, err = cli("rename", folder, "--apply=false")
    assert code == 0
    assert "Preview only" in err
    assert names(folder) == before
    assert [line.split(" -> ")[1] for line in preview.splitlines()] == [
        "64x48--blue-sky.png",
        "64x48--red-car-bright-photo-1.png",
        "64x48--red-car-bright-photo-2.PNG",
        "72x56--red-car-bright-photo--3s-10.00f.mp4",
    ]
    assert len(model.prompts) == 4

    code, applied, _ = cli("rename", folder, "--apply")
    assert (code, applied) == (0, preview)
    assert len(model.prompts) == 4, "apply must not ask again"
    assert names(folder) == sorted(line.split(" -> ")[1] for line in preview.splitlines())
    assert list((llm.user_dir() / "twat-llm-names").iterdir()) == []


def test_apply_asks_again_when_file_or_model_changed(folder: Path, model: FakeModel, cli: Cli) -> None:
    file = picture(folder / "a.png")
    cli("rename", file)
    cli("rename", file, "--model=other")
    assert len(model.prompts) == 2
    picture(file, size=(80, 60))
    code, out, _ = cli("rename", file, "--apply", "--model=other")
    assert code == 0
    assert len(model.prompts) == 3
    assert out.endswith("-> 80x60--red-car-bright-photo.png\n")


def test_apply_when_saved_reply_damaged_then_asks_again(folder: Path, model: FakeModel, cli: Cli) -> None:
    file = picture(folder / "a.png")
    cli("rename", file)
    [saved] = (llm.user_dir() / "twat-llm-names").iterdir()
    saved.write_bytes(b"\xff../..")
    assert cli("rename", file, "--apply")[0] == 0
    assert len(model.prompts) == 2
    assert names(folder) == ["64x48--red-car-bright-photo.png"]


def test_rename_when_reply_cannot_be_saved_then_warns(folder: Path, model: FakeModel, cli: Cli) -> None:
    (llm.user_dir() / "twat-llm-names").write_text("in the way")
    code, _, err = cli("rename", picture(folder / "a.png"), "--apply")
    assert code == 0
    assert "Warning: cannot save the description" in err
    assert names(folder) == ["64x48--red-car-bright-photo.png"]


def test_failed_files_do_not_stop_the_others(folder: Path, model: FakeModel, cli: Cli) -> None:
    (folder / "a.png").write_text("not an image")
    for name in ("b.png", "c.png"):
        picture(folder / name)
    (folder / "notes.txt").write_text("text")
    model.replies = ["...", "Green tree"]
    code, out, err = cli("rename", folder, folder / "missing.png", folder / "notes.txt", "--apply")
    assert code == 1
    assert "4 of 5 files failed" in err
    assert [line for line in err.splitlines() if "no words" in line and "b.png" in line]
    assert out.endswith("c.png -> 64x48--green-tree.png\n")
    assert names(folder) == ["64x48--green-tree.png", "a.png", "b.png", "notes.txt"]
    assert len(model.prompts) == 2, "unreadable files cost nothing"


def test_folder_scan_skips_links_hidden_and_other_files(folder: Path, model: FakeModel, cli: Cli) -> None:
    real = picture(folder.parent / "real.png")
    (folder / "link.png").symlink_to(real)
    picture(folder / ".hidden.png")
    (folder / "notes.txt").touch()
    (folder / "sub.png").mkdir()
    code, _, err = cli("rename", folder, "--apply")
    assert code == 1
    assert "Skipped symbolic link" in err
    assert "No images or videos" in err
    assert model.requested == []

    # A link named directly is renamed itself.
    assert cli("rename", folder / "link.png", "--apply")[0] == 0
    assert (folder / "64x48--red-car-bright-photo.png").is_symlink()
    assert real.is_file()


def test_link_and_its_target_keep_their_own_replies(folder: Path, model: FakeModel, cli: Cli) -> None:
    file = picture(folder / "a.png")
    link = folder / "b.png"
    link.symlink_to(file.name)
    model.replies = ["Red car", "Blue sky"]
    _, preview, _ = cli("rename", link, file)
    code, applied, _ = cli("rename", link, file, "--apply")
    assert (code, applied) == (0, preview)
    assert len(model.prompts) == 2


def test_same_file_given_twice_is_asked_once(
    folder: Path, model: FakeModel, cli: Cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(folder)
    picture(Path("1,2.png"))
    assert cli("rename", "1,2.png", folder, folder / ".." / "media" / "1,2.png", "--apply")[0] == 0
    assert len(model.prompts) == 1


def test_file_with_matching_name_is_kept(folder: Path, model: FakeModel, cli: Cli) -> None:
    file = picture(folder / "64x48--red-car-bright-photo.png")
    assert cli("rename", file, "--apply")[0] == 0
    assert names(folder) == [file.name]


def test_rename_never_replaces_file_that_appears_late(
    folder: Path, model: FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = picture(folder / "a.png")
    late = folder / "64x48--red-car-bright-photo.png"
    move = media._move

    def competing(source: Path, target: Path) -> None:
        late.write_text("other")
        move(source, target)

    monkeypatch.setattr(media, "_move", competing)
    rename_media([file], apply=True)
    assert late.read_text() == "other"
    assert names(folder) == [
        "64x48--red-car-bright-photo-1.png",
        "64x48--red-car-bright-photo.png",
    ]


def test_failed_rename_leaves_no_placeholder(folder: Path, model: FakeModel, monkeypatch: pytest.MonkeyPatch) -> None:
    file = picture(folder / "a.png")

    def refuse(*_: object) -> None:
        raise PermissionError

    monkeypatch.setattr(os, "rename", refuse)
    with pytest.raises(RuntimeError, match="1 of 1 files failed"):
        rename_media([file], apply=True)
    assert names(folder) == ["a.png"]


@pytest.mark.parametrize(
    ("reply", "words"),
    [
        ("../../etc/passwd\0\n\x1b[31m", "etc-passwd-31m"),
        ("..hidden", "hidden"),
        ("CON", "con"),
        ("C:\\Windows|*?", "c-windows"),
        ("Łódź café", "lodz-cafe"),
        ("one two three four five six seven", "one-two-three-four-five-six"),
        ("x" * 5000, "x" * 80),
    ],
)
def test_reply_becomes_safe_name(reply: str, words: str, folder: Path, model: FakeModel) -> None:
    model.replies = [reply]
    rename_media([picture(folder / "a.png")], apply=True)
    assert names(folder) == [f"64x48--{words}.png"]
