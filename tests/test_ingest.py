import pytest
from pydantic import ValidationError

from dpcommon.ingest import (
    IngestBatchResponse,
    IngestItem,
    IngestItemResponse,
    generate_schema,
    load_fixtures,
    load_schema,
)


def test_committed_schema_matches_models():
    # If this fails, the contract changed: follow "Changing the contract" in the
    # README, then regenerate with `python -m dpcommon.ingest`.
    assert load_schema() == generate_schema()


def test_fixtures_exist():
    assert {"datapoints_full", "datapoints_minimal", "manual_title_only"} <= load_fixtures().keys()


@pytest.mark.parametrize("name,payload", sorted(load_fixtures().items()))
def test_every_fixture_validates(name, payload):
    item = IngestItem.model_validate(payload)
    assert item.schema_version == 1
    assert item.title


def test_sender_without_schema_version_is_v1():
    # Production DataPoints predates the contract and doesn't send the field
    payload = dict(load_fixtures()["datapoints_minimal"])
    assert "schema_version" not in payload
    assert IngestItem.model_validate(payload).schema_version == 1


def test_unknown_fields_are_ignored():
    # A newer sender adding a field must not break an older receiver
    payload = {**load_fixtures()["manual_title_only"], "reading_level": "advanced"}
    item = IngestItem.model_validate(payload)
    assert not hasattr(item, "reading_level")


def test_unknown_schema_version_rejected():
    with pytest.raises(ValidationError):
        IngestItem.model_validate({**load_fixtures()["manual_title_only"], "schema_version": 2})


def test_title_and_source_required():
    with pytest.raises(ValidationError):
        IngestItem.model_validate({"source": "manual"})
    with pytest.raises(ValidationError):
        IngestItem.model_validate({"title": "t"})


def test_full_fixture_round_trips():
    payload = load_fixtures()["datapoints_full"]
    item = IngestItem.model_validate(payload)
    assert item.model_dump(mode="json") == payload
    assert item.related_links[1].title is None


def test_response_models():
    one = IngestItemResponse(id="i1", url="composer://item/i1", already_existed=False)
    batch = IngestBatchResponse(items=[one], created=1, skipped=0)
    assert IngestBatchResponse.model_validate(batch.model_dump()) == batch


def test_briefs_are_optional_and_kept():
    item = IngestItem.model_validate(load_fixtures()["datapoints_full"])
    assert [(b.length, b.tone) for b in item.briefs] == [("short", "neutral"), ("sentence", "analytical")]
    assert IngestItem.model_validate(load_fixtures()["datapoints_minimal"]).briefs == []


def test_a_brief_with_a_length_or_tone_added_later_is_still_accepted():
    payload = {**load_fixtures()["manual_title_only"],
               "briefs": [{"length": "headline", "tone": "wry", "content": "x"}]}
    assert IngestItem.model_validate(payload).briefs[0].tone == "wry"
