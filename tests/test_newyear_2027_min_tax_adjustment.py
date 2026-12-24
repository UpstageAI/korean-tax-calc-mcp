"""최저한세 조정 2027 — 조세특례제한법 제132조① 개정(법률 제22152호, 부칙 제34조: 2027.1.1. 이후 개시 과세연도부터).
세율(제132조① 각 호 외의 부분·법인세법 제55조)·시행령 제126조는 그대로라 목록이 바뀌지 않은 입력은 2026과 같은 결과.
제4호에 제63조의2·제104조의24 추가(100% 감면 연도 제외), 제3호에서 종전 제29조의2·제29조의3 삭제."""
import pytest

from tests._helpers import call

BASE = {"sme": False, "net_income": 3_000_000_000, "income_add": 200_000_000, "income_deduct": 100_000_000}


def _run(year, **kw):
    return call("minimum_tax_adjustment", {**BASE, "year": year, **kw})


@pytest.mark.parametrize("kw", [
    {},
    {"credits": [{"code": "13W", "current": 400_000_000}]},
    {"sme": True, "reductions": [{"code": "111", "amount": 150_000_000}], "credits": [{"code": "13W", "current": 100_000_000}]},
    {"credits": [{"code": "18S", "current": 300_000_000, "carryforward": [{"year": 2025, "amount": 50_000_000}]}], "months": 6},
    {"reductions": [{"code": "108", "amount": 500_000_000}]},
])
def test_2027_equals_2026_when_lists_untouched(kw):
    old, new = _run(2026, **kw), _run(2027, **kw)
    assert "error" not in old and "error" not in new
    a, b = dict(old["결과"]), dict(new["결과"])
    for r in (a, b):   # 이월 미공제의 발생연도만 사업연도를 따라감
        r["이월_미공제"] = [{k: v for k, v in x.items() if k != "발생연도"} for x in r.get("이월_미공제", [])]
    assert str(a).replace("2026", "Y") == str(b).replace("2027", "Y")
    text = " ".join(new["대조"])
    assert "대조" not in old and "제22152호" in text and "부칙 제34조" in text and "2026-12-24" in text


def test_hand_calculation_2027():
    # 과세표준 31억: 산출세액 = 2억×10% + 29억×20% = 6억, 최저한세(일반 100억 이하 10%) = 3.1억
    # 통합투자세액공제 4억 → 감면후 2억 < 3.1억 → 1.1억 배제·이월
    r = _run(2027, credits=[{"code": "13W", "current": 400_000_000}])["결과"]
    assert r["최저한세"] == 310_000_000 and r["감면후세액"] == 200_000_000 and r["최저한세_미달"] is True
    assert r["차감세액"] == 310_000_000
    assert sum(x["금액"] for x in r["이월_미공제"]) == 110_000_000


@pytest.mark.parametrize("code", ["109", "11F", "11H"])
def test_newly_subject_reductions(code):
    red = {"code": code, "amount": 500_000_000}
    old = _run(2026, reductions=[red])["결과"]                      # 2026까지: 적용제외 그대로
    assert old["최저한세_미달"] is False and old["최저한세_적용제외"]["감면세액"] == 500_000_000
    need = _run(2027, reductions=[red])                             # 2027: 100% 감면 연도인지 없으면 계산 안 함
    assert "error" in need and "full_exemption" in str(need) and "부칙 제34조" in str(need)
    full = _run(2027, reductions=[{**red, "full_exemption": True}])["결과"]
    assert {k: v for k, v in full.items() if k != "판단"} == {k: v for k, v in old.items() if k != "판단"}
    part = _run(2027, reductions=[{**red, "full_exemption": False}])
    r = part["결과"]
    # 산출 6억 − 감면 5억 = 1억 < 최저한세 3.1억 → 감면 2.1억 배제
    assert r["감면후세액"] == 100_000_000 and r["최저한세_미달"] is True and r["차감세액"] == 310_000_000
    assert r["최저한세_적용제외"]["감면세액"] == 0
    assert [(x["코드"], x["배제액"]) for x in r["배제_내역"]] == [(code, 210_000_000)]
    assert "대상감면" in str(part)


@pytest.mark.parametrize("code", ["14S", "14X", "18J"])
def test_old_29_2_29_3_carryforward_blocked_in_2027(code):
    cr = [{"code": code, "carryforward": [{"year": 2022, "amount": 30_000_000}]}]
    assert "error" not in _run(2026, credits=cr)
    r = _run(2027, credits=cr)
    assert "error" in r and "부칙 제34조" in str(r) and "제29조의2" in str(r)


def test_2028_rejected():
    with pytest.raises(Exception, match="2027"):
        _run(2028)
