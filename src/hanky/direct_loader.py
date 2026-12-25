from contextlib import contextmanager
from pathlib import Path
from typing import ContextManager, Iterator, Optional, Sequence

from anki.collection import Collection

from hanky.anki_utils import (
    PreparedCard,
    add_deck,
    backup_collection,
    commit_card_with_media,
    prepare_card,
)
from hanky.config import Config, require_anki_db_path
from hanky.errors import (
    CollectionInUseError,
    CollectionNotFoundError,
    ModelNotFoundError,
)
from hanky.fs import has_handle
from hanky.loader import Loader
from hanky.media import CardMedia


class DirectLoader(Loader[PreparedCard]):
    """Adds cards by opening the anki collection file directly, so the Anki
    application must be closed. This is the default loader.

    The collection path, in-use check and backup folder come from the
    pipeline's :class:`~hanky.config.Config`.
    """

    def __init__(self) -> None:
        self._col: Optional[Collection] = None
        self._config: Optional[Config] = None

    def _open_collection(self, config: Config) -> Collection:
        """Open the anki collection.

        **The collection must be closed** with :meth:`_close_collection`, since
        it opens an sqlite db conn under the hood

        Raises an error if another process has a handle for the collection, or
        if hanky lacks the permissions to check for one at all (in which case
        it refuses to open the collection rather than assume it's safe to do
        so).
        """
        db_path = Path(require_anki_db_path(config)).expanduser().absolute()

        if not db_path.exists() or not db_path.is_file():
            raise CollectionNotFoundError(
                f"'{db_path}' either does not exist or is not a file. Please check the provided path to the anki collection."
            )

        if config.DO_SAFETY_CHECK:
            try:
                in_use = has_handle(config.ANKI_DB_PATH)
            except RuntimeError as e:
                raise CollectionInUseError(
                    f"Could not verify that no other process has the anki "
                    f"collection open ({e}). Refusing to open it, since "
                    f"doing so while another process (e.g. Anki itself) "
                    f"has it open risks database corruption. Set "
                    f"DO_SAFETY_CHECK=false in your config to bypass this "
                    f"check."
                ) from e

            if in_use:
                raise CollectionInUseError(
                    "At least one other process is using the anki database. "
                    "Ensure the Anki application is closed before using Hanky "
                    "to avoid possible database corruption. To add cards while "
                    "Anki is open, use AnkiConnectLoader in your script."
                )

        self._col = Collection(str(db_path))
        self._config = config
        return self._col

    def _close_collection(self) -> None:
        """Close the anki collection and its underlying sqlite conn."""
        if self._col is not None:
            self._col.close()
        # drop the reference so a closed collection is never handed back out
        # and a later session can re-open cleanly
        self._col = None
        self._config = None

    def _opened(self) -> tuple[Collection, Config]:
        if self._col is None or self._config is None:
            raise RuntimeError("The loader must be open to do this.")
        return self._col, self._config

    def open(self, config: Config) -> ContextManager[Collection]:
        return self.session(config)

    @contextmanager
    def session(self, config: Config) -> Iterator[Collection]:
        """Open the anki collection for the duration of a ``with`` block.

        Not part of the shared loader interface, since only this loader has a
        collection to give out. See :meth:`hanky.HankyPipeline.session`.
        """
        was_opened_here = self._col is None
        col = self._open_collection(config) if self._col is None else self._col
        try:
            yield col
        finally:
            if was_opened_here:
                self._close_collection()

    def before_run(self, config: Config, dry_run: bool) -> None:
        if dry_run:
            return
        with self.session(config) as col:
            backup_collection(col, config.BACKUP_FOLDER)

    def check_model(self, model_name: str) -> None:
        col, _ = self._opened()
        if not col.models.by_name(model_name):
            raise ModelNotFoundError(
                f"Model '{model_name}' does not exist in your anki collection. Ensure it has been added before using it with hanky."
            )

    def ensure_deck(self, deck_name: str) -> None:
        col, _ = self._opened()
        add_deck(col, deck_name)

    def prepare_card(
        self,
        deck_name: str,
        model_name: str,
        card: dict,
        media: Sequence[CardMedia],
    ) -> PreparedCard:
        col, config = self._opened()
        return prepare_card(
            col,
            deck_name,
            model_name,
            allow_duplicates=config.ALLOW_DUPLICATES,
            **card,
        )

    def commit_card(
        self, prepared: PreparedCard, card: dict, media: Sequence[CardMedia]
    ) -> None:
        col, _ = self._opened()
        commit_card_with_media(col, prepared, card, media)
