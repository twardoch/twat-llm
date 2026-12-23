# this_file: tests/test_mallmo.py
"""Test suite for twat_llm.mallmo."""

import socket
from collections.abc import Iterator
import httpx
import pytest
from llm.default_plugins.openai_models import Chat, Completion, Responses
from llm.errors import NeedsKeyException
from llm.parts import StreamEvent
from openai import DefaultHttpxClient
from unittest.mock import patch, MagicMock
from pathlib import Path
import io

from PIL import Image
import llm  # Import the llm module itself for llm.Attachment and llm.UnknownModelError

# Module to test
from twat_llm import mallmo  # Assuming mallmo is now part of twat_llm package
from twat_llm.mallmo import (
    LLMError,
    MediaProcessingError,
    ModelInvocationError,
    BatchProcessingError,
    _resize_image,
    # _extract_middle_frame, # Removed as part of cv2 dependency removal
    _prepare_media,
    _try_model,
    _process_step,
    ask,
    ask_chain,
    ask_batch,
    cli,
)

# A known good small PNG (1x1 pixel, black) as bytes
# (base64: iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=)
BLACK_PIXEL_PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x04\x00\x00\x00\xb5\x1c\x0c\x02\x00\x00\x00\x0bIDAT\x08\x99c`\x00\x00\x00\x06\x00\x01\x00\x00 \xae\xce\xbf\x00\x00\x00\x00IEND\xaeB`\x82"

# --- Test Helper Functions ---


def test_resize_image():
    """Test image resizing functionality."""
    # Create a dummy PIL Image object
    img = Image.new("RGB", (100, 100), color="red")
    resized_bytes = _resize_image(img, max_size=(50, 50))
    assert isinstance(resized_bytes, bytes)
    # Further checks could involve decoding the bytes and checking dimensions
    # For simplicity, we're just checking if it returns bytes.

    # Test with RGBA image
    img_rgba = Image.new("RGBA", (100, 100), color=(255, 0, 0, 128))
    resized_bytes_rgba = _resize_image(img_rgba, max_size=(50, 50))
    assert isinstance(resized_bytes_rgba, bytes)
    # Check if it converted to RGB (JPEG doesn't support alpha)
    img_from_bytes = Image.open(io.BytesIO(resized_bytes_rgba))
    assert img_from_bytes.mode == "RGB"


def test_ask_sends_turned_photo_upright(tmp_path: Path) -> None:
    exif = Image.Exif()
    exif[0x0112] = 6
    path = tmp_path / "a.jpg"
    Image.new("RGB", (64, 48)).save(path, exif=exif)
    with Image.open(io.BytesIO(_prepare_media(path))) as sent:
        assert sent.size == (48, 64)


# Tests for _extract_middle_frame removed as the function itself was removed.
# - test_extract_middle_frame_success
# - test_extract_middle_frame_open_fail
# - test_extract_middle_frame_read_fail


@patch("twat_llm.mallmo.Image.open")
@patch("twat_llm.mallmo._resize_image")
def test_prepare_media_image(mock_resize, mock_image_open):
    """Test preparing an image file."""
    mock_img_instance = MagicMock(spec=Image.Image)
    mock_img_instance.mode = "RGB"
    mock_image_open.return_value = mock_img_instance
    mock_resize.return_value = b"resized_image_bytes"

    result = _prepare_media(Path("test.jpg"))
    assert result == b"resized_image_bytes"
    mock_image_open.assert_called_once_with(Path("test.jpg"))
    mock_resize.assert_called_once_with(mock_img_instance)


def test_prepare_media_video_unsupported():
    """Test that _prepare_media raises an error for video files (no longer supported)."""
    with pytest.raises(
        MediaProcessingError,
        match=r"Video file type \(\.mp4\) processing is not supported in this version\. Please provide an image file\.",
    ):
        _prepare_media(Path("test.mp4"))


def test_prepare_media_unsupported_type():
    """Test preparing an unsupported file type."""
    with pytest.raises(MediaProcessingError, match=r"Unsupported media file type: \.txt"):
        _prepare_media(Path("test.txt"))


