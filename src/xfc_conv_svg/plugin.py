"""SVG / SVGZ / HTML decoder (file → xfc/vector) and encoder (xfc/vector → file).

SVG-to-HTML conversions (and back) run both steps in one worker; the vector is passed in memory.
"""

from __future__ import annotations

import gzip
import zlib
from pathlib import Path

from xfc_core.converter import Converter, Job, Progress, Result
from xfc_format_vector import SVG_NS, Page, Vector, parse_svg

from . import html_in, html_out

SVG = "image/svg+xml"
SVGZ = "image/svg+xml-compressed"
HTML = "text/html"
VECTOR = "xfc/vector"

GZIP_MAGIC = b"\x1f\x8b"
# Largest SVG unpacked from an SVGZ file, in megabytes (config ``max_svgz_megabytes``; 0 = no
# limit): a few KB of gzip can unpack to gigabytes.
DEFAULT_MAX_SVGZ_MB = 500


class TooLarge(ValueError):
    pass


class SvgConverter(Converter):
    def max_unpacked(self) -> int | None:
        mb = self.ctx.config.get("max_svgz_megabytes", DEFAULT_MAX_SVGZ_MB)
        return int(mb * 1_000_000) if mb else None

    def convert(self, job: Job, progress: Progress) -> Result:
        if job.target == VECTOR:
            if job.source in (SVG, SVGZ):
                vector = read_svg(job.input_path, self.max_unpacked())
                warnings: list[str] = []
            elif job.source == HTML:
                vector, warnings = read_html(job.input_path)
            else:
                raise ValueError(f"unsupported step {job.source} → {job.target}")
            progress.update(1.0)
            return Result(object=vector, warnings=warnings)
        if job.source == VECTOR:
            if job.output is None:
                raise ValueError(f"{job.target} is a file format: an output path is required")
            vector = job.input
            if job.target in (SVG, SVGZ):
                result = write_svg(vector, job.target, job.output, job.output_dir)
            elif job.target == HTML:
                result = write_html(vector, job.output, job.options.get("embed", "inline"))
            else:
                raise ValueError(f"unsupported step {job.source} → {job.target}")
            progress.update(1.0)
            return result
        raise ValueError(f"unsupported step {job.source} → {job.target}")


# ---- decoding -------------------------------------------------------------------------------


def _gunzip(data: bytes, limit: int | None) -> bytes:
    d = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS)
    try:
        out = d.decompress(data, limit + 1 if limit else 0)
    except zlib.error as e:
        raise ValueError(f"not a valid SVGZ (gzip) file: {e}") from None
    if limit and (len(out) > limit or d.unconsumed_tail):
        raise TooLarge(
            f"the SVGZ unpacks to more than {limit // 1_000_000:,} MB; to allow it: "
            "xfc-cli config set conv.svg max_svgz_megabytes <MB> (0 = no limit)"
        )
    return out


def read_svg(path: Path, max_unpacked: int | None = DEFAULT_MAX_SVGZ_MB * 1_000_000) -> Vector:
    """An .svg or .svgz file (either name: gzip is recognised by its first bytes)."""
    data = path.read_bytes()
    if data.startswith(GZIP_MAGIC):
        data = _gunzip(data, max_unpacked)
    page = parse_svg(data)
    title = _svg_title(page.svg)
    return Vector([page], title=title)


def _svg_title(svg: str) -> str | None:
    root = Page(svg).root()
    t = root.find(f"{{{SVG_NS}}}title")
    if t is None:
        return None
    return " ".join("".join(t.itertext()).split()) or None


def read_html(path: Path) -> tuple[Vector, list[str]]:
    found = html_in.extract(html_in.decode_html(path.read_bytes()))
    if not found.pages:
        raise ValueError("the HTML page contains no <svg> elements or embedded SVG images")
    warnings = list(found.warnings)
    return Vector(found.pages, title=found.title), warnings


# ---- encoding -------------------------------------------------------------------------------


def write_svg(vector: Vector, target: str, output: Path, output_dir: Path) -> Result:
    """One file per page: the first at ``output``, the rest in ``output_dir`` (the engine names
    them ``<stem>-<n>.svg``)."""
    outputs: list[Path] = []
    for n, page in enumerate(vector.pages, start=1):
        path = output if n == 1 else output_dir / f"{output.stem}-{n}{output.suffix}"
        path.parent.mkdir(parents=True, exist_ok=True)
        data = page.to_bytes()
        if target == SVGZ:
            data = gzip.compress(data, compresslevel=9, mtime=0)
        path.write_bytes(data)
        outputs.append(path)
    return Result(outputs=outputs)


def write_html(vector: Vector, output: Path, embed: str) -> Result:
    title = vector.title or output.stem
    text, warnings = html_out.render(vector, title, embed)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8", newline="\n")
    return Result(warnings=warnings)
