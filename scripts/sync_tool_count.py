"""Synchronize the tool totals in README.md and pyproject.toml."""

import argparse
import asyncio
import difflib
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def replace_count(content, pattern, count):
    updated, matches = re.subn(
        pattern, lambda match: f"{match[1]}{count}{match[2]}", content, flags=re.MULTILINE
    )
    if matches != 1:
        raise ValueError(f"expected one count matching {pattern!r}, found {matches}")
    return updated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="show stale lines without writing")
    args = parser.parse_args()

    # Direct execution starts with scripts/ on the import path.
    sys.path.insert(0, str(ROOT))
    from korean_tax_calc_mcp import server

    total = len(asyncio.run(server.mcp.list_tools()))
    # README excludes three PDF tools and one domestic comparable-company tool.
    code_only = total - 3 - 1
    targets = {
        "README.md": (
            (r"(^세금 계산은 AI가 자주 틀립니다\.[^\n]* 도구 )\d+(개,)", total),
            (r"(^도구 )\d+(개 중 PDF 도구 3개와 국내 비교기업 후보 도구를 뺀 )", total),
            (r"(^도구 \d+개 중 PDF 도구 3개와 국내 비교기업 후보 도구를 뺀 )\d+(개는)", code_only),
            (r"(^<summary><b>도구 전체 \()\d+(개\)</b></summary>$)", total),
        ),
        "pyproject.toml": ((r'(^description = "[^"\n]*\()\d+( tools\))', total),),
    }

    changes = {}
    for filename, replacements in targets.items():
        original = updated = (ROOT / filename).read_text(encoding="utf-8")
        try:
            for pattern, count in replacements:
                updated = replace_count(updated, pattern, count)
        except ValueError as error:
            print(f"{filename}: {error}", file=sys.stderr)
            return 1
        if original != updated:
            changes[filename] = (original, updated)

    for filename, (original, updated) in changes.items():
        if args.check:
            sys.stdout.writelines(difflib.unified_diff(
                original.splitlines(keepends=True),
                updated.splitlines(keepends=True),
                fromfile=filename,
                tofile=f"{filename} (expected)",
                n=0,
            ))
        else:
            (ROOT / filename).write_text(updated, encoding="utf-8")
    return int(args.check and bool(changes))


if __name__ == "__main__":
    sys.exit(main())
