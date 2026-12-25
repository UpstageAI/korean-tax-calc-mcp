"""해외 자산 신고·자료 제출 기한과 과태료 금액(국조법 제53조·제56조·제58조·제59조·제90조·제91조) — 대상 여부는 입력으로 받고 날짜·금액만 대조."""
from tests._helpers import call, call_raw, dumps


def ov(**a): return call_raw("overseas_reporting_obligations", a)
def row(r, name): return next(x for x in r["결과"]["신고·제출 기한"] if x["자료"] == name)


def test_filing_due_dates():
    # 제53조①: 다음 연도 6.1.~6.30. — 2026년분 2027.6.30.(수), 2023년분 2024.6.30.(일) → 7.1.(월)
    a = row(ov(fiscal_end="2026-12-31", filings=["해외금융계좌 신고"]), "해외금융계좌 신고")
    assert (a["기간"], a["기한"]) == ("2027-06-01~2027-06-30", "2027-06-30") and "20% 이하" in a["기한까지 내지 않거나 거짓으로 낸 경우"]
    a = row(ov(fiscal_end="2023-12-31", filings=["해외금융계좌 신고"]), "해외금융계좌 신고")
    assert (a["기한(이월 전)"], a["기한"]) == ("2024-06-30", "2024-07-01")
    # 제58조: 종료일이 속하는 달의 말일부터 6개월 — 12월 결산 2027.6.30., 3월 결산(2026.3.31.) → 9.30.(수), 2월 결산(2026.2.28.) → 8.31.(월)
    r = ov(fiscal_end="2026-12-31", filings=["해외직접투자명세등", "해외부동산등명세", "해외신탁명세"], trust_value=2_000_000_000)
    assert [x["기한"] for x in r["결과"]["신고·제출 기한"]] == ["2027-06-30"] * 3
    assert "5천만원 이하" in row(r, "해외직접투자명세등")["기한까지 내지 않거나 거짓으로 낸 경우"]
    assert "200,000,000원, 상한 100,000,000원" in row(r, "해외신탁명세")["기한까지 내지 않거나 거짓으로 낸 경우"]  # 제91조④ 10%·1억원 한도
    assert row(ov(fiscal_end="2026-03-31", filings=["해외직접투자명세등"]), "해외직접투자명세등")["기한"] == "2026-09-30"
    assert row(ov(fiscal_end="2026-02-28", filings=["해외부동산등명세"]), "해외부동산등명세")["기한"] == "2026-08-31"
    assert "50,000,000원, 상한 50,000,000원" in dumps(ov(fiscal_end="2026-12-31", filings=["해외신탁명세"], trust_value=500_000_000))


def test_explanation_request_and_limitation():
    # 제56조②·제59조②: 요구(통지)를 받은 날부터 90일 — 2026-03-10 → 6.8.(월). 20% 과태료(제90조②·제91조③)
    q = ov(fiscal_end="2026-12-31", explanation_notice="2026-03-10", explanation_for="해외금융계좌", unexplained_amount=300_000_000)["결과"]["출처 소명"]
    assert q["기한"] == "2026-06-08" and "제56조" in q["근거"] and "60,000,000원" in q["소명하지 않거나 거짓으로 소명한 경우"] and "기준" not in q
    q = ov(fiscal_end="2026-12-31", explanation_notice="2026-03-10", explanation_for="취득자금")["결과"]["출처 소명"]
    assert q["기한"] == "2026-06-08" and "제59조" in q["근거"] and "80%" in q["기준"]
    # 90일째가 토요일이면 다음 월요일: 2026-02-13 + 90일 = 5.14.(목) 그대로, 2026-02-22 + 90일 = 5.23.(토) → 5.26.(화, 5.25. 대체공휴일)
    q = ov(fiscal_end="2026-12-31", explanation_notice="2026-02-22", explanation_for="취득자금")["결과"]["출처 소명"]
    assert (q["기한(이월 전)"], q["기한"]) == ("2026-05-23", "2026-05-26")
    # 제58조⑥: 자료 제출·보완 요구를 받은 날부터 60일 — 2026-03-10 → 5.9.(토) → 5.11.(월)
    q = ov(fiscal_end="2026-12-31", request_date="2026-03-10")["결과"]["자료 제출·보완 요구"]
    assert (q["기한(이월 전)"], q["기한"]) == ("2026-05-09", "2026-05-11")
    # 역외거래 무신고 10년: 기한 2022-05-31 → 2032-05-31
    r = ov(fiscal_end="2026-12-31", tax_due_date="2022-05-31", tax_case="무신고")
    assert (r["결과"]["역외거래 부과제척기간"]["제척기간(년)"], r["결과"]["역외거래 부과제척기간"]["만료일"]) == (10, "2032-05-31")


def test_no_eligibility_judgment_and_inputs():
    r = ov(fiscal_end="2026-12-31", filings=["해외금융계좌 신고", "해외직접투자명세등"])
    g = r["결과"]["조문 MCP에서 확인"]
    assert g["도구"].startswith("offshore_case_guide") and g["인자"] == {"year": 2026, "holdings": ["해외금융계좌", "해외현지법인"]}
    assert "대상 여부를 판정하지 않음" in dumps(r["주의"])
    assert "year" not in ov(fiscal_end="2027-12-31", filings=["해외신탁명세"])["결과"]["조문 MCP에서 확인"]["인자"]
    for bad in ({"fiscal_end": "2021-12-31", "filings": ["해외신탁명세"]}, {"fiscal_end": "2026-12-31"}, {"fiscal_end": "2026-12-31", "tax_case": "무신고"},
                {"fiscal_end": "2026-12-31", "explanation_notice": "2026-03-10"}, {"fiscal_end": "2026-12-31", "filings": ["해외금융계좌 신고"], "trust_value": 1},
                {"fiscal_end": "2026-12-31", "filings": ["해외금융계좌 신고"], "unexplained_amount": 1}):
        assert "error" in ov(**bad), bad
    assert call("find_tool", {"query": "해외부동산 명세서 제출"})["결과"]["후보"][0]["도구"] == "overseas_reporting_obligations"
