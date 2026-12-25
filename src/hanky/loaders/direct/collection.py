"""What the direct loader does to an anki collection once it is open."""

from dataclasses import dataclass
from pathlib import Path
from typing import List, Sequence

from anki.collection import Collection
from anki.decks import DeckId
from anki.models import NotetypeDict
from anki.notes import Note, NoteFieldsCheckResult

from hanky.loaders.card_fields import (
    Mistake,
    check_field_names,
    describe_mistake,
    field_text,
)
from hanky.errors import InvalidCardError, ModelNotFoundError
from hanky.media import CardMedia


def backup_collection(col: Collection, backup_folder: str):
    """Backups the anki collection to a folder

    Args:
        col: The anki collection to backup
        backup_folder: the directory/folder to store the backup in
    """
    folder_path = Path(backup_folder)
    folder_path.mkdir(parents=True, exist_ok=True)
    if not col.create_backup(
        backup_folder=backup_folder,
        force=True,
        wait_for_completion=True,
    ):
        raise RuntimeError("Unable to create backup of anki collection.")


@dataclass
class PreparedCard:
    """A note built and checked against the collection, but not yet added.

    Attributes:
        note: the anki note, with its fields already filled in
        deck_id: the id of the deck the note will be added to
        is_duplicate: whether anki considers this a duplicate of a note
            already in the collection. Always false when duplicates are
            allowed.
    """

    note: Note
    deck_id: DeckId
    is_duplicate: bool


def _write_fields(note: Note, card: dict) -> None:
    """Write card values onto a note, as the strings anki stores."""
    for k, v in card.items():
        note[k] = field_text(v)


_MISTAKES = {
    NoteFieldsCheckResult.EMPTY: Mistake.BLANK_FIRST_FIELD,
    NoteFieldsCheckResult.MISSING_CLOZE: Mistake.MISSING_CLOZE,
    NoteFieldsCheckResult.NOTETYPE_NOT_CLOZE: Mistake.CLOZE_IN_OTHER_NOTE_TYPE,
    NoteFieldsCheckResult.FIELD_NOT_CLOZE: Mistake.CLOZE_IN_OTHER_FIELD,
}


def find_model(col: Collection, model_name: str) -> NotetypeDict:
    """Find a model/note type by name.

    Raises:
        ModelNotFoundError: it doesn't exist
    """
    model = col.models.by_name(model_name)
    if model is None:
        raise ModelNotFoundError(
            f"Model '{model_name}' does not exist in your anki collection. Ensure it has been added before using it with hanky."
        )
    return model


def prepare_card(
    col: Collection,
    deck_name: str,
    model_name: str,
    card: dict,
    allow_duplicates: bool = False,
) -> PreparedCard:
    """Build a note of a given model type and check whether it can be added,
    without adding it or otherwise touching the collection.

    Args:
        col: The anki collection the card is destined for
        deck_name: the full destination deck name as a seen in anki.
        model_name: the name of the flash card model as seen in anki.
        card: the card's field values
        allow_duplicates: never report the card as a duplicate. Mistakes in
            the card are still rejected.

    Returns:
        A :class:`PreparedCard`

    Raises:
        ModelNotFoundError: The model doesn't exist
        ValueError: The deck doesn't exist
        KeyError: The card is missing a field, or has one the model does not
        InvalidCardError: The first field is blank, or cloze deletions are
            missing or used where they aren't supported
    """
    model = find_model(col, model_name)
    deck_id = col.decks.id(deck_name, create=False)
    if deck_id is None:
        raise ValueError(
            f"Deck '{deck_name}' does not exist in your anki collection. Ensure it has been created before using it with hanky."
        )

    expected_fields = col.models.field_names(model)
    check_field_names(card, expected_fields)

    note = col.new_note(model)
    _write_fields(note, card)

    # anki's check gives a single result, and only says a card is a duplicate
    # if there is nothing else wrong with it
    state = note.fields_check()
    if state in _MISTAKES:
        raise InvalidCardError(
            describe_mistake(_MISTAKES[state], model_name, expected_fields[0])
        )
    is_duplicate = not allow_duplicates and state == NoteFieldsCheckResult.DUPLICATE

    return PreparedCard(note=note, deck_id=deck_id, is_duplicate=is_duplicate)


def commit_card(
    col: Collection,
    prepared: PreparedCard,
    card: dict,
    media: Sequence[CardMedia],
) -> None:
    """Write a card's media AND add the card, or leave the collection as it
    was found.

    Anki writes media and adds notes independently, so if we fail to write
    the card to the collection here we go back and remove added media.

    Callers should only reach here once :func:`prepare_card` has said the card is
    addable.

    Args:
        col: The anki collection to add the card and its media to
        prepared: the note to add, from :func:`prepare_card`
        card: the card's field values, updated in place so its media
            references point at the names anki stored the media under
        media: the media to write before adding the card
    """
    introduced: List[str] = []
    try:
        for m in media:
            already_had = col.media.have(m.desired_name)
            actual_fname = col.media.write_data(m.desired_name, m.data)
            if not already_had or actual_fname != m.desired_name:
                introduced.append(actual_fname)
            m.replace_refs(actual_fname, card)

        # again, as the media references may have changed since it was prepared
        _write_fields(prepared.note, card)
        col.add_note(prepared.note, prepared.deck_id)
    except Exception:
        if introduced:
            col.media.trash_files(introduced)
        raise


def add_deck(col: Collection, deck_name: str):
    """Adds a deck to anki. If the deck already exists nothing will happen

    Args:
        col: The anki collection to add the deck to
        deck_name: the full name of the deck to be added
    """
    col.decks.id(deck_name)
