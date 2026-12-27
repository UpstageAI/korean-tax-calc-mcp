"""대도시 법인 취득, 가업상속공제 최초 추징, 가지급금 익금산입의 귀속."""
import pytest

from scripts.generate_tool_contract import call


PURCHASE = {"cause": "매매·교환", "asset": "농지 외 부동산", "acquired_on": "2024-11-11", "tax_base": 3_000_000_000}
METRO = {"event": "대도시 설립", "event_on": "2019-11-11", "property_in_metro": True, "exempt_industry_direct_use": False}
ESTATE = {"year": 2023, "death_date": "2023-03-02", "estate_value": 30_000_000_000, "business_farm_deduction": 25_000_000_000}
DISPOSAL = {"reason": "자산 처분", "event_on": "2025-03-20", "assessed_on": "2025-03-21", "justified": False, "disposal_ratio": 0.45}
LOAN = {"year_end": "2025-12-31", "movements": [{"date": "2025-01-01", "amount": 100_000_000}]}


def recapture(facts=None, **estate):
    return call("inheritance_tax", {**ESTATE, **estate, "recapture": {**DISPOSAL, **(facts or {})}})["결과"]["가업상속 사후관리 추징"]


def test_metropolitan_commercial_purchase():
    r = call("acquisition_tax", {**PURCHASE, "metro": METRO})["결과"]
    assert r["세율"] == {"취득세": "8%", "표준세율": "4%"}
    assert [r[k] for k in ("취득세", "지방교육세", "농어촌특별세", "합계")] == [240_000_000, 36_000_000, 6_000_000, 282_000_000]
    assert r["대도시 중과"]["적용"] and "제27조제3항" in r["대도시 중과"]["근거"]


@pytest.mark.parametrize(("facts", "applies"), [
    ({"event_on": "2019-11-12"}, True), ({"event_on": "2019-11-10"}, False),
    ({"property_in_metro": False}, False), ({"event": "해당 없음", "event_on": None}, False),
    ({"exempt_industry_direct_use": True}, False),
])
def test_metropolitan_facts(facts, applies):
    r = call("acquisition_tax", {**PURCHASE, "metro": {**METRO, **facts}})["결과"]
    assert r["대도시 중과"]["적용"] is applies
    assert r["합계"] == (282_000_000 if applies else 138_000_000)


@pytest.mark.parametrize("in_period", [True, False])
def test_acquired_before_establishment(in_period):
    facts = {**METRO, "event_on": "2025-01-01", "direct_office_use": True, "within_recapture_period": in_period}
    r = call("acquisition_tax", {**PURCHASE, "metro": facts})["결과"]["대도시 중과"]
    assert r["사후 추징"] is in_period
    if in_period:
        assert r["표준세율 납부 시 추가세액"] == 144_000_000


def test_missing_recapture_period():
    assert "error" in call("acquisition_tax", {**PURCHASE, "metro": {**METRO, "event_on": "2025-01-01", "direct_office_use": True}})


@pytest.mark.parametrize(("base", "education"), [(500_000, 0), (500_900, 6_010)])
def test_metro_exemption_and_final_rounding(base, education):
    r = call("acquisition_tax", {**PURCHASE, "tax_base": base, "metro": METRO})["결과"]
    assert r["지방교육세"] == education


def test_inclusion_and_single_assessment_date_rate():
    r = recapture()
    assert r["과세가액 산입액"] == r["산입 후 과세가액"] - r["산입 전 과세가액"] == 11_250_000_000
    assert r["추가 산출세액"] == 5_625_000_000
    assert (r["신고기한"], r["이자 기산일"], r["이자 일수"]) == ("2023-10-04", "2023-10-05", 533)
    assert (r["부과일 연이율"], r["이자상당액"], r["추징 합계"]) == (0.031, 254_635_273, 5_879_635_273)
    assert recapture({"assessed_on": "2025-03-20"})["부과일 연이율"] == 0.035


@pytest.mark.parametrize(("event", "ratio", "inclusion"), [
    ("2028-03-01", 0.399999, 0), ("2028-03-02", 0.4, 10_000_000_000), ("2028-03-03", 1.0, 0),
])
def test_inheritance_last_day_and_minimum_disposal(event, ratio, inclusion):
    assert recapture({"event_on": event, "assessed_on": event, "disposal_ratio": ratio})["과세가액 산입액"] == inclusion


