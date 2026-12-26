import json
from pathlib import Path

import pytest


DATA = Path(__file__).parent / "data"
SCREEN_SAMPLE = json.loads((DATA / "tool_contract_calls.json").read_text(encoding="utf-8"))["tp_comparable_screen"]
SCREENS = {
    "independence_pct": 25, "size_min": 5_000_000, "size_max": 1_000_000_000,
    "rnd_max": 0.03, "adv_max": 0.05, "wc_band": 0.15, "segment_min": 0.75,
    "outlier_k": 1.5, "sample_min": 8, "spread_ratio": 2, "op_tolerance": 0.005,
    "loss_years": 2, "related_max": 0.25, "related_purchase_max": 0.25, "related_total_max": 0.25,
}


@pytest.fixture
def screen_args(monkeypatch):
    monkeypatch.setenv("KTCM_WORK_DIR", str(DATA.resolve()))
    return {k: v for k, v in SCREEN_SAMPLE.items() if k != "_파일"}


@pytest.mark.parametrize("field", SCREENS)
@pytest.mark.parametrize("flag", [True, False])
def test_screen_rejects_boolean_threshold(call, screen_args, field, flag):
    result = call("tp_comparable_screen", {**screen_args, "screens": {**SCREENS, field: flag}})
    assert result["error"] == "입력 확인 필요 — 계산하지 않음"
    issue, = result["문제"]
    assert issue.startswith(f"screens.{field}={flag!r} — ")
    assert "결과" not in result


def test_numeric_screen_thresholds_keep_selection(call, screen_args):
    result = call("tp_comparable_screen", {**screen_args, "screens": SCREENS})
    assert result["결과"]["세_칸"] == {"확인됨": 0, "미확인": 16, "제외": 4}


@pytest.mark.parametrize("group,field,values,expected", [
    ("secured_debt", "채권최고액", {"채권최고액": 800, "채무액": 900}, 800),
    ("secured_debt", "채무액", {"채무액": 700}, 700),
    ("secured_debt", "임대보증금", {"임대보증금": 600}, 600),
    ("secured_debt", "전세금", {"전세금": 500}, 500),
    ("lease", "연간임대료", {"연간임대료": 120}, 1000),
    ("lease", "월임대료", {"월임대료": 15}, 1500),
    ("lease", "임대보증금", {"월임대료": 0, "임대보증금": 400}, 400),
    ("market_values", "가액", {"가액": 300, "대상": "해당재산", "종류": "매매", "날짜": "2025-11-20"}, 300),
])
def test_property_valuation_requires_numeric_amount(call, group, field, values, expected):
    args = {"kind": "증여", "valuation_date": "2025-11-20", "supplementary_value": 100}
    for value in (values[field], True, False):
        item = {**values, field: value}
        args[group] = [item] if group == "market_values" else item
        result = call("inheritance_gift_valuation", args)
        if isinstance(value, bool):
            assert result["error"] == "입력 확인 필요 — 계산하지 않음"
            issue, = result["문제"]
            assert issue.startswith(group) and "0 이상의 숫자가 아님" in issue
            assert "결과" not in result
        else:
            assert result["결과"]["평가액"] == expected
