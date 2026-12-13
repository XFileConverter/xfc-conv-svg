"""HTML → SVG pages: the ``<svg>`` elements of an HTML page (and SVG images embedded as
``data:`` URLs), each turned into a standalone SVG document.

Inline SVG in HTML is parsed by HTML rules, not XML: tag and attribute names are
case-insensitive (``lineargradient``), attributes may be unquoted or have no value, entities like
``&nbsp;`` exist, and there are no namespace declarations. This module rebuilds each ``<svg>``
as an ElementTree with proper names and namespaces, following the HTML standard's rules for
"foreign content" (tag/attribute case tables, HTML integration points, break-out tags), and
``xfc_format_vector`` serializes it as normalized SVG.
"""

from __future__ import annotations

import base64
import codecs
import html
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.parser import HTMLParser

from xfc_format_vector import (
    MATHML_NS,
    NAMESPACES,
    SVG_NS,
    XHTML_NS,
    XML_NS,
    Page,
    page_from_element,
    parse_svg,
)

# HTML standard, "adjust SVG tag names" / "adjust SVG attributes": the lowercase names the HTML
# tokenizer produces → the real (mixed-case) SVG names.
SVG_TAGS = {
    n.lower(): n
    for n in (
        "altGlyph altGlyphDef altGlyphItem animateColor animateMotion animateTransform clipPath "
        "feBlend feColorMatrix feComponentTransfer feComposite feConvolveMatrix "
        "feDiffuseLighting feDisplacementMap feDistantLight feDropShadow feFlood feFuncA feFuncB "
        "feFuncG feFuncR feGaussianBlur feImage feMerge feMergeNode feMorphology feOffset "
        "fePointLight feSpecularLighting feSpotLight feTile feTurbulence foreignObject glyphRef "
        "linearGradient radialGradient textPath"
    ).split()
}
SVG_ATTRS = {
    n.lower(): n
    for n in (
        "attributeName attributeType baseFrequency baseProfile calcMode clipPathUnits "
        "diffuseConstant edgeMode filterUnits glyphRef gradientTransform gradientUnits "
        "kernelMatrix kernelUnitLength keyPoints keySplines keyTimes lengthAdjust "
        "limitingConeAngle markerHeight markerUnits markerWidth maskContentUnits maskUnits "
        "numOctaves pathLength patternContentUnits patternTransform patternUnits pointsAtX "
        "pointsAtY pointsAtZ preserveAlpha preserveAspectRatio primitiveUnits refX refY "
        "repeatCount repeatDur requiredExtensions requiredFeatures specularConstant "
        "specularExponent spreadMethod startOffset stdDeviation stitchTiles surfaceScale "
        "systemLanguage tableValues targetX targetY textLength viewBox viewTarget "
        "xChannelSelector yChannelSelector zoomAndPan"
    ).split()
}
# An HTML start tag in SVG content (outside <foreignObject>) closes the SVG, as in browsers.
BREAKOUT = frozenset(
    "b big blockquote body br center code dd div dl dt em embed h1 h2 h3 h4 h5 h6 head hr i img "
    "li listing menu meta nobr ol p pre ruby s small span strong strike sub sup table tt u ul "
    "var".split()
)
# SVG elements whose children are HTML (HTML integration points)
INTEGRATION = frozenset({"foreignObject", "desc", "title"})
HTML_VOID = frozenset(
    "area base br col embed hr img input keygen link meta param source track wbr".split()
)
PREFIXES = {p: uri for uri, p in NAMESPACES.items()} | {"xml": XML_NS}


