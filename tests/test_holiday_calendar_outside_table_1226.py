"""공휴일표(2016~2027) 밖의 해 — 날짜 고정 공휴일의 연도별 목록, 2028년부터의 대체공휴일, 안내 없이 날짜만 나오던 도구.

근거: 관공서의 공휴일에 관한 규정 제2조(2012.10.9. 시행본 제2호 "국경일중 3ㆍ1절, 광복절 및 개천절", 2012.12.28. 시행본 "3ㆍ1절, 광복절, 개천절 및 한글날")·
제3조(대체공휴일: 국경일·노동절·어린이날·기독탄신일이 토·일요일과 겹치면 그 다음의 첫 번째 비공휴일), 국세기본법 제5조제1항.
"""
import hashlib
from datetime import date, timedelta

import pytest

from korean_tax_calc_mcp.engine import calc_deadline as DL
from tests._helpers import call_raw

M = 1_000_000


@pytest.mark.parametrize("day", ["2008-10-09", "2009-10-09", "2012-10-09", "2025-07-17", "2015-07-17"])
def test_not_a_holiday_before_it_became_one(day):
    assert DL.nonbusiness(date.fromisoformat(day)) is None


@pytest.mark.parametrize("day", ["2013-10-09", "2014-10-09", "2028-07-17", "2028-05-01"])
def test_holiday_once_in_force(day):
    assert "공휴일" in DL.nonbusiness(date.fromisoformat(day), labor_day=False)


@pytest.mark.parametrize("day", ["2029-05-07", "2030-05-06", "2031-03-03", "2032-05-03", "2032-07-19", "2032-08-16", "2032-10-04",
                                 "2032-10-11", "2032-12-27", "2033-05-02", "2033-07-18", "2033-10-10", "2033-12-26", "2035-05-07"])
def test_substitute_holidays_after_table(day):
    assert "대체공휴일" in DL.nonbusiness(date.fromisoformat(day))


def test_no_substitute_for_new_year_and_memorial_day_or_before_table():
    assert DL.nonbusiness(date(2033, 1, 3)) is None          # 2033.1.1.(토) — 1월 1일은 대체 대상 아님
    assert DL.nonbusiness(date(2032, 6, 7)) is None          # 2032.6.6.(일) — 현충일은 대체 대상 아님
    assert DL.nonbusiness(date(2015, 8, 17)) is None         # 2015.8.15.(토) — 표 앞의 해는 대체공휴일을 넣지 않음
    assert DL.roll(date(2032, 7, 17))["날짜"] == date(2032, 7, 20)


def test_every_day_2008_2035_matches_law_mcp_calendar():
    """조문 MCP(korean-tax-mcp)의 기한 달력과 2008~2035 모든 날짜에서 같은 답 — 두 저장소가 같은 해시를 시험에 둔다.
    한 줄: 'YYYY-MM-DD <국세기본법 제5조 기준 쉬는 날이면 1> <민법 제161조 기준 쉬는 날이면 1>', 줄바꿈으로 이어 SHA-256."""
    lines, d = [], date(2008, 1, 1)
    while d <= date(2035, 12, 31):
        lines.append(f"{d.isoformat()} {1 if DL.nonbusiness(d, True) else 0} {1 if DL.nonbusiness(d, False) else 0}")
        d += timedelta(days=1)
    assert len(lines) == 10227
    assert hashlib.sha256("\n".join(lines).encode()).hexdigest() == "0f824105ebdfdb167d9db602a3218a528e87a38edbf8b762a8300d4028b8e755"


CASES = [
    ("underreporting_penalty", {"additional_tax": 1 * M, "due": "2032-07-21", "amended_on": "2032-08-20", "reduction": "수정신고"}),
    ("late_payment_penalty", {"unpaid_tax": 1 * M, "due": "2032-07-21", "until": "2032-07-30"}),
    ("withholding_late_payment_penalty", {"unpaid_tax": 1 * M, "due": "2032-07-12", "until": "2032-07-30"}),
    ("withholding_late_payment_penalty", {"unpaid_tax": 1 * M, "due": "2032-07-12", "until": "2032-07-30", "tax": "local"}),
    ("nofiling_penalty", {"unfiled_tax": 1 * M, "due": "2032-07-21", "late_filed_on": "2032-08-20"}),
    ("amended_return_timing_compare", {"additional_tax": 1 * M, "due": "2032-07-21", "dates": ["2032-08-20"]}),
    ("overseas_reporting_obligations", {"tax_due_date": "2027-05-31"}),
    ("nonresident_inheritance_gift", {"kind": "증여", "event_date": "2027-12-15", "value": 100 * M}),
    ("vat_reverse_charge", {"year": 2027, "items": [{"이름": "자문", "대가": 10 * M, "공급자": "국내사업장_없음", "용도": "면세", "지급일": "2027-11-15"}]}),
    ("nominee_gift_tax", {"asset_value": 500 * M, "deemed_gift_date": "2019-03-01"}),
    ("local_tax_penalty", {"tax": "취득세", "principal": 1 * M, "reported_tax": 1 * M, "paid_tax": 1 * M, "payment_due": "2032-07-21",
                           "filing_due": "2032-07-21", "filed_on": "2032-07-20", "paid_on": "2032-07-30"}),
]


@pytest.mark.parametrize("tool,args", CASES, ids=[f"{t}-{i}" for i, (t, _) in enumerate(CASES)])
def test_tools_say_when_due_is_outside_holiday_table(tool, args):
    r = call_raw(tool, args)
    assert "공휴일표" in str(r), r


def test_values_that_were_wrong_before():
    # 2032.7.17.(토) 제헌절 → 대체공휴일 7.19.(월) → 기한 7.20.(화): 그날 신고·납부는 기한 안
    r = call_raw("nofiling_penalty", {"unfiled_tax": 1 * M, "due": "2032-07-17", "late_filed_on": "2032-07-20"})
    assert "error" in r and "기한 안의 신고" in str(r["문제"])
    r = call_raw("underreporting_penalty", {"additional_tax": 1 * M, "due": "2032-07-17", "amended_on": "2032-07-20", "reduction": "수정신고"})
    assert "error" in r and "2032-07-20" in str(r["문제"])
    r = call_raw("late_payment_penalty", {"unpaid_tax": 1 * M, "due": "2032-07-19", "until": "2032-07-20"})
    assert r["결과"]["가산세"] == 0 and r["결과"]["법정납부기한(적용)"] == "2032-07-20"
