"""2027 새해 경계 — 조세특례제한법(법률 제22152호, 2026.12.22. 공포·2027.1.1. 시행)으로 값이 바뀐 도구.

외국인근로자 단일세율: 2027 귀속 21%(부칙 제43조 — 시행 전 발생 근로소득은 19%), 최초 근로 시작 기한 2029.12.31.
외국인기술자 감면: 최초 근로 시작 기한 2029.12.31.(감면율·기간 그대로).
창업중소기업 감면: 2027.1.1. 이후 창업은 제6조 전부개정 — 권역을 정하는 대통령령이 없어 계산하지 않고 사유를 알림.
"""
import json

import pytest

from tests._helpers import call

VERIFIED = "2026-12-24"


def text(x):
    return json.dumps(x, ensure_ascii=False)


def _flat(year, first, pay=300_000_000, **kw):
    return call("foreign_worker_flat_tax", {"year": year, "first_work_date": first, "taxable_pay": pay, **kw})


def test_flat_rate_is_19_for_2026_and_21_for_2027():
    r26, r27 = _flat(2026, "2026-12-31"), _flat(2027, "2026-12-31")
    assert r26["결과"]["단일세율"]["세율"] == 19 and r26["결과"]["단일세율"]["소득세"] == 57_000_000
    assert r27["결과"]["단일세율"]["세율"] == 21 and r27["결과"]["단일세율"]["소득세"] == 63_000_000
    # 지방소득세 = 단일세율의 100분의 10(지방세특례제한법 제106조의2 — 2.1%)
    assert r27["결과"]["단일세율"]["지방소득세"] == 6_300_000
    assert "법률 제22152호" in r27["근거"] and "부칙 제43조" in r27["근거"]
    assert "법률 제22152호" not in r26["근거"]
    assert VERIFIED in text(r27["대조"]) and "법률 제22151호" in text(r27["대조"])
    assert VERIFIED not in text(r26.get("대조", []))


def test_flat_rate_progressive_side_is_same_in_2027():
    # 누진세율 비교에 쓰는 소득세법 조문(제47·55·59조, 본인공제, 표준세액공제)은 법률 제22151호가 바꾸지 않았다
    assert _flat(2027, "2026-12-31")["결과"]["누진세율"] == _flat(2026, "2026-12-31")["결과"]["누진세율"]


def test_flat_rate_start_deadline_moves_to_2029():
    # 2026 귀속 시행본의 시작 기한은 2026.12.31., 2027 귀속 시행본은 2029.12.31.
    assert _flat(2027, "2027-01-01")["결과"]["단일세율_적용가능"] is True
    assert _flat(2027, "2027-12-31")["결과"]["단일세율_적용가능"] is True
    assert _flat(2027, "2027-01-01", monthly_pay=10_000_000)["결과"]["월_원천징수_단일세율"] == 2_100_000


def test_flat_rate_2028_is_still_refused():
    with pytest.raises(Exception, match="2027"):
        call("foreign_worker_flat_tax", {"year": 2028, "first_work_date": "2027-01-01", "taxable_pay": 1})


def test_expert_window_deadline_boundary():
    from datetime import date

    from korean_tax_calc_mcp.engine import calc_foreign_worker as FW
    assert FW.expert_windows(date(2029, 12, 31), False)["구간"]
    with pytest.raises(ValueError, match="2029.12.31."):
        FW.expert_windows(date(2030, 1, 1), False)
    # 단일세율: 2027 시행본의 시작 기한 양쪽
    assert FW.flat_eligibility(2027, date(2027, 12, 31))["가능"] is True
    assert FW.FLAT_TEXT[2027]["start_deadline"] == date(2029, 12, 31) and FW.FLAT_TEXT[2026]["start_deadline"] == date(2026, 12, 31)


def _expert(year, first):
    return call("foreign_expert_income_reduction", {"year": year, "first_work_date": first, "gross_pay": 100_000_000,
                                                    "category": "연구원", "category_requirements_met": True})


def test_expert_reduction_start_deadline_2029():
    r = _expert(2027, "2027-01-01")
    assert r["결과"]["감면_적용가능"] is True and r["결과"]["감면세액"] == 7_170_000
    assert r["결과"]["감면구간"][0]["끝"] == "2036-12"
    assert "법률 제22152호(시작 기한 2029.12.31." in r["근거"] and VERIFIED in text(r["대조"])
    # 2026.12.31. 최초 근로는 종전 기한 안 — 2026 귀속 결과에는 2027 대조 문구가 없다
    r26 = _expert(2026, "2026-12-31")
    assert "법률 제22152호" not in r26["근거"] and VERIFIED not in text(r26["대조"])
    # 같은 총급여의 2027 산출세액은 2026과 같다(제47·55조 그대로)
    assert _expert(2027, "2026-01-01")["결과"]["산출세액"] == _expert(2026, "2026-01-01")["결과"]["산출세액"]


def _startup(founded, year, **kw):
    return call("startup_tax_reduction", {"founded_on": founded, "region": "수도권 밖", "year": year, "first_income_year": year,
                                          "tax": 10_000_000, "taxable_base": 100_000_000, **kw})


def test_startup_founded_2026_12_31_still_computes_for_2026():
    r = _startup("2026-12-31", 2026)
    assert "error" not in r and r["결과"]["감면세액"] == 3_000_000  # 50%이나 최저한세(7%) 700만원 때문에 300만원만


def test_startup_founded_in_2027_is_refused_with_reason():
    r = _startup("2027-01-01", 2027)
    t = text(r)
    assert "error" in r
    assert "법률 제22152호" in t and "지방우대권역" in t and "대통령령" in t
    # 12/26: '공포되지 않아'라는 단정 대신 시행령 2027.1.1. 시행본 전체를 훑은 결과를 적는다
    assert "시행령 2027.1.1. 시행본에서 찾지 못해 계산하지 않음" in t and "조문 450개(조 제목·본문)·별표 18개·부칙 284개" in t and "조회일 2026-12-26" in t and "공포되지 않아" not in t


def test_startup_venture_confirmed_in_2027_is_refused_with_reason():
    r = call("startup_tax_reduction", {"founded_on": "2025-06-01", "region": "수도권과밀억제권역", "year": 2026, "first_income_year": 2026,
                                       "tax": 10_000_000, "taxable_base": 100_000_000, "venture_confirmed_on": "2027-01-01"})
    assert "error" in r and "부칙 제40조제2항" in text(r)
    assert "시행령 2027.1.1. 시행본에서 찾지 못해 계산하지 않음" in text(r) and "공포되지 않아" not in text(r)
