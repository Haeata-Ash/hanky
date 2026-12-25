"""The script which the publish workflow uses to get a version's release notes."""

import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).parent.parent
_SCRIPT = _ROOT / "scripts" / "release_notes.py"

_CHANGELOG = """# Changelog

About this file.

## Unreleased

## 0.8.0

### Added

- A thing

## 0.7.10

Ten

## 0.7.1

"""


def _run(version, changelog):
    return subprocess.run(
        [sys.executable, str(_SCRIPT), version, str(changelog)],
        capture_output=True,
        text=True,
    )


@pytest.fixture
def changelog(tmp_path):
    path = tmp_path / "CHANGELOG.md"
    path.write_text(_CHANGELOG)
    return path


def test_prints_only_the_section_for_the_version(changelog):
    result = _run("0.8.0", changelog)

    assert result.returncode == 0
    assert result.stdout == "### Added\n\n- A thing\n"


@pytest.mark.parametrize(
    "version",
    [
        "0.9.0",  # not there
        "0.7",  # only the start of other versions
        "0.7.1",  # there, but empty
        "0x8.0",  # not a pattern
    ],
)
def test_fails_without_notes_for_the_version(changelog, version):
    result = _run(version, changelog)

    assert result.returncode != 0
    assert result.stdout == ""
    assert f"no notes for {version}" in result.stderr


def test_the_changelog_can_be_read():
    result = _run("0.7.0", _ROOT / "CHANGELOG.md")

    assert result.returncode == 0
    assert "AnkiConnectLoader" in result.stdout
