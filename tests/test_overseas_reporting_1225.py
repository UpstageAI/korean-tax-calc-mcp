"""해외 자산 신고 의무 한 장(국조법 제53조·제58조·제59조·제90조·제91조) — 대상 판단과 기한 대조."""
from tests._helpers import call, call_raw, dumps


def ov(**a): return call_raw("overseas_reporting_obligations", a)
def row(r, name): return next(x for x in r["결과"]["신고·제출 의무"] if x["자료"].startswith(name))


def test_account_threshold_and_due():
    # 제53조①: 매월 말일 잔액 합계가 5억원 '초과' — 다음 연도 6.1.~6.30.
    r = ov(fiscal_end="2026-12-31", account_peak=500_000_001)
    a = row(r, "해외금융계좌")
    assert (a["의무"], a["기간"], a["기한"]) == ("있음", "2027-06-01~2027-06-30", "2027-06-30")
    assert row(ov(fiscal_end="2026-12-31", account_peak=500_000_000), "해외금융계좌")["의무"] == "없음"
    # 2024년분: 2025.6.30.(월). 2023년분: 2024.6.30.(일) → 7.1.(월)
    assert row(ov(fiscal_end="2024-12-31", account_peak=600_000_000), "해외금융계좌")["기한"] == "2025-06-30"
    a = row(ov(fiscal_end="2023-12-31", account_peak=600_000_000), "해외금융계좌")
    assert (a["기한(이월 전)"], a["기한"]) == ("2024-06-30", "2024-07-01")


def test_direct_investment_real_estate_and_trust():
    # 제58조: 종료일이 속하는 달의 말일부터 6개월 — 12월 결산 2027.6.30.(수), 3월 결산(2026.3.31.) → 9.30.(수), 2025.12.31. → 2026.6.30.(화)
    r = ov(fiscal_end="2026-12-31", direct_investment=True, ownership=0.1, real_estate_acquired=200_000_000, trust_value=500_000_000)
    d, e, t = row(r, "해외직접투자"), row(r, "해외부동산"), row(r, "해외신탁")
    assert d["기한"] == e["기한"] == t["기한"] == "2027-06-30" and "5천만원 이하" in d["불이행"] and "제59조제1항제1호" in d["불이행"]
    assert e["의무"] == "있음" and "보유현황" in e["판단"] and "1억원 한도" in e["불이행"]
    assert "50,000,000원" in t["불이행"] and "설정일이 속하는" in t["판단"]
    assert row(ov(fiscal_end="2026-03-31", direct_investment=True), "해외직접투자")["기한"] == "2026-09-30"
    # 지분 10% 미만이면 제1호~제4호 자료의 과태료·소명 대상이 아님(제91조① 괄호)
    assert "10% 이상을 직접·간접 소유한 경우만" in row(ov(fiscal_end="2026-12-31", direct_investment=True, ownership=0.05), "해외직접투자")["불이행"]
    # 부동산: 취득 2억 미만·처분 2억 이상이면 처분 명세만, 둘 다 2억 미만이면 의무 없음(제58조②)
    e = row(ov(fiscal_end="2026-12-31", real_estate_acquired=150_000_000, real_estate_disposed=200_000_000), "해외부동산")
    assert e["의무"] == "있음" and e["판단"].endswith("처분 명세")
    assert "제59조제1항제2호" in e["불이행"]  # 제59조①2호는 제58조②의 제1호 '또는 제2호' 자료 — 처분 명세만 내는 경우도 소명 대상
    assert row(ov(fiscal_end="2026-12-31", real_estate_acquired=199_999_999, real_estate_disposed=199_999_999), "해외부동산")["의무"] == "없음"
    # 실질 통제 신탁은 매 과세기간, 가액 20억이면 과태료 상한 1억원
    t = row(ov(fiscal_end="2026-12-31", trust_value=2_000_000_000, trust_controlled=True), "해외신탁")
    assert "과세기간·사업연도마다" in t["판단"] and "100,000,000원" in t["불이행"]


def test_explanation_deadline_limitation_and_scope():
    # 제59조②: 통지를 받은 날부터 90일 — 2026-03-10 → 6.8.(월). 역외거래 무신고 10년: 기한 2022-05-31 → 2032-05-31
    r = ov(fiscal_end="2026-12-31", account_peak=600_000_000, explanation_notice="2026-03-10", tax_due_date="2022-05-31", tax_case="무신고")
    assert r["결과"]["신고의무 위반금액 출처 소명(해외금융계좌)"]["기한"] == "2026-06-08" and "제56조" in r["결과"]["신고의무 위반금액 출처 소명(해외금융계좌)"]["근거"]
    assert not any(k.startswith("취득자금") for k in r["결과"])  # 계좌만 있으면 제59조 소명은 내지 않음
    q = ov(fiscal_end="2026-12-31", direct_investment=True, ownership=1.0, explanation_notice="2026-03-10")["결과"]["취득자금 출처 소명(해외직접투자·해외부동산·해외신탁)"]
    assert q["기한"] == "2026-06-08" and "80%" in q["기준"] and "제59조" in q["근거"]
    assert "error" in ov(fiscal_end="2026-12-31", explanation_notice="2026-03-10")  # 대상이 없으면 소명기한을 내지 않음
    assert "error" in ov(fiscal_end="2026-12-31", direct_investment=True, ownership=0.05, explanation_notice="2026-03-10")  # 지분 10% 미만은 제59조①1호 대상 아님
    assert "2024-03-01" in row(ov(fiscal_end="2025-02-28", trust_value=500_000_000), "해외신탁")["판단"]  # 2월 결산 기본 개시일
    # 해외신탁명세는 2025.1.1. 이후 개시하는 과세기간부터(법률 제19928호 부칙 제3조)
    assert row(ov(fiscal_end="2024-12-31", trust_value=500_000_000), "해외신탁")["의무"] == "없음"
    assert row(ov(fiscal_end="2025-03-31", trust_value=500_000_000), "해외신탁")["의무"] == "없음"  # 2024-04-01 개시
    assert row(ov(fiscal_end="2025-12-31", trust_value=500_000_000), "해외신탁")["기한"] == "2026-06-30"
    assert (r["결과"]["역외거래 부과제척기간"]["제척기간(년)"], r["결과"]["역외거래 부과제척기간"]["만료일"]) == (10, "2032-05-31")
    assert "조문 MCP" in dumps(r["주의"]) and "제3조제1항 단서에 따른 외국인 거주자만 제외" in dumps(r["주의"])
    assert "조문 MCP" in dumps(r["주의"]) and "error" in ov(fiscal_end="2021-12-31") and "error" in ov(fiscal_end="2026-12-31", ownership=0.5)
    # 제58조 대상이 없으면 제출기한을 계산하지 않아 공휴일표 범위 밖(2028) 알림도 없음. tax_case만 넣으면 오류
    assert "2028" not in dumps(ov(fiscal_end="2027-12-31", real_estate_acquired=100_000_000)["주의"]) and "2028" in dumps(ov(fiscal_end="2027-12-31", direct_investment=True)["주의"])
    assert "error" in ov(fiscal_end="2026-12-31", tax_case="무신고")
    assert call("find_tool", {"query": "해외부동산 명세서 제출"})["결과"]["후보"][0]["도구"] == "overseas_reporting_obligations"
