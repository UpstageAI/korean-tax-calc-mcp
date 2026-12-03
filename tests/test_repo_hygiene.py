import os
import re
import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
DOCUMENT_CHECKS = (
    (
        "local path",
        re.compile(
            r"""
            / (?: (?:Users|home)/ | private/tmp\b )
            | ~ /work\b
            | file: /{3}
            """,
            re.VERBOSE,
        ),
    ),
    ("work instruction ID", re.compile(r"지시-[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{4}")),
)


def tracked_paths():
    output = subprocess.check_output(["git", "ls-files", "-z"], cwd=REPO_ROOT)
    return [Path(os.fsdecode(entry)) for entry in output.split(b"\0") if entry]


def test_tracked_document_content():
    violations = []
    for path in tracked_paths():
        if path.suffix.lower() != ".md":
            continue
        if len(path.parts) > 1 and path.parts[0] != "docs":
            continue

        lines = (REPO_ROOT / path).read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines, start=1):
            for label, pattern in DOCUMENT_CHECKS:
                if pattern.search(line):
                    violations.append(f"{path}:{number}: {label}")

    assert not violations, "\n".join(violations)


def test_no_tracked_pytest_artifacts():
    assert not [p for p in tracked_paths() if any(s.startswith(".pytest-") for s in p.parts)]
