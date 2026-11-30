"""Mirror of the existing OCR service's result contract.

Source of truth: ``ocr-service-main/app/schemas.py`` and ``docs/CONTRACT.md``
(contract v2.3, 2026-11-24). Field names, types, enums and defaults are copied
from there. If the service contract changes, update this file and
``frontend/src/types/ocr.ts`` together.

Unknown fields are ignored (Pydantic's default) because the contract grows
additive-only (CONTRACT.md §8.2): a newer service must not break this platform.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

ElementType = Literal["Title", "Section-header", "Text", "Caption", "Table", "Picture", "Formula"]
OcrSource = Literal["nemotron-parse", "nemoretriever-ocr", "text_layer"]
PageQuality = Literal["ok", "review", "empty"]

ELEMENT_TYPES: tuple[str, ...] = ("Title", "Section-header", "Text", "Caption", "Table", "Picture", "Formula")


class Mode(str, Enum):
    """``mode`` query parameter of ``POST /ocr`` (CONTRACT.md §2.3)."""

    auto = "auto"
    force_ocr = "force_ocr"
    text_layer = "text_layer"


class Engine(str, Enum):
    """``engine`` query parameter of ``POST /ocr``."""

    auto = "auto"
    nemotron_parse = "nemotron-parse"
    nemoretriever_ocr = "nemoretriever-ocr"


class BBox(BaseModel):
    """Normalised 0..1 coordinates against the page image, top-left origin."""

    xmin: float
    ymin: float
    xmax: float
    ymax: float


class PageTrim(BaseModel):
    """Contract v2: the serving layer cut or cleaned this page's output (CONTRACT.md §7)."""

    rule: str
    mode: Literal["cut", "collapsed"]
    runs: int = 1
    element_index: int | None = None


class Element(BaseModel):
    type: ElementType
    # Plain text; LaTeX ``tabular`` for Table; LaTeX for Formula.
    text: str = ""
    bbox: BBox
    # VLM caption, Picture only; "" otherwise.
    description: str = ""
    # Only the nemoretriever-ocr engine provides a confidence; null otherwise.
    confidence: float | None = None
    # Crop path such as /media/{job_id}/picture_0.png (Picture + include_crops=true).
    image_url: str | None = None
    ocr_source: OcrSource
    # The engine's original class when it was remapped onto the seven types (e.g. "List-item").
    raw_type: str | None = None
    truncated: bool = False


class Page(BaseModel):
    page_number: int = Field(description="Zero-based")
    text_layer_available: bool = False
    trimmed: PageTrim | None = None
    quality: PageQuality = "ok"
    elements: list[Element] = Field(default_factory=list)


class OcrResult(BaseModel):
    """Body of a successful synchronous ``POST /ocr`` (HTTP 200)."""

    document_name: str
    page_count: int
    mode_used: Mode
    job_id: str
    pages: list[Page] = Field(default_factory=list)
    parser: str | None = None
    parser_version: str | None = None
    warnings: list[str] = Field(default_factory=list)


class JobAccepted(BaseModel):
    """Body of an asynchronous ``POST /ocr`` (HTTP 202). Job polling is a future platform feature."""

    job_id: str
    status: Literal["queued", "running", "done", "error"]
    result_url: str
    document_count: int | None = None