@patch("pathlib.Path.is_file", return_value=False)
@patch("twat_llm.mallmo.Image.open", side_effect=FileNotFoundError("File not found"))
def test_prepare_media_file_not_found(mock_image_open, mock_is_file):
    """Test preparing a non-existent file."""
    with pytest.raises(MediaProcessingError, match="Media file not found"):
        _prepare_media(Path("nonexistent.jpg"))


# --- Test Core LLM Interaction ---


@patch("twat_llm.mallmo.llm.get_model")
def test_try_model_success(mock_get_model):
    """Test successful model invocation."""
    mock_llm_model_instance = MagicMock(spec=llm.Model)
    mock_response = MagicMock(spec=llm.Response)
    mock_response.text.return_value = "Successful response"
    mock_llm_model_instance.prompt.return_value = mock_response
    mock_get_model.return_value = mock_llm_model_instance

    result = _try_model("Test prompt", "test-model")
    assert result == "Successful response"
    mock_get_model.assert_called_once_with("test-model")
    mock_llm_model_instance.prompt.assert_called_once_with("Test prompt", attachments=None)


@patch("twat_llm.mallmo.llm.get_model")
def test_try_model_failure_unknown_model(mock_get_model):
    """Test model invocation failure due to unknown model."""
    mock_get_model.side_effect = llm.UnknownModelError("Model not found")
    with pytest.raises(ModelInvocationError, match="Unknown model: test-model"):
        _try_model("Test prompt", "test-model")


@patch("twat_llm.mallmo.llm.get_model")
def test_try_model_failure_prompt_error(mock_get_model):
    """Test model invocation failure during prompt execution."""
    mock_llm_model_instance = MagicMock(spec=llm.Model)
    mock_llm_model_instance.prompt.side_effect = Exception("Prompt error")
    mock_get_model.return_value = mock_llm_model_instance

    with pytest.raises(ModelInvocationError, match="may have been billed"):
        _try_model("Test prompt", "test-model")


@patch("twat_llm.mallmo.llm.get_model")
def test_try_model_multimodal_check(mock_get_model):
    """Test model invocation with multimodal check."""
    mock_llm_model_instance = MagicMock(spec=llm.Model)
    mock_llm_model_instance.attachment_types = {"image/png"}
    mock_get_model.return_value = mock_llm_model_instance

    mock_attachment = llm.Attachment(type="image/jpeg", content=b"jpeg")

    with pytest.raises(
        ModelInvocationError,
        match="Model test-model does not support multimodal inputs",
    ):
        _try_model("Test prompt", "test-model", attachments=[mock_attachment])


@patch("twat_llm.mallmo._try_model")
def test_ask_success(mock_try_model):
    """Test ask function with a single successful model."""
    mock_try_model.return_value = "LLM response"
    result = ask("Hello", model_ids=["model1"])
    assert result == "LLM response"
    mock_try_model.assert_called_once_with("Hello", "model1", None)


@pytest.mark.parametrize("base", [Chat, Completion, Responses])
def test_openai_client_retries_disabled_for_this_call_only(base: type) -> None:
    class Plugin(base):
        pass

    model = Plugin("offline", key="fake")
    original = model.get_client
    with (
        patch("llm.get_model", return_value=model) as get_model,
        patch.object(DefaultHttpxClient, "send", side_effect=httpx.ReadTimeout("timeout")) as send,
        patch("time.sleep"),
        pytest.raises(ModelInvocationError, match="may have been billed"),
    ):
        ask("hi", model_ids=["first", "second"])
    assert [call.args[0].method for call in send.call_args_list] == ["POST"]
    get_model.assert_called_once_with("first")
    assert model.get_client == original


def test_wrapped_connection_refusal_allows_fallback() -> None:
    error = httpx.ConnectError("unavailable")
    error.__cause__ = ConnectionRefusedError()
    second = MagicMock()
    second.prompt.return_value.text.return_value = "recovered"
    with (
        patch("llm.get_model", side_effect=[Chat("first", key="fake"), second]),
        patch.object(DefaultHttpxClient, "send", side_effect=error) as send,
    ):
        assert ask("hi", model_ids=["first", "second"]) == "recovered"
    send.assert_called_once()


