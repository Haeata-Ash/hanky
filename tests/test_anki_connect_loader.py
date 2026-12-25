"""What is particular to loading through AnkiConnect. Behaviour it shares with
the direct loader is covered by the tests marked with ``ALL_LOADERS``."""

import socket
from pathlib import Path

import pytest
from fake_anki_connect import RpcError

from hanky import AnkiConnectLoader, CardMedia, Config, HankyPipeline
from hanky.errors import (
    AnkiConnectAuthenticationError,
    AnkiConnectError,
    AnkiConnectOutdatedError,
    AnkiConnectUnreachableError,
    ConfigError,
    LoadInterruptedError,
    SessionNotSupportedError,
)
from hanky.hanky import _run_app

CARD = {"Front": "chien", "Back": "dog"}


@pytest.fixture
def loader_kind():
    return "anki-connect"


def _pipeline(loader=None, model="Basic", **config):
    return HankyPipeline(
        model,
        config=Config(ANKI_DB_PATH="/no/such/collection.anki2", **config),
        loader=loader or AnkiConnectLoader(),
    )


def _load(pipeline, **kwargs):
    return pipeline.import_from_source([CARD], "French", **kwargs)


def test_cards_are_put_in_the_given_deck_and_note_type(app, anki_connect):
    _load(app)

    assert anki_connect.notes == [
        {"noteType": "Basic", "deck": "French", "fields": CARD}
    ]


def test_the_url_can_be_given_to_the_loader(anki_connect):
    loader = AnkiConnectLoader(url=anki_connect.url)

    report = _load(_pipeline(loader, ANKI_CONNECT_URL="http://127.0.0.1:1"))

    assert report.added == 1


@pytest.mark.parametrize("suffix", ["", "/"])
def test_the_url_may_end_with_a_slash(anki_connect, suffix):
    loader = AnkiConnectLoader(url=anki_connect.url + suffix)

    assert _load(_pipeline(loader)).added == 1


@pytest.mark.parametrize("url", ["", "127.0.0.1:8765", "localhost", "ftp://host"])
def test_an_invalid_url_is_a_config_error(url):
    with pytest.raises(ConfigError, match="ANKI_CONNECT|AnkiConnect URL"):
        _load(_pipeline(AnkiConnectLoader(url=url)))


def test_the_key_can_come_from_the_config(anki_connect):
    anki_connect.api_key = "secret"

    report = _load(
        _pipeline(
            ANKI_CONNECT_URL=anki_connect.url,
            ANKI_CONNECT_API_KEY="secret",
        )
    )

    assert report.added == 1


def test_the_key_given_to_the_loader_takes_precedence(anki_connect):
    anki_connect.api_key = "secret"
    loader = AnkiConnectLoader(api_key="secret")

    report = _load(
        _pipeline(
            loader, ANKI_CONNECT_URL=anki_connect.url, ANKI_CONNECT_API_KEY="wrong"
        )
    )

    assert report.added == 1


@pytest.mark.parametrize("key", ["", "wrong"])
def test_a_missing_or_wrong_key_is_an_authentication_error(app, anki_connect, key):
    anki_connect.api_key = "secret"
    app.config.ANKI_CONNECT_API_KEY = key

    with pytest.raises(AnkiConnectAuthenticationError, match="API key"):
        _load(app)


def test_whitespace_around_the_key_is_ignored(anki_connect):
    """Such as the line ending of a file it was read from."""
    anki_connect.api_key = "secret"
    loader = AnkiConnectLoader(url=anki_connect.url, api_key=" secret\n")

    assert _load(_pipeline(loader)).added == 1


@pytest.mark.parametrize("key", ["sec\nret", "s\u00e9cret", "s\u2713cret"])
def test_a_key_which_can_not_be_sent_is_an_error_that_does_not_show_it(
    anki_connect, key
):
    loader = AnkiConnectLoader(url=anki_connect.url, api_key=key)

    with pytest.raises(ConfigError) as exc_info:
        _load(_pipeline(loader))

    assert key not in str(exc_info.value)
    assert "cret" not in str(exc_info.value)


