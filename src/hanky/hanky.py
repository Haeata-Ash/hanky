import warnings
from contextlib import contextmanager
from pathlib import Path
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    Iterator,
    List,
    Mapping,
    Optional,
    Sequence,
    TYPE_CHECKING,
)

from hanky.processors import CardProcessingException, CardProcessor
from hanky.cli import make_parser
from hanky.config import Config
from hanky.loaders.direct.loader import DirectLoader
from hanky.errors import (
    LoadInterruptedError,
    SessionNotSupportedError,
    UnsupportedFileTypeError,
)
from hanky.extractors import DEFAULT_EXTRACTORS, Extractor, make_file_extractor
from hanky.loaders.base import ConnectionLostError, Loader
from hanky.media import CardMedia
from hanky.report import CardRecord, CardStatus, LoadReport, print_report

if TYPE_CHECKING:
    from anki.collection import Collection

_DEFAULT_CONFIG_PATH = Path("~/.config/hanky/hanky.toml").expanduser()


def _warn_renamed(old: str, new: str) -> None:
    """Warn that a deprecated HankyPipeline member was used, attributing the
    warning to the code which used it."""
    warnings.warn(
        f"HankyPipeline.{old} is deprecated and will be removed in 1.0. "
        f"Use {new} instead.",
        DeprecationWarning,
        stacklevel=3,
    )


