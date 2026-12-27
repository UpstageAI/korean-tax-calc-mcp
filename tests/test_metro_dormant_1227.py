"""휴면법인 인수의 시행본, 인수일 사실과 5년 경계를 실제 도구 호출로 확인한다."""
import pytest

from scripts.generate_tool_contract import call


PURCHASE = {"cause": "매매·교환", "asset": "농지 외 부동산", "tax_base": 3_000_000_000, "acquired_on": "2025-06-02"}
METRO = {"event": "휴면법인 인수", "event_on": "2020-06-02", "property_in_metro": True, "exempt_industry_direct_use": False}
FACTS = {"dormant_basis": "무실적·임원교체", "shareholder_event": "최초 과점주주 성립"}


def assess(acquired_on=PURCHASE["acquired_on"], **facts):
    return call("acquisition_tax", {**PURCHASE, "acquired_on": acquired_on, "metro": {**METRO, **FACTS, **facts}})


def test_commercial_purchase_on_last_day_matches_establishment():
    result = assess()
    ordinary_event = call("acquisition_tax", {**PURCHASE, "metro": {**METRO, "event": "대도시 설립"}})
    amounts = ("취득세", "지방교육세", "농어촌특별세", "합계")
    assert [result["결과"][k] for k in amounts] == [240_000_000, 36_000_000, 6_000_000, 282_000_000]
    assert result["결과"]["세율"] == {"취득세": "8%", "표준세율": "4%"}
    assert result["계산"] == ordinary_event["계산"]
    j = result["결과"]["대도시 중과"]
    assert j["적용"] and not j["사후 추징"]
    assert j["5년 말일"] == "2025-06-02"
    assert j["호출자 확인값"] == {"휴면법인 유형": "무실적·임원교체", "과점주주 성립": "최초 과점주주 성립",
                             "대도시 소재": True, "제외 업종 직접 사용": False}
    assert j["대조 시행본"] == {"인수일 시행령 제27조제1항·제2항": "2020-01-01",
                          "취득일 지방세법 제13조제2항": "2023-03-14", "취득일 시행령 제27조제3항": "2023-03-14"}


@pytest.mark.parametrize("acquired_on,applies", [("2025-06-01", True), ("2025-06-03", False)])
def test_either_side_of_last_day(acquired_on, applies):
    r = assess(acquired_on)["결과"]
    assert r["대도시 중과"]["적용"] is applies
    assert r["합계"] == (282_000_000 if applies else 138_000_000)


@pytest.mark.parametrize("basis", ["해산", "해산간주", "폐업", "계속등기", "재등록", "무실적·임원교체"])
def test_each_confirmed_dormant_category_on_takeover_day(basis):
    j = assess("2024-02-29", event_on="2024-02-29", dormant_basis=basis)["결과"]["대도시 중과"]
    assert j["적용"] and j["5년 말일"] == "2029-02-28"
    assert j["호출자 확인값"]["휴면법인 유형"] == basis


@pytest.mark.parametrize("facts", [
    {"dormant_basis": "해당 없음"}, {"shareholder_event": "해당 없음"},
    {"exempt_industry_direct_use": True}, {"property_in_metro": False},
])
def test_ordinary_rate_when_a_condition_fails(facts):
    r = assess(**facts)["결과"]
    assert not r["대도시 중과"]["적용"]
    assert r["합계"] == 138_000_000


@pytest.mark.parametrize("event_on,decree", [
    ("2014-01-01", "2014-01-01"), ("2014-11-18", "2014-01-01"),
    ("2014-11-19", "2014-11-19"), ("2014-12-31", "2014-11-19"),
    ("2015-01-01", "2014-11-19"), ("2016-12-31", "2014-11-19"),
    ("2017-01-01", "2017-01-01"), ("2017-07-25", "2017-01-01"),
    ("2017-07-26", "2017-07-26"), ("2017-12-28", "2017-07-26"),
    ("2017-12-29", "2017-07-26"), ("2017-12-31", "2017-07-26"),
])
def test_legacy_takeover_uses_share_rule_and_has_expired(event_on, decree):
    j = assess("2023-03-14", event_on=event_on, shareholder_event="다시 과점주주 성립")["결과"]["대도시 중과"]
    assert j["인수 기준"] == "과점주주가 된 때 과점주주가 인수한 주식등의 비율"
    assert j["대조 시행본"]["인수일 시행령 제27조제1항·제2항"] == decree
    assert not j["적용"] and j["결론"] == "인수 후 5년 경과"


