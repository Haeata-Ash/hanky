from pathlib import Path
from conftest import ALL_LOADERS

pytestmark = ALL_LOADERS


def _write_csv(path: Path, rows):
    """Write a Basic-model CSV (Front,Back header) at path, creating parents."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["Front,Back"]
    lines += [f"{front},{back}" for front, back in rows]
    path.write_text("\n".join(lines) + "\n", newline="")


def test_import_from_dir_builds_deck_names_from_the_directory_hierarchy(
    app, anki, tmp_path
):
    root = tmp_path / "french"
    _write_csv(root / "animals.csv", [("chat", "cat")])
    _write_csv(root / "grammar" / "passe_compose.csv", [("mange", "ate")])

    report = app.import_from_dir(str(root), "*.csv", recursive=True)

    assert anki.has_deck("french::animals")
    assert anki.has_deck("french::grammar::passe_compose")
    assert report.added == 2
    assert len(anki.notes()) == 2


def test_import_from_dir_recursive_flag_and_glob_control_which_files_load(
    app, anki, tmp_path
):
    root = tmp_path / "french"
    _write_csv(root / "top.csv", [("bonjour", "hello")])
    _write_csv(root / "sub" / "deep.csv", [("merci", "thanks")])

    (root / "notes.txt").write_text("not a card file\n")

    shallow = app.import_from_dir(str(root), "*.csv", recursive=False)

    assert shallow.added == 1
    assert anki.has_deck("french::top")
    assert not anki.has_deck("french::sub::deep")
    assert len(anki.notes()) == 1

    # the same call with recursive=True descends into the subdirectory
    deep = app.import_from_dir(str(root), "*.csv", recursive=True)

    assert deep.added == 1
    assert deep.skipped == 1
    assert anki.has_deck("french::sub::deep")
    assert len(anki.notes()) == 2
