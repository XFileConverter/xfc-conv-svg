"""SVG pages → an HTML page that shows them."""

from __future__ import annotations

import base64
import html
from collections import Counter

from xfc_format_vector import Page, Vector, iter_elements, page_from_element, rename_ids

STYLE = (
    "body { margin: 0; padding: 16px; background: #fff; }\n"
    "body > svg, body > img { display: block; margin: 0 auto 16px; max-width: 100%; }\n"
)


def _unique_ids(pages: list[Page]) -> tuple[list[Page], int]:
    """Pages whose ids don't clash: when inline SVGs share a page, an id used by two of them
    (a gradient called "a" in both, say) would make one point at the other's. Pages after the
    first get the prefix ``p<n>-`` on every id (and reference) when any id repeats."""
    roots = [p.root() for p in pages]
    counts = Counter(
        i for r in roots for i in {el.get("id") for el in iter_elements(r)} if i is not None
    )
    if not any(n > 1 for n in counts.values()):
        return pages, 0
    out = [pages[0]]
    for n, (page, root) in enumerate(zip(pages[1:], roots[1:], strict=True), start=2):
        rename_ids(root, lambda i, n=n: f"p{n}-{i}")
        out.append(page_from_element(root, name=page.name))
    return out, len(pages) - 1


def _img(page: Page, n: int) -> str:
    data = base64.b64encode(page.svg.encode("utf-8")).decode("ascii")
    size = "".join(
        f' {k}="{v:g}"' for k, v in (("width", page.width), ("height", page.height)) if v
    )
    alt = html.escape(page.name or f"Drawing {n}")
    return f'<img src="data:image/svg+xml;base64,{data}"{size} alt="{alt}">'


def render(vector: Vector, title: str, embed: str = "inline") -> tuple[str, list[str]]:
    """The HTML text and warnings. ``embed``: ``inline`` (``<svg>`` elements in the page: CSS,
    links, scripts and text selection work) or ``img`` (``<img>`` with a ``data:`` URL: each
    drawing stays isolated, like an image file)."""
    warnings: list[str] = []
    pages = vector.pages
    if embed == "inline":
        pages, renamed = _unique_ids(pages)
        if renamed:
            warnings.append(
                f"ids repeated across drawings: renamed in {renamed} of them (prefix p<n>-)"
            )
        body = [p.svg for p in pages]
    elif embed == "img":
        body = [_img(p, n) for n, p in enumerate(pages, start=1)]
    else:
        raise ValueError(f"unknown embed mode {embed!r} (use inline or img)")
    text = (
        "<!DOCTYPE html>\n"
        '<html>\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{html.escape(title)}</title>\n"
        f"<style>\n{STYLE}</style>\n"
        "</head>\n<body>\n" + "\n".join(body) + "\n</body>\n</html>\n"
    )
    return text, warnings
