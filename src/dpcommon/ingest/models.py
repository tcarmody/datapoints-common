"""
The ingest contract: what DataPoints sends to Composer's /v1/ingest/* API.

DataPoints builds an `IngestItemV1`; Composer's routes take it as the request
model. Both import this module, so the two sides can't disagree in code. Deploy
skew is handled by the rules in this package's README ("Changing the contract").
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

INGEST_ITEMS_PATH = "/v1/ingest/items"
INGEST_BATCH_PATH = "/v1/ingest/items/batch"
INGEST_KEY_HEADER = "X-Ingest-Key"


class _Contract(BaseModel):
    # Ignore unknown fields so an older Composer accepts a newer DataPoints'
    # additions instead of rejecting the request.
    model_config = ConfigDict(extra="ignore")


class RelatedLinkV1(_Contract):
    url: str
    title: str | None = None
    score: float | None = None


class BriefV1(_Contract):
    """A newsletter brief DataPoints wrote for the article. Plain strings rather than
    enums, so a length or tone added later doesn't make an older receiver reject the item."""

    length: str = Field(..., description="'sentence', 'short', or 'paragraph'")
    tone: str = Field(..., description="'neutral', 'opinionated', or 'analytical'")
    content: str


class IngestItemV1(_Contract):
    """An article promoted from a source (DataPoints, or manual) into Composer."""

    # Defaults to 1 because senders from before the contract existed omit it.
    schema_version: Literal[1] = 1
    source: str = Field(..., description="e.g. 'datapoints', 'manual'")
    source_ref: str | None = Field(
        None,
        description="Stable ID in the source system. Ingest is idempotent on (source, source_ref).",
    )
    url: str | None = None
    title: str
    author: str | None = None
    published_at: str | None = Field(None, description="ISO 8601")
    content: str | None = None
    summary: str | None = None
    key_points: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    related_links: list[RelatedLinkV1] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    # Added in dpcommon 0.4.0, within v1: the newsletter briefs the source has for the
    # article, any lengths and tones. Composer uses one when compiling a collection.
    briefs: list[BriefV1] = Field(default_factory=list)


class IngestItemResponseV1(_Contract):
    id: str
    url: str
    already_existed: bool


class IngestBatchResponseV1(_Contract):
    items: list[IngestItemResponseV1]
    created: int
    skipped: int


# The current versions. Senders build these; receivers accept these.
IngestItem = IngestItemV1
IngestItemResponse = IngestItemResponseV1
IngestBatchResponse = IngestBatchResponseV1
RelatedLink = RelatedLinkV1
Brief = BriefV1
