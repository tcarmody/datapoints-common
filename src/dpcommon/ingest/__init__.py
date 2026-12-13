"""
The ingest contract shared by DataPoints (sender) and Composer (receiver).

Also ships the contract's JSON Schema and example payloads, so each app's tests
can check its own side against the same fixtures:

    from dpcommon.ingest import load_fixtures
    for name, payload in load_fixtures().items(): ...
"""

import json
from importlib.resources import files

from .models import (
    INGEST_BATCH_PATH,
    INGEST_ITEMS_PATH,
    INGEST_KEY_HEADER,
    IngestBatchResponse,
    IngestBatchResponseV1,
    IngestItem,
    IngestItemResponse,
    IngestItemResponseV1,
    IngestItemV1,
    Brief,
    BriefV1,
    RelatedLink,
    RelatedLinkV1,
)

SCHEMA_FILE = "ingest_item.v1.schema.json"

__all__ = [
    "INGEST_BATCH_PATH",
    "INGEST_ITEMS_PATH",
    "INGEST_KEY_HEADER",
    "IngestBatchResponse",
    "IngestBatchResponseV1",
    "IngestItem",
    "IngestItemResponse",
    "IngestItemResponseV1",
    "IngestItemV1",
    "Brief",
    "BriefV1",
    "RelatedLink",
    "RelatedLinkV1",
    "generate_schema",
    "load_fixtures",
    "load_schema",
]


def generate_schema() -> dict:
    """JSON Schema of the current request model, as Pydantic generates it."""
    return IngestItem.model_json_schema()


def load_schema() -> dict:
    """The committed JSON Schema. A test keeps it equal to generate_schema()."""
    return json.loads(files(__package__).joinpath(SCHEMA_FILE).read_text())


def load_fixtures() -> dict[str, dict]:
    """Example request payloads, keyed by file stem."""
    fixtures = files(__package__).joinpath("fixtures")
    return {
        entry.name.removesuffix(".json"): json.loads(entry.read_text())
        for entry in sorted(fixtures.iterdir(), key=lambda e: e.name)
        if entry.name.endswith(".json")
    }
