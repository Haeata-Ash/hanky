import pytest

from hanky import DirectLoader, HankyPipeline


def test_a_pipeline_uses_the_loader_it_is_given(app):
    # the app fixture holds the collection open, so close it for a second pipeline
    config = app.config
    app.loader._close_collection()
    loader = DirectLoader()
    pipeline = HankyPipeline("Basic", config=config, loader=loader)

    report = pipeline.import_from_source([{"Front": "un", "Back": "one"}], "French")

    assert pipeline.loader is loader
    assert report.added == 1
    with pipeline.session() as col:
        assert col.note_count() == 1


def test_a_pipeline_defaults_to_its_own_direct_loader():
    one, two = HankyPipeline("Basic"), HankyPipeline("Basic")

    assert isinstance(one.loader, DirectLoader)
    assert one.loader is not two.loader


def test_the_loader_is_keyword_only():
    with pytest.raises(TypeError):
        HankyPipeline("Basic", DirectLoader())
