import re
from types import MappingProxyType

import pytest

from hanky.errors import InvalidCardError, ModelNotFoundError
from hanky.processors import CardProcessingException
from conftest import ALL_LOADERS

pytestmark = ALL_LOADERS


def test_import_from_source_stamps_the_model_onto_a_processor_error(app):
    def boom(card):
        raise RuntimeError("api down")

    app.register_card_processor(boom)

    with pytest.raises(CardProcessingException) as exc_info:
        app.import_from_source(
            [{"Front": "chien", "Back": "dog"}], "French", fail_fast=True
        )

    assert exc_info.value.model == "Basic"
    assert "Basic" in str(exc_info.value)


def test_import_from_source_reports_a_processor_error_with_the_model(app):
    def boom(card):
        raise RuntimeError("api down")

    app.register_card_processor(boom)

    report = app.import_from_source([{"Front": "chien", "Back": "dog"}], "French")

    assert report.failed == 1
    assert "Basic" in report.errors[0].detail


def test_import_from_source_reports_why_a_processor_failed(app):
    def scrape(card):
        raise RuntimeError("api returned 503")

    app.register_card_processor(scrape)

    report = app.import_from_source([{"Front": "chien", "Back": "dog"}], "French")

    assert report.failed == 1
    assert "api returned 503" in report.errors[0].detail


def test_report_distinguishes_two_cards_that_failed_for_different_reasons(app):
    def scrape(card):
        if card["Front"] == "chien":
            raise RuntimeError("api returned 503")
        raise ValueError("no translation found")

    app.register_card_processor(scrape)

    report = app.import_from_source(
        [{"Front": "chien", "Back": "dog"}, {"Front": "chat", "Back": "cat"}], "French"
    )

    assert report.failed == 2
    details = [r.detail for r in report.errors]
    assert any("api returned 503" in d for d in details)
    assert any("no translation found" in d for d in details)


def test_import_from_source_adds_every_card_from_the_source(app, anki):
    source = [
        {"Front": "bonjour", "Back": "hello"},
        {"Front": "chat", "Back": "cat"},
    ]

    report = app.import_from_source(source, "French")

    assert report.added == 2
    assert report.total == 2
    assert len(anki.notes()) == 2
    assert anki.has_deck("French")


def test_import_from_source_creates_the_destination_deck(app, anki):
    app.import_from_source([{"Front": "un", "Back": "one"}], "French::Numbers")

    assert anki.has_deck("French::Numbers")


def test_import_from_source_reports_a_dupe_as_skipped(app, anki):
    source = [
        {"Front": "bonjour", "Back": "hello"},
        {"Front": "bonjour", "Back": "hello"},
    ]

    report = app.import_from_source(source, "French")

    assert report.added == 1
    assert report.skipped == 1
    assert report.failed == 0
    assert len(anki.notes()) == 1


def test_import_from_source_accepts_a_non_dict_mapping(app, anki):
    source = [MappingProxyType({"Front": "bonjour", "Back": "hello"})]

    report = app.import_from_source(source, "French")

    assert report.added == 1
    assert len(anki.notes()) == 1


def test_import_from_source_unknown_model_raises_model_not_found(app):
    app._model = "NoSuchModel"

    with pytest.raises(ModelNotFoundError, match="NoSuchModel"):
        app.import_from_source([{"Front": "a", "Back": "b"}], "French")


def test_import_from_source_unknown_model_does_not_consume_the_source(app):
    app._model = "NoSuchModel"
    consumed = []

    def source():
        for item in [{"Front": "a", "Back": "b"}]:
            consumed.append(item)
            yield item

    with pytest.raises(ModelNotFoundError):
        app.import_from_source(source(), "French")

    # the model check must happen before the source is iterated, so a source
    # with side effects (e.g. a network call) is never touched.
    assert consumed == []


def test_import_from_source_unknown_model_does_not_create_a_deck(app, anki):
    app._model = "NoSuchModel"

    with pytest.raises(ModelNotFoundError):
        app.import_from_source([{"Front": "a", "Back": "b"}], "French")

    assert not anki.has_deck("French")


@pytest.mark.parametrize("bad_item", ["not a dict", 42, ["Front", "x"], None])
def test_import_from_source_collects_a_non_mapping_item_as_an_error(app, bad_item):
    report = app.import_from_source([bad_item], "French")

    assert report.added == 0
    assert report.failed == 1
    assert report.errors[0].card == bad_item
    assert "dictionary" in report.errors[0].detail


def test_import_from_source_continues_past_a_non_mapping_item(app, anki):
    source = [
        {"Front": "bonjour", "Back": "hello"},
        "not a dict",
        {"Front": "chat", "Back": "cat"},
    ]

    report = app.import_from_source(source, "French")

    # both valid cards are added; only the bad item is recorded as an error
    assert report.added == 2
    assert report.failed == 1
    assert len(anki.notes()) == 2


def test_import_from_source_fail_fast_raises_and_stops_at_the_first_bad_item(app, anki):
    source = [
        {"Front": "bonjour", "Back": "hello"},
        "not a dict",
        {"Front": "chat", "Back": "cat"},
    ]

    with pytest.raises(ValueError, match="dictionary"):
        app.import_from_source(source, "French", fail_fast=True)

    # the valid card before the bad item was still added; the one after was not
    assert len(anki.notes()) == 1


