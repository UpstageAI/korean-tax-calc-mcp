"""비거주자 원천징수 2027 지급분과 지급 행 묶음 도구 — 손계산과 2026 결과 대조."""
import copy

import pytest

from tests._helpers import call, call_raw

NR = {"income_kind": "인적용역", "amount": 1_000_000, "recipient_type": "개인", "residence_country": "US", "service_location": "국내"}
CASES = [
    ("nonresident_withholding", NR),
    ("nonresident_withholding", {"income_kind": "사용료", "amount": 55_000_000, "recipient_type": "법인", "residence_country": "일본", "treaty_rate": 0.1}),
    ("nonresident_withholding", {"income_kind": "이자", "amount": 12_345_678, "recipient_type": "법인", "residence_country": "US"}),
    ("nonresident_withholding", {"income_kind": "배당", "amount": 9_999_999, "recipient_type": "개인", "residence_country": "US", "net_of_tax": True}),
    ("nonresident_capital_gains_withholding", {"seller_type": "개인", "asset_kind": "부동산등", "gross_price": 1_000_000_000, "acquisition_cost": 700_000_000, "transfer_expenses": 10_000_000}),
    ("nonresident_capital_gains_withholding", {"seller_type": "법인", "asset_kind": "주식", "gross_price": 100_000_000}),
]


@pytest.mark.parametrize("tool,args", CASES)
def test_2027_amounts_equal_2026(tool, args):
    old, new = call(tool, {**args, "year": 2026}), call(tool, {**args, "year": 2027})
    assert "error" not in old and "error" not in new
    assert "대조" not in old
    for key in ("국내세율", "적용세율", "원천징수세액", "지방소득세", "합계", "수취인_송금액", "과세표준"):
        assert old["결과"].get(key) == new["결과"].get(key), key
    text = " ".join(new["대조"])
    assert "2026-12-24" in text and "법률 제22151호" in text and "법률 제22148호" in text and "가상자산소득은 계산하지 않음" in text


@pytest.mark.parametrize("tool,args", CASES)
def test_2028_is_refused(tool, args):
    try:
        out = call(tool, {**args, "year": 2028})
    except Exception as exc:          # 입력 범위(le=2027)에서 막히는 도구
        assert "2027" in str(exc)
    else:
        assert "error" in out


def test_hand_calculation_2027():
    r = call("nonresident_withholding", {**NR, "year": 2027})["결과"]
    # 1,000,000 × 20% = 200,000, 지방소득세 10% = 20,000
    assert (r["원천징수세액"], r["지방소득세"], r["합계"], r["수취인_송금액"]) == (200_000, 20_000, 220_000, 780_000)
    # 주식 1억, 취득가액 8천만: min(1억 × 10% = 1,000만, 2천만 × 20% = 400만) = 400만
    g = call("nonresident_capital_gains_withholding", {"seller_type": "법인", "asset_kind": "주식", "year": 2027,
                                                        "gross_price": 100_000_000, "acquisition_cost": 80_000_000})
    assert g["결과"]["원천징수세액"] == 4_000_000 and g["결과"]["지방소득세"] == 400_000
    assert any("제1호가목" in x for x in g["한계"])


def test_foreign_corporation_other_income_basis_moves_in_2027():
    args = {"income_kind": "기타", "amount": 1_000_000, "recipient_type": "법인", "residence_country": "US"}
    old, new = call("nonresident_withholding", {**args, "year": 2026}), call("nonresident_withholding", {**args, "year": 2027})
    assert old["결과"]["원천징수세액"] == new["결과"]["원천징수세액"] == 200_000
    assert "8호다목" not in old["결과"]["근거"] and new["결과"]["근거"] == "법인세법 제98조①8호다목"
    assert any("부칙 제9조" in x and "가상자산소득은 계산하지 않음" in x for x in new["판단"])
    person = call("nonresident_withholding", {**args, "recipient_type": "개인", "year": 2027})
    assert "다목" not in person["결과"]["근거"]          # 소득세법 제156조제1항제8호는 그대로


ROWS = [
    {"label": "국내 개인(계속·반복)", "tool": "계산 MCP withholding_tax",
     "args": {"kind": "사업", "year": 2026, "paid_date": "2026-11-10", "continuous_personal_service": True, "amount": 500_000}},
    {"label": "국내 개인(일시)", "tool": "계산 MCP other_income_aggregate",
     "args": {"year": 2026, "items": [{"kind": "일시적인적용역", "amount": 500_000}]}},
    {"label": "해외 개인", "tool": "계산 MCP nonresident_withholding",
     "args": {"income_kind": "인적용역", "recipient_type": "개인", "residence_country": "US", "year": 2026, "amount": 1_000_000, "service_location": "국내"}},
]


def test_rows_sum_matches_each_tool():
    out = call_raw("payment_withholding_rows", {"rows": copy.deepcopy(ROWS)})
    rows = out["행"]
    # 500,000 × 3% = 15,000 / (500,000 − 60% 필요경비) × 20% = 40,000 / 1,000,000 × 20% = 200,000
    assert [r["원천징수세액"] for r in rows] == [15_000, 40_000, 200_000]
    assert [r["지방소득세"] for r in rows] == [1_500, 4_000, 20_000]
    assert out["결과"] == {"원천징수세액 합계": 255_000, "지방소득세 합계": 25_500, "합계": 280_500, "계산한 행": 3, "계산하지 않은 행": []}
    assert rows[0]["원천징수세액"] == call("withholding_tax", ROWS[0]["args"])["결과"]["원천징수세액"]
    assert rows[2]["도구 결과"]["합계"] == call("nonresident_withholding", ROWS[2]["args"])["결과"]["합계"]
    assert "제103조의13" in rows[0]["지방소득세 근거"] and "지방소득세 근거" not in rows[2]
    assert [r["이름"] for r in rows] == [r["label"] for r in ROWS]


def test_rows_2027_use_new_business_income_rate_and_carry_records():
    rows = copy.deepcopy(ROWS)
    rows[0]["args"].update(year=2027, paid_date="2027-01-10")
    rows[2]["args"]["year"] = 2027
    out = call_raw("payment_withholding_rows", {"rows": [rows[0], rows[2]]})
    assert [r["원천징수세액"] for r in out["행"]] == [10_000, 200_000]      # 2027.1.1. 이후 지급 사업소득 2%
    assert all("대조" in r for r in out["행"])
    assert out["결과"]["합계"] == 11_000 + 220_000


def test_bad_rows_are_reported_and_left_out_of_totals():
    rows = copy.deepcopy(ROWS[:1]) + [
        {"label": "금액 형식 오류", "tool": "withholding_tax", "args": {"kind": "사업", "amount": "abc", "year": 2026}},
        {"tool": "income_tax", "args": {"taxable_income": 1}},
        {"tool": "nonresident_withholding", "args": {**NR, "year": 2028}},
    ]
    out = call_raw("payment_withholding_rows", {"rows": rows})
    assert out["결과"]["계산하지 않은 행"] == [2, 3, 4] and out["결과"]["계산한 행"] == 1
    assert out["결과"]["합계"] == 16_500
    assert [r["상태"] for r in out["행"]] == ["계산함", "계산하지 않음", "계산하지 않음", "계산하지 않음"]
    assert "withholding_tax·other_income_aggregate·nonresident_withholding만" in out["행"][2]["사유"]
    assert any("2028" in x for x in out["행"][3]["문제"])


def test_empty_rows_are_refused():
    with pytest.raises(Exception, match="at least 1 item"):
        call_raw("payment_withholding_rows", {"rows": []})
