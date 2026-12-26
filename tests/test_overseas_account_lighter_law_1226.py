"""해외금융계좌 수정신고 감경 — 2020.2.11. 개정 감경표(70·50·20·10 → 90·70·50·30)와 질서위반행위규제법 제3조제2항.
수정신고가 2020.2.11. 전이고 부과가 그 뒤(또는 부과일 미입력)면 종전표로 계산하고 개정표 금액을 '다른_경우_감경'에 함께 낸다."""
from _helpers import call as c

ARGS = {"month_end_totals_krw": [3_000_000_000] * 12}


def test_old_table_with_lighter_alternative():
    r = c("overseas_account_reporting", {**ARGS, "year": 2018, "corrected_on": "2019-10-01"})
    g = r["결과"]
    assert g["감경비율"] == 70 and g["다른_경우_감경"]["감경비율"] == 90
    assert g["다른_경우_감경"]["감경후_과태료"] == g["과태료"] * 10 // 100
    assert any("질서위반행위규제법 제3조제2항" in x for x in r["판단"])


def test_no_alternative_when_assessed_before_2020_2_11():
    r = c("overseas_account_reporting", {**ARGS, "year": 2018, "corrected_on": "2019-10-01", "assessed_on": "2020-01-15"})
    assert "다른_경우_감경" not in r["결과"] and r["결과"]["감경비율"] == 70


def test_no_alternative_for_new_table():
    r = c("overseas_account_reporting", {**ARGS, "year": 2019, "corrected_on": "2020-10-01"})
    assert "다른_경우_감경" not in r["결과"] and r["결과"]["감경비율"] == 90


def test_new_table_for_old_violation_explains_basis():
    r = c("overseas_account_reporting", {**ARGS, "year": 2018, "corrected_on": "2020-03-02"})
    assert r["결과"]["감경비율"] == 70 and any("제3조제1항" in x and "같은 조 제2항" in x and "개정 감경표" in x for x in r["판단"])
