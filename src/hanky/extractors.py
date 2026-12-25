"""Extractors, which read cards from files."""

import csv
import json
from dataclasses import dataclass, field
from typing import Callable, IO, Any, Dict, Iterator, Mapping


Extractor = Callable[[IO[Any]], Iterator[dict]]


@dataclass
class ExtractorSpec:
    """How to register a default extractor: the extractor plus the open() options
    that format needs."""

    extractor: Extractor
    is_text: bool = True
    fopen_kwargs: Dict[str, Any] = field(default_factory=dict)


def json_extractor(f: IO[Any]) -> Iterator[dict]:
    """Extract cards from a JSON file.

    Accepts either a single object (one card) or a list of objects (many
    cards). Any other top-level shape is an error.
    """
    data = json.load(f)
    if isinstance(data, Mapping):
        yield dict(data)
    elif isinstance(data, list):
        yield from data
    else:
        raise ValueError(
            "JSON card file must contain an object or a list of objects, "
            f"not a {type(data).__name__}."
        )


def make_file_extractor(
    extractor: Extractor, is_text: bool = True, **fopen_kwargs
) -> Callable[[str], Iterator[dict]]:
    """Wrap an extractor so it opens a file path and yields card data.

    The returned generator opens the file (in text or binary mode) and runs it
    through ``extractor``.

    Args:
        extractor: the callable which takes an open file object and yields
            dictionaries of card data
        is_text: whether the file should be opened as text (rather than binary)
        fopen_kwargs: any other keyword args to pass to the open() call

    Returns:
        A generator function taking a file path and yielding card data.
    """

    def extractor_wrapper(fpath: str) -> Iterator[dict]:
        with open(fpath, "r" if is_text else "rb", **fopen_kwargs) as f:
            yield from extractor(f)

    return extractor_wrapper


# csv must be opened with newline="" so the csv module can handle quoted
# fields that contain embedded newlines (see the csv module docs).
DEFAULT_EXTRACTORS: Dict[str, ExtractorSpec] = {
    ".json": ExtractorSpec(json_extractor),
    ".csv": ExtractorSpec(csv.DictReader, fopen_kwargs={"newline": ""}),
}
