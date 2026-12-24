<!-- this_file: AGENTS.md -->

# Working on twat-llm

LLM integration for twat. This package is a plugin of [twat](https://github.com/twardoch/twat), registered
under the `twat.plugins` entry point as `llm`. It needs Python 3.12 or newer.

## Layout of `src/twat_llm/`

- `__main__.py`: The command line.
- `adapters.py`: Stable text-operation adapters used by twat_text.
- `mallmo.py`: Mallmo: Minimal LLM helper built on Simon Willison's `llm` library.
- `media.py`: Describe images and videos with a model, and name files after what they show.
- `twat_llm.py`: Twat_llm: High-level LLM actions with structured input/output.

## Rules

- Model calls cost money. Tests use fakes, and failed calls are not repeated automatically.
- `rename` changes names only with `--apply`. An empty path must stay an error, so that it can never mean the current folder.
- Results go to stdout, messages to stderr. Keep `--help` and imports offline.
- Use the shared launcher and `twat.common.files`. Never replace a file without `--overwrite`.
- Code and tests must work on Linux, macOS and Windows: name the encoding of text files, and compare paths as `Path` objects.
- Keep credentials, private paths and real provider calls out of code, tests and documentation.

## Check a change

```bash
uvx ruff check --no-fix src tests
uvx ruff format --check src tests
uvx hatch test
```

The tests need `ffmpeg` and `ffprobe` on `PATH`.

These are the checks that CI runs on Linux. The host repository's `windows.yml` workflow runs the tests of all
packages on Windows. To test against a host checkout, put its `src` first on `PYTHONPATH`. If Hatch reports
missing `twat` features, its environment is old: run `uvx hatch env prune`.

## Release

The version comes from the Git tag; `__version__.py` is generated. **Pushing a `vX.Y.Z` tag publishes to PyPI**, and
a published version cannot be replaced. Before tagging, move the `[Unreleased]` entries of `CHANGELOG.md` under
the new version. `uvx gitnextver` commits everything in the folder, tags the next patch version and pushes both.
