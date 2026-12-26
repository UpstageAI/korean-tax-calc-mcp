"""이전소득금액 사후관리 — 시행령 제25조 2023.2.28. 개정(대통령령 제33272호) 전후."""
from tests._helpers import call_raw, dumps

def tp(**a): return call_raw("tp_adjustment_followup", a)
BASE = dict(adjustment=1_000_000_000, basis="신고", counterparty="주주")


def test_report_time_choice_only_from_2023_02_28():
    assert "2023.2.28. 신설" in tp(**BASE, start_date="2023-02-27", exclusion="신고 때 바로 처분 선택")["error"]
    assert "결과" in tp(**BASE, start_date="2023-02-28", exclusion="신고 때 바로 처분 선택")


def test_dividend_timing_before_and_after():
    old = tp(**BASE, start_date="2022-03-31", exclusion="처분 요청서 제출")
    new = tp(**BASE, start_date="2024-03-31", exclusion="처분 요청서 제출")
    assert "2023.2.28. 개정 전" in dumps(old["판단"]) and "신고한 날" in dumps(new["판단"])
    assert "2023.2.28. 전" in dumps(old["주의"]) and "대조하지 않았으므로" not in dumps(new["주의"])


def test_before_full_revision_note():
    assert "2021.2.17." in dumps(tp(**BASE, start_date="2021-01-31")["주의"])
