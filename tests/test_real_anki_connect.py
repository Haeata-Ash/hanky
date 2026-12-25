"""Checks hanky, and our fake of AnkiConnect, against the real add-on.

Skipped unless it is asked for, since it needs Anki to be open and ADDS CARDS TO
THE OPEN PROFILE. Create a throwaway profile for it, open that profile in Anki,
then name it:

    HANKY_TEST_PROFILE="hanky test" uv run pytest tests/test_real_anki_connect.py

The profile needs Anki's built in Basic and Cloze note types. To also check what
happens when the user switches profile, name a second throwaway profile with
HANKY_TEST_OTHER_PROFILE. The test switches Anki to it, and leaves it open.

HANKY_TEST_ANKI_CONNECT_URL and HANKY_TEST_ANKI_CONNECT_API_KEY are only needed
if the add-on isn't using its default settings.
"""

import os
import uuid

import pytest

from hanky import (
    AnkiConnectLoader,
    CardMedia,
    Config,
    HankyPipeline,
    LoadInterruptedError,
)
from hanky.loaders.anki_connect.client import AnkiConnectClient
from hanky.errors import AnkiConnectError

PROFILE = os.environ.get("HANKY_TEST_PROFILE")
OTHER_PROFILE = os.environ.get("HANKY_TEST_OTHER_PROFILE")
URL = os.environ.get("HANKY_TEST_ANKI_CONNECT_URL", "http://127.0.0.1:8765")
API_KEY = os.environ.get("HANKY_TEST_ANKI_CONNECT_API_KEY", "")

pytestmark = pytest.mark.skipif(not PROFILE, reason="HANKY_TEST_PROFILE is not set")


@pytest.fixture
def client():
    """Refuses to go any further unless the throwaway profile is the one open."""
    client = AnkiConnectClient(URL, API_KEY)
    active = client.call("collection.get")["profile"]
    if active != PROFILE:
        pytest.fail(
            f"Anki has the profile '{active}' open, not the throwaway profile "
            f"'{PROFILE}'. Nothing was changed."
        )
    return client


@pytest.fixture
def word():
    """Differs each time, so that cards from earlier runs aren't duplicates."""
    return f"word-{uuid.uuid4().hex}"


@pytest.fixture
def make_pipeline(client):
    def make(model="Basic", **config):
        # no collection path, as it must never be used
        return HankyPipeline(
            model,
            config=Config(ANKI_DB_PATH="/no/such/collection.anki2", **config),
            loader=AnkiConnectLoader(url=URL, api_key=API_KEY),
        )

    return make


def _load(pipeline, *cards):
    return pipeline.import_from_source(cards, "hanky test::real")


def _fields_of(client, word):
    """The fields of every note which mentions a word."""
    ids = client.call("notes.search", query=word)["ids"]
    return [client.call("notes.get", id=i)["fields"] for i in ids]


def test_a_card_is_added_once(client, make_pipeline, word):
    card = {"Front": word, "Back": "dog"}

    first = _load(make_pipeline(), card)
    second = _load(make_pipeline(), card)

    assert (first.added, second.skipped) == (1, 1)
    assert _fields_of(client, word) == [card]


def test_duplicates_are_added_if_allowed(client, make_pipeline, word):
    card = {"Front": word, "Back": "dog"}

    report = _load(make_pipeline(ALLOW_DUPLICATES=True), card, card)

    assert report.added == 2
    assert _fields_of(client, word) == [card, card]


@pytest.mark.parametrize("allow_duplicates", [False, True])
@pytest.mark.parametrize(
    "model, fields, reason",
    [
        ("Basic", {"Front": "", "Back": "{word}"}, "blank"),
        ("Cloze", {"Text": "{word}", "Back Extra": ""}, "no cloze deletion"),
        ("Basic", {"Front": "{word}", "Back": "{{c1::x}}"}, "note type 'Basic'"),
        (
            "Cloze",
            {"Text": "{word} {{c1::x}}", "Back Extra": "{{c1::x}}"},
            "in a field",
        ),
    ],
)
def test_mistakes_are_rejected(
    client, make_pipeline, word, model, fields, reason, allow_duplicates
):
    card = {name: text.replace("{word}", word) for name, text in fields.items()}

    report = _load(make_pipeline(model, ALLOW_DUPLICATES=allow_duplicates), card)

    assert report.failed == 1
    assert reason in report.errors[0].detail
    assert _fields_of(client, word) == []


