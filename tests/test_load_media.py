from conftest import ALL_LOADERS
from hanky.media import CardMedia

pytestmark = ALL_LOADERS


def test_media_written_and_referenced_on_the_card(app, anki):
    media = CardMedia(b"fake-audio-bytes", ".mp3")
    ref = media.media_ref

    def add_audio(card):
        card["Back"] = f"{card['Back']} {ref}"
        return card, media

    app.register_card_processor(add_audio)

    report = app.import_from_source([{"Front": "chien", "Back": "dog"}], "French")

    assert report.added == 1

    note = anki.notes()[0]

    assert ref in note["Back"]
    assert anki.media_names() == [media.desired_name]


def test_import_from_source_accumulates_media_from_a_list(app, anki):
    one = CardMedia(b"audio-one", ".mp3")
    two = CardMedia(b"audio-two", ".mp3")

    def add_two(card):
        card["Front"] = f"{card['Front']} {one.media_ref} {two.media_ref}"
        return card, [one, two]

    app.register_card_processor(add_two)

    report = app.import_from_source([{"Front": "chat", "Back": "cat"}], "French")

    assert report.added == 1

    note = anki.notes()[0]

    assert one.media_ref in note["Front"]
    assert two.media_ref in note["Front"]
    assert sorted(anki.media_names()) == sorted([one.desired_name, two.desired_name])


def test_a_skipped_duplicate_leaves_no_media_behind(app, anki):
    """Media belongs to the card. If the card is rejected as a duplicate, its
    media must never reach the collection."""

    def add_audio(card):
        # media derived from Back, so the duplicate's media is its own file
        # rather than one shared with the card that was added
        media = CardMedia(f"audio-for-{card['Back']}".encode(), ".mp3")
        card["Back"] = f"{card['Back']} {media.media_ref}"
        return card, media

    app.register_card_processor(add_audio)

    # anki dedupes on the first field, so the second card is a duplicate
    # despite carrying a different Back
    source = [{"Front": "chien", "Back": "dog"}, {"Front": "chien", "Back": "hound"}]
    report = app.import_from_source(source, "French")

    assert (report.added, report.skipped) == (1, 1)

    # only the added card's media was ever written
    assert anki.media_names() == [CardMedia(b"audio-for-dog", ".mp3").desired_name]


def test_a_failed_card_leaves_no_media_behind(app, anki):
    """A card whose fields don't match the model is rejected by prepare_card,
    which happens before any media is written."""

    def add_audio(card):
        media = CardMedia(f"audio-for-{card['Front']}".encode(), ".mp3")
        card["Back"] = f"{card['Back']} {media.media_ref}"
        return card, media

    app.register_card_processor(add_audio)

    # the processor succeeds, but "Bogus" is not a field on the Basic model,
    # so every card is rejected when its note is built
    source = [
        {"Front": "chien", "Back": "dog", "Bogus": "x"},
        {"Front": "chat", "Back": "cat", "Bogus": "x"},
    ]
    report = app.import_from_source(source, "French")

    assert report.added == 0
    assert report.failed == 2

    assert anki.media_names() == []


def test_media_shared_with_an_added_card_survives_a_duplicate(app, anki):
    """Two cards carrying byte-identical media share one file. Rejecting the
    second card must not take the first card's media with it."""
    shared = CardMedia(b"one-and-the-same", ".mp3")

    def add_audio(card):
        card["Back"] = f"{card['Back']} {shared.media_ref}"
        return card, shared

    app.register_card_processor(add_audio)

    source = [{"Front": "chien", "Back": "dog"}, {"Front": "chien", "Back": "dog"}]
    report = app.import_from_source(source, "French")

    assert (report.added, report.skipped) == (1, 1)

    assert anki.media_names() == [shared.desired_name]


def test_media_is_taken_back_out_when_adding_the_note_fails(app, anki, monkeypatch):
    """The one remaining window: the card passed every check, its media was
    written, and adding the note failed anyway."""
    media = CardMedia(b"doomed-audio", ".mp3")

    def add_audio(card):
        card["Back"] = f"{card['Back']} {media.media_ref}"
        return card, media

    app.register_card_processor(add_audio)

    anki.fail_to_add_notes(monkeypatch)

    report = app.import_from_source([{"Front": "chien", "Back": "dog"}], "French")

    assert report.added == 0
    assert report.failed == 1
    assert anki.media_names() == []


def test_media_the_collection_already_had_is_not_taken_back_out(app, anki, monkeypatch):
    """Rollback must only remove media this card introduced. A file an
    existing note already references has to survive."""
    shared = CardMedia(b"pre-existing-audio", ".mp3")

    def add_audio(card):
        card["Back"] = f"{card['Back']} {shared.media_ref}"
        return card, shared

    app.register_card_processor(add_audio)

    # first card lands and brings the media with it
    app.import_from_source([{"Front": "chien", "Back": "dog"}], "French")
    assert anki.media_names() == [shared.desired_name]

    # a later card reusing that media fails to be added
    anki.fail_to_add_notes(monkeypatch)
    report = app.import_from_source([{"Front": "chat", "Back": "cat"}], "French")

    assert report.failed == 1
    assert anki.media_names() == [shared.desired_name]


def test_an_invalid_card_leaves_no_media_behind(app, anki):
    def add_audio(card):
        media = CardMedia(b"audio", ".mp3")
        card["Back"] = f"{card['Back']} {media.media_ref}"
        return card, media

    app.register_card_processor(add_audio)

    report = app.import_from_source([{"Front": "", "Back": "dog"}], "French")

    assert report.failed == 1
    assert anki.media_names() == []


def test_references_follow_media_anki_stores_under_another_name(app, anki):
    """Anki renames media if there is a different file with the same name."""
    media = CardMedia(b"audio", ".mp3")
    anki.add_media(media.desired_name, b"something else")

    def add_audio(card):
        card["Back"] = media.media_ref
        return card, media

    app.register_card_processor(add_audio)

    report = app.import_from_source([{"Front": "chien", "Back": ""}], "French")

    assert report.added == 1
    (renamed,) = set(anki.media_names()) - {media.desired_name}
    assert anki.notes()[0]["Back"] == f"[sound:{renamed}]"


def test_media_renamed_by_anki_is_taken_back_out_under_its_new_name(
    app, anki, monkeypatch
):
    media = CardMedia(b"audio", ".mp3")
    anki.add_media(media.desired_name, b"something else")
    app.register_card_processor(lambda card: (card, media))
    anki.fail_to_add_notes(monkeypatch)

    report = app.import_from_source([{"Front": "chien", "Back": "dog"}], "French")

    assert report.failed == 1
    assert anki.media_names() == [media.desired_name]
