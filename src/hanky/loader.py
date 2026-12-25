"""The interface between a pipeline and the way it puts cards into Anki.

Internal: the loaders themselves are public, but this interface may change.
"""

from abc import ABC, abstractmethod
from typing import Any, ContextManager, Generic, Protocol, Sequence, TypeVar

from anki.collection import Collection

from hanky.config import Config
from hanky.media import CardMedia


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

    Other than :meth:`open`, :meth:`session` and :meth:`before_run`, methods
    may only be called while the loader is open.
    """

    @abstractmethod
    def open(self, config: Config) -> ContextManager[Any]:
        """Connect to Anki for the duration of a ``with`` block.

        May be nested: only the outermost block connects and disconnects, and
        its config is the one used throughout.
        """

    @abstractmethod
    def session(self, config: Config) -> ContextManager[Collection]:
        """Like :meth:`open`, but gives script authors the anki collection."""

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
    def prepare_card(self, deck_name: str, model_name: str, card: dict) -> PreparedT:
        """Settle everything that could reject a card, without changing
        anything in Anki. Raises if the card can't be added."""

    @abstractmethod
    def commit_card(
        self, prepared: PreparedT, card: dict, media: Sequence[CardMedia]
    ) -> None:
        """Add a prepared card and its media, or neither.

        Args:
            prepared: the card to add, from :meth:`prepare_card`
            card: the card's field values, updated in place so its media
                references point at the names anki stored the media under
            media: the media to store with the card
        """