@pytest.mark.parametrize(("event", "days"), [("2023-10-03", 0), ("2023-10-04", 0), ("2023-10-05", 1), ("2023-10-06", 2)])
def test_interest_days(event, days):
    r = recapture({"event_on": event, "determined_tax": 365_000_000})
    assert (r["이자 일수"], r["이자상당액"]) == (days, days * 31_000)


def test_tax_recomputed_across_brackets():
    r = recapture(estate_value=25_600_000_000)
    assert r["산입 전 산출세액"] == 9_500_000
    assert r["산입 후 산출세액"] == 5_212_500_000  # 113억 4,500만원 × 50% − 누진공제 4억 6,000만원
    assert r["추가 산출세액"] == 5_212_500_000 - 9_500_000


def test_no_recapture_with_reasonable_cause():
    r = recapture({"justified": True})
    assert r["과세가액 산입액"] == r["추징 합계"] == 0


def test_non_disposal_uses_entire_deduction():
    r = recapture({"reason": "가업 미종사", "disposal_ratio": None})
    assert r["과세가액 산입액"] == ESTATE["business_farm_deduction"]


@pytest.mark.parametrize(("year", "event", "expected_rate"), [
    (2019, "2026-03-02", 0.9), (2019, "2027-03-02", 0.8), (2019, "2028-03-02", 0.7),
    (2020, "2025-03-01", 1.0), (2020, "2025-03-02", 0.8),
])
def test_confirmed_historical_schedules(year, event, expected_rate):
    r = recapture({"event_on": event, "assessed_on": None, "confirmed_rules": year}, year=year, death_date=f"{year}-03-02")
    assert r["기간별 추징률"] == expected_rate
    assert r["과세가액 산입액"] == 11_250_000_000 * round(expected_rate * 100) // 100
    assert r["이자상당액"] is None


def test_transition_requires_applicable_provision():
    r = call("inheritance_tax", {**ESTATE, "year": 2019, "death_date": "2019-03-02", "recapture": DISPOSAL})
    assert "부칙" in r["error"]


def test_missing_interest_rate_keeps_principal():
    r = recapture({"assessed_on": "2028-04-01"})
    assert r["추가 산출세액"] == 5_625_000_000
    assert r["이자상당액"] is None and r["추징 합계"] is None


@pytest.mark.parametrize(("recipient", "disposition"), [
    ("대표자", "상여"), ("임원", "상여"), ("직원", "상여"), ("주주", "배당"), ("법인", "기타사외유출"),
    ("개인사업자", "기타사외유출"), ("기타", "기타소득"), ("귀속 불분명", "상여"),
])
def test_disposition_of_actual_adjustment(recipient, disposition):
    r = call("deemed_interest", {**LOAN, "recipient": recipient})["결과"]
    assert r["소득처분"]["처분"] == disposition
    assert r["소득처분"]["금액"] == r["익금산입"] == 4_600_000


def test_no_income_inclusion_and_foreign_loan():
    r = call("deemed_interest", {**LOAN, "charged_rate": 0.045, "recipient": "대표자"})["결과"]
    assert r["차액"] > 0 and r["소득처분"]["금액"] == 0 and r["소득처분"]["처분"] == "해당 없음"
    assert "error" in call("deemed_interest", {**LOAN, "foreign_related": True, "recipient": "주주"})


@pytest.mark.parametrize(("tool", "args", "option", "key"), [
    ("acquisition_tax", PURCHASE, "metro", "대도시 중과"), ("inheritance_tax", ESTATE, "recapture", "가업상속 사후관리 추징"),
    ("deemed_interest", LOAN, "recipient", "소득처분"),
])
def test_omitted_and_null_keep_original_output(tool, args, option, key):
    results = [call(tool, inputs) for inputs in (args, {**args, option: None})]
    for r in results:
        r.pop("호출_id", None)
        r.pop("엑셀", None)
        assert key not in r["결과"]
    assert results[0] == results[1]


