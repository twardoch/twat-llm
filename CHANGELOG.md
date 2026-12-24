---
this_file: CHANGELOG.md
---

# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [3.0.2] - 2026-12-24

### Documentation

- The code is the same as in the previous version.
- `AGENTS.md` describes the layout, rules, checks and release of this package.
- Finished and outdated entries are gone from the planning files.

## [3.0.1] - 2026-12-23

### Added

- `describe` prints a description of an image, or of a video by its middle frame.
- `rename` names images and videos after their size and content, for example `1920x1080--red-car-bright-photo--12s-25.00f.mp4`. It shows a preview unless `--apply` is given. `--apply` reuses the previewed replies and never replaces an existing file.
- The `video` extra installs `twat-video` for both commands. Videos also need FFmpeg.
- `describe_media` and `rename_media` for Python. `python-slugify` is a new dependency.

### Fixed

- `ask` turns photos upright, following their EXIF orientation, before sending them.

## [3.0.0]

### Changed

- Require Python 3.12 or later.
- Require `twat>=3.0.0` for all command entry points and batch file publication. Numeric-looking paths and prompts stay text. Use full option names. Unknown, abbreviated and repeated options fail before execution, and `-h` or `--help` never runs a command.
- Allow fallback on HTTP 401 or 429, connection refusal or DNS failure only for the bundled OpenAI models. Failed polls and errors after any response content stop the prompt with a billing warning, including in batches and chains.
- Disable SDK retries for the bundled OpenAI models and their subclasses.
- Validate arguments before running the person, web search, action configuration and FunChain examples. Help and invalid arguments start no actions.
- Batch output now requires `--overwrite` to replace an existing file.
- The test suite runs offline.

### Removed

- Direct Fire and Tenacity dependencies, the private flag parser and automatic retries of failed model calls.
- The unused `rich` dependency and `fs` extra, the unused packages in the `all` extra, the `Makefile`, `DEVELOPMENT.md`, a packaged agent file and one diagnostic example.

### Fixed

- `--verbose` accepts `true` or `false` in any case and rejects other values.
- Both batch interfaces expand paths and reject input aliases before calling a model. They publish results only after the batch succeeds.
- Honor `--model` at every prompt step of `ask-chain` and print each command result once.
- Use `llm` attachment types and send resized images as JPEG attachments.
- Keep credentials out of debug and example logs. Isolate tests from dotenv files and check the benchmark's recovery response on every run.

## Before 3.0.0

### Fixed

- Excluded coding-agent instructions and local session files from wheels and source distributions.
- Ignored local coding-agent session files in Git.

## [v0.0.1] - 2025-02-15

### Added

- Initial release of the project
- Created `mallmo.py` with LLM interaction functionality:
  - Core `ask()` function for LLM prompting with media support
  - `ask_batch()` for parallel processing of multiple prompts
  - `ask_chain()` for chaining multiple prompts or functions
  - Support for multiple fallback models
  - Media file processing (images and video frames)
  - CLI interface
- Added `llm_plugins.py` for checking installed LLM plugins
- Created `funchain.py` as a simple example of chain functionality
- Basic project structure with Python package setup

### Changed

- Moved `twat_llm.py` to `src/twat_llm/` directory
- Enhanced code quality with type hints and modern Python features
- Improved error handling and logging

### Fixed

- Added missing newline at end of files
- Updated `.gitignore` to exclude `_private` directory

## Before 3.0.0

### Added

- `DEFAULT_MAX_PROCESSES` constant in `mallmo.py` for configurable batch parallelism
- `docs/index.md` — user-facing documentation explaining what an LLM is and how to use the library
- `docs/api.md` — full public API reference for `ask`, `ask_chain`, `ask_batch`, text adapters, and `process_data`

### Changed

- `cli()` in `mallmo.py`: now prints responses and error messages to stdout/stderr (previously returned silently); passes `data=None` explicitly to `ask()`
- `WebSearchParams.query` field now enforces `min_length=1` (empty queries raise `ValidationError`)
- Test suite: fixed 6 benchmark tests using `side_effect` instead of `return_value=iter(...)` to prevent iterator exhaustion across benchmark rounds
- Test suite: fixed env-var isolation in `test_api_key_settings_no_env` and `test_api_key_settings_validation` using `monkeypatch`
- Test suite: fixed integration CLI tests that assumed `cwd="/root/repo"` (Docker-only path)

[unreleased]: https://github.com/twardoch/twat-llm/compare/v0.0.1...HEAD
[v0.0.1]: https://github.com/twardoch/twat-llm/releases/tag/v0.0.1