class HankyPipeline:
    """An ETL style pipeline for adding flash cards to anki. The class runs
    cards from their source to its loader, and exposes a simplified interface
    for adding transformation logic. Optionally runnable as a CLI application.

    Cards are added using the anki model/note type the pipeline was constructed
    with (a single CLI run can override it via --model).

    Keeps track of 'card processor' functions/callables which enrich or
    transform their data before adding the card to the database.

    Keeps track of 'extractor' functions which read possibly incomplete card data from files.

    Attributes:
        config: the pipeline's Config object, lazy loaded if not provided
        processors: list of user defined card processor callables, in registration order
        loader: puts finished cards into anki
        extractors: dictionary of file extensions mapped to a function which reads card data
    """

    def __init__(
        self,
        model: str,
        *,
        config: Optional[Config] = None,
        loader: Optional[Loader[Any]] = None,
    ):
        """Initializes a HankyPipeline application object

        Note: if no config object is provided, hanky will try load from the default config location,
        before finally using the default configuration values if the file does not exist.

        Args:
            model: the name of the anki model/note type to create cards with
            config: custom config object
            loader: how to put cards into anki, defaults to a
                :class:`~hanky.loaders.direct.loader.DirectLoader`
        """
        if not isinstance(model, str):
            raise TypeError(
                "'model' must be the name of an anki model/note type (a string)"
            )

        self._config = config

        self.loader: Loader[Any] = loader if loader is not None else DirectLoader()
        self._model = model
        self.processors: List[CardProcessor] = list()
        self.extractors: Dict[str, Callable[[str], Iterator[dict]]] = dict()
        for ext, spec in DEFAULT_EXTRACTORS.items():
            self.register_extractor(
                ext, spec.extractor, is_text=spec.is_text, **spec.fopen_kwargs
            )

    @property
    def config(self):
        """Hanky application configuration. Lazy loaded on first use.

        Note that if configuration is not provided, hanky will try to lazy load from
        default config file location. If the file does not exist, hanky will use the
        default configuration.

        """
        if self._config is not None:
            return self._config

        if _DEFAULT_CONFIG_PATH.is_file():
            self._config = Config.from_toml(_DEFAULT_CONFIG_PATH.as_posix())
        else:
            self._config = Config()

        return self._config

    @contextmanager
    def session(self) -> "Iterator[Collection]":
        """Opens the anki collection if it isn't already open, and closes it on exit
        including when the body raises. Any exception from the body propagates unchanged.

        Only the scope that opened the collection closes it, so sessions may
        be nested safely.

        Yields:
            The open anki :class:`~anki.collection.Collection`.

        Raises:
            SessionNotSupportedError: the pipeline's loader is not a
                :class:`~hanky.loaders.direct.loader.DirectLoader`
        """
        # Checks for a specific loader because only the direct loader has an open
        # collection to hand out. Putting session() on the Loader interface would
        # make every other loader implement it just to refuse. It stays on the
        # pipeline because existing scripts call it here.
        if not isinstance(self.loader, DirectLoader):
            raise SessionNotSupportedError(
                f"session() gives direct access to the anki collection, which "
                f"{type(self.loader).__name__} does not open. Use DirectLoader "
                f"if your script needs it."
            )
        with self.loader.session(self.config) as col:
            yield col

    def register_extractor(
        self, file_ext: str, extractor: Extractor, is_text=True, **fopen_kwargs
    ) -> None:
        """Register a function to use to extract card data from files with a certain extension.

        Args:
            file_ext:
                the file ext, including the dot, for example '.csv'
            extractor: the callable which takes an IO object and returns
                dictionaries of card data
            is_text: If the extractor reads the file as text (rather than binary),
                true if it does
            fopen_kwargs: Any other keyword args to be passed to open() call

        Returns:
            None
        """
        # extensions are matched case-insensitively
        file_ext = file_ext.lower()
        self.extractors[file_ext] = make_file_extractor(
            extractor, is_text, **fopen_kwargs
        )

    def register_card_processor(
        self,
        processor: Callable[[dict], dict],
        required_fields: List[str] = [],
    ) -> None:
        """Adds a python callable to be called as a processor during a pipeline run.

        The callable will be called with the first argument being the card
        data (a dictionary mapping field names to values) BEFORE the card
        is added to the anki database. A registered function could be used
        to alter existing card data (transform), add data (enrich) or anything else.

        If multiple callables are registered, they will be called in the same
        order in which they were registered.

        Args:
            processor: the callable to apply to each card. Any parameters
                declared on it beyond the card are automatically treated as
                expected key word arguments - see
                :class:`~hanky.processors.CardProcessor`.
            required_fields: list of fields expected to be present in the card
                when the callable is applied

        Returns:
            None
        """
        self.processors.append(CardProcessor(processor, required_fields))

    def card_processor(self, required_fields: List[str] = []):
        """Decorator which automatically registers a card processor function

        A card processor takes a card (dictionary of field, value pairs) and any
        defined arguments and then performs some action based on its fields or
        values. For example it could be used to:
            - generate media, such as audio based on the field of a card
            - query an api for a translation, based on the field of a card
            - ensure all fields are lower case
            - perform a mathmatical operation then write back the answer as a string
            - set a field of a card which is currently missing

        The decorated function will be called on every card each time the pipeline
        is run, whether via the CLI or the import_from_* methods. The first argument
        to the decorated function will always be the card data as a dictionary of
        fields, value pairs. Any further parameters it declares are automatically
        treated as key word arguments passed in from the command line via
        `--args key=value`: a parameter with no default is required, one with a
        default is optional.

        The decorated function must return a dictionary.

        Args:
            required_fields: list of fields expected to be present in the card
                when the card processor is called.

        Returns:
            Decorated card processor function
        """

        def decorator(func):
            self.register_card_processor(func, required_fields)
            return func

        return decorator

    def get_extractor(self, suffix) -> Callable:
        """Get the extractor function for a particular file extension"""
        suffix = suffix.lower()
        if suffix not in self.extractors:
            supported = ", ".join(sorted(self.extractors)) or "none"
            raise UnsupportedFileTypeError(
                f"No extractor is registered for the file extension '{suffix}'. "
                f"Supported extensions: {supported}. Register an extractor for "
                f"this extension with register_extractor()."
            )
        return self.extractors[suffix]

    # Deprecated aliases from when extractors were called loaders, kept until
    # 1.0. See docs/adr/0001.

    def register_loader(
        self, file_ext: str, loader: Extractor, is_text=True, **fopen_kwargs
    ) -> None:
        """Deprecated alias for :meth:`register_extractor`."""
        _warn_renamed("register_loader()", "register_extractor()")
        self.register_extractor(file_ext, loader, is_text, **fopen_kwargs)

    def get_loader(self, suffix) -> Callable:
        """Deprecated alias for :meth:`get_extractor`."""
        _warn_renamed("get_loader()", "get_extractor()")
        return self.get_extractor(suffix)

    @property
    def loaders(self) -> Dict[str, Callable[[str], Iterator[dict]]]:
        """Deprecated alias for ``extractors``."""
        _warn_renamed("loaders", "extractors")
        return self.extractors

    @loaders.setter
    def loaders(self, value: Dict[str, Callable[[str], Iterator[dict]]]) -> None:
        _warn_renamed("loaders", "extractors")
        self.extractors = value

    def import_from_source(
        self,
        source: Iterable[Mapping],
        deck_name: str,
        fail_fast: bool = False,
        dry_run: bool = False,
        verbose: bool = False,
        **model_args,
    ) -> LoadReport:
        """Load cards from any iterable of dictionaries into a deck.

        By default a card that cannot be added is recorded then skipped and loading
        continues with the next card. Pass ``fail_fast=True`` to instead raise
        on the first such card.

        Args:
            source: any iterable yielding dictionaries (mappings) of card
                field names to values
            deck_name: the name of the destination deck
            fail_fast: raise on the first bad card instead of collecting it
            dry_run: run card processors and build the report as normal, but
                don't create the deck, write media, or add any cards. Duplicate
                and invalid cards will not be found.
            verbose: record every added/skipped card's dictionary on the
                returned report (see :attr:`~hanky.report.LoadReport.records`),
                for a caller to print or inspect.
            **model_args: arguments to provide to the card processor functions

        Returns:
            A :class:`LoadReport` describing what was added, skipped and failed.

        Raises:
            ModelNotFoundError: the pipeline's model does not exist in the collection
            LoadInterruptedError: the connection to anki was lost partway through.
                Its report covers the cards up to then.
            Exception: if ``fail_fast`` is set, whatever a bad card raised
        """

        with self.loader.open(self.config):
            added = 0
            skipped = 0
            records: List[CardRecord] = []
            try:
                self.loader.check_model(self._model)

                if not dry_run:
                    self.loader.ensure_deck(deck_name)

                for item in source:
                    try:
                        if not isinstance(item, Mapping):
                            raise ValueError(
                                f"Card source for model '{self._model}' yielded a "
                                f"{type(item).__name__}, expected a dictionary (mapping)."
                            )
                        card_status: CardStatus = "added"
                        card = dict(item)
                        media: List[CardMedia] = []
                        for t in self.processors:
                            card, new_media = t(card, **model_args)
                            media += new_media

                        if dry_run:
                            added += 1
                            card_status = "added"
                        else:
                            # settle everything that could reject this card before
                            # writing any of its media
                            prepared = self.loader.prepare_card(
                                deck_name, self._model, card, media
                            )

                            if prepared.is_duplicate:
                                skipped += 1
                                card_status = "skipped"
                            else:
                                self.loader.commit_card(prepared, card, media)
                                added += 1
                                card_status = "added"

                        # we only put added/skipped card content in report
                        # with verbose
                        if verbose:
                            records.append(CardRecord(card, card_status))
                    except ConnectionLostError as e:
                        records.append(
                            CardRecord(card=item, status="failed", detail=e.card_detail)
                        )
                        raise
                    except Exception as e:
                        # inject model info into exception which processor doesn't know
                        if isinstance(e, CardProcessingException):
                            e.model = self._model
                        if fail_fast:
                            raise
                        records.append(
                            CardRecord(card=item, status="failed", detail=str(e))
                        )
            except ConnectionLostError as e:
                raise LoadInterruptedError(
                    f"The load was stopped before it finished. {e}",
                    LoadReport(added=added, skipped=skipped, records=records),
                ) from e.__cause__

            return LoadReport(added=added, skipped=skipped, records=records)

    def import_from_file(
        self,
        fpath: str,
        deck_name: Optional[str] = None,
        fail_fast: bool = False,
        dry_run: bool = False,
        verbose: bool = False,
        **model_args,
    ) -> LoadReport:
        """Load cards from a file into a deck.

        Reads the file using the extractor registered for its extension and feeds
        the resulting dictionaries into :meth:`import_from_source`.

        Args:
            fpath: the path to the file
            deck_name: Optionally the name of the deck. Defaults to the
                filename without its extension.
            fail_fast: raise on the first bad card instead of collecting it
            dry_run: see :meth:`import_from_source`
            verbose: see :meth:`import_from_source`
            **model_args: arguments to provide to the card processor functions

        Returns:
            A :class:`LoadReport`, with the file path recorded against any
            errors.
        """
        path = Path(fpath).absolute()

        # deck is the specified name or filename without extension
        deck_name = deck_name if deck_name else path.stem

        source = self.get_extractor(path.suffix)(str(path))
        try:
            report = self.import_from_source(
                source,
                deck_name,
                fail_fast=fail_fast,
                dry_run=dry_run,
                verbose=verbose,
                **model_args,
            )
        except LoadInterruptedError as e:
            e.report = e.report.with_source(str(path))
            raise
        return report.with_source(str(path))

    def import_from_dir(
        self,
        root_dir: str,
        glob_pattern: str,
        recursive=False,
        fail_fast: bool = False,
        dry_run: bool = False,
        verbose: bool = False,
        **model_args,
    ) -> LoadReport:
        """Load cards from file(s) inside a directory.

        The deck names are built from the relative paths of each file from the
        root directory. So the following file system structure with root directory
        'french':
        french
        ├── animals.csv
        ├── bodies.csv
        ├── clothing.csv
        └── grammar
            └── passe_compose.csv

        Results in the following decks:
        french
        french::animals
        french::bodies
        french::clothing
        french::grammar
        french::grammar::passe_compose

        Args:
            root_dir: The root directory in which to find the files
            glob_pattern: A glob pattern such as '*.csv' to match the desired files
            recursive: whether or not to descend into sub directories, defaults to false
            fail_fast: raise on the first bad card instead of collecting it
            dry_run: see :meth:`import_from_source`
            verbose: see :meth:`import_from_source`
            **model_args: arguments to provide to the card processor functions

        Returns:
            A :class:`LoadReport` aggregating the results across every file.
        """
        root = Path(root_dir).expanduser()

        root_deck = root.name

        def _glob(root, pattern, recursive):
            if recursive:
                for path in root.rglob(pattern):
                    yield path
            else:
                for path in root.glob(pattern):
                    yield path

        report = LoadReport()

        # open the loader once, nested calls in import_from_file will reuse it
        with self.loader.open(self.config):
            for path in _glob(root, glob_pattern, recursive):
                if path.is_file():
                    path = path.relative_to(root)
                    abs_path = root.joinpath(path)
                    parents = [p.name for p in reversed(path.parents)]

                    # don't need the first empty entry for the current directory
                    parents.pop(0)
                    deck_list = [root_deck]

                    i = 0
                    while i < len(parents):
                        deck_list.append(parents[i])
                        i += 1
                    deck_list.append(path.stem)
                    full_deck = "::".join(deck_list)

                    try:
                        report += self.import_from_file(
                            str(abs_path),
                            deck_name=full_deck,
                            fail_fast=fail_fast,
                            dry_run=dry_run,
                            verbose=verbose,
                            **model_args,
                        )
                    except LoadInterruptedError as e:
                        e.report = report + e.report
                        raise

        return report

    def run(self) -> None:
        """Run the HankyPipeline object as a CLI application. With
        the default loader, this method performs a backup of the current anki
        collection, unless run with ``--dry-run``.

        """
        _run_app(self)


