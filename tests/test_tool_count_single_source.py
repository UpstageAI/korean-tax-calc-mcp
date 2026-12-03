"""Keep published tool totals and registration tests tied to the server."""

import asyncio
from pathlib import Path
import re
import subprocess
import sys

from korean_tax_calc_mcp import server

ROOT = Path(__file__).resolve().parents[1]


def test_sync_tool_count_check():
    result = subprocess.run(
        [sys.executable, "scripts/sync_tool_count.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_published_tool_counts_match_server():
    total = len(asyncio.run(server.mcp.list_tools()))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert re.findall(r"도구 (\d+)개,", readme) == [str(total)]
    assert re.findall(r"^도구 (\d+)개 중 .*? 뺀 (\d+)개는", readme, re.M) == [
        (str(total), str(total - 3 - 1)),
    ]
    assert re.findall(r"<summary><b>도구 전체 \((\d+)개\)</b></summary>", readme) == [str(total)]
    assert re.findall(r'^description = "[^"\n]*\((\d+) tools\)', pyproject, re.M) == [str(total)]


def test_no_hardcoded_tool_counts_in_tests():
    count_check = re.compile(r"\blen\(([^()]*(?:\([^()]*(?:\([^()]*\)[^()]*)*\)[^()]*)*)\)\s*==\s*([1-9][0-9]{2})\b")
    # These length checks count form rows, company candidates, and audit case IDs.
    other_counts = {
        ("test_form_4_8.py", "codes", "165"),
        ("test_form_4_8.py", "set(codes)", "165"),
        ("test_kr_comparables_index.py", "asked", "143"),
        ("audit/test_precheck_corp.py", "set(ids)", "168"),
    }
    violations = []
    for path in sorted((ROOT / "tests").rglob("*.py")):
        relative = path.relative_to(ROOT / "tests").as_posix()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for match in count_check.finditer(line):
                if (relative, *match.groups()) not in other_counts:
                    violations.append(f"{relative}:{number}: {match[0]}")
    assert not violations, "\n".join(violations)
