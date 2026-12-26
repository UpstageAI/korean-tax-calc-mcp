"""도구 입력·출력 칸 고정 — 칸 이름·형·고를 수 있는 값·기본값, 표본 호출의 결과 키가 바뀌면 깨진다. Claude 작성(2026-12-26).
일부러 바꾼 것이면 `uv run --with pytest python -m scripts.generate_tool_contract`로 tests/data/tool_contract.json을 다시 만들고 CHANGELOG에 적는다
(칸을 빼거나 이름·형을 바꾸면 부르는 쪽이 깨진다 — 1.0 뒤에는 major 판).
출력 표본은 '오늘'을 2026-12-26으로 고정해 부른다. 숫자 범위·글자 꼴은 고정하지 않는다(범위를 좁히는 변경은 잡지 못함)."""
import json
from pathlib import Path

import pytest

from korean_tax_calc_mcp import server
from scripts.generate_tool_contract import CALLS, CONTRACT, _usable, input_shape

_C = json.loads(Path(CONTRACT).read_text(encoding="utf-8"))
_CALLS = json.loads(Path(CALLS).read_text(encoding="utf-8"))
_TOOLS = {t.name: t for t in server.mcp._tool_manager.list_tools()}
_HOW = "일부러 바꿨으면 uv run --with pytest python -m scripts.generate_tool_contract 후 CHANGELOG에"


def test_same_tool_set():
    assert sorted(_TOOLS) == sorted(_C), f"도구가 늘거나 줄었음 — {_HOW}"


@pytest.mark.parametrize("name", sorted(_C))
def test_input_fields_fixed(name):
    assert input_shape(_TOOLS[name]) == _C[name]["입력"], f"{name} 입력 칸이 바뀜 — {_HOW}"


@pytest.mark.parametrize("name", sorted(k for k, v in _C.items() if v["출력"] is not None))
def test_output_fields_fixed(name):
    assert _usable(name, _CALLS[name]) == _C[name]["출력"], f"{name} 출력 키가 바뀜(또는 표본 호출이 실패) — {_HOW}"


@pytest.mark.parametrize("name", ["daily_worker_withholding", "withholding_tax"])
def test_output_keys_do_not_follow_real_calendar(name, monkeypatch):
    """실제 날짜가 2027년이 되어도 고정 '오늘'로 불러 같은 키 — year를 비운 표본이 해 바뀜에 저절로 깨지지 않게."""
    from datetime import datetime
    from korean_tax_calc_mcp import kst
    monkeypatch.setattr(kst, "now", lambda: datetime(2027, 3, 2, 12, 0, tzinfo=kst.KST))
    assert _usable(name, _CALLS[name]) == _C[name]["출력"]


def test_every_tool_has_output_sample():
    """1.0 약속은 출력 칸까지 — 새 도구도 표본 호출을 tests/data/tool_contract_calls.json에 넣어야 함(외부 응답은 tests/contract_mocks.py)."""
    missing = sorted(k for k, v in _C.items() if v["출력"] is None)
    assert not missing, f"출력 표본 없는 도구: {missing}"


def test_sample_calls_leave_no_secret_or_workdir_env():
    """표본 호출이 외부 키·작업 폴더 환경을 바꾼 채 두지 않음."""
    import os
    before = {k: os.environ.get(k) for k in ("KTCM_WORK_DIR", "KR_COMPARABLES_CACHE_DIR", "UPSTAGE_API_KEY", "DART_API_KEY")}
    _usable("ksic_lookup", _CALLS["ksic_lookup"])
    _usable("kr_comparable_candidates", _CALLS["kr_comparable_candidates"])
    assert before == {k: os.environ.get(k) for k in before}