@pytest.mark.parametrize(("ratio", "event", "expected"), [
    (0.09999, "2025-03-02", 0), (0.1, "2025-03-02", 2_000_000_000),
    (0.19999, "2025-03-03", 0), (0.2, "2025-03-03", 4_000_000_000),
])
def test_historical_disposal_thresholds(ratio, event, expected):
    r = recapture({"disposal_ratio": ratio, "event_on": event, "confirmed_rules": 2020},
                  year=2020, death_date="2020-03-02")
    assert r["과세가액 산입액"] == expected


def test_historical_employment_year_end_and_longest_compliance():
    facts = {"reason": "고용 요건 위반", "event_on": "2025-03-31", "assessed_on": None, "disposal_ratio": None,
             "confirmed_rules": 2020, "employment_year_end": "2020-12-31"}
    r = recapture(facts, year=2020, death_date="2020-03-02")
    assert r["사후관리 말일"] == "2027-12-31" and r["기간별 추징률"] == 1.0
    r = recapture({**facts, "event_on": "2027-12-31", "longest_compliance_end": "2025-12-31"},
                  year=2020, death_date="2020-03-02")
    assert r["기간별 추징률"] == 0.8 and r["과세가액 산입액"] == 20_000_000_000


def test_modern_employment_full_five_years():
    r = recapture({"reason": "고용 요건 위반", "event_on": "2028-03-02", "disposal_ratio": None, "assessed_on": None})
    assert r["추가 산출세액"] == 12_500_000_000


def test_death_in_leap_year():
    r = recapture({"event_on": "2029-02-28", "assessed_on": None}, year=2024, death_date="2024-02-29")
    assert r["사후관리 말일"] == "2029-02-28" and r["과세가액 산입액"] == 11_250_000_000


def test_historical_unknown_interest_never_uses_modern_rate():
    r = recapture({"event_on": "2019-12-01", "assessed_on": "2019-12-10"}, year=2019, death_date="2019-03-02")
    assert r["과세가액 산입액"] == 11_250_000_000
    assert r["이자상당액"] is None and "원문 필요" in r["확인 필요"][0]


@pytest.mark.parametrize(("query", "tool"), [
    ("가업상속 사후관리", "inheritance_tax"), ("대도시 법인 중과 취득세", "acquisition_tax"),
    ("가지급금 인정이자 소득처분", "deemed_interest"),
])
def test_discovery_for_optional_calculations(query, tool):
    assert call("find_tool", {"query": query})["결과"]["후보"][0]["도구"] == tool


@pytest.mark.parametrize(("facts", "expected"), [
    ({"event_on": None}, True),
    ({"event_on": None, "property_in_metro": False}, False),
    ({"event_on": "2025-04-03", "within_recapture_period": True}, True),
])
def test_metropolitan_factory_single_surcharge(facts, expected):
    metro = {**METRO, "event": "대도시 공장 신설·증설", **facts}
    r = call("acquisition_tax", {**PURCHASE, "metro": metro})["결과"]
    assert r["대도시 중과"]["적용"] is expected
    assert r["합계"] == (282_000_000 if expected else 138_000_000)
    assert "제13조제2항제2호" in r["대도시 중과"]["근거"]


def test_optional_recapture_date_preserves_original_estate_fields():
    args = {k: v for k, v in ESTATE.items() if k != "death_date"}
    before = call("inheritance_tax", args)
    after = call("inheritance_tax", {**args, "recapture": {**DISPOSAL, "death_date": ESTATE["death_date"]}})
    assert set(before) == set(after) and "기준일" not in after
    assert after["결과"].pop("가업상속 사후관리 추징")["추가 산출세액"] == 5_625_000_000
    assert after["결과"] == before["결과"]
    assert "error" in call("inheritance_tax", {**ESTATE, "recapture": {**DISPOSAL, "death_date": "2023-04-01"}})


def test_interest_start_notes_holiday_rollover():
    # 2023-03-02 개시: 신고기한 2023-09-30(토) → 국세기본법 제5조 이월 2023-10-04, 이자는 다음 날부터
    r = recapture()
    assert r["신고기한"] == "2023-10-04" and r["이자 기산일"] == "2023-10-05"
    assert any("2023-09-30에서 2023-10-04로 이월" in n for n in r["확인 필요"])
    plain = recapture(death_date="2023-04-03")   # 신고기한 2023-10-31(화) — 이월 없음
    assert not any("이월" in n for n in plain["확인 필요"])
