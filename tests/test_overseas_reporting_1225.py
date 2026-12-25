"""해외 자산 신고·자료 제출 기한과 과태료 금액(국조법 제53조·제56조·제58조·제59조·제90조·제91조) — 대상 여부는 입력으로 받고 날짜·금액만 대조."""
from tests._helpers import call, call_raw, dumps


def ov(**a): return call_raw("overseas_reporting_obligations", a)
def row(r, name): return next(x for x in r["결과"]["신고·제출 기한"] if x["자료"] == name)


def test_filing_due_dates():
    # 제53조①: 다음 연도 6.1.~6.30. — 2026년분 2027.6.30.(수), 2023년분 2024.6.30.(일) → 7.1.(월)
    a = row(ov(fiscal_end="2026-12-31", filings=["해외금융계좌 신고"]), "해외금융계좌 신고")
    assert (a["기간"], a["기한"]) == ("2027-06-01~2027-06-30", "2027-06-30") and "20% 이하" in a["과태료"]
    a = row(ov(fiscal_end="2023-12-31", filings=["해외금융계좌 신고"]), "해외금융계좌 신고")
    assert (a["기한(이월 전)"], a["기한"]) == ("2024-06-30", "2024-07-01")
    # 제58조: 종료일이 속하는 달의 말일부터 6개월 — 12월 결산 2027.6.30., 3월 결산(2026.3.31.) → 9.30.(수), 2월 결산(2026.2.28.) → 8.31.(월)
    r = ov(fiscal_end="2026-12-31", filings=["해외직접투자명세등", "해외부동산등명세", "해외신탁명세"], trust_value=2_000_000_000)
    assert [x["기한"] for x in r["결과"]["신고·제출 기한"]] == ["2027-06-30"] * 3
    assert "5천만원 이하" in row(r, "해외직접투자명세등")["과태료"]
    t = row(r, "해외신탁명세")["과태료"]  # 종료일 2026.12.31. — 위반행위는 모두 2027.1.1. 이후라 개정 한도 10억원만(20억 × 10% = 2억)
    assert "10억원) = 200,000,000원" in t and "1억원) =" not in t and "부칙 제4조" in t
    assert "1억원) =" not in row(ov(fiscal_end="2027-06-30", filings=["해외신탁명세"], trust_value=5_000_000_000), "해외신탁명세")["과태료"]
    # 7월 결산(2026-07-31 → 기한 2027.1.31.(일) → 2.1.): 종료일은 시행 전, 기한은 시행 뒤 — 두 경우를 함께
    jul = row(ov(fiscal_end="2026-07-31", filings=["해외신탁명세"], trust_value=2_000_000_000), "해외신탁명세")["과태료"]
    assert "10억원) = 200,000,000원" in jul and "1억원) = 100,000,000원" in jul and "violation_date" in jul
    # 법률 제22146호 부칙 제4조: 시행(2027.1.1.) 전의 위반행위는 종전 한도 — 위반행위일을 넣으면 한 금액만
    one = lambda d, fe="2026-12-31": row(ov(fiscal_end=fe, filings=["해외신탁명세"], trust_value=2_000_000_000, violation_date=d), "해외신탁명세")["과태료"]
    assert "10억원) = 200,000,000원" in one("2027-01-01", "2026-06-30") and "1억원) =" not in one("2027-01-01", "2026-06-30")
    assert "1억원) = 100,000,000원" in one("2026-12-31", "2026-06-30") and "10억원) =" not in one("2026-12-31", "2026-06-30")
    assert "10억원) = 200,000,000원" in one("2027-03-02", "2025-12-31")      # 기한(2026.6.30.)이 지난 뒤라도 2027년의 위반행위(예: 자료 요구 뒤 60일 기한을 넘긴 제91조④2호 위반)
    # 자료 요구 뒤 60일 기한이 2026.12.31. 이후면(요구 2026-12-01 → 2027-01-30(토) → 2.1.) 제출기한이 시행 전에 지났어도 두 경우를 함께, 그 전이면(요구 2026-10-01 → 11.30.) 1억원만
    req = lambda d: row(ov(fiscal_end="2025-12-31", filings=["해외신탁명세"], trust_value=2_000_000_000, request_date=d), "해외신탁명세")["과태료"]
    assert "10억원) = 200,000,000원" in req("2026-12-01") and "1억원) = 100,000,000원" in req("2026-12-01") and "제91조제4항제2호" in req("2026-12-01")
    assert "10억원) = 200,000,000원" in req("2026-11-01") and "10억원) =" not in req("2026-10-01")          # 11.1. + 60일 = 12.31.
    assert "error" in ov(fiscal_end="2026-12-31", filings=["해외부동산등명세"], violation_date="2027-01-01")
    # 위반행위일은 과세기간·사업연도 종료일 뒤의 날만(그 전에는 그 과세기간 명세의 위반이 생길 수 없음)
    assert "종료일" in ov(fiscal_end="2027-12-31", filings=["해외신탁명세"], violation_date="2025-01-01")["error"]
    assert "error" in ov(fiscal_end="2026-12-31", filings=["해외신탁명세"], violation_date="2026-12-31")
    assert row(ov(fiscal_end="2026-03-31", filings=["해외직접투자명세등"]), "해외직접투자명세등")["기한"] == "2026-09-30"
    assert row(ov(fiscal_end="2026-02-28", filings=["해외부동산등명세"]), "해외부동산등명세")["기한"] == "2026-08-31"
    # 제출기한이 2027.1.1. 전(2025년분 → 2026.6.30.)이면 1억원 한도만: 5억 → 5천만원, 10억 → 정확히 1억원
    old = lambda v: row(ov(fiscal_end="2025-12-31", filings=["해외신탁명세"], trust_value=v), "해외신탁명세")["과태료"]
    assert "1억원) = 50,000,000원" in old(500_000_000) and "1억원) = 100,000,000원" in old(1_000_000_000) and "10억원)" not in old(1_000_000_000)
    assert "2027.1.1. 이후에 한 위반행위" in old(1)
    # 개정 한도 경계: 가액 100억이면 10% = 10억원(한도와 같음), 200억이면 10억원에서 멈춤. 6월 결산(2026-06-30 → 기한 2026.12.31.)은 개정 전
    new = lambda v: row(ov(fiscal_end="2026-12-31", filings=["해외신탁명세"], trust_value=v), "해외신탁명세")["과태료"]
    assert "10억원) = 1,000,000,000원" in new(10_000_000_000) and "10억원) = 1,000,000,000원" in new(20_000_000_000)
    # 6월 결산(2026-06-30 → 기한 2026.12.31.)은 기한이 지나는 때가 시행일과 맞닿아 두 경우를 함께, 5월 결산(기한 2026.11.30.)은 1억원만
    edge = row(ov(fiscal_end="2026-06-30", filings=["해외신탁명세"], trust_value=10**10), "해외신탁명세")["과태료"]
    assert "10억원) = 1,000,000,000원" in edge and "1억원) = 100,000,000원" in edge and "맞닿음" in edge
    assert "10억원) =" not in row(ov(fiscal_end="2026-05-31", filings=["해외신탁명세"], trust_value=10**10), "해외신탁명세")["과태료"]
    assert "개정 한도 10억원" in row(ov(fiscal_end="2026-12-31", filings=["해외신탁명세"]), "해외신탁명세")["과태료"]  # 가액을 안 넣어도 개정 안내
    # 월 중간 결산일도 그 달 말일부터: 2026-06-15 → 12.31.(목), 윤년 2024-02-29 → 8.31.(토) → 9.2.(월)
    assert row(ov(fiscal_end="2026-06-15", filings=["해외직접투자명세등"]), "해외직접투자명세등")["기한"] == "2026-12-31"
    a = row(ov(fiscal_end="2024-02-29", filings=["해외직접투자명세등"]), "해외직접투자명세등")
    assert (a["기한(이월 전)"], a["기한"]) == ("2024-08-31", "2024-09-02")
    assert "신고하지 않거나 과소 신고" in row(ov(fiscal_end="2026-12-31", filings=["해외금융계좌 신고"]), "해외금융계좌 신고")["과태료"]  # 제90조① 문구
    assert "역년 기준" in dumps(ov(fiscal_end="2026-03-31", filings=["해외금융계좌 신고"])["주의"])


