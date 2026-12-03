"""Generated tool tables and sweep samples must match the stored files."""

import asyncio
import re

import pytest

from korean_tax_calc_mcp import server
from scripts.generate_tool_catalog import READMES, ROOT, SAMPLES, generate

GROUP = re.compile(
    r"<summary><b>([^<]*?)</b>(?: \((\d+)\))?</summary>\n\n"
    r"\| (?:도구 \| 하는 일|Tool \| What it does) \|\n(.*?)</details>",
    re.S,
)
ROW = re.compile(r"^\| `([a-z_0-9]+)` \|", re.M)


@pytest.mark.parametrize("path", [entry[0] for entry in READMES.values()] + [SAMPLES])
def test_generated_tool_catalog_matches_stored_file(path):
    assert generate()[path] == (ROOT / path).read_bytes()


@pytest.mark.parametrize("path", [entry[0] for entry in READMES.values()])
def test_documented_tools_match_registration(path):
    registered = [tool.name for tool in asyncio.run(server.mcp.list_tools())]
    documented = []
    for title, count, table in GROUP.findall((ROOT / path).read_text(encoding="utf-8")):
        rows = ROW.findall(table)
        if count:
            assert int(count) == len(rows), title
        documented.extend(rows)
    assert sorted(documented) == sorted(registered)
