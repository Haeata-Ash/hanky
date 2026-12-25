import io
import json

import pytest

from hanky import HankyPipeline
from hanky.errors import UnsupportedFileTypeError
from hanky.fs import json_extractor


def test_json_extractor_reads_a_list_of_objects():
    f = io.StringIO(json.dumps([{"Front": "un", "Back": "one"}, {"Front": "deux"}]))

    cards = list(json_extractor(f))

    assert cards == [{"Front": "un", "Back": "one"}, {"Front": "deux"}]


def test_json_extractor_reads_a_single_object_as_one_card():
    f = io.StringIO(json.dumps({"Front": "un", "Back": "one"}))

    cards = list(json_extractor(f))

    assert cards == [{"Front": "un", "Back": "one"}]


@pytest.mark.parametrize("top_level", [42, "a string", True])
def test_json_extractor_rejects_other_top_level_shapes(top_level):
    f = io.StringIO(json.dumps(top_level))

    with pytest.raises(ValueError, match="object or a list"):
        list(json_extractor(f))


def test_import_from_file_reads_a_single_object_json_file(app, tmp_path):
    fpath = tmp_path / "french.json"
    fpath.write_text(json.dumps({"Front": "bonjour", "Back": "hello"}))

    report = app.import_from_file(str(fpath))

    assert report.added == 1
    assert app._open_collection().note_count() == 1


def test_get_extractor_unknown_extension_raises_helpful_error(app):
    with pytest.raises(UnsupportedFileTypeError, match=r"\.txt") as exc_info:
        app.get_extractor(".txt")

    assert "register_extractor()" in str(exc_info.value)
    assert "loader" not in str(exc_info.value)


def test_get_extractor_matches_extension_case_insensitively(app):
    assert app.get_extractor(".CSV") is app.get_extractor(".csv")


def test_register_extractor_is_case_insensitive(app):
    app.register_extractor(".XML", lambda f: iter([]))

    assert app.get_extractor(".xml") is not None


def test_import_from_file_reads_an_uppercase_extension(app, tmp_path):
    fpath = tmp_path / "FRENCH.CSV"
    fpath.write_text("Front,Back\nbonjour,hello\n")

    report = app.import_from_file(str(fpath))

    assert report.added == 1
    assert app._open_collection().note_count() == 1


def pipe_separated_extractor(f):
    for line in f:
        front, back = line.strip().split("|")
        yield {"Front": front, "Back": back}


def test_import_from_file_uses_a_registered_extractor(app, tmp_path):
    fpath = tmp_path / "french.psv"
    fpath.write_text("bonjour|hello\n")

    app.register_extractor(".psv", pipe_separated_extractor)
    report = app.import_from_file(str(fpath))

    assert report.added == 1
    assert sorted(app.extractors) == [".csv", ".json", ".psv"]


def test_register_loader_still_works_but_warns(app, tmp_path):
    fpath = tmp_path / "french.psv"
    fpath.write_text("bonjour|hello\n")

    with pytest.warns(DeprecationWarning, match="register_extractor") as warned:
        app.register_loader(
            ".psv", loader=pipe_separated_extractor, is_text=True, encoding="utf-8"
        )

    assert [w.filename for w in warned] == [__file__]
    assert app.import_from_file(str(fpath)).added == 1


def test_get_loader_still_works_but_warns(app):
    with pytest.warns(DeprecationWarning, match="get_extractor") as warned:
        extractor = app.get_loader(".csv")

    assert [w.filename for w in warned] == [__file__]
    assert extractor is app.get_extractor(".csv")


def test_loaders_still_works_but_warns(app):
    with pytest.warns(DeprecationWarning, match="extractors") as warned:
        loaders = app.loaders

    assert [w.filename for w in warned] == [__file__]
    assert loaders is app.extractors


def test_assigning_loaders_still_works_but_warns(app):
    csv_only = {".csv": app.get_extractor(".csv")}

    with pytest.warns(DeprecationWarning, match="extractors") as warned:
        app.loaders = csv_only

    assert [w.filename for w in warned] == [__file__]
    assert app.extractors == csv_only


@pytest.mark.filterwarnings("error:HankyPipeline:DeprecationWarning")
def test_hanky_does_not_use_its_own_deprecated_names(app, tmp_path):
    (tmp_path / "cards").mkdir()
    (tmp_path / "cards" / "french.csv").write_text("Front,Back\nbonjour,hello\n")

    HankyPipeline("Basic")
    report = app.import_from_dir(str(tmp_path / "cards"), "*.csv")

    assert report.added == 1
