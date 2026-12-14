"""Formulas as MathML for the HTML export (latex2mathml, MIT, pure Python).

The OCR's LaTeX is untrusted, and latex2mathml copies some of it through unescaped (``\\text{<b>}``
becomes ``<mtext><b></mtext>``; ``\\href`` becomes an ``href`` attribute). So its output is never
used as it is: it is parsed as XML and rebuilt from an allow-list of MathML element and attribute
names, with every text and attribute value escaped again. Anything outside the allow-list (an
unknown element such as ``<script>``/``<style>``, an attribute such as ``href`` or ``onclick``),
any unknown command latex2mathml left as text (``\\input``), output that is not well-formed, or
output over 50 kB means no MathML: the caller keeps its plain rendering.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from html import escape

from .common import clean_text, strip_formula_delimiters

MATHML_NS = "http://www.w3.org/1998/Math/MathML"
MAX_MATHML_BYTES = 50_000
MAX_LATEX_CHARS = 4_000

ELEMENTS = frozenset(
    "math mrow mi mn mo ms mtext mspace msub msup msubsup mfrac msqrt mroot mstyle merror mpadded mphantom "
    "mfenced menclose munder mover munderover mmultiscripts mprescripts none mtable mtr mtd mlabeledtr "
    "maligngroup malignmark".split()
)
ATTRIBUTES = frozenset(
    "display displaystyle scriptlevel mathvariant mathsize stretchy fence separator separators lspace rspace "
    "accent accentunder linethickness columnalign rowalign columnspacing rowspacing columnlines rowlines "
    "frame framespacing notation minsize maxsize movablelimits largeop symmetric form width height depth "
    "voffset align columnspan rowspan open close bevelled numalign denomalign equalrows equalcolumns "
    "rowspan".split()
)
# Attribute values: lengths, names, numbers and the like. Never a URL, script or style.
_VALUE = re.compile(r"[A-Za-z0-9 .#%+\-]{0,64}")
_LEFTOVER_COMMAND = re.compile(r"\\[A-Za-z]")


def _rebuild(node: ET.Element, out: list[str]) -> bool:
    tag = node.tag
    if tag.startswith("{"):
        namespace, _, tag = tag[1:].partition("}")
        if namespace != MATHML_NS:
            return False
    if tag not in ELEMENTS:
        return False
    attrs = []
    for name, value in sorted(node.attrib.items()):
        if name.startswith("{") or name not in ATTRIBUTES:
            continue  # dropped: only allow-listed presentation attributes are kept
        if not _VALUE.fullmatch(value):
            continue
        attrs.append(f' {name}="{escape(value, quote=True)}"')
    out.append(f"<{tag}{''.join(attrs)}>")
    if node.text:
        if _LEFTOVER_COMMAND.search(node.text):
            return False  # a command latex2mathml did not understand
        out.append(escape(node.text, quote=False))
    for child in node:
        if not _rebuild(child, out):
            return False
        if child.tail:
            if _LEFTOVER_COMMAND.search(child.tail):
                return False
            out.append(escape(child.tail, quote=False))
    out.append(f"</{tag}>")
    return True


def sanitise_mathml(markup: str) -> str | None:
    """The MathML rebuilt from the allow-list (root ``<math>`` without attributes), or None."""
    try:
        root = ET.fromstring(markup)
    except ET.ParseError:
        return None
    if root.tag not in (f"{{{MATHML_NS}}}math", "math"):
        return None
    out: list[str] = []
    if not _rebuild(root, out):
        return None
    inner = "".join(out)
    # Drop the root's own tag: the caller writes <math> with its own attributes.
    inner = re.sub(r"^<math[^>]*>", "", inner)
    inner = re.sub(r"</math>$", "", inner)
    return inner


def formula_mathml(latex: str, alttext: str) -> str | None:
    """``<math display="block" alttext="...">`` for the formula, or None to use the plain rendering."""
    body = strip_formula_delimiters(clean_text(latex)).strip()
    if not body or len(body) > MAX_LATEX_CHARS:
        return None
    try:
        from latex2mathml.converter import convert
    except ImportError:  # pragma: no cover - the dependency is in requirements.txt
        return None
    try:
        raw = convert(body)
    except Exception:  # noqa: BLE001 - any conversion error: the plain rendering is used
        return None
    if len(raw.encode("utf-8")) > MAX_MATHML_BYTES:
        return None
    inner = sanitise_mathml(raw)
    if inner is None:
        return None
    markup = (
        f'<math xmlns="{MATHML_NS}" display="block" role="math" alttext="{escape(clean_text(alttext), quote=True)}">'
        f"{inner}</math>"
    )
    if len(markup.encode("utf-8")) > MAX_MATHML_BYTES:
        return None
    return markup
