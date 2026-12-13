import gzip
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from xfc_format_vector import SVG_NS, XHTML_NS, Vector, parse_svg

from xfc_conv_svg import html_out, plugin
from xfc_conv_svg.html_in import decode_html, extract

SAMPLES = Path(__file__).parent / "samples"
NS = f'xmlns="{SVG_NS}"'


def svgs(html: str) -> list[str]:
    return [p.svg for p in extract(html).pages]


# ---- HTML → SVG -------------------------------------------------------------------------------


def test_html_rules_become_xml() -> None:
    (out,) = svgs(
        "<svg viewbox='0 0 1 1' preserveaspectratio=none><clippath id=c></clippath>"
        "<fegaussianblur stddeviation=2 /><rect hidden width=1></svg>"
    )
    assert out == (
        f'<svg {NS} viewBox="0 0 1 1" preserveAspectRatio="none"><clipPath id="c"/>'
        '<feGaussianBlur stdDeviation="2"/><rect hidden="" width="1"/></svg>'
    )
    ET.fromstring(out)


def test_xlink_and_declared_prefixes() -> None:
    (out,) = svgs(
        '<svg xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:foo="urn:foo">'
        '<use xlink:href="#a" foo:bar="1"/><g inkscape:label="L" unknown:x="1"/></svg>'
    )
    assert '<use xlink:href="#a" foo:bar="1"/>' in out
    assert 'inkscape:label="L"' in out  # well-known prefix
    assert "unknown" not in out
    ET.fromstring(out)


def test_unknown_prefixed_element_is_dropped_with_warning() -> None:
    r = extract("<svg><zz:meta><zz:x/></zz:meta><rect/></svg>")
    assert r.pages[0].svg == f"<svg {NS}><rect/></svg>"
    assert any("zz:meta" in w for w in r.warnings)


def test_foreign_object_content_is_xhtml() -> None:
    (out,) = svgs(
        "<svg><foreignObject><div>a<br>b<img src=x.png></div>"
        "<svg><circle/></svg></foreignObject></svg>"
    )
    assert f'<foreignObject><div xmlns="{XHTML_NS}">a<br/>b<img src="x.png"/></div>' in out
    assert "</div><svg><circle/></svg></foreignObject>" in out  # SVG is the default there
    root = ET.fromstring(out)
    assert root.find(f".//{{{XHTML_NS}}}div") is not None


def test_html_breakout_tag_closes_the_svg() -> None:
    r = extract("<svg><rect><p>text</p><svg><circle/></svg>")
    assert [p.svg for p in r.pages] == [f"<svg {NS}><rect/></svg>", f"<svg {NS}><circle/></svg>"]
    assert any("not closed" in w for w in r.warnings)


def test_style_cdata_comments_and_entities() -> None:
    (out,) = svgs(
        "<svg><style>a &gt; b { fill: red }</style><!-- hi -->"
        "<text>x<![CDATA[<y>]]>&amp;&eacute;</text></svg>"
    )
    assert "<style>a &gt; b { fill: red }</style><!-- hi -->" in out
    assert "<text>x&lt;y&gt;&amp;é</text>" in out


def test_nested_svg_stays_one_page_and_order_is_kept() -> None:
    html = (
        "<svg id=one><svg><rect/></svg></svg>"
        '<img src="data:image/svg+xml;base64,'
        'PHN2ZyB4bWxucz0naHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmcnLz4=">'
        "<svg id=three></svg>"
    )
    assert [p.name for p in extract(html).pages] == ["one", None, "three"]


def test_linked_svg_files_and_bad_images_are_reported() -> None:
    r = extract('<img src="a/logo.svg?v=2"><img src="data:image/svg+xml,nope"><svg/>')
    assert len(r.pages) == 1
    assert any("a/logo.svg?v=2" in w for w in r.warnings)
    assert any("aren't valid SVG" in w for w in r.warnings)