def _rejection(status: int, method: str = "POST") -> httpx.HTTPStatusError:
    return httpx.HTTPStatusError(
        "rejected", request=httpx.Request(method, "https://example.invalid"), response=httpx.Response(status)
    )


class ResponseError(Exception):
    def __init__(self, request: httpx.Request | None = None) -> None:
        self.response = httpx.Response(429, request=request)


@pytest.mark.parametrize("base", [llm.Model, Chat])
@pytest.mark.parametrize("failure", ["429", "refused"])
def test_failed_post_poll_stops_after_acceptance(failure: str, base: type) -> None:
    requests: list[tuple[str, str]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, request.url.path))
        if request.url.path == "/start":
            return httpx.Response(202, request=request)
        if request.url.path == "/poll":
            if failure == "refused":
                raise httpx.ConnectError(failure, request=request) from ConnectionRefusedError()
            return httpx.Response(429, request=request)
        return httpx.Response(200, request=request, text="second reply")

    transport = httpx.MockTransport(handle)

    def post(path: str) -> httpx.Response:
        request = httpx.Request("POST", f"https://example.invalid/{path}")
        return transport.handle_request(request).raise_for_status()

    class PollingModel(base):
        model_id = "first"

        def __init__(self) -> None:
            if base is Chat:
                super().__init__("first", key="fake")

        def execute(self, *args: object, **kwargs: object) -> Iterator[str]:
            post("start")
            yield post("poll").text

    class SecondModel(llm.Model):
        model_id = "second"

        def execute(self, *args: object, **kwargs: object) -> Iterator[str]:
            yield post("second").text

    with patch("llm.get_model", side_effect=[PollingModel(), SecondModel()]) as get_model:
        with pytest.raises(ModelInvocationError, match="may have been billed"):
            ask("bill once", model_ids=["first", "second"])
        get_model.assert_called_once_with("first")
    assert requests == [("POST", "/start"), ("POST", "/poll")]


@pytest.mark.parametrize("wrapped", [False, True])
def test_refused_poll_does_not_allow_fallback(wrapped: bool) -> None:
    error = httpx.ConnectError("unavailable", request=httpx.Request("GET", "https://example.invalid"))
    error.__cause__ = ConnectionRefusedError()
    if wrapped:
        outer = httpx.ConnectError("wrapped")
        outer.__cause__ = error
        error = outer
    with patch("llm.get_model") as get_model:
        get_model.return_value.prompt.side_effect = error
        with pytest.raises(ModelInvocationError, match="may have been billed"):
            ask("hi", model_ids=["first", "second"])
        get_model.assert_called_once_with("first")


@pytest.mark.parametrize(
    ("chunk", "error"),
    [
        (None, _rejection(401, "GET")),
        (None, _rejection(429, "GET")),
        (None, _rejection(401)),
        (None, _rejection(429)),
        (None, ConnectionRefusedError()),
        (None, socket.gaierror()),
        (None, ResponseError()),
        ("partial", _rejection(429, "GET")),
        ("partial", _rejection(401)),
        ("partial", ConnectionRefusedError()),
        ("partial", socket.gaierror()),
        ("partial", NeedsKeyException()),
        ("partial", llm.UnknownModelError()),
        (StreamEvent(type="tool_call_name", chunk="lookup"), _rejection(429)),
    ],
)
def test_unproven_rejection_stops(chunk: str | StreamEvent | None, error: Exception) -> None:
    class StreamingModel(llm.Model):
        model_id = "first"

        def execute(self, *args: object, **kwargs: object) -> Iterator[str | StreamEvent]:
            if chunk is not None:
                yield chunk
            raise error

    with patch("llm.get_model", return_value=StreamingModel()) as get_model:
        with pytest.raises(ModelInvocationError, match="may have been billed"):
            ask("bill once", model_ids=["first", "second"])
        get_model.assert_called_once_with("first")


