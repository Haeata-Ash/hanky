"""The interface between a pipeline and the way it puts cards into Anki.

Internal: the loaders themselves are public, but this interface may change.
"""

from abc import ABC, abstractmethod
from typing import (
    Any,
    ContextManager,
    Generic,
    Optional,
    Protocol,
    Sequence,
    TypeVar,
)

from hanky.config import Config
from hanky.media import CardMedia


class ConnectionLostError(Exception):
    """Raised by a loader when it can no longer reach the collection it opened,
    so there is no point trying any more cards.

    Chained from the error which describes what happened.

    Attributes:
        card_detail: what to report about the card being loaded, if any
    """

    def __init__(self, reason: str, card_detail: Optional[str] = None) -> None:
        super().__init__(reason)
        self.card_detail = card_detail or f"The card was not added. {reason}"


class Prepared(Protocol):
    """A card which has been checked, but not yet added.

    Attributes:
        is_duplicate: whether the card should be skipped as a duplicate.
            Always false when duplicates are allowed.
    """

    is_duplicate: bool


PreparedT = TypeVar("PreparedT", bound=Prepared)


class Loader(ABC, Generic[PreparedT]):
    """Puts finished cards, and their media and decks, into Anki.

    Other than :meth:`open` and :meth:`before_run`, methods may only be called
    while the loader is open. Those methods raise :class:`ConnectionLostError`
    if the load can't continue. Any other error is about the one card.
    """

    @abstractmethod
    def open(self, config: Config) -> ContextManager[Any]:
        """Connect to Anki for the duration of a ``with`` block.

        May be nested: only the outermost block connects and disconnects, and
        its config is the one used throughout.
        """

    @abstractmethod
    def before_run(self, config: Config, dry_run: bool) -> None:
        """Do any work needed before a command line run, such as a backup."""

    @abstractmethod
    def check_model(self, model_name: str) -> None:
        """Check that a model/note type exists.

        Raises:
            ModelNotFoundError: it does not
        """

    @abstractmethod
    def ensure_deck(self, deck_name: str) -> None:
        """Create a deck, unless it already exists."""

    @abstractmethod
    def prepare_card(
        self,
        deck_name: str,
        model_name: str,
        card: dict,
        media: Sequence[CardMedia],
    ) -> PreparedT:
        """Settle everything that could reject a card, without changing
        anything in Anki. Raises if the card can't be added."""

    @abstractmethod
    def commit_card(
        self, prepared: PreparedT, card: dict, media: Sequence[CardMedia]
    ) -> None:
        """Add a prepared card and its media, or neither. The exception is when
        there is no telling whether the card was added: its media is then kept.

        Args:
            prepared: the card to add, from :meth:`prepare_card`
            card: the card's field values, updated in place so its media
                references point at the names anki stored the media under
            media: the media to store with the card
        """
