"""Measure public MCP tool listings over local stdio without calling calculators."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters, stdio_client


FORMULA = "ceil(compact tools/list result JSON characters / 4)"
COLUMNS = ("selection", "tools", "description_chars", "input_schema_chars", "json_chars", "estimated_tokens")
TOOL_COLUMNS = ("name", "description_chars", "input_schema_chars", "total_chars")


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def tool_sizes(tool):
    description = len(tool.get("description", ""))
    schema = len(compact(tool["inputSchema"]))
    return {"name": tool["name"], "description_chars": description,
            "input_schema_chars": schema, "total_chars": description + schema}


def measure(selection, listing):
    result = listing.model_dump(mode="json", by_alias=True, exclude_none=True)
    sizes = [tool_sizes(tool) for tool in result["tools"]]
    chars = len(compact(result))
    return {
        "selection": selection,
        "tools": len(sizes),
        "description_chars": sum(row["description_chars"] for row in sizes),
        "input_schema_chars": sum(row["input_schema_chars"] for row in sizes),
        "json_chars": chars,
        "estimated_tokens": (chars + 3) // 4,
    }


async def browse(client, group=None):
    response = await client.call_tool("find_tool", {"group": group} if group else {})
    if response.is_error:
        raise ValueError(f"find_tool failed for {group!r}")
    return json.loads(response.content[0].text)["결과"]


async def collect(by_tool=False):
    rows = []
    for profile in ("full", "default"):
        server = StdioServerParameters(
            command=sys.executable, args=["-m", "korean_tax_calc_mcp", "--tool-profile", profile],
            cwd=Path(__file__).resolve().parents[1],
        )
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            await client.initialize()
            listing = await client.list_tools()
            if by_tool:
                result = listing.model_dump(mode="json", by_alias=True, exclude_none=True)
                return sorted(map(tool_sizes, result["tools"]), key=lambda row: (-row["total_chars"], row["name"]))
            rows.append(measure(profile, listing))
            if profile == "default":
                menu = await browse(client)
                for group in sorted(menu["묶음"]):
                    await browse(client, group)
                    rows.append(measure(group, await client.list_tools()))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--by-tool", action="store_true", help="Rank the full profile by description and input schema size.")
    args = parser.parse_args()
    rows = asyncio.run(collect(by_tool=args.by_tool))
    columns = TOOL_COLUMNS if args.by_tool else COLUMNS
    formula = "description characters + compact inputSchema JSON characters" if args.by_tool else FORMULA
    if args.format == "json":
        print(json.dumps({"formula": formula, "rows": rows}, ensure_ascii=False, indent=2))
    else:
        note = f"Total characters = {formula}." if args.by_tool else f"Estimated tokens = {FORMULA}. Each group listing includes find_tool."
        print(note + "\n")
        print("| " + " | ".join(columns) + " |")
        print("|" + "---|" * len(columns))
        for row in rows:
            print("| " + " | ".join(str(row[key]) for key in columns) + " |")


if __name__ == "__main__":
    main()
