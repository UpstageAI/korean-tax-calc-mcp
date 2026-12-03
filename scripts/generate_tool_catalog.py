"""Regenerate the README tool tables and offline workbook sweep inputs."""

import asyncio
import json
from pathlib import Path

from korean_tax_calc_mcp import server

ROOT = Path(__file__).resolve().parents[1]
START = "<!-- 도구표 시작 -->"
END = "<!-- 도구표 끝 -->"
READMES = {
    "ko": ("README.md", "| 도구 | 하는 일 |"),
    "en": ("README-EN.md", "| Tool | What it does |"),
}
SAMPLES = "tests/data/blend_sweep_calls.json"


def _render_tables(groups, language, header):
    sections = []
    for group in groups.values():
        rows = group["rows"]
        title = group["titles"][language]
        count = f" ({len(rows)})" if group["count"] else ""
        lines = ["<details>", f"<summary><b>{title}</b>{count}</summary>", "",
                 header, "|---|---|"]
        lines.extend(f"| `{name}` | {descriptions[language]} |"
                     for name, descriptions in rows.items())
        sections.append("\n".join(lines + ["", "</details>"]))
    return "\n".join(sections)


def _replace_region(text, tables):
    start, end = START + "\n", END + "\n"
    if text.count(start) != 1 or text.count(end) != 1:
        raise ValueError("Expected one generated table region per README")
    before, rest = text.split(start, 1)
    _, separator, after = rest.partition(end)
    if not separator:
        raise ValueError("Generated table markers are out of order")
    return before + start + tables + "\n" + end + after


def generate(root=ROOT):
    """Return all generated files without writing them or calling the tools."""
    groups = json.loads((ROOT / "scripts/legacy_tool_tables.json").read_text(encoding="utf-8"))
    samples = json.loads((ROOT / "scripts/legacy_blend_samples.json").read_text(encoding="utf-8"))
    names = {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    for name, tool in sorted(server._DISCOVERED_TOOLS.items()):
        groups[tool.group]["rows"][name] = {"ko": tool.ko, "en": tool.en}
        samples[name] = tool.sample

    rows = [name for group in groups.values() for name in group["rows"]]
    if set(rows) != names or len(rows) != len(names) or samples.keys() != names:
        raise ValueError(
            f"Tool catalog mismatch: missing rows {sorted(names - set(rows))}, "
            f"unexpected rows {sorted(set(rows) - names)}, "
            f"duplicate rows {len(rows) - len(set(rows))}, "
            f"sample coverage differences {sorted(samples.keys() ^ names)}"
        )

    files = {}
    for language, (path, header) in READMES.items():
        original = (root / path).read_bytes().decode("utf-8")
        tables = _render_tables(groups, language, header)
        files[path] = _replace_region(original, tables).encode("utf-8")
    lines = [f" {json.dumps(name)}: {json.dumps(args, ensure_ascii=False)}"
             for name, args in samples.items() if args is not None]
    files[SAMPLES] = ("{\n" + ",\n".join(lines) + "\n}\n").encode("utf-8")
    return files


def write_generated_files(root=ROOT):
    for path, content in generate(root).items():
        target = root / path
        if not target.exists() or target.read_bytes() != content:
            target.write_bytes(content)


if __name__ == "__main__":
    write_generated_files()
