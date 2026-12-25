from pathlib import Path

import pytest

from hanky.cli import make_parser
from hanky.hanky import _run_app


def _backup_files(folder) -> list[Path]:
    return list(Path(folder).glob("*.colpkg"))


def _write_csv(path: Path, rows):
    """Write a Basic-model CSV (Front,Back header) at path, creating parents."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["Front,Back"]
    lines += [f"{front},{back}" for front, back in rows]
    path.write_text("\n".join(lines) + "\n", newline="")


def test_pipe_takes_a_positional_file_and_flags():
    ns = make_parser().parse_args(
        ["pipe", "words.csv", "--model", "Basic", "--into", "english::vocab"]
    )
    assert ns.operation == "pipe"
    assert ns.file == "words.csv"
    assert ns.model == "Basic"
    assert ns.deck == "english::vocab"


def test_pipe_into_is_optional():
    ns = make_parser().parse_args(["pipe", "words.csv", "--model", "Basic"])
    assert ns.deck is None


def test_pipe_model_override_is_optional():
    ns = make_parser().parse_args(["pipe", "words.csv"])
    assert ns.model is None


def test_pipe_args_parses_key_value_pairs():
    ns = make_parser(True).parse_args(
        ["pipe", "words.csv", "--args", "lang=french", "voice=Lea"]
    )
    assert ns.args == {"lang": "french", "voice": "Lea"}


def test_pipe_args_missing_equals_exits_cleanly(capsys):
    with pytest.raises(SystemExit) as exc_info:
        make_parser(True).parse_args(["pipe", "words.csv", "--args", "lang"])

    assert exc_info.value.code == 2
    assert "missing '='" in capsys.readouterr().err


def test_pipe_dir_takes_positional_dir_and_pattern():
    ns = make_parser().parse_args(
        ["pipe-dir", "./french", "*.csv", "--model", "Basic", "-r"]
    )
    assert ns.operation == "pipe-dir"
    assert ns.dir == "./french"
    assert ns.pattern == "*.csv"
    assert ns.model == "Basic"
    assert ns.is_rec is True


def test_pipe_dir_model_override_is_optional():
    ns = make_parser().parse_args(["pipe-dir", "./french", "*.csv"])
    assert ns.model is None


def test_pipe_dry_run_flag_parses():
    ns = make_parser().parse_args(["pipe", "words.csv", "--dry-run"])
    assert ns.dry_run is True


def test_pipe_dir_dry_run_flag_parses():
    ns = make_parser().parse_args(["pipe-dir", "./french", "*.csv", "--dry-run"])
    assert ns.dry_run is True


def test_pipe_verbose_flag_parses():
    ns = make_parser().parse_args(["pipe", "words.csv", "--verbose"])
    assert ns.verbose is True


def test_pipe_verbose_short_flag_parses():
    ns = make_parser().parse_args(["pipe", "words.csv", "-v"])
    assert ns.verbose is True


def test_pipe_dir_verbose_flag_parses():
    ns = make_parser().parse_args(["pipe-dir", "./french", "*.csv", "--verbose"])
    assert ns.verbose is True


def test_pipe_defaults_the_deck_to_the_filename(app, tmp_path):
    fpath = tmp_path / "French.csv"
    _write_csv(fpath, [("chien", "dog")])

    _run_app(app, ["pipe", str(fpath), "--model", "Basic"])

    assert app.loader._col.decks.id("French", create=False) is not None


def test_pipe_dry_run_skips_backup_and_leaves_the_collection_untouched(app, tmp_path):
    fpath = tmp_path / "French.csv"
    _write_csv(fpath, [("chien", "dog")])

    _run_app(app, ["pipe", str(fpath), "--model", "Basic", "--dry-run"])

    assert app.loader._col.decks.id("French", create=False) is None
    assert app.loader._col.note_count() == 0
    assert _backup_files(app.config.BACKUP_FOLDER) == []


def test_pipe_backs_up_the_collection_before_loading(app, tmp_path):
    fpath = tmp_path / "French.csv"
    _write_csv(fpath, [("chien", "dog")])

    _run_app(app, ["pipe", str(fpath)])

    assert len(_backup_files(app.config.BACKUP_FOLDER)) == 1
