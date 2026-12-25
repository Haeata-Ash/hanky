"""What is particular to the direct loader. Behaviour it shares with other
loaders is covered by the tests marked with ``ALL_LOADERS``, and opening the
collection by ``test_session.py``."""

import pytest


@pytest.mark.parametrize(
    "field", ["col", "deck_name", "model_name", "allow_duplicates", "prepared"]
)
def test_a_field_can_have_any_name(app, anki, field):
    """Including the names of hanky's own parameters."""
    col = app.loader._col
    note_type = col.models.copy(col.models.by_name("Basic"))
    col.models.rename_field(note_type, note_type["flds"][1], field)
    col.models.update_dict(note_type)
    app._model = note_type["name"]

    report = app.import_from_source([{"Front": "chien", field: "dog"}], "French")

    assert [r.detail for r in report.errors] == []
    assert anki.notes() == [{"Front": "chien", field: "dog"}]


def test_a_card_fails_if_its_deck_is_removed_during_the_load(app, anki):
    def remove_deck(card):
        with app.session() as col:
            col.decks.remove([col.decks.id("French")])
        return card

    app.register_card_processor(remove_deck)

    report = app.import_from_source([{"Front": "chien", "Back": "dog"}], "French")

    assert report.failed == 1
    assert "Deck 'French' does not exist" in report.errors[0].detail
    assert anki.notes() == []