@pytest.mark.parametrize(
    "error",
    [
        NeedsKeyException(),
        ConnectionRefusedError(),
        socket.gaierror(),
        _rejection(401),
        _rejection(429),
        ResponseError(),
        ResponseError(httpx.Request("POST", "https://example.invalid")),
    ],
)
def test_ask_fallback(error: Exception) -> None:
    model = MagicMock(spec=llm.Model) if isinstance(error, NeedsKeyException) else Chat("offline", key="fake")
    with patch("llm.get_model", return_value=model) as get_model, patch.object(model, "prompt") as prompt:
        prompt.return_value.text.side_effect = [error, "recovered"]
        assert ask("hi", model_ids=["first", "second"]) == "recovered"
        assert [call.args[0] for call in get_model.call_args_list] == ["first", "second"]


@patch("llm.get_model", side_effect=llm.UnknownModelError("unknown"))
def test_ask_all_models_fail(get_model: MagicMock) -> None:
    with pytest.raises(LLMError, match="All models failed"):
        ask("hi", model_ids=["first", "second"])
    assert get_model.call_count == 2


@pytest.mark.parametrize("error", [TimeoutError(), httpx.ReadError("broken"), _rejection(500), RuntimeError("429")])
@pytest.mark.parametrize("mode", ["ask", "batch", "chain"])
def test_uncertain_submission_stops(mode: str, error: Exception) -> None:
    with patch("llm.get_model") as get_model, patch("twat_llm.mallmo.ProcessPoolExecutor") as pool:
        pool.return_value.__enter__.return_value.map.side_effect = map
        model = get_model.return_value
        model.prompt.return_value.text.side_effect = error
        with pytest.raises(LLMError, match="may have been billed"):
            if mode == "batch":
                ask_batch(["hi"])
            elif mode == "chain":
                ask_chain("hi", ["first", "second"])
            else:
                ask("hi")
        model.prompt.assert_called_once()
        get_model.assert_called_once()


@patch("llm.get_model")
def test_ask_with_media(get_model: MagicMock, tmp_path: Path) -> None:
    image = tmp_path / "small.png"
    Image.new("RGB", (4, 4)).save(image)
    model = MagicMock(spec_set=llm.Model)
    model.attachment_types = {"image/jpeg"}
    model.prompt.return_value.text.return_value = "Image response"
    get_model.return_value = model
    assert ask("Describe", media_paths=[image]) == "Image response"
    [attachment] = model.prompt.call_args.kwargs["attachments"]
    assert isinstance(attachment, llm.Attachment)
    assert attachment.type == "image/jpeg"
    assert Image.open(io.BytesIO(attachment.content)).format == "JPEG"


def test_process_step_string():
    """Test _process_step with a string (prompt)."""
    with patch("twat_llm.mallmo.ask", return_value="Processed: Hello") as mock_ask_func:
        result = _process_step("Hello", "initial_data")
        assert result == "Processed: Hello"
        mock_ask_func.assert_called_once_with(prompt="Hello", data="initial_data")


def test_process_step_function():
    """Test _process_step with a callable."""
    mock_func = MagicMock(return_value="Function output")
    result = _process_step(mock_func, "initial_data")
    assert result == "Function output"
    mock_func.assert_called_once_with("initial_data")


def test_process_step_tuple():
    """Test _process_step with a tuple (processor, kwargs)."""
    mock_func = MagicMock(return_value="Function output with kwargs")
    kwargs = {"key": "value"}
    result = _process_step((mock_func, kwargs), "initial_data")
    assert result == "Function output with kwargs"
    mock_func.assert_called_once_with("initial_data", key="value")


def test_process_step_invalid_type():
    """Test _process_step with an invalid type."""
    with pytest.raises(TypeError, match="Step must be a string, function, or a 1-2 element tuple"):
        _process_step(123, "initial_data")  # type: ignore


def test_process_step_invalid_tuple_format():
    """Test _process_step with an invalid tuple format."""
    with pytest.raises(TypeError, match="Optional second element in step tuple must be a dictionary"):
        _process_step(("prompt", "not_a_dict"), "initial_data")  # type: ignore


