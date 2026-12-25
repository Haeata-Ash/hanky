"""What is particular to loading through AnkiConnect. Behaviour it shares with
the direct loader is covered by the tests marked with ``ALL_LOADERS``."""

import socket
from pathlib import Path

import pytest

from hanky import AnkiConnectLoader, CardMedia, Config, HankyPipeline
from hanky.errors import (
    AnkiConnectAuthenticationError,
    AnkiConnectError,
    AnkiConnectOutdatedError,
    AnkiConnectUnreachableError,
    ConfigError,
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


def test_the_key_is_not_shown_when_the_config_is_printed():
    assert "secret" not in repr(Config(ANKI_CONNECT_API_KEY="secret"))


def test_nothing_listening_is_an_unreachable_error():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    loader = AnkiConnectLoader(url=f"http://127.0.0.1:{port}")

    with pytest.raises(AnkiConnectUnreachableError, match="Anki is running"):
        _load(_pipeline(loader))


def test_no_answer_in_time_is_an_unreachable_error(monkeypatch):
    monkeypatch.setattr("hanky.anki_connect._TIMEOUT_SECONDS", 0.05)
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


def test_a_card_with_media_fails_and_is_not_added(app, anki):
    media = CardMedia(b"audio", ".mp3")

    def add_audio(card):
        card["Back"] = media.media_ref
        return card, media

    app.register_card_processor(add_audio)

    report = _load(app)

    assert (report.added, report.failed) == (0, 1)
    assert "media" in report.errors[0].detail
    assert anki.notes() == []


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
