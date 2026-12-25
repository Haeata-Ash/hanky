from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional, Sequence

from hanky.anki_connect import AnkiConnectClient
from hanky.config import Config
from hanky.errors import AnkiConnectError, InvalidCardError, ModelNotFoundError
from hanky.loader import Loader
from hanky.media import CardMedia
from hanky.validation import Mistake, check_field_names, describe_mistake, field_text

_MISTAKES = {
    "emptyFirstField": Mistake.BLANK_FIRST_FIELD,
    "missingCloze": Mistake.MISSING_CLOZE,
    "notClozeNoteType": Mistake.CLOZE_IN_OTHER_NOTE_TYPE,
    "notClozeField": Mistake.CLOZE_IN_OTHER_FIELD,
}


@dataclass
class _NoteType:
    id: str
    fields: List[str]


@dataclass
class _PreparedNote:
    """A note AnkiConnect has validated, but not yet added."""

    note: Dict[str, Any]
    is_duplicate: bool


@dataclass
class _Connection:
    """What is known about the collection anki has open.

    Attributes:
        session: identifies the collection. Sent with every request, so that
            AnkiConnect refuses it if the user has since switched profile.
    """

    client: AnkiConnectClient
    profile: str
    session: str
    allow_duplicates: bool
    note_types: Dict[str, _NoteType]
    deck_ids: Dict[str, str]

    def call(self, method: str, **params: Any) -> Any:
        return self.client.call(method, session=self.session, **params)


class AnkiConnectLoader(Loader[_PreparedNote]):
    """Adds cards to the running Anki application, through the AnkiConnect
    add-on. Cards go to whichever profile is open, and no backup is made.
    """

    def __init__(
        self, *, url: Optional[str] = None, api_key: Optional[str] = None
    ) -> None:
        """
        Args:
            url: where AnkiConnect is listening, defaults to the config's
                ANKI_CONNECT_URL
            api_key: the key AnkiConnect is protected with, defaults to the
                config's ANKI_CONNECT_API_KEY
        """
        self._url = url
        self._api_key = api_key
        self._connection: Optional[_Connection] = None

    @contextmanager
    def open(self, config: Config) -> Iterator[None]:
        was_opened_here = self._connection is None
        if was_opened_here:
            self._connection = self._connect(config)
        try:
            yield
        finally:
            if was_opened_here:
                self._connection = None

    def _connect(self, config: Config) -> _Connection:
        client = AnkiConnectClient(
            url=config.ANKI_CONNECT_URL if self._url is None else self._url,
            api_key=(
                config.ANKI_CONNECT_API_KEY if self._api_key is None else self._api_key
            ),
        )
        try:
            collection = client.call("collection.get")
        except AnkiConnectError as e:
            if e.error_type == "collectionUnavailable":
                raise AnkiConnectError(
                    "Anki is running, but has no collection open. Choose a profile "
                    "in Anki, then try again.",
                    error_type=e.error_type,
                ) from e
            raise
        return _Connection(
            client=client,
            profile=collection["profile"],
            session=collection["session"],
            allow_duplicates=config.ALLOW_DUPLICATES,
            note_types={},
            deck_ids={},
        )

    def _connected(self) -> _Connection:
        if self._connection is None:
            raise RuntimeError("The loader must be open to do this.")
        return self._connection

    def before_run(self, config: Config, dry_run: bool) -> None:
        with self.open(config):
            print(f"Using Anki profile '{self._connected().profile}'.")
        if not dry_run:
            print("No backup is made when loading through AnkiConnect.")

    def check_model(self, model_name: str) -> None:
        connection = self._connected()
        try:
            found = connection.call("noteTypes.get", noteType={"name": model_name})
        except AnkiConnectError as e:
            if e.error_type == "notFound":
                raise ModelNotFoundError(
                    f"Model '{model_name}' does not exist in your anki collection. Ensure it has been added before using it with hanky."
                ) from e
            raise
        connection.note_types[model_name] = _NoteType(
            id=found["id"], fields=[field["name"] for field in found["fields"]]
        )

    def ensure_deck(self, deck_name: str) -> None:
        connection = self._connected()
        # returns the existing deck if there is one
        deck = connection.call("decks.create", name=deck_name)
        # anki may tidy up the name, so the deck is referred to by its id
        connection.deck_ids[deck_name] = deck["id"]

    def prepare_card(
        self, deck_name: str, model_name: str, card: dict
    ) -> _PreparedNote:
        connection = self._connected()
        note_type = connection.note_types[model_name]
        # AnkiConnect ignores missing fields
        check_field_names(card, note_type.fields)

        note = {
            "noteType": {"id": note_type.id},
            "deck": {"id": connection.deck_ids[deck_name]},
            "fields": _fields(card),
            "duplicates": {
                "allow": connection.allow_duplicates,
                "scope": "collection",
                "acrossNoteTypes": False,
            },
            # the direct loader has no such check
            "rejectEmptyQuestions": False,
        }
        issues = connection.call("notes.validate", note=note)["issues"]

        # a card can be a duplicate and have something wrong with it too
        for issue in issues:
            if issue["type"] in _MISTAKES:
                mistake = _MISTAKES[issue["type"]]
                raise InvalidCardError(
                    describe_mistake(mistake, model_name, note_type.fields[0])
                )
            if issue["type"] != "duplicate":
                raise InvalidCardError(issue["message"])

        return _PreparedNote(note=note, is_duplicate=bool(issues))

    def commit_card(
        self, prepared: _PreparedNote, card: dict, media: Sequence[CardMedia]
    ) -> None:
        if media:
            raise AnkiConnectError(
                "The card has media, which can't be added through AnkiConnect yet. "
                "Use DirectLoader for cards with media."
            )
        self._connected().call(
            "notes.create", **{**prepared.note, "fields": _fields(card)}
        )


def _fields(card: dict) -> Dict[str, str]:
    return {name: field_text(value) for name, value in card.items()}