def test_title_and_no_css_warning_without_style() -> None:
    r = extract("<title> My\n page </title><svg/>")
    assert r.title == "My page"
    assert r.warnings == []


@pytest.mark.parametrize(
    ("data", "text"),
    [
        ("<p>zażółć</p>".encode(), "<p>zażółć</p>"),
        (b"\xef\xbb\xbf<p>\xc5\xbc</p>", "<p>ż</p>"),
        ('<meta charset="iso-8859-2"><p>ż</p>'.encode("iso-8859-2"), "ż"),
        (b"<p>caf\xe9</p>", "café"),  # not UTF-8: windows-1252
    ],
)
def test_decode_html(data: bytes, text: str) -> None:
    assert text in decode_html(data)


def test_html_without_svg_fails(tmp_path: Path) -> None:
    f = tmp_path / "x.html"
    f.write_text("<p>nothing</p>")
    with pytest.raises(ValueError, match="no <svg>"):
        plugin.read_html(f)


# ---- SVG / SVGZ -------------------------------------------------------------------------------


def test_svg_and_svgz_read_the_same() -> None:
    a = plugin.read_svg(SAMPLES / "logo.svg")
    b = plugin.read_svg(SAMPLES / "logo.svgz")
    assert a == b
    assert a.title == "XFC logo"
    assert (a.pages[0].width, a.pages[0].height) == (120, 60)


def test_svgz_size_limit(tmp_path: Path) -> None:
    f = tmp_path / "bomb.svgz"
    f.write_bytes(gzip.compress(f"<svg {NS}>".encode() + b" " * 3_000_000 + b"</svg>"))
    with pytest.raises(plugin.TooLarge, match="max_svgz_megabytes"):
        plugin.read_svg(f, max_unpacked=1_000_000)
    assert plugin.read_svg(f, max_unpacked=None).pages


def test_write_svg_pages(tmp_path: Path) -> None:
    v = Vector([parse_svg(f"<svg {NS}/>"), parse_svg(f'<svg {NS} id="b"/>')])
    out = tmp_path / "out" / "d.svgz"
    r = plugin.write_svg(v, plugin.SVGZ, out, tmp_path / "extra")
    assert r.outputs == [out, tmp_path / "extra" / "d-2.svgz"]
    assert gzip.decompress(out.read_bytes()).startswith(b'<?xml version="1.0"')
    assert parse_svg(gzip.decompress(r.outputs[1].read_bytes())).name == "b"


# ---- SVG → HTML -------------------------------------------------------------------------------


def test_render_inline_round_trips() -> None:
    v = plugin.read_svg(SAMPLES / "logo.svg")
    text, warnings = html_out.render(v, "Logo & co")
    assert warnings == []
    assert "<title>Logo &amp; co</title>" in text
    back = extract(text)
    assert back.title == "Logo & co"
    assert [p.svg for p in back.pages] == [p.svg for p in v.pages]


def test_render_renames_clashing_ids() -> None:
    page = f'<svg {NS}><linearGradient id="g"/><rect fill="url(#g)"/></svg>'
    v = Vector([parse_svg(page), parse_svg(page), parse_svg(f'<svg {NS}><g id="x"/></svg>')])
    text, warnings = html_out.render(v, "t")
    pages = svgs(text)
    assert 'id="g"' in pages[0] and 'fill="url(#g)"' in pages[0]
    assert 'id="p2-g"' in pages[1] and 'fill="url(#p2-g)"' in pages[1]
    assert 'id="p3-x"' in pages[2]
    assert warnings and "renamed" in warnings[0]


def test_render_img_mode() -> None:
    v = plugin.read_svg(SAMPLES / "logo.svg")
    text, _ = html_out.render(v, "t", embed="img")
    assert '<img src="data:image/svg+xml;base64,' in text
    assert 'width="120" height="60" alt="Drawing 1"' in text
    assert [p.svg for p in extract(text).pages] == [v.pages[0].svg]
    with pytest.raises(ValueError):
        html_out.render(v, "t", embed="object")
