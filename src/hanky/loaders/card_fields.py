"""What a card's fields must be named and contain, and the text stored for them.

Shared by every loader so that they agree. Most of the checking is done by Anki:
this gives its results one set of names and messages.
"""

from enum import Enum, auto
from typing import Any, Mapping, Sequence


class Mistake(Enum):
    """Something in a card's content which is almost certainly a mistake."""

    BLANK_FIRST_FIELD = auto()
    MISSING_CLOZE = auto()
    CLOZE_IN_OTHER_NOTE_TYPE = auto()
    CLOZE_IN_OTHER_FIELD = auto()


def field_text(value: Any) -> str:
    """The text anki stores for a card's value.

    None means there is no value, such as a column missing from a short csv
    row, so it is an empty field.
    """
    return "" if value is None else str(value).strip()


def check_field_names(card: Mapping, expected: Sequence[str]) -> None:
    """Check that a card has exactly the fields its note type does.

    Raises:
        KeyError: a field is missing, or isn't in the note type
    """
    for name in expected:
        if name not in card:
            raise KeyError(f"Expected field '{name}' is missing.")
    for name in card:
        if name not in expected:
            raise KeyError(f"The note type has no field '{name}'.")


def describe_mistake(mistake: Mistake, model_name: str, first_field: str) -> str:
    """Say what is wrong with a card."""
    return {
        Mistake.BLANK_FIRST_FIELD: f"The first field '{first_field}' is blank.",
        Mistake.MISSING_CLOZE: (
            f"'{model_name}' is a cloze note type, but the card has no cloze "
            f"deletion such as '{{{{c1::answer}}}}'."
        ),
        Mistake.CLOZE_IN_OTHER_NOTE_TYPE: (
            f"The card has a cloze deletion, but the note type '{model_name}' "
            f"doesn't support them."
        ),
        Mistake.CLOZE_IN_OTHER_FIELD: (
            f"The card has a cloze deletion in a field of '{model_name}' that "
            f"doesn't support them."
        ),
    }[mistake]