def test_explanation_request_and_limitation():
    # 제56조②·제59조②: 요구(통지)를 받은 날부터 90일 — 2026-03-10 → 6.8.(월). 20% 과태료(제90조②·제91조③)
    q = ov(fiscal_end="2024-12-31", explanation_notice="2026-03-10", explanation_for="해외금융계좌", unexplained_amount=300_000_000)["결과"]["출처 소명"]
    assert q["기한"] == "2026-06-08" and "제56조" in q["근거"] and "60,000,000원" in q["소명하지 않거나 거짓으로 소명한 경우"] and "기준" not in q
    q = ov(explanation_notice="2026-03-10", explanation_for="취득자금")["결과"]["출처 소명"]
    assert q["기한"] == "2026-06-08" and "제59조" in q["근거"] and "80%" in q["기준"] and "과세당국이 승인하면" in q["계산"]
    # 제59조②: 요구받은 금액의 80% 이상을 소명하면 전액 소명 — 10억 요구에 2억 미소명(정확히 80%)은 0원, 2억 1원 미소명은 20%
    f = lambda u: ov(fiscal_end="2024-12-31", explanation_notice="2026-03-10", explanation_for="취득자금", requested_amount=1_000_000_000, unexplained_amount=u)["결과"]["출처 소명"]["소명하지 않거나 거짓으로 소명한 경우"]
    assert f(200_000_000).endswith("→ 0원") and "200,000,001원 × 20% = 40,000,000원" in f(200_000_001)
    assert "requested_amount를 넣으면" in ov(explanation_notice="2026-03-10", explanation_for="취득자금", unexplained_amount=1)["결과"]["출처 소명"]["소명하지 않거나 거짓으로 소명한 경우"]
    # 90일째가 토요일이면 다음 평일: 2026-02-22 + 90일 = 5.23.(토) → 5.26.(화, 5.25. 대체공휴일)
    q = ov(explanation_notice="2026-02-22", explanation_for="취득자금")["결과"]["출처 소명"]
    assert (q["기한(이월 전)"], q["기한"]) == ("2026-05-23", "2026-05-26")
    # 제58조⑥: 자료 제출·보완 요구를 받은 날부터 60일 — 2026-03-10 → 5.9.(토) → 5.11.(월)
    q = ov(request_date="2026-03-10")["결과"]["자료 제출·보완 요구"]
    assert (q["기한(이월 전)"], q["기한"]) == ("2026-05-09", "2026-05-11") and "각 제2호" in q["과태료"] and "제58조제5항·제6항" in q["근거"]
    assert "기한" in ov(fiscal_end="2027-12-31", filings=["해외직접투자명세등"], request_date="2028-08-01")["결과"]["자료 제출·보완 요구"]  # 2027 결산 명세의 요구는 2028년에 옴
    # 역외거래 무신고 10년: 기한 2022-05-31 → 2032-05-31
    r = ov(tax_due_date="2022-05-31", tax_case="무신고")
    assert "역외거래에 해당할 때" in r["결과"]["역외거래 부과제척기간"]["전제"] and "역외거래(국세기본법 제26조의2)에 해당하는지" in r["결과"]["조문 MCP에서 확인"]["확인할 것"]
    assert (r["결과"]["역외거래 부과제척기간"]["제척기간(년)"], r["결과"]["역외거래 부과제척기간"]["만료일"]) == (10, "2032-05-31")


