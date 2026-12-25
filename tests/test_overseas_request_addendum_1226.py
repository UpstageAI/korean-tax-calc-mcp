"""자료 제출·보완 요구(국제조세조정에 관한 법률 제58조제5항) — 법률 제19928호 부칙 제3조의2 적용례 안내.

원문(부칙 제3조의2): "제58조제5항의 개정규정은 이 법 시행 전에 제58조제1항 각 호 외의 부분 또는 같은 조 제2항 각 호 외의 부분에 따른 기한이 도래한 경우로서
이 법 시행 당시 그 기한의 다음 날부터 2년이 지나지 아니한 경우에 대해서도 적용한다."
2024.1.1.·2022.1.1. 시행본 제58조제3항 단서: "다만, 제1항 각 호 외의 부분 또는 제2항 각 호 외의 부분에 따른 기한의 다음 날부터 2년이 지난 경우에는
해외현지법인명세서등의 제출이나 보완을 요구할 수 없다."
"""
from tests._helpers import call_raw


def test_request_note_cites_addendum_3_2():
    r = call_raw("overseas_reporting_obligations", {"request_date": "2026-03-02"})
    assert r["결과"]["자료 제출·보완 요구"]["기한"] and "부칙 제3조의2" in str(r["주의"]) and "2년이 지난 경우에는" in str(r["주의"]) and "이 법 시행 당시" in str(r["주의"])
    plain = call_raw("overseas_reporting_obligations", {"filings": ["해외금융계좌 신고"], "fiscal_end": "2026-12-31"})
    assert "부칙 제3조의2" not in str(plain["주의"])
