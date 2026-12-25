"""Losing Anki partway through a load, which can only happen with AnkiConnect."""

import threading

import pytest
from fake_anki_connect import DropConnection, RpcError

from hanky import CardMedia, LoadInterruptedError
from hanky.errors import AnkiConnectUnreachableError
from hanky.hanky import _run_app

ONE = {"Front": "un", "Back": "one"}
TWO = {"Front": "deux", "Back": "two"}
THREE = {"Front": "trois", "Back": "three"}


@pytest.fixture
def loader_kind():
    return "anki-connect"


@pytest.fixture
def processed(app):
    """The cards the processors have seen. Every card is given its own media."""
    seen = []

    def add_audio(card):
        seen.append(card["Front"])
        media = CardMedia(card["Front"].encode(), ".mp3")
        card["Back"] += media.media_ref
        return card, media

    app.register_card_processor(add_audio)
    return seen


def on_nth_call(n, action):
    """A hook which acts from the nth time it is called onwards."""
    calls = 0

    def hook():
        nonlocal calls
        calls += 1
        if calls >= n:
            action()

    return hook


def drop():
    raise DropConnection


def _interrupt(app, source=(ONE, TWO, THREE), **kwargs):
    with pytest.raises(LoadInterruptedError) as exc_info:
        app.import_from_source(source, "French", **kwargs)
    return exc_info.value


@pytest.mark.parametrize("fail_fast", [False, True])
@pytest.mark.parametrize(
    "method", ["notes.validate", "media.list", "media.store", "notes.create"]
)
def test_a_lost_connection_stops_the_load(
    app, anki_connect, processed, method, fail_fast
):
    anki_connect.before[method] = on_nth_call(2, drop)

    error = _interrupt(app, fail_fast=fail_fast)

    assert (error.report.added, error.report.failed) == (1, 1)
    assert error.report.errors[0].card == TWO
    # nothing was asked of the processors for the third card
    assert processed == ["un", "deux"]


@pytest.mark.parametrize("hook", ["before", "after"])
def test_a_card_being_added_may_have_been_added(app, anki_connect, processed, hook):
    getattr(anki_connect, hook)["notes.create"] = on_nth_call(2, drop)

    error = _interrupt(app)

    assert "may have been added" in error.report.errors[0].detail
    # the request was not sent a second time
    methods = [method for method, _ in anki_connect.calls]
    assert methods.count("notes.create") == (1 if hook == "before" else 2)


def test_media_is_kept_if_its_card_may_have_been_added(app, anki_connect, processed):
    # only this one reply is lost, so it would be possible to delete the media
    anki_connect.after["notes.create"] = drop

    _interrupt(app)

    assert len(anki_connect.notes) == 1
    assert len(anki_connect.media) == 1


@pytest.mark.parametrize(
    "method", ["notes.validate", "media.list", "media.store", "operations.get"]
)
def test_a_card_which_was_never_sent_is_not_said_to_have_been_added(
    app, anki_connect, processed, method
):
    anki_connect.before[method] = drop

    error = _interrupt(app)

    assert "may have been added" not in error.report.errors[0].detail
    assert anki_connect.notes == []


def test_a_timeout_stops_the_load(app, anki_connect, processed, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr("hanky.loaders.anki_connect.client._TIMEOUT_SECONDS", 0.2)
    anki_connect.before["notes.create"] = on_nth_call(2, lambda: release.wait(5))

    error = _interrupt(app)
    release.set()

    assert (error.report.added, error.report.failed) == (1, 1)
    assert "may have been added" in error.report.errors[0].detail
    assert processed == ["un", "deux"]


@pytest.mark.parametrize("new_session", ["session-2", None])
@pytest.mark.parametrize("method", ["notes.validate", "media.store", "notes.create"])
def test_switching_or_closing_the_profile_stops_the_load(
    app, anki_connect, processed, method, new_session
):
    def switch():
        anki_connect.session = new_session

    anki_connect.before[method] = on_nth_call(2, switch)

    error = _interrupt(app)

    assert "profile" in str(error)
    assert (error.report.added, error.report.failed) == (1, 1)
    # a request for the wrong collection is refused, so nothing was written
    assert "may have been added" not in error.report.errors[0].detail
    assert len(anki_connect.notes) == 1
    assert processed == ["un", "deux"]


def test_every_collection_request_carries_the_session(app, anki_connect, processed):
    app.import_from_source([ONE, ONE, TWO], "French")

    without = {m for m, params in anki_connect.calls if "session" not in params}
    assert without == {"collection.get", "operations.get"}


def test_anki_restarting_while_media_is_stored_stops_the_load(
    app, anki_connect, processed
):
    anki_connect.before["operations.get"] = anki_connect.operations.clear

    error = _interrupt(app)

    assert processed == ["un"]
    assert error.report.failed == 1


def test_losing_the_connection_while_tidying_up_stops_the_load(
    app, anki_connect, processed
):
    anki_connect.errors["notes.create"] = RpcError(1003, "editorConflict", "Oops.")
    anki_connect.before["media.delete"] = drop

    error = _interrupt(app)

    assert processed == ["un"]
    # what went wrong with the card itself is still what is reported
    assert "Oops." in error.report.errors[0].detail


def test_other_errors_still_fail_only_their_card(app, anki_connect, processed):
    anki_connect.errors["notes.create"] = RpcError(1003, "editorConflict", "Open.")

    report = app.import_from_source([ONE, TWO], "French")

    assert report.failed == 2


def test_the_error_says_why_and_keeps_its_cause(app, anki_connect):
    anki_connect.before["notes.validate"] = drop

    error = _interrupt(app)

    assert "stopped" in str(error)
    assert isinstance(error.__cause__, AnkiConnectUnreachableError)


def test_the_report_has_the_path_of_the_file(app, anki_connect, tmp_path):
    fpath = tmp_path / "French.csv"
    fpath.write_text("Front,Back\nun,one\n")
    anki_connect.before["notes.create"] = drop

    with pytest.raises(LoadInterruptedError) as exc_info:
        app.import_from_file(str(fpath))

    assert exc_info.value.report.errors[0].source == str(fpath)


@pytest.mark.parametrize("method", ["noteTypes.get", "decks.create", "notes.create"])
def test_the_report_includes_earlier_files_of_a_directory(
    app, anki_connect, tmp_path, method
):
    root = tmp_path / "french"
    root.mkdir()
    (root / "a.csv").write_text("Front,Back\nun,one\n")
    (root / "b.csv").write_text("Front,Back\ndeux,two\n")
    anki_connect.before[method] = on_nth_call(2, drop)

    with pytest.raises(LoadInterruptedError) as exc_info:
        app.import_from_dir(str(root), "*.csv")

    assert exc_info.value.report.added == 1


def test_a_run_prints_the_report_so_far_then_fails(app, anki_connect, tmp_path, capsys):
    fpath = tmp_path / "French.csv"
    fpath.write_text("Front,Back\nun,one\ndeux,two\ntrois,three\n")
    anki_connect.before["notes.create"] = on_nth_call(2, drop)

    with pytest.raises(LoadInterruptedError):
        _run_app(app, ["pipe", str(fpath)])

    out = capsys.readouterr().out
    assert "Added 1, skipped 0, failed 1" in out
    assert "may have been added" in out
