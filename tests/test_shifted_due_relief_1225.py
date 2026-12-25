"""법정신고기한이 휴일이라 다음 날로 넘어간 경우의 감면 구간(국세기본법 제5조제1항·제48조제2항)."""
import json

import pytest

from tests._helpers import call

M = 1_000_000


def dumps(x):
    return json.dumps(x, ensure_ascii=False)


# 2025-05-31(토) → 2025-06-02(월)이 기한. 1개월 이내의 마지막 날은 2025-07-02
@pytest.mark.parametrize("filed, rate", [("2025-07-02", "50%"), ("2025-07-03", "30%")])
def test_late_filing_relief(filed, rate):
    r = call("nofiling_penalty", {"unfiled_tax": 10 * M, "due": "2025-05-31", "late_filed_on": filed})
    assert r["결과"]["감면율"] == rate and "2025-06-02(월)" in dumps(r["주의"])
    assert r["결과"] == call("nofiling_penalty", {"unfiled_tax": 10 * M, "due": "2025-06-02", "late_filed_on": filed})["결과"]


def test_filing_on_the_shifted_due_date_is_not_late():
    r = call("nofiling_penalty", {"unfiled_tax": 10 * M, "due": "2025-05-31", "late_filed_on": "2025-06-02"})
    assert "기한 안의 신고" in dumps(r["문제"])


@pytest.mark.parametrize("amended, rate", [("2025-07-02", 0.9), ("2025-07-03", 0.75)])
def test_amended_return_relief(amended, rate):
    r = call("underreporting_penalty", {"additional_tax": 10 * M, "reduction": "수정신고", "due": "2025-05-31", "amended_on": amended})
    assert r["결과"]["감면율"] == rate and "2025-06-02(월)" in dumps(r["주의"])


def test_weekday_due_date_adds_no_note():
    r = call("underreporting_penalty", {"additional_tax": 10 * M, "reduction": "수정신고", "due": "2025-07-25", "amended_on": "2025-08-25"})
    assert r["결과"]["감면율"] == 0.9 and "넘" not in dumps(r.get("주의", "")) and "다음 날인" not in dumps(r)


def test_timing_table_counts_tax_days_from_the_shifted_date():
    r = call("amended_return_timing_compare", {"additional_tax": 10 * M, "due": "2025-05-31", "dates": ["2025-07-02", "2025-07-03"]})
    a, b = r["결과"]["비교표"]
    assert (a["감면율"], a["납부지연_일수"], b["감면율"]) == ("90%", 30, "75%")
    assert dumps(r["주의"]).count("다음 날인") == 1


@pytest.mark.parametrize("filing", ["과소신고", "무신고"])
@pytest.mark.parametrize("day", ["2025-06-01", "2025-06-02"])
def test_timing_table_refuses_dates_up_to_the_shifted_due(filing, day):
    r = call("amended_return_timing_compare", {"additional_tax": 10 * M, "due": "2025-05-31", "filing": filing, "dates": [day]})
    assert "2025-06-02(월)" in dumps(r["문제"]) and "결과" not in r