@dataclass
class Extracted:
    pages: list[Page] = field(default_factory=list)
    title: str | None = None
    warnings: list[str] = field(default_factory=list)
    has_page_css: bool = False


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        # in document order: (<svg> element, its xmlns:prefix declarations) or a parsed image
        self.items: list[tuple[ET.Element, dict[str, str]] | Page] = []
        self.stack: list[ET.Element] = []  # open elements of the current <svg>
        self.attached: list[bool] = []  # per open element: part of the tree (False = dropped)
        self.prefixes: dict[str, str] = {}  # xmlns:prefix declarations seen in this <svg>
        self.title: list[str] | None = None
        self.title_done = False
        self.has_page_css = False
        self.dropped: set[str] = set()
        self.bad_images = 0
        self.svg_files: list[str] = []
        self.unclosed = 0

    # ---- outside any <svg> ------------------------------------------------------------------

    def _outside(self, tag: str, attrs: dict[str, str]) -> None:
        if tag == "svg":
            self._open_root(attrs)
        elif tag == "img":
            self._img(attrs.get("src", ""), attrs)
        elif tag == "title" and not self.title_done:
            self.title = []
        elif tag == "style" or (
            tag == "link" and "stylesheet" in attrs.get("rel", "").lower().split()
        ):
            self.has_page_css = True

    def _img(self, src: str, attrs: dict[str, str]) -> None:
        src = src.strip()
        if src[:5].lower() != "data:":
            path = urllib.parse.urlsplit(src).path.lower()
            if path.endswith((".svg", ".svgz")):
                self.svg_files.append(src)
            return
        header, _, payload = src[5:].partition(",")
        parts = [p.strip().lower() for p in header.split(";")]
        if parts[0] != "image/svg+xml":
            return
        try:
            data = (
                base64.b64decode(urllib.parse.unquote(payload))
                if "base64" in parts
                else urllib.parse.unquote_to_bytes(payload)
            )
            page = parse_svg(data, name=attrs.get("id") or None)
        except ValueError:
            self.bad_images += 1
            return
        self.items.append(page)

    # ---- inside an <svg> ----------------------------------------------------------------------

    def _open_root(self, attrs: dict[str, str]) -> None:
        self.prefixes = {}
        root = ET.Element(f"{{{SVG_NS}}}svg")
        self._set_attrs(root, attrs, svg=True)
        self.items.append((root, self.prefixes))
        self.stack = [root]
        self.attached = [True]

    def _ns_of_child(self, tag: str) -> str:
        parent = self.stack[-1]
        p_ns, p_local = parent.tag[1:].split("}", 1)
        if tag == "svg":
            return SVG_NS
        if tag == "math":
            return MATHML_NS
        if p_ns == XHTML_NS or (p_ns == SVG_NS and p_local in INTEGRATION):
            return XHTML_NS
        return p_ns

    def _resolve_prefix(self, prefix: str) -> str | None:
        return self.prefixes.get(prefix) or PREFIXES.get(prefix)

    def _set_attrs(self, el: ET.Element, attrs: dict[str, str], svg: bool) -> None:
        for k, v in attrs.items():  # xmlns:foo="…" first, for the prefixed names below
            if k.startswith("xmlns:"):
                self.prefixes.setdefault(k[6:], v)
        for k, v in attrs.items():
            if k == "xmlns" or k.startswith("xmlns:"):
                continue  # namespaces are implied by the element; the serializer declares them
            if ":" in k:
                prefix, local = k.split(":", 1)
                uri = self._resolve_prefix(prefix)
                if uri is None or not local:
                    self.dropped.add(k)
                    continue
                el.set(local if uri == "" else f"{{{uri}}}{local}", v)
            else:
                el.set(SVG_ATTRS.get(k, k) if svg else k, v)

    def _inside_start(self, tag: str, attrs: dict[str, str], closed: bool) -> None:
        parent = self.stack[-1]
        p_ns = parent.tag[1:].split("}", 1)[0]
        in_svg_content = p_ns == SVG_NS and parent.tag[len(SVG_NS) + 2 :] not in INTEGRATION
        if (
            in_svg_content
            and tag in BREAKOUT
            or (tag == "font" and in_svg_content and ({"color", "face", "size"} & attrs.keys()))
        ):
            self._close_root()
            self.unclosed += 1
            self._outside(tag, attrs)
            return
        ns = self._ns_of_child(tag)
        attached = self.attached[-1]
        if ":" in tag:  # e.g. <sodipodi:namedview>
            prefix, local = tag.split(":", 1)
            uri = self._resolve_prefix(prefix)
            if uri is None or not local:
                self.dropped.add(tag)
                attached = False
            else:
                ns, tag = uri, local
        if ns == SVG_NS:
            tag = SVG_TAGS.get(tag, tag)
        el = ET.Element(f"{{{ns}}}{tag}")
        self._set_attrs(el, attrs, svg=ns == SVG_NS)
        if attached:
            parent.append(el)
        void = ns == XHTML_NS and tag in HTML_VOID
        if not (closed or void):
            self.stack.append(el)
            self.attached.append(attached)

    def _inside_end(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, -1, -1):
            local = self.stack[i].tag.rsplit("}", 1)[-1]
            if local.lower() == tag or (":" in tag and local.lower() == tag.split(":", 1)[1]):
                del self.stack[i:]
                del self.attached[i:]
                if not self.stack:
                    self._close_root()
                return
        # an end tag that matches nothing open is ignored, as browsers do

    def _close_root(self) -> None:
        self.stack = []
        self.attached = []

    def _text(self, data: str) -> None:
        if not self.attached[-1]:
            return
        el = self.stack[-1]
        if len(el):
            last = el[-1]
            last.tail = (last.tail or "") + data
        else:
            el.text = (el.text or "") + data

    # ---- HTMLParser callbacks -----------------------------------------------------------------

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if self.stack:
            self._inside_start(tag, a, closed=False)
        else:
            self._outside(tag, a)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if self.stack:
            self._inside_start(tag, a, closed=True)
        elif tag == "svg":  # <svg/>: an empty drawing
            self._open_root(a)
            self._close_root()
        else:
            self._outside(tag, a)

    def handle_endtag(self, tag: str) -> None:
        if self.stack:
            self._inside_end(tag)
        elif tag == "title" and self.title is not None:
            self.title_done = True

    def handle_data(self, data: str) -> None:
        if self.stack:
            el = self.stack[-1]
            if el.tag in (f"{{{SVG_NS}}}style", f"{{{SVG_NS}}}script"):
                # HTMLParser passes <style>/<script> content raw; in SVG content browsers decode
                # character references in it
                data = html.unescape(data)
            self._text(data)
        elif self.title is not None and not self.title_done:
            self.title.append(data)

    def handle_comment(self, data: str) -> None:
        if self.stack and self.attached[-1]:
            self.stack[-1].append(ET.Comment(data))

    def unknown_decl(self, data: str) -> None:
        if self.stack and data.startswith("CDATA["):  # allowed in foreign content
            self._text(data[6:])

    def close(self) -> None:
        super().close()
        if self.stack:
            self.unclosed += 1
            self._close_root()


