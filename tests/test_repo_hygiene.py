import os
import re
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath


REPO_ROOT = Path(__file__).resolve().parents[1]
ROOT_MARKDOWN_ALLOWLIST = (
    "README*.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "SECURITY.md",
    "LICENSE*",
)
HANGUL_SYLLABLE = re.compile(r"[가-힣]")
REPORT_PREFIX = re.compile(r"^(?:REPORT_|REVIEW_|결과)")


def test_tracked_document_names():
    output = subprocess.check_output(["git", "ls-files", "-z"], cwd=REPO_ROOT)
    violations = []

    for entry in output.split(b"\0"):
        if not entry:
            continue
        path = PurePosixPath(os.fsdecode(entry))
        is_root = len(path.parts) == 1
        is_markdown = path.suffix.lower() == ".md"

        if is_root and is_markdown and not any(
            fnmatchcase(path.name, pattern) for pattern in ROOT_MARKDOWN_ALLOWLIST
        ):
            violations.append(f"{str(path)!r}: root Markdown is outside the allowlist")

        if is_root or path.parts[0] == "docs":
            if is_markdown and HANGUL_SYLLABLE.search(path.name):
                violations.append(f"{str(path)!r}: Markdown name contains Hangul")
            if REPORT_PREFIX.match(path.name):
                violations.append(f"{str(path)!r}: name starts with a report prefix")

    assert not violations, "\n".join(violations)
