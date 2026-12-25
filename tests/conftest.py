from pathlib import Path

import pytest
from anki.collection import Collection
from fake_anki_connect import FakeAnkiConnect, RpcError
from hanky.loaders.anki_connect.loader import AnkiConnectLoader
from hanky.hanky import HankyPipeline
from hanky.config import Config
import hanky.hanky as hanky_module
import hanky.config as config_module


@pytest.fixture(autouse=True)
def fake_default_config(tmp_path, monkeypatch):
    """Useful if testing on a system with default config file which
    we don't want to use
    """
    monkeypatch.setattr(
        hanky_module, "_DEFAULT_CONFIG_PATH", tmp_path / "no_such_config.toml"
    )


@pytest.fixture(autouse=True)
def fake_default_backup_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(
        config_module,
        "_get_default_backup_folder",
        lambda: str(tmp_path / "default_backups"),
    )


@pytest.fixture
def loader_kind():
    """Which loader the ``app`` fixture uses. Tests of behaviour every loader
    shares override this by parametrizing it, see ``ALL_LOADERS``."""
    return "direct"


ALL_LOADERS = pytest.mark.parametrize("loader_kind", ["direct", "anki-connect"])


@pytest.fixture
def anki_connect():
    with FakeAnkiConnect() as fake:
        yield fake


@pytest.fixture(autouse=True)
def app(
    request, loader_kind, tmp_path, fake_default_config, fake_default_backup_folder
):
    db_path = tmp_path / "collection.anki2"
    backup_folder = str(tmp_path / "backups")

    if loader_kind == "anki-connect":
        yield HankyPipeline(
            "Basic",
            config=Config(
                # must never be opened by this loader, so doesn't exist
                ANKI_DB_PATH=str(db_path),
                BACKUP_FOLDER=backup_folder,
                ANKI_CONNECT_URL=request.getfixturevalue("anki_connect").url,
            ),
            loader=AnkiConnectLoader(),
        )
        return

    # create new collection, then close so it can be opened in test
    Collection(str(db_path)).close()

    app = HankyPipeline(
        "Basic",
        config=Config(
            ANKI_DB_PATH=str(db_path),
            DO_SAFETY_CHECK=False,
            BACKUP_FOLDER=backup_folder,
        ),
    )
    with app.session():
        yield app


class DirectAnki:
    """What ended up in the collection the direct loader writes to."""

    def __init__(self, col):
        self._col = col

    def media_names(self) -> list[str]:
        return [f.name for f in Path(self._col.media.dir()).iterdir()]

    def add_media(self, name, data):
        assert self._col.media.write_data(name, data) == name

    def fail_to_add_notes(self, monkeypatch):
        def add_note(*args, **kwargs):
            raise RuntimeError("db went away")

        monkeypatch.setattr(type(self._col), "add_note", add_note)

    def notes(self) -> list[dict]:
        return [dict(self._col.get_note(i).items()) for i in self._col.find_notes("")]

    def has_deck(self, name) -> bool:
        return self._col.decks.id(name, create=False) is not None


class FakeAnki:
    """What ended up in the fake the AnkiConnect loader sends cards to."""

    def __init__(self, fake):
        self._fake = fake

    def media_names(self) -> list[str]:
        return list(self._fake.media)

    def add_media(self, name, data):
        self._fake.media[name] = data

    def fail_to_add_notes(self, monkeypatch):
        self._fake.errors["notes.create"] = RpcError(1003, "editorConflict", "Open.")

    def notes(self) -> list[dict]:
        return [note["fields"] for note in self._fake.notes]

    def has_deck(self, name) -> bool:
        return name in self._fake.decks


@pytest.fixture
def anki(request, app, loader_kind):
    """What a user would see in Anki, whichever loader ``app`` uses."""
    if loader_kind == "anki-connect":
        return FakeAnki(request.getfixturevalue("anki_connect"))
    return DirectAnki(app.loader._col)
