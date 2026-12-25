"""Print a version's section of the changelog, or fail if it has no notes.

Used by the publish workflow, so that nothing is released without notes:

    python scripts/release_notes.py 0.8.0
"""

import sys
from pathlib import Path

_CHANGELOG = Path(__file__).parent.parent / "CHANGELOG.md"


def release_notes(changelog: str, version: str) -> str:
    """Get the text between a version's heading and the next version's."""
    notes: list[str] = []
    in_section = False
    for line in changelog.splitlines():
        if line.startswith("## "):
            in_section = line.removeprefix("## ").strip() == version
        elif in_section:
            notes.append(line)
    return "\n".join(notes).strip()


def main() -> None:
    version = sys.argv[1]
    path = Path(sys.argv[2]) if len(sys.argv) > 2 else _CHANGELOG
    notes = release_notes(path.read_text(encoding="utf-8"), version)
    if not notes:
        sys.exit(
            f"{path.name} has no notes for {version}. "
            f"Add them under a '## {version}' heading."
        )
    print(notes)


if __name__ == "__main__":
    main()