# ---- reading the file -------------------------------------------------------------------------

_META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([\w.:-]+)""", re.IGNORECASE)


def decode_html(data: bytes) -> str:
    """HTML bytes → text: BOM, else ``<meta charset>`` in the first 1024 bytes, else UTF-8,
    else windows-1252 (the HTML standard's fallback)."""
    for bom, enc in (
        (codecs.BOM_UTF8, "utf-8"),
        (codecs.BOM_UTF16_LE, "utf-16-le"),
        (codecs.BOM_UTF16_BE, "utf-16-be"),
    ):
        if data.startswith(bom):
            return data[len(bom) :].decode(enc, errors="replace")
    m = _META_CHARSET.search(data[:1024])
    if m:
        try:
            name = codecs.lookup(m.group(1).decode("ascii")).name
        except (LookupError, UnicodeDecodeError):
            name = None
        if name:
            if name.startswith("utf-16"):  # the bytes were ASCII-compatible to match: not UTF-16
                name = "utf-8"
            return data.decode(name, errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def extract(text: str) -> Extracted:
    """Every ``<svg>`` element (and ``data:`` SVG image) of an HTML page, in document order."""
    p = _Extractor()
    p.feed(text)
    p.close()
    result = Extracted(has_page_css=p.has_page_css)
    if p.title is not None:
        result.title = " ".join("".join(p.title).split()) or None
    for item in p.items:
        if isinstance(item, Page):
            result.pages.append(item)
        else:
            root, prefixes = item
            result.pages.append(
                page_from_element(root, prefixes={u: k for k, u in prefixes.items()})
            )
    w = result.warnings
    if p.dropped:
        names = ", ".join(sorted(p.dropped)[:5]) + (", …" if len(p.dropped) > 5 else "")
        w.append(f"dropped names with an unknown namespace prefix: {names}")
    if p.unclosed:
        w.append(f"{p.unclosed} <svg> element(s) not closed properly; ended as a browser would")
    if p.bad_images:
        w.append(f"skipped {p.bad_images} embedded SVG image(s) that aren't valid SVG")
    if p.svg_files:
        n = len(p.svg_files)
        w.append(
            f"{n} <img> element(s) link to separate SVG files ({p.svg_files[0]}"
            f"{', …' if n > 1 else ''}), which aren't read: convert those files directly"
        )
    if result.pages and p.has_page_css:
        w.append(
            "the page's own CSS isn't carried over: SVGs styled by it may look different "
            "(styles inside each <svg> are kept)"
        )
    return result