def test_ask_chain_simple():
    """Test ask_chain with simple string prompts."""
    with patch("twat_llm.mallmo.ask") as mock_ask_func:

        def side_effect_func(prompt, data, **kwargs):  # Add **kwargs to match 'ask' signature
            return f"{prompt} processed with {data}"

        mock_ask_func.side_effect = side_effect_func

        steps = ["Step1", "Step2"]
        result = ask_chain("Initial", steps)
        assert result == "Step2 processed with Step1 processed with Initial"
        assert mock_ask_func.call_count == 2
        mock_ask_func.assert_any_call(prompt="Step1", data="Initial")
        mock_ask_func.assert_any_call(prompt="Step2", data="Step1 processed with Initial")


@patch("twat_llm.mallmo.ProcessPoolExecutor")
def test_ask_batch_success(mock_process_pool_executor):
    """Test ask_batch successful processing."""
    prompts = ["prompt1", "prompt2"]
    expected_responses = ["response1", "response2"]

    mock_executor_instance = MagicMock()
    mock_executor_instance.map.return_value = iter(expected_responses)  # map returns an iterator
    mock_process_pool_executor.return_value.__enter__.return_value = mock_executor_instance

    responses = ask_batch(prompts, model_ids=["test-model"])

    assert responses == expected_responses
    mock_executor_instance.map.assert_called_once()
    # Check arguments passed to map
    map_args = mock_executor_instance.map.call_args[0]
    assert map_args[0] == mallmo._process_single_prompt_for_batch
    # Convert generator to list for comparison
    assert list(map_args[1]) == [
        ("prompt1", ["test-model"]),
        ("prompt2", ["test-model"]),
    ]


def test_ask_batch_empty_prompts():
    """Test ask_batch with no prompts."""
    responses = ask_batch([])
    assert responses == []


@patch("twat_llm.mallmo.ProcessPoolExecutor")
def test_ask_batch_processing_error_in_worker(mock_process_pool_executor):
    """Test ask_batch when a worker in ProcessPoolExecutor raises an error."""
    prompts = ["prompt1", "prompt2"]

    mock_executor_instance = MagicMock()

    # Simulate one of the map calls raising an exception
    def map_side_effect(func, iterables):
        results = []
        for item in iterables:
            if item[0] == "prompt2":  # Let's say processing prompt2 fails
                msg = "Worker failed"
                raise ValueError(msg)
            results.append(f"processed_{item[0]}")
        return iter(results)

    mock_executor_instance.map.side_effect = BatchProcessingError("Worker failed")  # More direct way to test this
    mock_process_pool_executor.return_value.__enter__.return_value = mock_executor_instance

    with pytest.raises(BatchProcessingError, match="Batch processing failed: Worker failed"):
        ask_batch(prompts, model_ids=["test-model"])


# --- CLI Tests ---


@patch("twat_llm.mallmo.ask")
@patch("sys.exit")  # Patch sys.exit
def test_cli_simple_prompt(mock_exit, mock_ask_func, capsys):
    """Test CLI with a simple prompt."""
    mock_ask_func.return_value = "CLI response"
    cli(prompt="Hello CLI", model="test-cli-model")
    captured = capsys.readouterr()
    assert "CLI response" in captured.out
    mock_ask_func.assert_called_once_with("Hello CLI", data=None, model_ids=["test-cli-model"], media_paths=None)
    mock_exit.assert_not_called()  # Should not exit if successful


@patch("twat_llm.mallmo.ask_batch")
@patch("sys.exit")  # Patch sys.exit
def test_cli_batch_prompt_file(mock_exit, mock_ask_batch, capsys, tmp_path):
    """Test CLI with batch prompts from a file."""
    prompt_file = tmp_path / "prompts.txt"
    prompt_file.write_text("Prompt 1\nPrompt 2")

    mock_ask_batch.return_value = ["Response 1", "Response 2"]

    cli(batch_prompts_file=str(prompt_file), model="test-batch-model")

    captured = capsys.readouterr()
    assert "Processing 2 prompts in batch mode..." in captured.out
    assert "Response for prompt 1:\nResponse 1" in captured.out
    assert "Response for prompt 2:\nResponse 2" in captured.out
    mock_ask_batch.assert_called_once_with(["Prompt 1", "Prompt 2"], model_ids=["test-batch-model"], num_processes=None)


