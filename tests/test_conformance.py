"""Conformance suite from xfc-core: checks the manifest, starts this module in a real worker and
runs every declared conversion that has a sample file of its source format in tests/samples/."""

from xfc_core.testing import conformance_tests

globals().update(conformance_tests())
