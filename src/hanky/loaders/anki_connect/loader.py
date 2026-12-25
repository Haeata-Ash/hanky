import base64
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional, Sequence

from hanky.loaders.anki_connect.client import MAX_REQUEST_BYTES, AnkiConnectClient
from hanky.config import Config
from hanky.errors import (
    AnkiConnectAuthenticationError,
    AnkiConnectError,
    AnkiConnectUnreachableError,
    InvalidCardError,
    ModelNotFoundError,
)
from hanky.loaders.base import ConnectionLostError, Loader
from hanky.media import CardMedia
from hanky.loaders.card_fields import (
    Mistake,
    check_field_names,
    describe_mistake,
    field_text,
)

# media is sent as base64, which is a third larger, along with a little else
MAX_MEDIA_BYTES = (MAX_REQUEST_BYTES - 1024) // 4 * 3

_MISTAKES = {
    "emptyFirstField": Mistake.BLANK_FIRST_FIELD,
    "missingCloze": Mistake.MISSING_CLOZE,
    "notClozeNoteType": Mistake.CLOZE_IN_OTHER_NOTE_TYPE,
    "notClozeField": Mistake.CLOZE_IN_OTHER_FIELD,
}


# errors AnkiConnect gives before it writes anything. After any other, such as
# an internal error, there is no telling whether it did
_REFUSALS = {
    "busy",
    "editorConflict",
    "invalidParams",
    "notFound",
    "unsupportedCapability",
    "validationFailed",
}


class _UnknownResultError(AnkiConnectError):
    """Raised when a card may or may not have been added."""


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
        with _losing_connection():
            return self.client.call(method, session=self.session, **params)

    def wait_for(self, operation: dict) -> Any:
        with _losing_connection():
            return self.client.wait_for(operation)


@contextmanager
def _losing_connection() -> Iterator[None]:
    """Tell errors which mean the load can't continue apart from the rest."""
    try:
        yield
    except AnkiConnectUnreachableError as e:
        raise ConnectionLostError(str(e)) from e
    except AnkiConnectError as e:
        if e.error_type in ("staleSession", "collectionUnavailable"):
            raise ConnectionLostError(
                "The profile Anki had open was closed or switched."
            ) from e
        raise


class AnkiConnectLoader(Loader[_PreparedNote]):
    """Adds cards to the running Anki application, through the AnkiConnect
    add-on. Cards go to whichever profile is open, and no backup is made.

    Media of more than about 12 MB is too large for AnkiConnect.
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
        self,
        deck_name: str,
        model_name: str,
        card: dict,
        media: Sequence[CardMedia],
    ) -> _PreparedNote:
        connection = self._connected()
        for m in media:
            _check_size(m)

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
        connection = self._connected()
        introduced: List[str] = []
        try:
            for m in media:
                # anki may add to the end of the name, so look for those too
                stem = m.desired_name.rpartition(".")[0]
                already_had = connection.call("media.list", pattern=f"{stem}*")
                stored = connection.wait_for(
                    connection.call(
                        "media.store",
                        filename=m.desired_name,
                        source={"data": base64.b64encode(m.data).decode("ascii")},
                        # keeps the name if the content is the same
                        collision="rename",
                    )
                )
                if stored["filename"] not in already_had:
                    introduced.append(stored["filename"])
                m.replace_refs(stored["filename"], card)

            self._create_note({**prepared.note, "fields": _fields(card)})
        except (ConnectionLostError, _UnknownResultError):
            # nothing can be deleted without a connection, and if the card may
            # have been added then it needs its media
            raise
        except Exception as e:
            self._delete_media(introduced, card_error=e)
            raise

    def _create_note(self, note: Dict[str, Any]) -> None:
        try:
            self._connected().call("notes.create", **note)
        except ConnectionLostError as e:
            # if the collection has changed AnkiConnect refuses to write to it,
            # but no reply at all says nothing
            if isinstance(e.__cause__, AnkiConnectUnreachableError):
                raise ConnectionLostError(
                    str(e), card_detail=_may_have_been_added(e)
                ) from e.__cause__
            raise
        except AnkiConnectAuthenticationError:
            raise
        except AnkiConnectError as e:
            if e.error_type in _REFUSALS:
                raise
            raise _UnknownResultError(
                _may_have_been_added(e), error_type=e.error_type
            ) from e

    def _delete_media(self, filenames: Sequence[str], card_error: Exception) -> None:
        """Take back media introduced by a card which could not be added."""
        for filename in filenames:
            try:
                self._connected().call("media.delete", filename=filename)
            except AnkiConnectError:
                # why the card failed matters more than failing to tidy up
                pass
            except ConnectionLostError as e:
                raise ConnectionLostError(
                    str(e), card_detail=str(card_error)
                ) from e.__cause__


def _may_have_been_added(reason: Exception) -> str:
    return f"The card may have been added, so check for it in Anki. {reason}"


def _check_size(media: CardMedia) -> None:
    """Check that media fits in a request to AnkiConnect."""
    if len(media.data) > MAX_MEDIA_BYTES:
        raise AnkiConnectError(
            f"The card's media is too large for AnkiConnect: "
            f"{len(media.data) / 1_000_000:.1f} MB, when the limit is "
            f"{MAX_MEDIA_BYTES / 1_000_000:.1f} MB."
        )


def _fields(card: dict) -> Dict[str, str]:
    return {name: field_text(value) for name, value in card.items()}
