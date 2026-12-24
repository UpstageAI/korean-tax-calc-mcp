"""2027년 양도분 주식 대주주 판정·양도소득세 — 2027.1.1. 시행본(법률 제22151호, 2026.12.22. 공포) 대조.

세율(제104조①11호·12호)·주식등 기본공제(제103조①2호)·예정신고(제105조)·대주주 요건(시행령 제157조·제167조의8)이 그대로다.
제94조①3호 후단(자기주식등 취득으로 인한 양도)·가목2) 단서는 바뀌었고, 결과의 대조에 적는다.
"""
import json

import pytest

from korean_tax_calc_mcp.engine import calc_stock
from tests._helpers import call

M = 1_000_000


def swap(args, day):
    return {**args, "transfer_date": day}


MAJOR_CASES = [
    {"market": "코스피", "own_ratio": 0.012, "own_mcap": 3_000 * M},
    {"market": "코스피", "own_ratio": 0.005, "own_mcap": 5_000 * M},
    {"market": "코스닥", "own_ratio": 0.019, "own_mcap": 4_999 * M},
    {"market": "비상장", "own_ratio": 0.04, "own_mcap": 500 * M},
    {"market": "비상장", "own_ratio": 0.01, "own_mcap": 3_000 * M, "venture": True},
    {"market": "코스피", "own_ratio": 0.006, "own_mcap": 2_000 * M, "related_ratio": 0.006, "related_mcap": 2_000 * M, "is_max_group": True},
    {"market": "코스피", "own_ratio": 0.5, "own_mcap": 90_000 * M, "is_corporation": True},
]


@pytest.mark.parametrize("args", MAJOR_CASES)
def test_major_shareholder_2027_same_as_2026(args):
    r27 = call("stock_major_shareholder", swap(args, "2027-06-30"))
    r26 = call("stock_major_shareholder", swap(args, "2026-06-30"))
    assert r27["결과"] == r26["결과"]
    t = json.dumps(r27["대조"], ensure_ascii=False)
    assert "제157조" in t and "2026-12-24" in t and "대조" not in r26


TAX_CASES = [
    {"market": "코스피", "major_shareholder": True, "sme": False, "gain": 500 * M, "acquisition_date": "2024-01-10"},
    {"market": "코스피", "major_shareholder": True, "sme": False, "gain": 100 * M, "acquisition_date": "2026-09-01"},
    {"market": "비상장", "major_shareholder": False, "sme": True, "transfer_price": 80 * M, "acquisition_price": 30 * M, "expenses": 1 * M},
    {"market": "비상장", "major_shareholder": False, "sme": False, "gain": 50 * M},
    {"market": "국외", "sme": False, "gain": 30 * M},
    {"market": "코스닥", "major_shareholder": False, "sme": True, "otc_trade": True, "gain": 20 * M},
]


@pytest.mark.parametrize("args", TAX_CASES)
def test_stock_tax_2027_same_as_2026(args):
    r27 = call("stock_capital_gains_tax", swap(args, "2027-03-15"))
    args26 = dict(args)
    if "acquisition_date" in args26:   # 보유기간이 같게 취득일도 한 해 당김
        args26["acquisition_date"] = str(int(args26["acquisition_date"][:4]) - 1) + args26["acquisition_date"][4:]
    r26 = call("stock_capital_gains_tax", swap(args26, "2026-03-15"))
    for k in ("과세대상", "양도차익", "기본공제", "과세표준", "적용세율", "산출세액", "지방소득세"):
        assert r27["결과"][k] == r26["결과"][k]
    assert r27["결과"]["예정신고기한"] == (None if args["market"] == "국외" else "2027-08-31")
    t = json.dumps(r27["대조"], ensure_ascii=False)
    assert "법률 제22151호" in t and "제94조제1항제3호" in t and "의제배당" in t and "대조" not in r26


def test_stock_tax_2027_under_one_year_rate():
    # 대주주·비중소·1년 미만 보유(2026-09-01 취득 → 2027-03-15 양도): 30% — (1억 − 250만) × 30% = 2,925만
    r = call("stock_capital_gains_tax", swap(TAX_CASES[1], "2027-03-15"))["결과"]
    assert r["산출세액"] == 29_250_000 and "30%" in r["적용세율"]


def test_stock_tax_2027_hand_value():
    # 대주주·비중소·1년 이상 보유, 양도차익 5억: 과세표준 4억9,750만 → 3억×20% + 1억9,750만×25% = 6,000만 + 4,937.5만 = 1억937.5만
    r = call("stock_capital_gains_tax", {"transfer_date": "2027-12-31", **TAX_CASES[0]})["결과"]
    assert r["과세표준"] == 497_500_000 and r["산출세액"] == 109_375_000 and r["예정신고기한"] == "2028-02-29"


def test_2028_blocked_and_2026_periods_untouched():
    for tool, args in (("stock_major_shareholder", MAJOR_CASES[0]), ("stock_capital_gains_tax", TAX_CASES[0])):
        r = call(tool, swap(args, "2028-01-01"))
        assert "error" in r and "2016~2027" in json.dumps(r, ensure_ascii=False)
    R = calc_stock._rules()
    for k in ("대주주 요건", "세율", "예정신고", "중소기업 판정"):
        assert R[k][-1]["from"] == "2027-01-01" and R[k][-1]["to"] == "2027-12-31" and "대조" in R[k][-1]
        assert R[k][-2]["to"] == "2026-12-31" and "대조" not in R[k][-2]
        assert {a: b for a, b in R[k][-1].items() if a not in ("from", "to", "대조")} == {a: b for a, b in R[k][-2].items() if a not in ("from", "to")}