def test_the_key_is_not_shown_when_the_config_is_printed():
    assert "secret" not in repr(Config(ANKI_CONNECT_API_KEY="secret"))


def test_nothing_listening_is_an_unreachable_error():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    loader = AnkiConnectLoader(url=f"http://127.0.0.1:{port}")

    with pytest.raises(AnkiConnectUnreachableError, match="Anki is running") as e:
        _load(_pipeline(loader))

    assert "urlopen" not in str(e.value)


def test_no_answer_in_time_is_an_unreachable_error(monkeypatch):
    monkeypatch.setattr("hanky.loaders.anki_connect.client._TIMEOUT_SECONDS", 0.05)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        loader = AnkiConnectLoader(url=f"http://127.0.0.1:{s.getsockname()[1]}")

        with pytest.raises(AnkiConnectUnreachableError, match="timed out"):
            _load(_pipeline(loader))


def test_an_add_on_from_before_the_v1_api_is_an_outdated_error(app, anki_connect):
    anki_connect.is_legacy = True

    with pytest.raises(AnkiConnectOutdatedError, match="Update the AnkiConnect"):
        _load(app)


def test_no_open_profile_is_a_clear_error(app, anki_connect):
    anki_connect.session = None

    with pytest.raises(AnkiConnectError, match="Choose a profile"):
        _load(app)


def test_proxies_in_the_environment_are_not_used(app, monkeypatch):
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    monkeypatch.setenv("no_proxy", "")

    assert _load(app).added == 1


def test_a_card_with_an_empty_front_is_still_added(app, anki_connect):
    """AnkiConnect can reject these, but the direct loader doesn't."""
    app._model = "Backwards"

    report = app.import_from_source([{"Front": "chien", "Back": ""}], "French")

    assert report.added == 1


def test_the_same_first_field_in_another_note_type_is_not_a_duplicate(
    app, anki_connect
):
    _load(app)
    app._model = "Backwards"

    assert _load(app).added == 1


@pytest.fixture
def add_audio(app):
    """Attach the given media to every card."""

    def register(*media):
        def add(card):
            card["Back"] = " ".join(m.media_ref for m in media)
            return card, list(media)

        app.register_card_processor(add)

    return register


def test_media_is_sent_as_data_and_stored_before_the_card(app, anki_connect, add_audio):
    add_audio(CardMedia(b"audio", ".mp3"))
    # the store is still running the first few times the loader asks
    anki_connect.polls_until_done = 3

    assert _load(app).added == 1

    methods = [method for method, _ in anki_connect.calls]
    (store,) = [p for method, p in anki_connect.calls if method == "media.store"]
    assert store["source"] == {"data": "YXVkaW8="}
    assert methods[-1] == "notes.create"
    assert methods.count("operations.get") == 4


def test_a_failed_store_fails_only_that_card(app, anki, anki_connect, add_audio):
    add_audio(CardMedia(b"audio", ".mp3"))
    anki_connect.errors["media.store"] = RpcError(1012, "ioError", "Disk full.")

    assert _load(app).failed == 1
    assert anki.notes() == []

    del anki_connect.errors["media.store"]
    assert _load(app).added == 1


def test_media_stored_before_another_file_fails_is_taken_back_out(
    app, anki, anki_connect, add_audio, monkeypatch
):
    one, two = CardMedia(b"one", ".mp3"), CardMedia(b"two", ".mp3")
    add_audio(one, two)
    store = anki_connect.do_media_store

    def fail_on_the_second(filename, **params):
        if filename == two.desired_name:
            raise RpcError(1012, "ioError", "Disk full.")
        return store(filename, **params)

    monkeypatch.setattr(anki_connect, "do_media_store", fail_on_the_second)

    report = _load(app)

    assert "Disk full" in report.errors[0].detail
    assert anki.media_names() == []


