"""The export design system: one palette, type scale and spacing for the visual formats (Word,
Excel, HTML), in three presets. Machine-readable formats (TXT, CSV, JSON) and the searchable PDF
(which keeps the original pages) take no styling.

Presets change presentation only, never extracted values:

- ``professional`` (default): dark navy headings and table headers, muted teal accents, subtle
  alternating table rows, compact layout.
- ``minimal``: black and white, thin grey borders, bold header text instead of a filled header.
  Suitable for printing and formal submission.
- ``original``: the document's own structure with as little added styling as possible (plain
  headers, no row banding). The OCR service does not report colours, so none are invented.
"""

from __future__ import annotations

from dataclasses import dataclass

STYLES = ("professional", "minimal", "original")
DEFAULT_STYLE = "professional"

# ── Palette (hex without "#"; Word and openpyxl take it this way, HTML adds the "#") ──
NAVY = "243B53"  # primary heading, header fill
TEAL = "0F766E"  # accent
TEAL_LIGHT = "E6F4F1"  # light accent background
ROW_ALT = "F5F7FA"  # alternating table row
BORDER = "D9E2EC"  # table borders
TEXT = "243447"  # main text
TEXT_MUTED = "62748A"  # secondary text, captions, metadata
WARNING = "FFF4CC"  # warning highlight
WHITE = "FFFFFF"
BLACK = "000000"
GREY_BORDER = "BFBFBF"

# ── Typography (points) ──
FONT = "Calibri"  # widely installed; Word falls back to its default when missing
FONT_FALLBACKS = "Aptos, Calibri, 'Segoe UI', Arial, Helvetica, sans-serif"  # HTML/CSS stack
MONO_FONT = "Consolas"
MATH_FONT = "Cambria Math"
SIZE_BODY = 11
SIZE_TITLE = 19
SIZE_H1 = 15
SIZE_H2 = 12.5
SIZE_H3 = 11.5
SIZE_TABLE = 9.5
SIZE_CAPTION = 9
SIZE_META = 8
LINE_SPACING = 1.12

# ── Page (inches) ──
MARGIN_IN = 0.75
A4_WIDTH_IN = 8.27
A4_HEIGHT_IN = 11.69
TEXT_WIDTH_IN = A4_WIDTH_IN - 2 * MARGIN_IN  # 6.77
LANDSCAPE_TEXT_WIDTH_IN = A4_HEIGHT_IN - 2 * MARGIN_IN


@dataclass(frozen=True)
class Theme:
    """What a preset decides. Colours are hex strings without "#", or None for "none"."""

    name: str
    heading: str  # heading text colour
    accent: str  # rules, caption marks, links
    text: str
    muted: str
    header_fill: str | None  # table header background
    header_text: str  # table header text colour
    band_fill: str | None  # alternating row background
    border: str  # table border colour
    total_border: str  # top border of a recognised total row


THEMES = {
    "professional": Theme("professional", NAVY, TEAL, TEXT, TEXT_MUTED, NAVY, WHITE, ROW_ALT, BORDER, NAVY),
    "minimal": Theme("minimal", BLACK, BLACK, BLACK, "595959", None, BLACK, None, GREY_BORDER, BLACK),
    "original": Theme("original", BLACK, "404040", BLACK, "595959", None, BLACK, None, GREY_BORDER, "404040"),
}


def normalise_style(style: str | None) -> str:
    return style if style in STYLES else DEFAULT_STYLE


def theme(style: str | None) -> Theme:
    return THEMES[normalise_style(style)]
