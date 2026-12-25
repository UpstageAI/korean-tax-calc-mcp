"""자료 제출·보완 요구(국제조세조정에 관한 법률 제58조제5항) — 법률 제19928호 부칙 제3조의2 적용례 안내.

원문(부칙 제3조의2): "제58조제5항의 개정규정은 이 법 시행 전에 제58조제1항 각 호 외의 부분 또는 같은 조 제2항 각 호 외의 부분에 따른 기한이 도래한 경우로서
이 법 시행 당시 그 기한의 다음 날부터 2년이 지나지 아니한 경우에 대해서도 적용한다."
2024.1.1. 시행본 제58조제3항 단서(2022.1.1. 시행본도 같음, 2025.1.1. 시행본 제5항에는 없음): "다만, 제1항 각 호 외의 부분 또는 제2항 각 호 외의 부분에 따른 기한의 다음 날부터 2년이 지난 경우에는
해외현지법인명세서등의 제출이나 보완을 요구할 수 없다."
"""
from tests._helpers import call_raw


def test_request_note_cites_addendum_3_2():
    r = call_raw("overseas_reporting_obligations", {"request_date": "2026-03-02"})
    assert r["결과"]["자료 제출·보완 요구"]["기한"] and "부칙 제3조의2" in str(r["주의"]) and "2년이 지난 경우에는" in str(r["주의"]) and "이 법 시행 당시" in str(r["주의"])
    plain = call_raw("overseas_reporting_obligations", {"filings": ["해외금융계좌 신고"], "fiscal_end": "2026-12-31"})
    assert "부칙 제3조의2" not in str(plain["주의"])


def test_trust_statement_before_2025_is_not_handled():
    """법률 제19928호 부칙 제1조 단서(제58조제3항 개정규정 2025.1.1. 시행)·제3조("2025년 1월 1일 이후 개시하는 과세기간 또는 사업연도")."""
    r = call_raw("overseas_reporting_obligations", {"filings": ["해외신탁명세"], "fiscal_end": "2024-12-31"})
    assert "error" in r and "부칙" in str(r)
    ok = call_raw("overseas_reporting_obligations", {"filings": ["해외신탁명세"], "fiscal_end": "2025-12-31"})
    assert ok["결과"]["신고·제출 기한"][0]["기한"] == "2026-06-30"


def test_old_article_numbers_note_only_before_2023():
    """2022.1.1. 시행본 제62조①·② '20퍼센트', 제63조① '5천만원 이하'·② '10퍼센트 이하의 과태료(1억원을 한도로 한다)'·③ '20퍼센트' — 2023.1.1. 시행본부터 제90조·제91조."""
    old = call_raw("overseas_reporting_obligations", {"filings": ["해외부동산등명세"], "fiscal_end": "2022-03-31"})     # 기한 2022-09-30
    assert old["결과"]["신고·제출 기한"][0]["기한"] == "2022-09-30" and "제62조" in str(old["주의"]) and "제63조" in str(old["주의"])
    new = call_raw("overseas_reporting_obligations", {"filings": ["해외부동산등명세"], "fiscal_end": "2022-12-31"})     # 기한 2023-06-30
    assert "제63조" not in str(new["주의"])
    notice = call_raw("overseas_reporting_obligations", {"explanation_notice": "2022-10-04", "explanation_for": "해외금융계좌", "unexplained_amount": 100_000_000})
    assert "20,000,000원" in str(notice["결과"]["출처 소명"]) and "제62조" in str(notice["주의"])


def test_request_note_only_for_investment_and_real_estate_statements():
    """옛 제58조제3항 단서와 부칙 제3조의2는 '제1항 각 호 외의 부분 또는 제2항 각 호 외의 부분에 따른 기한'(해외직접투자명세등·해외부동산등명세)만 다룸."""
    trust = call_raw("overseas_reporting_obligations", {"filings": ["해외신탁명세"], "fiscal_end": "2026-12-31", "request_date": "2027-09-01"})
    assert trust["결과"]["자료 제출·보완 요구"]["기한"] and "부칙 제3조의2" not in str(trust["주의"])
    both = call_raw("overseas_reporting_obligations", {"filings": ["해외신탁명세", "해외부동산등명세"], "fiscal_end": "2026-12-31", "request_date": "2027-09-01"})
    assert "부칙 제3조의2" in str(both["주의"]) and "2025.1.1. 전이면" in str(both["주의"])
