"""Check README and docs formatting,package metadata and server instructions."""

import re

import pytest

from korean_tax_calc_mcp import server as S
from scripts.generate_tool_catalog import ROOT


@pytest.mark.parametrize("fname", ["README.md", "README-EN.md", "docs/guide.md", "docs/guide-en.md", "docs/tools.md", "docs/tools-en.md"])
def test_readme_details_render(fname):
    txt = (ROOT / fname).read_text(encoding="utf-8")
    assert txt.count("<details>") == txt.count("</details>")
    # 표·mermaid가 렌더링되려면 </summary> 다음 줄이 비어 있어야 함
    assert not re.search(r"</summary>\n(?!\n)", txt)


def test_pyproject_has_no_tool_count():
    txt = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert not re.search(
        r"\d+\s*tools\b|도구\s*\d+\s*개|도구 전체\s*\(\d+\s*개\)|\d+\s*개는 생성형",
        txt,
        re.IGNORECASE,
    )


def test_version_same_in_pyproject_server_json_and_lock():
    """판 올림 때 pyproject.toml·server.json(두 곳)·uv.lock의 자기 판을 같이 바꾼다 — uv.lock이 낡으면 uv run마다 잠금 파일이 바뀜."""
    import json
    v = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
    sj = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    assert sj["version"] == v and all(p["version"] == v for p in sj["packages"])
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    assert re.search(r'\[\[package\]\]\nname = "korean-tax-calc-mcp"\nversion = "' + re.escape(v) + '"', lock)


def test_server_instructions_answer_in_user_language():
    ins = S.mcp.instructions
    assert "language the user asked" in ins and "질문한 언어로" in ins
