"""Every declared conversion with a sample in tests/samples, run in real workers."""

from xfc_core.testing import conformance_tests


def vectors() -> list:
    from xfc_format_vector import SVG_NS, Vector, parse_svg

    one = f'<svg xmlns="{SVG_NS}" width="20" height="10"><rect width="20" height="10"/></svg>'
    two = f'<svg xmlns="{SVG_NS}" viewBox="0 0 5 5"><circle r="2" cx="2.5" cy="2.5"/></svg>'
    return [Vector.single(one), Vector([parse_svg(one), parse_svg(two)], title="Two")]


globals().update(conformance_tests(objects={"xfc/vector": vectors}))
