"""최저한세·농어촌특별세 2027 과세연도 — 2026 결과와 대조, 대조 기록, 2028 거부."""
import pytest

from tests._helpers import call

MIN = {"base_before_incentives": 30_000_000_000, "sme": False}
RST = {"items": [{"article": "제24조", "amount": 10_000_000}, {"article": "제7조", "amount": 5_000_000}, {"article": "제29조의8", "amount": 7_000_000}]}


@pytest.mark.parametrize("tool,args,mark", [("minimum_tax", MIN, "법률 제22152호"), ("rural_special_tax", RST, "법률 제22147호")])
def test_2027_equals_2026(tool, args, mark):
    old, new = call(tool, {**args, "year": 2026}), call(tool, {**args, "year": 2027})
    assert "대조" not in old and old["결과"] == new["결과"]
    text = " ".join(new["대조"])
    assert mark in text and "2026-12-24" in text
    with pytest.raises(Exception, match="2027"):
        call(tool, {**args, "year": 2028})


def test_hand_calculations_2027():
    # 일반 법인 300억: 100억 × 10% + 200억 × 12% = 34억
    assert call("minimum_tax", {**MIN, "year": 2027})["결과"]["최저한세"] == 3_400_000_000
    # 중소기업 7%, 졸업 뒤 4년차 9%
    assert call("minimum_tax", {"base_before_incentives": 1_000_000_000, "year": 2027})["결과"]["최저한세"] == 70_000_000
    assert call("minimum_tax", {"base_before_incentives": 1_000_000_000, "year": 2027, "sme": False, "grace_year": 4})["결과"]["최저한세"] == 90_000_000
    # 통합투자 1,000만 + 통합고용 700만 과세 × 20% = 340만, 중소기업 특별세액감면 500만 비과세
    r = call("rural_special_tax", {**RST, "year": 2027})["결과"]
    assert (r["농어촌특별세"], r["비과세_감면세액"]) == (3_400_000, 5_000_000)


def test_deleted_article_is_refused_in_2027_only():
    item = {"items": [{"article": "제20조", "amount": 1_000_000}]}
    assert call("rural_special_tax", {**item, "year": 2026})["결과"]["농어촌특별세"] == 0
    out = call("rural_special_tax", {**item, "year": 2027})
    assert "error" in out and "삭제" in out["문제"][0]


def test_minimum_tax_adjustment_refuses_2028():
    # 2027은 목록 개정(법률 제22152호 부칙 제34조)을 반영해 받음 — tests/test_newyear_2027_min_tax_adjustment.py
    with pytest.raises(Exception, match="2027"):
        call("minimum_tax_adjustment", {"year": 2028, "net_income": 1, "income_add": 0, "income_deduct": 0})