def test_no_eligibility_judgment_and_inputs():
    r = ov(fiscal_end="2026-12-31", filings=["해외금융계좌 신고", "해외직접투자명세등"])
    g = r["결과"]["조문 MCP에서 확인"]
    assert g["도구"].startswith("offshore_case_guide") and g["인자"] == {"year": 2026, "holdings": ["해외금융계좌", "해외현지법인"]}
    assert "대상 여부를 판정하지 않음" in dumps(r["주의"])
    assert ov(fiscal_end="2027-12-31", filings=["해외신탁명세"])["결과"]["조문 MCP에서 확인"]["인자"] == {"year": 2027, "holdings": ["해외신탁"]}  # offshore_case_guide는 2027년분까지
    for bad in ({"fiscal_end": "2021-12-31", "filings": ["해외신탁명세"]}, {"fiscal_end": "2026-12-31"}, {}, {"filings": ["해외신탁명세"]}, {"tax_case": "무신고"},
                {"fiscal_end": "2026-12-31", "explanation_notice": "2026-03-10"}, {"fiscal_end": "2026-12-31", "filings": ["해외금융계좌 신고"], "trust_value": 1},
                {"fiscal_end": "2026-12-31", "filings": ["해외금융계좌 신고"], "unexplained_amount": 1},
                {"fiscal_end": "2021-12-31", "tax_due_date": "2022-05-31"}, {"fiscal_end": "2026-12-31", "tax_due_date": "2022-05-31", "trust_value": 1},
                {"fiscal_end": "2026-12-31", "explanation_notice": "2026-03-10", "explanation_for": "해외금융계좌", "requested_amount": 10},
                {"fiscal_end": "2026-12-31", "explanation_notice": "2026-03-10", "explanation_for": "취득자금", "requested_amount": 10, "unexplained_amount": 11}):
        assert "error" in ov(**bad), bad
    # 2025.1.1. 전에 개시했을 수 있는 과세기간·사업연도에는 개정규정 시행일 알림(부칙 제19928호 제1조·제3조)
    note = lambda fe: "부칙 제1조" in dumps(ov(fiscal_end=fe, filings=["해외신탁명세"])["주의"])
    assert note("2025-03-31") and note("2025-12-30") and not note("2025-12-31")
    assert "error" in ov(fiscal_end="2024-12-31", filings=["해외신탁명세"])     # 2025.1.1. 전에 끝난 과세기간은 부칙 제3조 적용례(2025.1.1. 이후 개시) 밖 — 값을 내지 않음
    assert "부칙 제1조" in dumps(ov(fiscal_end="2024-12-31", filings=["해외부동산등명세"])["주의"])
    assert "부칙 제3조의 적용례" in dumps(ov(fiscal_end="2025-12-31", filings=["해외신탁명세"])["주의"])
    assert "부칙" not in dumps(ov(fiscal_end="2024-12-31", filings=["해외금융계좌 신고"])["주의"])  # 계좌 신고만이면 제58조 개정 알림 없음
    assert "1억원) = 100,000,000원" in dumps(ov(fiscal_end="2025-12-31", filings=["해외신탁명세"], trust_value=1_000_000_010))
    for bad in ({"fiscal_end": "2028-01-01", "filings": ["해외신탁명세"]}, {"request_date": "2030-01-05"},
                {"fiscal_end": "2026-12-31", "explanation_notice": "2021-12-31", "explanation_for": "취득자금"},
                {"fiscal_end": "2026-12-31", "filings": ["해외금융계좌 신고"], "request_date": "2026-03-10"}):
        assert "error" in ov(**bad), bad
    assert "error" not in ov(fiscal_end="2022-01-01", filings=["해외직접투자명세등"])
    assert call("find_tool", {"query": "해외부동산 명세서 제출"})["결과"]["후보"][0]["도구"] == "overseas_reporting_obligations"
