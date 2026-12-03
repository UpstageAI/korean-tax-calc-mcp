"""Generated tool tables and sweep samples must match the stored files."""

import pytest

from scripts.generate_tool_catalog import READMES, ROOT, SAMPLES, generate


@pytest.mark.parametrize("path", [entry[0] for entry in READMES.values()] + [SAMPLES])
def test_generated_tool_catalog_matches_stored_file(path):
    assert generate()[path] == (ROOT / path).read_bytes()
