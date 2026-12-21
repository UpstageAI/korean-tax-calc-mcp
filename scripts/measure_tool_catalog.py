"""Measure public MCP tool listings over local stdio without calling calculators."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters, stdio_client


FORMULA = "ceil(compact tools/list result JSON characters / 4)"
COLUMNS = ("selection", "tools", "description_chars", "input_schema_chars", "json_chars", "estimated_tokens")


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def measure(selection, listing):
    result = listing.model_dump(mode="json", by_alias=True, exclude_none=True)
    tools = result["tools"]
    chars = len(compact(result))
    return {
        "selection": selection,
        "tools": len(tools),
        "description_chars": sum(len(tool.get("description", "")) for tool in tools),
        "input_schema_chars": sum(len(compact(tool["inputSchema"])) for tool in tools),
        "json_chars": chars,
        "estimated_tokens": (chars + 3) // 4,
    }


async def browse(client, group=None):
    response = await client.call_tool("find_tool", {"group": group} if group else {})
    if response.is_error:
        raise ValueError(f"find_tool failed for {group!r}")
    return json.loads(response.content[0].text)["결과"]


async def collect():
    rows = []
    for profile in ("full", "default"):
        server = StdioServerParameters(
            command=sys.executable, args=["-m", "korean_tax_calc_mcp", "--tool-profile", profile],
            cwd=Path(__file__).resolve().parents[1],
        )
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            await client.initialize()
            rows.append(measure(profile, await client.list_tools()))
            if profile == "default":
                menu = await browse(client)
                for group in sorted(menu["묶음"]):
                    await browse(client, group)
                    rows.append(measure(group, await client.list_tools()))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    args = parser.parse_args()
    rows = asyncio.run(collect())
    if args.format == "json":
        print(json.dumps({"formula": FORMULA, "rows": rows}, ensure_ascii=False, indent=2))
    else:
        print(f"Estimated tokens = {FORMULA}. Each group listing includes find_tool.\n")
        print("| " + " | ".join(COLUMNS) + " |")
        print("|" + "---|" * len(COLUMNS))
        for row in rows:
            print("| " + " | ".join(str(row[key]) for key in COLUMNS) + " |")


if __name__ == "__main__":
    main()
