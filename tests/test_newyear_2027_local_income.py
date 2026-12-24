"""개인지방소득세 종합소득분 2027 귀속 — 지방세법 제92조 표준세율 등은 2027.1.1. 시행본(법률 제21308호)에서 그대로.
제93조제18항(가상자산소득 결정세액)은 2027.1.1. 시행이지만 소득세법 가상자산소득 과세가 2029.1.1. 이후 양도·대여분부터로 미뤄져
(법률 제22151호 — 법률 제17757호 부칙 제5조 개정) 2027 귀속에는 생기지 않는다 — 계산하지 않고 대조 기록에 알림."""
from tests._helpers import call

ARGS = {"tax_base": 60_000_000, "local_credit": 15_000, "local_reduction": 5_000}


def test_2027_equals_2026():
    old = call("local_comprehensive_income_tax", {**ARGS, "year": 2026, "prepayments": [{"year": 2026, "kind": "특별징수", "amount": 40_000}]})
    new = call("local_comprehensive_income_tax", {**ARGS, "year": 2027, "prepayments": [{"year": 2027, "kind": "특별징수", "amount": 40_000}]})
    a, b = dict(old["결과"]), dict(new["결과"])
    assert a.pop("귀속연도") == 2026 and b.pop("귀속연도") == 2027 and a == b
    # 6,000만: 624,000 + (6,000만 − 5,000만) × 24/1000 = 864,000
    assert new["결과"]["산출세액"] == 864_000 and new["결과"]["결정세액"] == 844_000
    text = " ".join(new["대조"])
    assert "대조" not in old and "제21308호" in text and "제93조제18항" in text and "2029.1.1." in text and "2026-12-24" in text


def test_linked_income_tax_record_2027():
    nat = call("income_tax", {"year": 2027, "base": 60_000_000})
    r = call("local_comprehensive_income_tax", {"year": 2027, "national_call": {"tool": "income_tax", "args": {"year": 2027, "base": 60_000_000}, "data": nat}})
    assert r["결과"]["산출세액"] == 864_000


def test_installments_2027_and_2028_rejected():
    r = call("local_comprehensive_income_tax", {"year": 2027, "tax_base": 300_000_000, "request": "분납"})
    assert r["결과"]["분납"]["as_of"] == "2028-05-01" and "대조" in r
    assert "error" in call("local_comprehensive_income_tax", {"year": 2028, "tax_base": 60_000_000})
