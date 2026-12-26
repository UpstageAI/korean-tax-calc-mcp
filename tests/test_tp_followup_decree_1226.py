"""이전소득금액 사후관리 — 시행령 제25조 2023.2.28. 개정(대통령령 제33272호) 전후."""
from datetime import date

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
    # 구 시행령 제15조·제15조의2·제16조(2020.8.12. 시행본)와 대조 — 값은 같고 조문 번호만 다름
    old = tp(**BASE, start_date="2021-01-31")
    new = tp(**BASE, start_date="2021-03-31")
    assert "2021.2.17." in dumps(old["주의"]) and "구 제15조의2 → 제22조" in dumps(old["주의"]) and "대조하지 않았으므로" not in dumps(old["주의"])
    assert old["결과"]["임시유보"] == new["결과"]["임시유보"] and old["결과"]["기한까지 반환 확인서를 내지 않은 금액"] == new["결과"]["기한까지 반환 확인서를 내지 않은 금액"]
    # 기한 길이(90일·15일)는 같은 식
    assert (date.fromisoformat(old["결과"]["반환 확인서 제출"]["기한(이월 전)"]) - date(2021, 1, 31)).days == 90


def test_pre_2021_fiscal_year_note():
    # 법률 제17651호 부칙 제2조: 2021.1.1. 전 개시 과세연도 조정분은 구 법 — 사업연도 종료일을 넣어 2021.12.31. 이후면 알림 없음
    assert "제17651호 부칙 제2조" in dumps(tp(**BASE, start_date="2022-03-31")["주의"])
    assert "제17651호 부칙 제2조" not in dumps(tp(**BASE, start_date="2022-03-31", fiscal_year_end="2021-12-31")["주의"])
    assert "구 제16조제2항" in dumps(tp(**BASE, start_date="2024-03-31")["주의"]) and "구 제16조제2항" not in dumps(tp(**BASE, start_date="2022-03-31")["주의"])
