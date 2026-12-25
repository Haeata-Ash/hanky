# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Hanky is a library and CLI that reads flash cards from files, runs them through user-defined **card processors**, and adds them to an Anki collection. Users mostly write a script that builds a `HankyPipeline`, registers processors and calls `.run()`; see `README.md` for the public contract and `demo/` for full examples.

## Commands

```sh
uv sync  # install, incl. dev group
uv run pytest  # all tests
uv run pytest tests/test_load.py::test_import_from_source_stamps_the_model_onto_a_processor_error  # one test
uv run ruff format . && uv run ruff check .  # format, lint
uv run mypy src/hanky  # type check
```

CI runs all of these, with tests on Python 3.11 to 3.13. Versions come from git tags (hatch-vcs); pushing a version tag publishes to PyPI.

## Architecture

`HankyPipeline` (`src/hanky/hanky.py`) owns the flow. `import_from_dir` calls `import_from_file`, which calls `import_from_source`, where the per-card loop lives:

extractor yields dicts → each `CardProcessor` in registration order → `loader.prepare_card` → `loader.commit_card` → `LoadReport`

A pipeline has exactly one **loader**, the only part that touches Anki. `Loader` (`src/hanky/loader.py`) is the internal interface; `DirectLoader` (`src/hanky/direct_loader.py`) is the default and opens the collection file through the `anki` library. Keep Anki-specific code out of the pipeline.

Constraints that span files:

- **Validate before writing.** `prepare_card` settles everything that could reject a card (missing deck or fields, blank first field, cloze mistakes, duplicates) without touching the collection. Only then does `commit_card` write media and the note, trashing media it introduced if the add fails. Keep new rejection checks in the prepare step.
- **Anki access goes through `loader.open()`.** Opens nest, and only the outermost closes. `session()` gives scripts the collection itself, and only works with `DirectLoader`. `DirectLoader` refuses to open if another process has the database open, to avoid corrupting it.
- **A bad card doesn't stop the load.** Per-card exceptions become `failed` records in the report unless `fail_fast` is set.
- **Processor arguments come from the function signature.** Parameters after the card are filled from `--args key=value`, always as strings; those without defaults are required.
- **Hanky never creates note types.** The model must already exist in Anki; decks are created on demand.
- **`dry_run` skips the prepare step too**, so it doesn't detect duplicates, missing fields, blank first fields or cloze mistakes.

Expected, user-facing errors subclass `HankyError` and are exported from `hanky/__init__.py`.

## Tests

The autouse `app` fixture in `tests/conftest.py` provides a pipeline on a real, temporary Anki collection that is already open, and redirects the default config and backup paths away from the user's own.

## Agent skills

### Issue tracker

Issues and specs live as local markdown files under `.scratch/<feature-slug>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default triage roles, recorded as a `Status:` line in each issue file. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