def _run_app(app: HankyPipeline, args: Optional[Sequence[str]] = None):
    """Run a HankyPipeline object as a CLI application"""

    # check if we should show --args option
    # no need if there are no defined card processors
    parser = make_parser(bool(app.processors))

    if args is None:
        parsed_args = parser.parse_args()
    else:
        parsed_args = parser.parse_args(args)

    # model arguments we handle seperately
    # since can't check if they are present in
    # the namespace
    model_args = {}
    try:
        model_args = parsed_args.args
    except AttributeError:
        pass

    # TODO: shouldn't really mutate _model like this
    if parsed_args.model is not None:
        app._model = parsed_args.model

    dry_run = parsed_args.dry_run
    if dry_run:
        print("Dry run: no changes will be made to your anki collection.")
    verbose = parsed_args.verbose

    report = LoadReport()
    # opened once for the whole run, so that cards can only go to the collection
    # which before_run backed up, or told the user about
    with app.loader.open(app.config):
        app.loader.before_run(app.config, dry_run)
        try:
            if parsed_args.operation == "pipe":
                print(
                    f"Loading into deck {parsed_args.deck} from file {parsed_args.file}"
                )
                report = app.import_from_file(
                    parsed_args.file,
                    deck_name=parsed_args.deck,
                    fail_fast=parsed_args.fail_fast,
                    dry_run=dry_run,
                    verbose=verbose,
                    **model_args,
                )

            elif parsed_args.operation == "pipe-dir":
                print(f"Loading from dirrectory {parsed_args.dir}")
                report = app.import_from_dir(
                    parsed_args.dir,
                    parsed_args.pattern,
                    parsed_args.is_rec,
                    fail_fast=parsed_args.fail_fast,
                    dry_run=dry_run,
                    verbose=verbose,
                    **model_args,
                )
        except LoadInterruptedError as e:
            print_report(e.report, verbose=verbose)
            raise

    print_report(report, verbose=verbose)