def test_the_original_error_is_reported_if_media_can_not_be_taken_back_out(
    app, anki_connect, add_audio
):
    add_audio(CardMedia(b"audio", ".mp3"))
    anki_connect.errors["notes.create"] = RpcError(1003, "editorConflict", "Oops.")
    anki_connect.errors["media.delete"] = RpcError(1012, "ioError", "Locked.")

    report = _load(app)

    assert "Oops." in report.errors[0].detail


def test_a_card_added_despite_an_error_may_have_been_added_and_keeps_its_media(
    app, anki_connect, add_audio
):
    """The add-on can fail after it has written the card, for example in another
    add-on's hook."""
    add_audio(CardMedia(b"audio", ".mp3"))

    def fail():
        raise RpcError(-32603, "internalError", "Oops.")

    anki_connect.after["notes.create"] = fail

    report = _load(app)

    assert report.failed == 1
    assert "may have been added" in report.errors[0].detail
    assert "Oops." in report.errors[0].detail
    assert len(anki_connect.notes) == 1
    assert len(anki_connect.media) == 1


def test_media_over_the_size_limit_fails_before_anything_is_sent_for_the_card(
    app, anki_connect, add_audio
):
    add_audio(CardMedia(b"small", ".mp3"), CardMedia(bytes(13_000_000), ".wav"))

    report = _load(app)

    assert report.failed == 1
    assert "too large" in report.errors[0].detail
    assert {method for method, _ in anki_connect.calls} == {
        "collection.get",
        "noteTypes.get",
        "decks.create",
    }


def test_media_just_under_the_size_limit_is_stored(app, anki, add_audio):
    add_audio(CardMedia(bytes(12_500_000), ".wav"))

    assert _load(app).added == 1


def test_a_collection_path_is_not_needed_where_there_is_no_default(
    anki_connect, monkeypatch
):
    monkeypatch.setattr("hanky.config._get_system", lambda: "Windows")
    config = Config(ANKI_CONNECT_URL=anki_connect.url)

    pipeline = HankyPipeline("Basic", config=config, loader=AnkiConnectLoader())

    assert _load(pipeline).added == 1


def test_session_is_not_supported(app):
    with pytest.raises(SessionNotSupportedError, match="AnkiConnectLoader"):
        with app.session():
            pass


def test_a_run_says_which_profile_is_used_and_that_there_is_no_backup(
    app, anki, tmp_path, capsys
):
    fpath = tmp_path / "French.csv"
    fpath.write_text("Front,Back\nchien,dog\n")

    _run_app(app, ["pipe", str(fpath)])

    out = capsys.readouterr().out
    assert "Test Profile" in out
    assert "No backup" in out
    assert out.index("Test Profile") < out.index("Loading into deck")
    assert len(anki.notes()) == 1
    assert not Path(app.config.BACKUP_FOLDER).exists()


def test_a_run_only_uses_the_profile_it_printed(app, anki_connect, tmp_path):
    fpath = tmp_path / "French.csv"
    fpath.write_text("Front,Back\nchien,dog\n")

    def switch():
        anki_connect.session = "session-2"

    # the first request after connecting
    anki_connect.before["noteTypes.get"] = switch

    with pytest.raises(LoadInterruptedError):
        _run_app(app, ["pipe", str(fpath)])

    methods = [method for method, _ in anki_connect.calls]
    assert methods.count("collection.get") == 1
    assert anki_connect.notes == []


def test_a_dry_run_changes_nothing_and_does_not_mention_backups(
    app, anki_connect, tmp_path, capsys
):
    fpath = tmp_path / "French.csv"
    fpath.write_text("Front,Back\nchien,dog\n")

    _run_app(app, ["pipe", str(fpath), "--dry-run"])

    out = capsys.readouterr().out
    assert "Test Profile" in out
    assert "backup" not in out.lower()
    assert {method for method, _ in anki_connect.calls} == {
        "collection.get",
        "noteTypes.get",
    }
