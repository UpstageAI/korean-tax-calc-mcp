"""2027 지급분·귀속분 경계 — 소득세법(법률 제22151호, 2026.12.22. 공포·2027.1.1. 시행)으로 값이 바뀐 도구.

원천징수세율: 사업소득 3% → 2%(부칙 제16조 — 시행 이후 지급분), 의료보건·보험모집·방문판매·음료배달은 3%.
자녀세액공제: 제59조의2③ 출산·입양 공제 삭제(부칙 제21조 — 시행 전 출산·입양 신고분은 종전), 연령은 2026.4.21. 부칙 제2조②2호 10세.
"""
import json

import pytest

from korean_tax_calc_mcp.engine import calc_income as I
from tests._helpers import call

VERIFIED = "2026-12-24"


def text(x):
    return json.dumps(x, ensure_ascii=False)


def _wh(kind, year, amount=1_000_000, **kw):
    return call("withholding_tax", {"kind": kind, "amount": amount, "year": year, **kw})


def test_business_income_rate_is_3_until_2026_and_2_from_2027():
    r26, r27 = _wh("사업", 2026), _wh("사업", 2027)
    assert r26["결과"] == {"원천징수세액": 30_000, "세율": 0.03}
    assert r27["결과"] == {"원천징수세액": 20_000, "세율": 0.02}
    assert "법률 제22151호" in r27["근거"] and "부칙 제16조" in text(r27["판단"])
    assert VERIFIED in text(r27["대조"]) and "대조" not in r26
    # 지급일로 넣어도 같다(12/31과 1/1)
    assert _wh("사업", 2026, paid_date="2026-12-31")["결과"]["세율"] == 0.03
    assert _wh("사업", 2027, paid_date="2027-01-01")["결과"]["세율"] == 0.02


@pytest.mark.parametrize("kind", ["의료보건", "보험모집", "방문판매", "음료배달"])
def test_listed_business_kinds_stay_3_percent(kind):
    r27, r26 = _wh(kind, 2027), _wh(kind, 2026)
    assert r27["결과"] == {"원천징수세액": 30_000, "세율": 0.03}
    assert r26["결과"] == {"원천징수세액": 30_000, "세율": 0.03}
    assert "제129조①3호" in r27["근거"] and "법률 제22151호" in r27["근거"]
    assert "2027.1.1. 이후 지급분부터" in text(r26["판단"])


def test_medical_scope_is_flagged_as_decree_pending():
    assert "대통령령" in text(_wh("의료보건", 2027)["판단"])
    assert "대통령령으로 정함" not in text(_wh("보험모집", 2027)["판단"])


@pytest.mark.parametrize("kind", ["이자", "배당", "비영업대금", "기타", "봉사료", "일용", "비실명", "외국인직업운동가", "온투업이자"])
def test_other_kinds_same_in_2027(kind):
    assert _wh(kind, 2027)["결과"] == _wh(kind, 2026)["결과"]
    assert VERIFIED in text(_wh(kind, 2027)["대조"])


def test_small_amount_rule_treats_listed_kinds_as_business():
    # 2%: 40,000원 → 800원 < 1천원 → 징수하지 않음. 계속·반복 인적용역이면 징수(제86조제1호)
    assert _wh("사업", 2027, amount=40_000)["결과"]["원천징수세액"] == 0
    assert _wh("사업", 2027, amount=40_000, continuous_personal_service=True)["결과"]["원천징수세액"] == 800
    assert _wh("보험모집", 2027, amount=30_000, continuous_personal_service=True)["결과"]["원천징수세액"] == 900
    assert _wh("보험모집", 2027, amount=30_000)["결과"]["원천징수세액"] == 0


def test_withholding_2028_is_out_of_range():
    r = _wh("사업", 2028)
    assert "2028" in text(r) and "결과" not in r
    with pytest.raises(I.NoYearTable):
        I.withholding_rate("사업", 2028)
    with pytest.raises(I.NoYearTable):
        I.withholding_rate("이자", 2015)


def _child(year, children):
    return call("child_tax_credit", {"year": year, "children": children})


def test_birth_credit_gone_from_2027():
    born = [{"age": 0, "basic_deduction": True, "born_or_adopted_this_year": True, "order": 2}]
    r26, r27 = _child(2026, born), _child(2027, born)
    assert r26["결과"]["출산입양_③"] == 500_000
    assert r27["결과"]["출산입양_③"] == 0 and r27["결과"]["자녀세액공제"] == 0
    assert "제21조" in r27["근거"] and "법률 제22151호" in r27["근거"] and VERIFIED in r27["근거"]
    assert "법률 제22151호" not in r26["근거"]
    # 2027 귀속은 순서(order) 없이도 계산한다
    assert _child(2027, [{"age": 0, "basic_deduction": True, "born_or_adopted_this_year": True}])["결과"]["출산입양_③"] == 0


def test_child_age_rule_2027():
    # 부칙(2026.4.21.) 제2조②2호 10세 이상, ③ 2017년생은 본문 13세 → 2027 귀속 10세(2017년생)는 제외, 11세부터 포함
    kids = [{"age": a, "basic_deduction": True} for a in (9, 10, 11, 13)]
    r = _child(2027, kids)
    assert r["결과"]["①대상_인원"] == 2 and r["결과"]["기본분_①"] == 550_000
    assert "제2조③" in text(r["판단"]) and "10세 이상" in text(r["판단"])
    # 2026 귀속은 그대로: 9세 이상(2017년생 9세는 13세 기준으로 제외) → 10·11·13세 포함
    assert _child(2026, kids)["결과"]["①대상_인원"] == 3


def test_child_amounts_same_as_2026():
    kids = [{"age": 15, "basic_deduction": True}] * 3
    assert _child(2027, kids)["결과"]["기본분_①"] == _child(2026, kids)["결과"]["기본분_①"] == 950_000


def test_child_2028_is_out_of_range():
    with pytest.raises(Exception, match="2027|2028"):
        _child(2028, [{"age": 15, "basic_deduction": True}])


def test_income_tax_rate_table_2027_same_as_2026():
    for base in (14_000_000, 14_000_001, 88_000_000, 1_000_000_001):
        r27, r26 = call("income_tax", {"base": base, "year": 2027}), call("income_tax", {"base": base, "year": 2026})
        assert r27["결과"] == r26["결과"]
        assert "법률 제22151호" in text(r27["대조"]) and VERIFIED in text(r27["대조"]) and "대조" not in r26
    with pytest.raises(Exception):
        call("income_tax", {"base": 1, "year": 2028})


def test_no_empty_judgement_key_is_added():
    # 판단할 것이 없는 호출에는 빈 '판단' 칸을 만들지 않는다(2026년까지의 응답 모양 그대로)
    for kind, year in (("사업", 2026), ("이자", 2026), ("배당", 2020), ("이자", 2027)):
        assert "판단" not in _wh(kind, year)