@pytest.mark.parametrize("event_on,decree,defined", [
    ("2018-01-01", "2018-01-01", False), ("2019-11-11", "2018-01-01", False),
    ("2019-12-31", "2018-01-01", False), ("2020-01-01", "2020-01-01", False),
    ("2020-06-01", "2020-01-01", False), ("2020-08-01", "2020-01-01", False),
    ("2023-03-13", "2020-01-01", False), ("2023-03-14", "2023-03-14", True),
    ("2023-12-20", "2023-03-14", True), ("2023-12-21", "2023-03-14", True),
    ("2024-11-01", "2023-03-14", True), ("2026-12-27", "2023-03-14", True),
])
def test_first_shareholder_wording_at_takeover(event_on, decree, defined):
    j = assess("2026-12-27", event_on=event_on)["결과"]["대도시 중과"]
    rule = "최초로 그 법인의 과점주주가 된 때"
    assert j["인수 기준"] == (rule + "(지방세기본법 제46조제2호)" if defined else rule)
    assert j["대조 시행본"]["인수일 시행령 제27조제1항·제2항"] == decree
    assert "최초" in assess("2026-12-27", event_on=event_on, shareholder_event="다시 과점주주 성립")["error"]


def test_unverified_takeover_edition():
    event_on = "2013-12-31"
    error = assess(event_on=event_on)["error"]
    assert event_on in error and "원문 필요" in error


@pytest.mark.parametrize("acquired_on", ["2020-08-01", "2023-03-13", "2028-01-01"])
def test_unverified_property_acquisition_edition(acquired_on):
    error = assess(acquired_on)["error"]
    assert acquired_on in error and "원문 필요" in error


@pytest.mark.parametrize("acquired_on,act", [
    ("2023-03-14", "2023-03-14"), ("2023-07-09", "2023-03-14"), ("2023-07-10", "2023-03-14"),
    ("2025-12-31", "2023-03-14"), ("2026-01-01", "2026-01-01"), ("2026-06-30", "2026-01-01"),
    ("2026-07-01", "2026-07-01"), ("2026-12-28", "2026-07-01"), ("2027-12-31", "2026-07-01"),
])
def test_acquisition_date_selects_its_own_act_and_decree(acquired_on, act):
    j = assess(acquired_on, event_on="2023-03-13")["결과"]["대도시 중과"]
    assert j["적용"]
    assert j["대조 시행본"] == {"인수일 시행령 제27조제1항·제2항": "2020-01-01",
                          "취득일 지방세법 제13조제2항": act, "취득일 시행령 제27조제3항": "2023-03-14"}


@pytest.mark.parametrize("event_on,acquired_on,decree,last_day,applies", [
    ("2018-06-30", "2023-06-30", "2018-01-01", "2023-06-30", True),
    ("2018-06-30", "2023-07-01", "2018-01-01", "2023-06-30", False),
    ("2023-06-30", "2023-06-30", "2023-03-14", "2028-06-30", True),
    ("2027-12-31", "2027-12-31", "2023-03-14", "2032-12-31", True),
])
def test_takeover_in_continuous_edition(event_on, acquired_on, decree, last_day, applies):
    result = assess(acquired_on, event_on=event_on)["결과"]
    j = result["대도시 중과"]
    assert j["대조 시행본"]["인수일 시행령 제27조제1항·제2항"] == decree
    assert j["5년 말일"] == last_day and j["적용"] is applies
    assert result["합계"] == (282_000_000 if applies else 138_000_000)


@pytest.mark.parametrize("facts", [
    {"event_on": None}, {"direct_office_use": False}, {"within_recapture_period": True},
    {"event_on": "2025-06-03"}, {"event": "대도시 설립"},
])
def test_dates_and_facts_belong_to_the_selected_event(facts):
    assert "error" in assess(**facts)


@pytest.mark.parametrize("field", FACTS)
def test_missing_confirmation_does_not_mean_false(field):
    facts = {k: v for k, v in FACTS.items() if k != field}
    error = call("acquisition_tax", {**PURCHASE, "metro": {**METRO, **facts}})["error"]
    assert field in error and "호출자 확인값" in error


def test_omitting_new_inputs_preserves_standard_purchase_and_establishment():
    ordinary = call("acquisition_tax", PURCHASE)["결과"]
    assert "대도시 중과" not in ordinary and ordinary["합계"] == 138_000_000
    r = call("acquisition_tax", {**PURCHASE, "metro": {**METRO, "event": "대도시 설립"}})["결과"]
    assert r["합계"] == 282_000_000
    assert r["대도시 중과"]["원문 기준일"] == "2024-11-01"
    assert "호출자 확인값" not in r["대도시 중과"]
