"""README 도구 표와 배포 대기 중인 신규 도구가 등록 도구를 모두 설명하는지 확인한다."""
import asyncio
import pathlib
import re

import pytest

from korean_tax_calc_mcp import server as S

ROOT = pathlib.Path(__file__).resolve().parents[1]
NAMES = {t.name for t in asyncio.run(S.mcp.list_tools())}
GROUP = re.compile(r"<summary><b>([^<]*?)</b> \((\d+)\)</summary>(.*?)</details>", re.S)
ROW = re.compile(r"^\| `([a-z_0-9]+)` \|", re.M)
NEW_TOOL = re.compile(r"도구 `([a-z_0-9]+)`를 추가했습니다\.$", re.M)


def release_pending_tools():
    # 배포 시 README 도구 표에 반영할 신규 도구 이름은 변경 기록 조각에 명시한다.
    return {
        name
        for fragment in (ROOT / "changelog.d").glob("feat-*.md")
        for name in NEW_TOOL.findall(fragment.read_text(encoding="utf-8"))
    }


@pytest.mark.parametrize("fname", ["README.md", "README-EN.md"])
def test_readme_tool_groups_match_registered_tools(fname):
    txt = (ROOT / fname).read_text(encoding="utf-8")
    rows = []
    for m in GROUP.finditer(txt):
        got = ROW.findall(m.group(3))
        assert int(m.group(2)) == len(got), (m.group(1), m.group(2), len(got))
        rows += got
    assert len(rows) == len(set(rows)), "같은 도구가 두 묶음에"
    documented = set(rows) | release_pending_tools()
    assert documented == NAMES, (NAMES - documented, documented - NAMES)


@pytest.mark.parametrize("fname", ["README.md", "README-EN.md"])
def test_readme_details_render(fname):
    txt = (ROOT / fname).read_text(encoding="utf-8")
    assert txt.count("<details>") == txt.count("</details>")
    # 표·mermaid가 렌더링되려면 </summary> 다음 줄이 비어 있어야 함
    assert not re.search(r"</summary>\n(?!\n)", txt)


def test_pyproject_description_has_no_stale_count():
    txt = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    desc = re.search(r'^description = "(.*)"$', txt, re.M).group(1)
    for n in re.findall(r"(\d+) tools", desc):
        assert int(n) == len(NAMES)


def test_server_instructions_answer_in_user_language():
    ins = S.mcp.instructions
    assert "language the user asked" in ins and "질문한 언어로" in ins