@patch("twat_llm.mallmo.ask_batch")
@patch("sys.exit")  # Patch sys.exit
def test_cli_batch_prompt_output_file(mock_exit, mock_ask_batch, tmp_path, capsys):
    """Test CLI with batch prompts and output to a file."""
    prompt_file = tmp_path / "prompts.txt"
    prompt_file.write_text("Prompt 1\nPrompt 2")
    output_file_path = tmp_path / "output.txt"

    mock_ask_batch.return_value = ["Response 1", "Response 2"]

    # Capture print statements to stdout for verification
    with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
        cli(batch_prompts_file=str(prompt_file), output_file=str(output_file_path))

    mock_ask_batch.assert_called_once_with(["Prompt 1", "Prompt 2"], model_ids=None, num_processes=None)
    assert output_file_path.read_text() == "Response 1\nResponse 2\n"
    assert f"Batch output written to {output_file_path!s}" in mock_stdout.getvalue()
    mock_exit.assert_not_called()


@patch("sys.exit")  # Patch sys.exit
def test_cli_no_prompt_or_batch_file(mock_exit, capsys):
    """Test CLI when neither prompt nor batch_prompts_file is provided."""
    cli()  # Call with no arguments
    captured = capsys.readouterr()
    assert "Error: You must provide a 'prompt' or use '--batch_prompts_file'." in captured.err
    mock_exit.assert_called_once_with(1)


@patch("twat_llm.mallmo.ask", side_effect=LLMError("Test LLM Error"))
@patch("sys.exit")  # Patch sys.exit
def test_cli_llm_error(mock_exit, mock_ask, capsys):
    """Test CLI handling of LLMError."""
    cli(prompt="test")
    captured = capsys.readouterr()
    assert "LLM Error: Test LLM Error" in captured.err
    mock_exit.assert_called_once_with(1)


@patch("pathlib.Path.read_text")
@patch("twat_llm.mallmo.ask_batch")
@patch("sys.exit")  # Patch sys.exit
def test_cli_batch_file_read_error(mock_exit, mock_ask_batch, mock_file_open, capsys):
    """Test CLI with batch prompts file that causes a read error."""
    mock_file_open.side_effect = OSError("Cannot read file")
    cli(batch_prompts_file="nonexistent_or_unreadable.txt")
    captured = capsys.readouterr()
    assert "Error reading batch prompts file" in captured.err
    mock_ask_batch.assert_not_called()
    mock_exit.assert_called_once_with(1)


@patch("twat_llm.mallmo.ask_batch")
@patch("sys.exit")  # Patch sys.exit
def test_cli_batch_empty_file(mock_exit, mock_ask_batch, capsys, tmp_path):
    """Test CLI with an empty batch prompts file."""
    prompt_file = tmp_path / "empty_prompts.txt"
    prompt_file.write_text("")  # Empty file

    # The cli function exits with 0 if the batch file is empty but valid.
    cli(batch_prompts_file=str(prompt_file))
    captured = capsys.readouterr()
    assert "No prompts found in batch file." in captured.err
    mock_ask_batch.assert_not_called()
    mock_exit.assert_called_once_with(0)


@pytest.mark.parametrize("alias", ["same", "hardlink", "existing"])
def test_legacy_batch_preflight(alias: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows expands ~ from this
    source = tmp_path / "123"
    source.write_text("prompt")
    target = tmp_path / "answer"
    if alias == "hardlink":
        target.hardlink_to(source)
    elif alias == "same":
        target = source
    else:
        target.write_text("original")
    with patch("twat_llm.mallmo.ask_batch") as batch, pytest.raises(SystemExit) as exc:
        cli(batch_prompts_file=str(source), output_file=f"~/{target.name}", overwrite=alias != "existing")
    assert exc.value.code == 1
    batch.assert_not_called()
    assert source.read_text() == "prompt"
