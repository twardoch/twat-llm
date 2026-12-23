# `twat-llm`: LLM Integration for Python Applications

**`twat-llm`** owns text-heavy Large Language Model work in the [twat](https://github.com/twardoch/twat) ecosystem: prompts, chat-style calls, chains, batches, and text-centric multimodal analysis. Generated media belongs in `twat-genai`; deterministic text algorithms belong in `twat-text`.

## What is an LLM?

A **Large Language Model** (LLM) is an AI system trained on massive amounts of text that can read a question or instruction and write a coherent, context-aware reply. Well-known LLMs include OpenAI's GPT-4o, Anthropic's Claude, and Google's Gemini. This library uses Simon Willison's [`llm`](https://llm.datasette.io) library as the underlying engine, which supports dozens of providers through installable plugins.

When you send a prompt, `twat-llm`:

1. Optionally combines your instruction with data you supply.
1. Selects a model from a priority list. It can switch models only when the previous model could not have accepted the prompt.
1. Sends the request over HTTPS to the provider's API.
1. Returns the model's plain-text reply as a Python string.

`twat-llm` disables automatic SDK retries for models that use the OpenAI client bundled with `llm`, including subclasses. Other plugins may retry internally. If a plugin exposes no retry control, `twat-llm` cannot prevent those retries or guarantee a single charge.

## Who is `twat-llm` for?

This library is aimed at Python developers who need to:

- Interact with various LLMs through a unified and simplified interface.
- Enrich data by fetching and processing information from external APIs (e.g., professional profiles from Proxycurl, web search results from Brave Search).
- Implement complex workflows involving multiple LLM calls or a sequence of data processing steps.
- Handle media inputs (images, and videos by their middle frame) for multimodal LLMs.
- Ensure their applications are built with well-tested, type-checked, and maintainable code.

## Why is `twat-llm` useful?

`twat-llm` significantly reduces boilerplate and complexity when working with LLMs and external data by providing:

- **Simplified LLM Interaction:** Send a prompt with `mallmo.ask` and choose the order of fallback models.
- **Structured Data Processing:** A high-level interface (`process_data` with `ActionConfig`) for predefined tasks like person data enrichment and web search summarization.
- **External Service Integration:** Built-in support for services like Proxycurl (LinkedIn data) and Brave Search API, with LLM-powered summarization of their outputs.
- **Flexible Prompting & Chaining:** Support for direct prompting, incorporating external data into prompts, and chaining multiple LLM calls or Python functions for complex workflows (`mallmo.ask_chain`).
- **Efficient Batch Processing:** Capability to process multiple prompts in parallel for improved performance (`mallmo.ask_batch`).
- **Media Handling:** Utilities for processing and attaching images to LLM prompts.
- **Stable Text Adapter:** `summarize_text`, `rewrite_text`, `extract_structured_data`, and `classify_text` provide a narrow boundary used by `twat_text`.
- **Robust Development Practices:** Built with modern Python (3.12+), using Hatch for project management, Ruff for linting, MyPy for type checking, and a comprehensive test suite with Pytest.

## Installation

Requires Python 3.12 or later and `twat>=3.0.0`.

```bash
uv pip install twat-llm
```

### API Key Configuration

To use functionalities that interact with external services, you'll need to configure API keys. `twat-llm` uses `pydantic-settings` to load these from environment variables or a `.env` file located in your project's root directory.

**Required API Keys for certain features:**

- **Proxycurl (Person Enrichment):**
  - Set `PROXYCURL_API_KEY="your_proxycurl_api_key"`
  - Needed for the `enrich_person` action.
- **Brave Search (Web Search):**
  - Set `SEARCH_API_KEY="your_brave_search_api_key"`
  - Needed for the `search_web` action using the default Brave Search provider.

**General LLM Provider API Keys:**

The underlying `llm` library (by Simon Willison) is used for LLM interactions. You need to configure it with API keys for your chosen LLM providers (e.g., OpenAI, Anthropic, OpenRouter). Refer to the [`llm` library documentation on configuring keys](https://llm.datasette.io/en/stable/setup.html#configuring-keys) for detailed instructions. Common environment variables include:

- `OPENAI_API_KEY`
- `ANTHROPIC_API_KEY`
- etc.

**Example `.env` file:**

Create a file named `.env` in your project root:

```env
# For twat-llm specific services
PROXYCURL_API_KEY="your_proxycurl_api_key_here"
SEARCH_API_KEY="your_brave_search_api_key_here"

# For the LLM library (examples)
OPENAI_API_KEY="your_openai_api_key_here"
# ANTHROPIC_API_KEY="your_anthropic_api_key_here"
```

## How to Use

`twat-llm` offers multiple ways to interact with its features, catering to both quick command-line tasks and more complex programmatic integrations.

### Command-Line Interface (CLI)

```bash
twat-llm ask "What is the capital of Canada?"
twat-llm ask "What is in this image?" --media='["photo.jpg"]'
twat-llm ask "Translate hello to Spanish" --model=gpt-4o-mini
twat-llm complete "Once upon a time"
twat-llm ask-batch prompts.txt --output-file=responses.txt --processes=4 --overwrite=false
twat-llm ask-chain "input text" --steps='["Summarise this","Translate to French"]' --model=gpt-4o-mini
twat-llm describe photo.jpg
twat-llm describe clip.mp4 --prompt="Which season is it?"
twat-llm rename ./media               # preview: prints old -> new
twat-llm rename ./media --apply       # renames the files
twat-llm list-models
twat-llm version
```

`twat llm ...` and `python -m twat_llm ...` take the same arguments. Each verb also has a standalone command, such as `twat-llm-ask`. Use full option names such as `--model` and `--verbose=false`. Only help has a one-letter shortcut, `-h`. Help never runs the command. Unknown or repeated options fail before dispatch.

Batch output must be a new file unless you pass `--overwrite`. The prompts file is always protected, including links to it. Images may be JPG, PNG, GIF, BMP, WEBP or TIFF. The selected model must accept JPEG attachments.

#### Describe and rename media

`describe` prints what an image shows. For a video it looks at the middle frame. Videos need FFmpeg and the `video` extra: `uv pip install 'twat-llm[video]'`.

`rename` takes several files or folders and names each file after its size and up to six words from the model. Videos also get their length and frame rate:

```
photo.jpg -> 4032x3024--red-car-bright-photo.jpg
clip.mp4 -> 1920x1080--red-car-bright-photo--12s-25.00f.mp4
```

- Without `--apply`, nothing is renamed. The preview does ask the model about every file, which can cost money.
- `--apply` with the same model reuses the previewed reply for each file that has not changed, and asks only about the others. Running the preview again asks again. Each reply is deleted when `--apply` renames its file. If you never apply a preview, or change the file or the model first, its reply stays in the `twat-llm-names` folder inside the `llm` user directory. Only you can read the replies, and you can delete the folder at any time.
- Existing files are never replaced. A taken name gets a number. Do not let another program write to the same new name at the moment of the rename: that is not guarded against.
- Folder scans skip subfolders, hidden files, symbolic links and files that already have such a name with the right size. Name a file explicitly to rename it again.
- Each new name is printed before its file is renamed. If the output closes, no more files are renamed.
- If a file fails, the others continue and the command exits with status 1.

From Python, use `describe_media(path, prompt, model_ids=...)` and `rename_media(paths, model_ids=..., apply=...)`.

On a timeout or interrupted response, the request may have been billed. Check with the provider before resubmitting. In a parallel batch, other prompts may already have run.

### Programmatic Usage

For integration into your Python applications, `twat-llm` provides two main approaches:

1. **High-Level `process_data` Function:** For predefined, structured actions like data enrichment and web searching.
1. **Direct `mallmo` Module Functions:** For more granular control over LLM calls, chaining, and batching.

#### 1. Using `process_data` for Structured Actions

The `process_data` function (from `twat_llm.twat_llm`) uses an `ActionConfig` model to define operations. This is ideal for standardized tasks.

**Example: Enrich Person Profile (Proxycurl)**

Requires `PROXYCURL_API_KEY`.

```python
from twat_llm import process_data, ActionConfig, PersonEnrichmentParams

# Define parameters for person enrichment
enrich_params = PersonEnrichmentParams(
    linkedin_profile_url="https://www.linkedin.com/in/exampleprofile"
)

# Create the action configuration
enrich_config = ActionConfig(
    action_type="enrich_person",
    parameters=enrich_params
)

try:
    # Set debug=True for more verbose logging
    enriched_data = process_data(enrich_config, debug=True)
    print("Enriched Person Summary:", enriched_data.get("summary"))
    # print("Full enriched data:", enriched_data)
except ValueError as e:
    print(f"Error enriching person: {e}")
```

**Example: Search Web and Summarize (Brave Search)**

Requires `SEARCH_API_KEY`.

```python
from twat_llm import process_data, ActionConfig, WebSearchParams

# Define parameters for web search
search_params = WebSearchParams(query="latest trends in renewable energy")

# Create the action configuration
search_config = ActionConfig(
    action_type="search_web",
    parameters=search_params
)

try:
    search_summary = process_data(search_config, debug=True)
    print("Web Search Summary:", search_summary.get("summary"))
    # print("Full search data:", search_summary)
except ValueError as e:
    print(f"Error searching web: {e}")
```

#### 2. Using the `mallmo` Module Directly

The `twat_llm.mallmo` module offers finer control.

**Basic Prompting with `mallmo.ask()`**

```python
from twat_llm import mallmo
from pathlib import Path

try:
    # Simple prompt (uses default LLM models)
    response = mallmo.ask("What is the airspeed velocity of an unladen swallow?")
    print(f"LLM Response: {response}")

    # Prompt with input data
    text_to_summarize = "The quick brown fox jumps over the lazy dog. This sentence contains all letters of the alphabet."
    summary = mallmo.ask(
        prompt="Summarize this text in one short sentence: $input",
        data=text_to_summarize
    )
    print(f"Summary: {summary}")

    # Prompt with an image (ensure 'dummy_image.jpg' exists or change path)
    # from PIL import Image
    # Image.new('RGB', (60, 30), color = 'red').save("dummy_image.jpg") # Create dummy if needed
    image_response = mallmo.ask(
        prompt="Describe this image.",
        media_paths=[Path("dummy_image.jpg")] # Ensure this file exists for the example
    )
    print(f"Image Description: {image_response}")

except mallmo.LLMError as e:
    print(f"An LLM error occurred: {e}")
except mallmo.MediaProcessingError as e:
    print(f"A media processing error occurred: {e}")
```

#### Stable adapter API for `twat_text`

```python
from twat_llm import summarize_text, rewrite_text, extract_structured_data, classify_text

summary = summarize_text(long_text)
rewrite = rewrite_text(draft, instruction="Make this direct and concise")
jsonish = extract_structured_data(note, schema_hint="Return JSON with name and email")
label = classify_text(message, labels=["support", "sales", "spam"])
```

These helpers intentionally return provider text directly. Callers that need parsed JSON should parse and validate at their own boundary.

**Chaining Prompts and Functions with `mallmo.ask_chain()`**

`ask_chain` processes a sequence of steps. Each step can be an LLM prompt (string) or a Python callable. The output of one step becomes the input (`$input` or first argument) to the next.

```python
from twat_llm import mallmo

def add_exclamation(text: str) -> str:
    return text + "!"

def to_uppercase(text: str) -> str:
    return text.upper()

try:
    chain_steps = [
        "Tell me a short joke about computers.", # Step 1: LLM prompt
        add_exclamation,                       # Step 2: Python function
        to_uppercase,                          # Step 3: Python function
        "Translate the following to French: $input" # Step 4: LLM prompt
    ]

    # Initial data for the chain (can be empty if first step doesn't need it)
    initial_data = ""
    final_result = mallmo.ask_chain(initial_data, chain_steps)
    print(f"Chained Result (in French): {final_result}")

except mallmo.LLMError as e:
    print(f"Error in chain: {e}")
```

**Batch Processing Prompts with `mallmo.ask_batch()`**

Process multiple prompts in parallel. Media attachments are not supported in this batch function for simplicity.

```python
from twat_llm import mallmo

prompts_list = [
    "What is the primary function of a CPU?",
    "Name three benefits of using Python.",
    "Define 'artificial intelligence' in simple terms."
]

try:
    # Optionally specify model_ids or num_processes
    batch_responses = mallmo.ask_batch(prompts_list)
    for i, res in enumerate(batch_responses):
        print(f"Response {i+1}: {res}")
except mallmo.BatchProcessingError as e:
    print(f"Error in batch processing: {e}")
```

## How the Code Works: Technical Deep Dive

This section provides a more detailed look into the architecture and core components of `twat-llm`.

### Core Modules and Components

The library's functionality is primarily organized into two main Python modules within the `src/twat_llm` directory:

1. **`twat_llm.py` (High-Level Orchestration)**

   - **Purpose:** Provides the `process_data` function, which acts as the main entry point for structured, predefined data processing actions (e.g., "enrich_person", "search_web").
   - **`ActionConfig`:** A Pydantic `BaseModel` that defines the structure for an action request. It includes:
     - `action_type`: A literal string specifying the action (e.g., `"enrich_person"`).
     - `parameters`: A discriminated union (`AnyParams`) of Pydantic models specific to each action type (e.g., `PersonEnrichmentParams`, `WebSearchParams`). This ensures that parameters are validated against the correct schema for the specified action.
     - `api_keys`: An instance of `ApiKeySettings`.
   - **Parameter Models (e.g., `PersonEnrichmentParams`, `WebSearchParams`):** These Pydantic models define the expected inputs for each specific action, enabling automatic validation and clear error messages.
   - **`ApiKeySettings`:** A Pydantic `BaseSettings` model responsible for loading API keys (e.g., `PROXYCURL_API_KEY`, `SEARCH_API_KEY`) from environment variables or a `.env` file.
   - **Workflow:**
     1. `process_data` receives an `ActionConfig`.
     1. It validates the `action_type` and routes to a corresponding internal handler function (e.g., `_handle_enrich_person`, `_handle_search_web`).
     1. Handler functions use `httpx` to make synchronous API calls to external services (like Proxycurl or Brave Search).
     1. The JSON data received from these services is then passed to `mallmo.ask()` along with a specific prompt to an LLM for summarization or analysis.
     1. The final result, including raw data and the LLM-generated summary, is returned as a dictionary.
   - **Error Handling:** Uses custom `ValueError` exceptions for configuration issues or API failures, often wrapping `httpx.HTTPStatusError` or `httpx.RequestError`.

1. **`mallmo.py` (Core LLM Interaction Layer)**

   - **Purpose:** Contains the fundamental logic for interacting with LLMs, handling media, chaining operations, and batch processing. It's designed to be more granular and flexible than `twat_llm.py`.
   - **`ask(prompt, data, model_ids, media_paths)` Function:**
     - The primary function for sending a single prompt to an LLM.
     - **Prompt Formatting:** If `data` is provided, it's incorporated into the `prompt` string (replaces `$input` placeholder or appends).
     - **Media Processing:**
       - If `media_paths` are provided, `_prepare_media` is called for each path.
       - `_prepare_media` uses Pillow (`PIL`) to open images, and `_resize_image` to resize them (maintaining aspect ratio, converting to RGB, and saving as JPEG bytes) to a manageable size (default max 512x512). It rejects videos. `media.py` turns a video into its middle frame first.
       - Processed media are converted to `llm.Attachment` objects.
     - **Model selection:** Before any response content arrives, `ask` can switch models for an unknown model, an unsupported attachment type or a missing key, and only models that run `llm`'s bundled OpenAI code (one POST per prompt) also allow fallback on HTTP 401 or 429, connection refusal or DNS failure. A failed poll, a partial reply followed by an error or an uncertain submission stops the call with a billing warning. The same rules apply to each prompt in a chain or batch.
     - **LLM Interaction:** Uses the `llm` library by Simon Willison to interact with the actual LLM APIs.
   - **`ask_chain(data, steps, model_ids=None)` Function:** The selected models apply to every prompt step.
     - Processes an iterable of `steps`. Each step can be:
       - A string (which is treated as an LLM prompt and passed to `ask()`).
       - A Python callable (function/method).
       - A tuple of `(processor, kwargs_dict)` for more complex calls.
     - The output of one step is passed as input to the subsequent step (either as the `$input` variable in a prompt string or as the first argument to a callable).
   - **`ask_batch(prompts, model_ids, num_processes)` Function:**
     - Processes a sequence of `prompts` in parallel.
     - Uses `concurrent.futures.ProcessPoolExecutor` to distribute the `_process_single_prompt_for_batch` calls (which internally uses `ask`) across multiple CPU cores.
     - Media attachments are not supported in this batch function to simplify parallel execution.
   - **Error Handling:** Defines and uses custom exceptions:
     - `LLMError` (base class)
     - `MediaProcessingError`
     - `ModelInvocationError`
     - `BatchProcessingError`
   - **CLI:** The legacy `python -m twat_llm.mallmo` interface accepts a prompt or `--batch_prompts_file` and uses the same batch output checks.

### Key Libraries and Their Roles

- **`llm` (by Simon Willison):** The backbone for LLM communication. It provides a unified API to various LLM providers, manages model discovery, and handles API key configurations for these providers. `twat-llm` leverages it for the actual prompt execution.
- **`Pydantic` & `pydantic-settings`:** Used extensively for data validation, defining clear schemas for configurations (`ActionConfig`, parameter models), and loading settings/API keys from environment variables or `.env` files.
- **`httpx`:** A modern, asynchronous-capable HTTP client (though used synchronously in `twat_llm.py`). It's employed for making requests to external APIs like Proxycurl and Brave Search.
- **`Pillow` (PIL Fork):** Used in `mallmo.py` for image manipulation tasks, specifically opening, resizing, and converting images before they are sent to multimodal LLMs.
- **`python-slugify`:** Turns model text into safe file names.
- **`twat-video`** (optional): Reads video metadata and extracts the middle frame.
- **`twat`:** Validates command arguments, checks output paths and publishes completed batch files.
- **`Hatch` & `hatchling`:** The build system and project management tool used for dependency management, environment setup, running scripts (tests, linters), and packaging the library.

### Configuration Overview

- **`pyproject.toml`:** The central configuration file for the project. It defines:
  - Project metadata (name, version, author, license, etc.).
  - Core dependencies and optional extras (`[project.dependencies]`, `[project.optional-dependencies]`).
  - Build system configuration (`[build-system]`).
  - Tool configurations for Ruff (linter), MyPy (type checker), Pytest, and Coverage.
- **API Keys:** As detailed in the Installation section, API keys for external services (`PROXYCURL_API_KEY`, `SEARCH_API_KEY`) and LLM providers (via the `llm` library) are managed through environment variables, often facilitated by a `.env` file and loaded by `pydantic-settings`.

This structure allows `twat-llm` to offer both easy-to-use high-level abstractions for common tasks and more powerful, granular control for custom LLM workflows.

## Development

```bash
uvx hatch test
uvx ruff check --no-fix src tests
uvx ruff format --check src tests
uv build
```

The test suite is offline: models, keys and sockets are replaced in `tests/conftest.py`. Releases are cut from `vMAJOR.MINOR.PATCH` git tags, see `publish.sh`.

## License

MIT
