"""이전가격 조정 뒤 처리(국조법 제13조, 시행령 제21조~제25조) — 날짜·금액 손계산 대조."""
from tests._helpers import call_raw, dumps


def tp(**a): return call_raw("tp_adjustment_followup", a)
BASE = dict(adjustment=1_000_000_000, basis="결정·경정", start_date="2026-03-10", counterparty="주주")


def test_provisional_reserve_and_certificate_deadline():
    # 통지서 받은 날 3.10.부터 90일: 3월 21일 + 4월 30일 + 5월 31일 + 6월 8일 = 6.8.(월). 통지는 만료일부터 15일 → 6.23.
    r = tp(**BASE)
    assert r["결과"]["임시유보"]["금액"] == 1_000_000_000 and r["결과"]["반환 확인서 제출"]["기한"] == "2026-06-08"
    assert r["결과"]["기한까지 반환 확인서를 내지 않은 금액"] == {"금액": 1_000_000_000, "소득처분": "배당", "근거": "법 제13조제1항, 시행령 제23조제1항제2호"}
    assert r["결과"]["과세당국의 처분·조정 통지"]["기한"] == "2026-06-23" and "제24조제1항" in dumps(r["판단"])
    # 자회사(출자한 법인)는 출자의 증가(제23조①1호), 그 밖은 배당(3호)
    assert tp(**(BASE | {"counterparty": "출자한 법인"}))["결과"]["기한까지 반환 확인서를 내지 않은 금액"]["소득처분"] == "출자의 증가"
    assert tp(**(BASE | {"counterparty": "그 밖"}))["결과"]["기한까지 반환 확인서를 내지 않은 금액"]["소득처분"] == "배당"
    # 신고한 날 2026-03-31부터 90일 = 6.29.(월). 2026-03-08부터 90일 = 6.6.(토, 현충일) → 6.8.(월)
    assert tp(**(BASE | {"basis": "신고", "start_date": "2026-03-31"}))["결과"]["반환 확인서 제출"]["기한"] == "2026-06-29"
    d = tp(**(BASE | {"start_date": "2026-03-08"}))["결과"]["반환 확인서 제출"]
    assert (d["기한(이월 전)"], d["기한"]) == ("2026-06-06", "2026-06-08")
    # 상호합의절차가 개시됐으면 결과 통보일부터 90일(제22조①2호 괄호): 2026-09-01 + 90일 = 11.30.(월)
    assert tp(**BASE, map_notice_date="2026-09-01", map_start_date="2026-05-01")["결과"]["반환 확인서 제출"]["기한"] == "2026-11-30"
    # 그 괄호 규정은 과세당국이 결정·경정한 경우(제2호)만 — 신고한 경우에 넣으면 오류
    assert "결정·경정" in tp(**(BASE | {"basis": "신고"}), map_notice_date="2026-09-01", map_start_date="2026-05-01")["error"]
    # 통지 기한도 휴일이면 다음 날: 3.14. + 90일 = 6.12.(금), + 15일 = 6.27.(토) → 6.29.(월)
    d = tp(**(BASE | {"start_date": "2026-03-14"}))["결과"]
    assert d["반환 확인서 제출"]["기한"] == "2026-06-12" and (d["과세당국의 처분·조정 통지"]["기한(이월 전)"], d["과세당국의 처분·조정 통지"]["기한"]) == ("2026-06-27", "2026-06-29")


def test_partial_return_and_interest():
    # 반환 4억, 종료일 2024-12-31 다음 날부터 2026-05-20까지 505일(2025년 365일 + 2026년 140일), 4.6%: 4억 × 505 × 0.046 ÷ 365 = 25,457,534.2…
    r = tp(**BASE, returned=400_000_000, fiscal_year_end="2024-12-31", return_date="2026-05-20", interest_rate=0.046)
    assert r["결과"]["반환"]["반환이자"] == 25_457_534 and r["결과"]["반환"]["합계"] == 425_457_534
    assert r["결과"]["기한까지 반환 확인서를 내지 않은 금액"]["금액"] == 600_000_000 and "제22조제3항" in dumps(r["주의"])
    assert "error" in tp(**BASE, returned=1_000_000_001)


def test_exclusion_and_correlative_deadline():
    # 임시유보 배제(제25조①): 바로 처분
    r = tp(**BASE, exclusion="폐업")
    assert r["결과"]["처분"] == {"임시유보": "하지 않음", "금액": 1_000_000_000, "소득처분": "배당"} and "제25조" in dumps(r["판단"]) and "반환 확인서 제출" not in r["결과"]
    assert "error" in tp(**BASE, exclusion="신고 때 바로 처분 선택")
    # 대응조정: 통보받은 날부터 3개월(시행령 제21조①) — 2026-04-25 → 7.25.(토) → 7.27.(월)
    d = tp(**BASE, correlative_notice_date="2026-04-25")["결과"]["대응조정 수정신고·경정청구"]
    assert (d["기한(이월 전)"], d["기한"]) == ("2026-07-25", "2026-07-27")


