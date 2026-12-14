"""Formulas as MathML in the HTML export (app/services/exports/mathml.py)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest

from app.services.exports import mathml
from app.services.exports.mathml import ATTRIBUTES, ELEMENTS, MATHML_NS, formula_mathml, sanitise_mathml

from .test_exports import el, export, job_of, page


def html_of(formula: str) -> str:
    return export(job_of([page(0, [el("Formula", formula)])]), "html")[0].decode("utf-8")


def _all_names(markup: str) -> tuple[set[str], set[str]]:
    root = ET.fromstring(markup)
    tags, attrs = set(), set()
    for node in root.iter():
        tags.add(node.tag.split("}")[-1])
        attrs |= set(node.attrib)
    return tags, attrs


def test_formula_becomes_block_mathml_with_alttext():
    markup = formula_mathml(r"\(x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}\)", "x = (−b ± √(b² − 4ac)) / (2a)")
    assert markup.startswith(f'<math xmlns="{MATHML_NS}" display="block" role="math" alttext="x = (−b ± √(b² − 4ac)) / (2a)">')
    tags, attrs = _all_names(markup)
    assert {"mfrac", "msqrt", "msup"} <= tags and tags <= ELEMENTS
    assert attrs <= ATTRIBUTES | {"role", "alttext"}


def test_html_export_uses_mathml_and_keeps_the_latex():
    html = html_of(r"\(\sum_{i=1}^{n} x_i\)")
    block = html[html.index('<div class="formula">'): html.index("</div>", html.index('<div class="formula">'))]
    assert "<math " in block and 'display="block"' in block and 'alttext="∑ᵢ₌₁ⁿ xᵢ"' in block
    assert "<details>" in block and r"\sum_{i=1}^{n} x_i" in block
    assert "aria-label" not in block  # not on <math>: it would hide the MathML from screen readers


@pytest.mark.parametrize("latex", [
    r"\text{<script>alert(1)</script>}",
    r"\text{<style>body{}</style>}",
    r"\text{<b onclick=\"alert(1)\">x</b>}",
    r"\text{<img src=x onerror=alert(1)>}",
    r"\input{/etc/passwd}",
    r"\unknowncommand{x}",
    r"\frac{",  # conversion error
    "",
])
def test_unsafe_or_failing_formulas_fall_back(latex):
    assert formula_mathml(latex, "readable") is None


@pytest.mark.parametrize("latex", [r"\text{<script>alert(1)</script>}", r"\href{javascript:alert(1)}{x}",
                                   r"\style{background:url(evil)}{x}", r"\text{<b onclick=\"x\">y</b>}"])
def test_html_never_contains_active_content(latex):
    from html.parser import HTMLParser

    class Tags(HTMLParser):
        def __init__(self):
            super().__init__()
            self.found = []

        def handle_starttag(self, tag, attrs):
            self.found.append((tag, dict(attrs)))

    html = html_of(latex)
    parser = Tags()
    parser.feed(html)
    tags = parser.found
    names = [t for t, _ in tags]
    assert not {"script", "img", "iframe", "object", "embed"} & set(names)
    assert names.count("style") == 1  # the page's own stylesheet only
    assert all(a["href"].startswith("#") for _, a in tags if "href" in a)  # table-of-contents links only
    for _, attrs in tags:
        assert not any(name.startswith("on") or name in ("src", "xlink:href") for name in attrs)
    assert "math" in names or any(a.get("role") == "math" for _, a in tags)


def test_href_and_style_attributes_are_dropped():
    markup = formula_mathml(r"\href{javascript:alert(1)}{x}", "x")
    assert markup is not None and "href" not in markup and "javascript" not in markup
    markup = formula_mathml(r"\style{background:url(evil)}{x}", "x")
    assert markup is None or ("style" not in markup.split(">", 1)[1] and "url(" not in markup)


def test_sanitiser_rejects_unknown_elements_and_namespaces():
    assert sanitise_mathml(f'<math xmlns="{MATHML_NS}"><mi>x</mi><script>1</script></math>') is None
    assert sanitise_mathml('<svg xmlns="http://www.w3.org/2000/svg"><a href="x"/></svg>') is None
    assert sanitise_mathml("<math><mi>x</mi>") is None  # not well-formed
    kept = sanitise_mathml(
        f'<math xmlns="{MATHML_NS}"><mi mathvariant="bold" onclick="x" href="y" style="z">a&lt;b</mi></math>'
    )
    assert kept == '<mi mathvariant="bold">a&lt;b</mi>'
    assert sanitise_mathml(f'<math xmlns="{MATHML_NS}"><mi mathvariant="url(javascript:x)">a</mi></math>') == "<mi>a</mi>"


def test_alttext_is_escaped():
    markup = formula_mathml("x", 'a" onload="evil')
    assert 'alttext="a&quot; onload=&quot;evil"' in markup


def test_large_output_falls_back(monkeypatch):
    monkeypatch.setattr(mathml, "MAX_MATHML_BYTES", 200)
    assert formula_mathml(r"\frac{a+b+c+d+e+f}{g+h+i+j+k+l} + \sqrt{m+n+o+p}", "r") is None
    html = export(job_of([page(0, [el("Formula", r"\frac{a+b+c+d+e+f}{g+h+i+j+k+l} + \sqrt{m+n+o+p}")])]), "html")[0]
    text = html.decode("utf-8")
    assert "<math" not in text and 'role="math" aria-label=' in text  # the plain rendering


def test_conversion_error_keeps_plain_rendering():
    html = html_of(r"\frac{")
    assert "<math" not in html and '<p role="math" aria-label=' in html and "<details>" in html
