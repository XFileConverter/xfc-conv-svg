# xfc-conv-svg

SVG and HTML (inline <svg>) to and from xfc/vector; standard library only

| | |
|---|---|
| Module id | `conv.svg` |
| Kind | converter |
| Manifest | [`pyproject.toml`](pyproject.toml) → `[tool.xfc]` |

Part of [XFileConverter](https://github.com/XFileConverter). See
[xfc-docs](https://github.com/XFileConverter/xfc-docs) for the architecture and conventions.

## Conversions

All through the internal format [`xfc/vector`](https://github.com/XFileConverter/xfc-format-vector),
in one worker (the drawing is passed in memory). Standard library only: no dependencies.

| From | To | Notes |
|---|---|---|
| SVG, SVGZ | `xfc/vector` | normalized (XML declaration, DOCTYPE, entities resolved; `svg:` prefixes and a missing namespace fixed) |
| HTML | `xfc/vector` | every `<svg>` element of the page, plus SVG images embedded as `data:` URLs, one page each; HTML parsing rules (case, unquoted attributes, `&nbsp;`, `<foreignObject>` content) follow the HTML standard |
| `xfc/vector` | SVG, SVGZ | one file per page (`name-1.svg`, `name-2.svg`, …) |
| `xfc/vector` | HTML | a page showing every drawing; option `embed` = `inline` (default: `<svg>` in the page) or `img` (`<img>` with a `data:` URL); clashing ids are renamed |

```sh
xfc-cli convert page.html -t svg            # page-1.svg, page-2.svg, …
xfc-cli convert logo.svg -t html
xfc-cli convert logo.svg -t html -O embed=img
xfc-cli convert logo.svg -t svgz
```

Not done: rendering (SVG → PNG), laying out HTML, the page's own CSS (only styles inside each
`<svg>` are kept) and `<img>` links to separate SVG files (convert those files directly).

Setting `max_svgz_megabytes` (default 500, 0 = no limit) refuses SVGZ files that unpack to more.

## Development

With the [devkit](https://xfileconverter.github.io/xfc-docs/making-modules/) in an
XFileConverter installation (`xfc-cli modules install entry.devkit`):

```sh
xfc-devkit check     # manifest, lint, lock file
xfc-devkit test      # pytest in the module's environment
xfc-devkit try photo.png -t webp       # convert with this checkout in your installation
xfc-devkit debug photo.png -t webp     # the same, in one process (breakpoint() and pdb work)
```

Or directly with uv:

```sh
uv sync          # creates .venv with the dev dependencies
uv run pytest    # tests
uvx ruff check . && uvx ruff format .
```

## Releasing

Set `project.version` in `pyproject.toml`, commit, then push a matching tag `vX.Y.Z`.
CI builds and publishes the release (`xfc-devkit release X.Y.Z` does all of it).
Pre-releases (`X.Y.Zrc1`, `a1`, `b1`) are published on the beta channel.