def test_a_mistake_in_a_duplicate_is_still_reported(make_pipeline, word):
    pipeline = make_pipeline()

    report = _load(
        pipeline,
        {"Front": word, "Back": "dog"},
        {"Front": word, "Back": "{{c1::dog}}"},
    )

    assert (report.added, report.skipped, report.failed) == (1, 0, 1)


def test_a_card_with_an_empty_front_is_accepted(client, make_pipeline, word):
    """Its only card would come from a field which is left empty."""
    name = f"hanky test {word}"
    client.call(
        "noteTypes.create",
        name=name,
        fields=[{"name": "Word"}, {"name": "Hint"}],
        templates=[
            {"name": "Card 1", "questionHtml": "{{Hint}}", "answerHtml": "{{Word}}"}
        ],
    )

    report = _load(make_pipeline(name), {"Word": word, "Hint": ""})

    assert [r.detail for r in report.errors] == []
    assert report.added == 1


def test_identical_media_is_stored_once_under_the_same_name(
    client, make_pipeline, word
):
    media = CardMedia(word.encode(), ".mp3")
    pipeline = make_pipeline()

    def add_audio(card):
        card["Back"] = media.media_ref
        return card, media

    pipeline.register_card_processor(add_audio)

    report = _load(
        pipeline,
        {"Front": f"{word} one", "Back": ""},
        {"Front": f"{word} two", "Back": ""},
    )

    assert report.added == 2
    stem = media.desired_name.removesuffix(".mp3")
    assert client.call("media.list", pattern=f"{stem}*") == [media.desired_name]
    assert {f["Back"] for f in _fields_of(client, word)} == {media.media_ref}


def test_different_media_under_a_taken_name_is_renamed(client, make_pipeline, word):
    media = CardMedia(word.encode(), ".mp3")
    client.wait_for(
        client.call(
            "media.store", filename=media.desired_name, source={"data": "b3RoZXI="}
        )
    )
    pipeline = make_pipeline()

    def add_audio(card):
        card["Back"] = media.media_ref
        return card, media

    pipeline.register_card_processor(add_audio)

    assert _load(pipeline, {"Front": word, "Back": ""}).added == 1

    stem = media.desired_name.removesuffix(".mp3")
    names = client.call("media.list", pattern=f"{stem}*")
    assert len(names) == 2
    (renamed,) = set(names) - {media.desired_name}
    assert _fields_of(client, word)[0]["Back"] == f"[sound:{renamed}]"


def test_a_missing_note_type_is_not_found(client):
    with pytest.raises(AnkiConnectError) as exc_info:
        client.call("noteTypes.get", noteType={"name": f"no such {uuid.uuid4()}"})

    assert exc_info.value.error_type == "notFound"


# last, since it leaves Anki with another profile open
@pytest.mark.skipif(not OTHER_PROFILE, reason="HANKY_TEST_OTHER_PROFILE is not set")
def test_switching_profile_stops_the_load(client, make_pipeline, word):
    pipeline = make_pipeline()
    seen = []

    def switch_on_the_second(card):
        seen.append(card["Front"])
        if len(seen) == 2:
            client.wait_for(client.call("profiles.switch", name=OTHER_PROFILE))
        return card

    pipeline.register_card_processor(switch_on_the_second)

    with pytest.raises(LoadInterruptedError, match="closed or switched") as exc_info:
        _load(pipeline, *({"Front": f"{word} {n}", "Back": "x"} for n in range(3)))

    assert (exc_info.value.report.added, exc_info.value.report.failed) == (1, 1)
    assert len(seen) == 2
    # nothing was added to the profile which is open now
    assert _fields_of(client, word) == []