def test_import_from_source_collects_a_card_with_a_missing_field_as_an_error(app, anki):
    source = [
        {"Front": "bonjour", "Back": "hello"},
        {"Front": "only the front"},
    ]

    report = app.import_from_source(source, "French")

    assert report.added == 1
    assert report.failed == 1
    assert len(anki.notes()) == 1


def test_import_from_source_accepts_a_generator_source(app, anki):
    def gen():
        yield {"Front": "un", "Back": "one"}
        yield {"Front": "deux", "Back": "two"}

    report = app.import_from_source(gen(), "French")

    assert report.added == 2
    assert len(anki.notes()) == 2


def test_import_from_source_empty_source_adds_nothing_but_creates_the_deck(app, anki):
    report = app.import_from_source(iter([]), "French")

    assert report.added == 0
    assert report.total == 0
    assert len(anki.notes()) == 0
    assert anki.has_deck("French")


INVALID_CARDS = [
    pytest.param("Basic", {"Front": "", "Back": "dog"}, "'Front'.*blank", id="blank"),
    pytest.param(
        "Basic", {"Front": " <br> ", "Back": "dog"}, "'Front'.*blank", id="only-markup"
    ),
    pytest.param(
        "Cloze",
        {"Text": "le chien", "Back Extra": ""},
        "'Cloze'.*no cloze deletion",
        id="missing-cloze",
    ),
    pytest.param(
        "Basic",
        {"Front": "le {{c1::chien}}", "Back": "dog"},
        "'Basic'.*doesn't support",
        id="cloze-in-a-basic-note",
    ),
    pytest.param(
        "Cloze",
        {"Text": "le {{c1::chien}}", "Back Extra": "{{c1::dog}}"},
        "field.*doesn't support",
        id="cloze-in-the-wrong-field",
    ),
]


@pytest.mark.parametrize("allow_duplicates", [False, True])
@pytest.mark.parametrize("model, card, reason", INVALID_CARDS)
def test_an_invalid_card_fails_with_a_reason(
    app, anki, model, card, reason, allow_duplicates
):
    app._model = model
    app.config.ALLOW_DUPLICATES = allow_duplicates

    report = app.import_from_source([card], "French")

    assert (report.added, report.skipped, report.failed) == (0, 0, 1)
    assert re.search(reason, report.errors[0].detail)
    assert len(anki.notes()) == 0


def test_an_invalid_card_does_not_stop_the_rest_of_the_load(app):
    source = [
        {"Front": "bonjour", "Back": "hello"},
        {"Front": "", "Back": "dog"},
        {"Front": "chat", "Back": "cat"},
    ]

    report = app.import_from_source(source, "French")

    assert (report.added, report.failed) == (2, 1)


def test_fail_fast_raises_on_the_first_invalid_card(app, anki):
    source = [
        {"Front": "bonjour", "Back": "hello"},
        {"Front": "", "Back": "dog"},
        {"Front": "chat", "Back": "cat"},
    ]

    with pytest.raises(InvalidCardError, match="blank"):
        app.import_from_source(source, "French", fail_fast=True)

    assert len(anki.notes()) == 1


def test_allow_duplicates_still_adds_duplicates(app):
    app.config.ALLOW_DUPLICATES = True
    card = {"Front": "bonjour", "Back": "hello"}

    report = app.import_from_source([card, card], "French")

    assert (report.added, report.skipped, report.failed) == (2, 0, 0)


def test_a_valid_cloze_card_is_added(app):
    app._model = "Cloze"

    report = app.import_from_source(
        [{"Text": "le {{c1::chien}}", "Back Extra": "dog"}], "French"
    )

    assert report.added == 1


def test_a_duplicate_which_is_also_invalid_fails_rather_than_being_skipped(app):
    source = [
        {"Front": "chien", "Back": "dog"},
        {"Front": "chien", "Back": "{{c1::dog}}"},
    ]

    report = app.import_from_source(source, "French")

    assert (report.added, report.skipped, report.failed) == (1, 0, 1)


def test_a_short_csv_row_with_no_first_field_fails(app, tmp_path):
    fpath = tmp_path / "French.csv"
    fpath.write_text("Back,Front\ndog\n")

    report = app.import_from_file(str(fpath))

    assert (report.added, report.failed) == (0, 1)
    assert "'Front' is blank" in report.errors[0].detail


def test_a_none_value_is_written_as_an_empty_field(app, anki):
    app.import_from_source([{"Front": "chien", "Back": None}], "French")

    assert anki.notes()[0]["Back"] == ""


def test_a_card_with_a_field_the_note_type_does_not_have_fails(app, anki):
    source = [
        {"Front": "chien", "Back": "dog", "Bogus": "x"},
        {"Front": "chat", "Back": "cat"},
    ]

    report = app.import_from_source(source, "French")

    assert (report.added, report.failed) == (1, 1)
    assert "'Bogus'" in report.errors[0].detail
    assert len(anki.notes()) == 1


def test_whitespace_around_a_value_is_stripped(app, anki):
    app.import_from_source([{"Front": "  chien ", "Back": "\tdog\n"}], "French")

    assert anki.notes() == [{"Front": "chien", "Back": "dog"}]