def test_thresholds_written_in_the_decree_1225b():
    """조문 대조에서 빠져 있던 것 — 늦은 반환, 상호합의 개시 90일, 부과제척기간 4개월, 임시유보 배제 때 기한, 2027 알림."""
    # 확인서 기한 2026-06-08(통지 3.10. + 90일 = 6.8.) — 반환일이 기한 당일이면 받고 다음 날이면 반환으로 치지 않음(시행령 제22조①)
    assert "error" not in tp(**BASE, returned=400_000_000, return_date="2026-06-08") and "error" in tp(**BASE, returned=400_000_000, return_date="2026-06-09")
    assert "반환이자를 더해" in dumps(tp(**BASE, returned=400_000_000)["주의"])
    # 상호합의 개시가 통지 후 90일째(6.8.)면 결과 통보일부터, 91일째(6.9.)면 통지서를 받은 날부터
    assert tp(**BASE, map_start_date="2026-06-08", map_notice_date="2026-09-01")["결과"]["반환 확인서 제출"]["기한"] == "2026-11-30"
    r = tp(**BASE, map_start_date="2026-06-09", map_notice_date="2026-09-01")
    assert r["결과"]["반환 확인서 제출"]["기한"] == "2026-06-08" and "90일(2026-06-08)을 넘음" in dumps(r["판단"])
    assert "error" in tp(**BASE, map_notice_date="2026-09-01") and "error" in tp(**BASE, map_start_date="2026-03-09", map_notice_date="2026-09-01")
    # 부과제척기간: 결정일 3.10.부터 4개월(7.10.) 이내에 만료돼야 배제 사유 — 7.11. 만료면 임시유보 대상
    ex = dict(BASE, exclusion="부과제척기간 4개월 내 만료")
    assert "error" not in tp(**ex, assessment_period_end="2026-07-10") and "error" in tp(**ex, assessment_period_end="2026-07-11") and "error" in tp(**ex)
    assert "error" in tp(**BASE, assessment_period_end="2026-07-10")
    # 임시유보를 하지 않는 경우: 결정·경정일 3.10.부터 15일 → 3.25.(수) 통지, 통지서를 3.20.에 받으면 90일 → 6.18.(목)까지 반환 확인서
    r = tp(**dict(BASE, exclusion="폐업"), transfer_notice_date="2026-03-20")
    assert r["결과"]["과세당국의 처분·조정 통지"]["기한"] == "2026-03-25" and r["결과"]["반환 확인서 제출(처분·조정이 없었던 것으로 보는 기한)"]["기한"] == "2026-06-18"
    assert "transfer_notice_date" in dumps(tp(**dict(BASE, exclusion="폐업"))["주의"]) and "error" in tp(**BASE, transfer_notice_date="2026-03-20")
    assert "과세당국의 처분·조정 통지" not in tp(**dict(BASE, basis="신고", exclusion="신고 때 바로 처분 선택"))["결과"]
    # 2027 날짜에는 개정 확인 알림, 2026에는 없음. 2025 이전 날짜에는 개정 전 시행본 확인 알림
    note = "그 적용례를 조문 MCP에서 확인"
    assert note in dumps(tp(**(BASE | {"start_date": "2027-03-10"}))["주의"]) and note not in dumps(tp(**BASE)["주의"])
    assert note in dumps(tp(**BASE, correlative_notice_date="2027-02-10")["결과"]["대응조정 수정신고·경정청구"]["주의"])
    # 2023.2.28.~2026.2.26. 시행본은 2026.2.27. 시행본과 부령 이름만 달라(2025.12.30. 개정) 알림 없음, 2023.2.28. 전은 개정 전 문언 알림
    for d in ("2025-03-10", "2026-02-26", "2023-02-28"):
        assert "2023.2.28. 전" not in dumps(tp(**(BASE | {"start_date": d}))["주의"])
    assert "2023.2.28. 전" in dumps(tp(**(BASE | {"start_date": "2023-02-27"}))["주의"])
    # 90일 이내에 개시됐는데 결과 통보 전이면 기한이 정해지지 않음 — 통지서 기준 기한을 조용히 내지 않음. 90일 뒤 개시면 통지서 기준 그대로
    assert "결과 통보 전" in tp(**BASE, map_start_date="2026-04-01")["error"] and tp(**BASE, map_start_date="2026-06-09")["결과"]["반환 확인서 제출"]["기한"] == "2026-06-08"
    # 이전소득금액통지서는 과세당국이 처분할 때만 — 신고한 경우에는 통지서 기준 90일 기한을 내지 않고 안내도 붙이지 않음
    self_filed = dict(BASE, basis="신고", exclusion="처분 요청서 제출")
    assert "error" in tp(**self_filed, transfer_notice_date="2026-03-20") and "transfer_notice_date" not in dumps(tp(**self_filed)["주의"])
    assert "결정·경정할 당시" in dumps(tp(**dict(BASE, exclusion="폐업"), returned=1)["주의"])
    # 기한이 2027년으로 넘어가면(통지 2026-11-15 → 2027-02-15) 알림
    assert note in dumps(tp(**(BASE | {"start_date": "2026-11-15"}))["주의"])
    # 임시유보를 하지 않는 경우: 결정·경정(신고)한 날까지 확인된 반환만 처분 금액에서 뺌(시행령 제25조①) — 그 뒤 반환은 오류
    closed = dict(BASE, exclusion="폐업", returned=400_000_000)
    assert tp(**closed, return_date="2026-03-10")["결과"]["처분"]["금액"] == 600_000_000 and "제25조제1항" in tp(**closed, return_date="2026-03-11")["error"]
    assert "error" in tp(**dict(BASE, basis="신고", exclusion="처분 요청서 제출", returned=1), return_date="2026-05-01")
    # 제25조②(임시유보 뒤에 생긴 처분 요청서 제출·폐업 — 다시 처분)는 다루지 않는다고 두 경로 모두에 알림, exclusion의 근거는 제1항만
    assert "제25조제2항" in dumps(tp(**BASE)["주의"]) and "제25조제2항" in dumps(tp(**closed)["주의"]) and "제25조제2항" in tp(**closed, return_date="2026-03-11")["error"]
    assert "제25조제1항·제2항" not in dumps(tp(**closed))
