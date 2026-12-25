"""법인지방소득세와 주민세 사업소분·종업원분 — 조문에서 손으로 계산한 금액·기한과 대조."""
from tests._helpers import call, call_raw, dumps


def clit(**a): return call_raw("corporate_local_income_tax", a)
def rtb(**a): return call_raw("resident_tax_business", a)


def test_rate_table_follows_fiscal_year_start():
    # 2026.1.1. 이후 개시(부칙 제21308호 제11조): 2억 × 1% + 3억 × 2% = 200만 + 600만 = 800만
    r = clit(tax_base=500_000_000, fiscal_start="2026-01-01", fiscal_end="2026-12-31")
    assert r["결과"]["산출세액"] == 8_000_000 and "제21308호" in dumps(r["판단"])
    # 종료일 12.31.이 속하는 달의 말일부터 4개월 → 2027.4.30.(금)
    assert r["결과"]["신고·납부"]["기한"] == "2027-04-30"
    # 2025.1.1. 개시분은 종전 세율: 2억 × 0.9% + 3억 × 1.9% = 180만 + 570만 = 750만
    assert clit(tax_base=500_000_000, fiscal_start="2025-01-01", fiscal_end="2025-12-31")["결과"]["산출세액"] == 7_500_000
    # 2025.7.1. 개시(6월 말 결산)도 개시일 기준 종전 세율. 기한: 2026.6.30.의 말일부터 4개월 → 10.31.(토) → 11.2.(월)
    r = clit(tax_base=500_000_000, fiscal_start="2025-07-01", fiscal_end="2026-06-30")
    assert (r["결과"]["산출세액"], r["결과"]["신고·납부"]["기한(이월 전)"], r["결과"]["신고·납부"]["기한"]) == (7_500_000, "2026-10-31", "2026-11-02")
    # 표의 누진 금액과 일치: 200억 → 3억9,800만(2026) / 3억7,800만(2025). 3천억 → 65억5,800만 / 62억5,800만
    assert clit(tax_base=20_000_000_000, fiscal_start="2026-01-01", fiscal_end="2026-12-31")["결과"]["산출세액"] == 398_000_000
    assert clit(tax_base=20_000_000_000, fiscal_start="2024-01-01", fiscal_end="2024-12-31")["결과"]["산출세액"] == 378_000_000
    assert clit(tax_base=300_000_000_000, fiscal_start="2026-01-01", fiscal_end="2026-12-31")["결과"]["산출세액"] == 6_558_000_000
    assert clit(tax_base=300_000_000_000, fiscal_start="2025-01-01", fiscal_end="2025-12-31")["결과"]["산출세액"] == 6_258_000_000
    # 구간을 넘는 금액도 정수 계산 그대로(끝수 오차 없음): 3천억 + 3원 → 65억5,800만 + 3 × 2.5% = 0.075원 → 10원 미만 버림
    assert clit(tax_base=300_000_000_003, fiscal_start="2026-01-01", fiscal_end="2026-12-31")["결과"]["산출세액"] == 6_558_000_000
    assert clit(tax_base=987_654_321_987, fiscal_start="2026-01-01", fiscal_end="2026-12-31")["결과"]["산출세액"] == 6_558_000_000 + (687_654_321_987 * 25 // 1000) // 10 * 10
    # 제60조의2제1항제1호 법인: 200억 이하 2%(2026) / 1.9%(2025), 2025.1.1. 전 개시분에는 표가 없음
    assert clit(tax_base=100_000_000, fiscal_start="2026-01-01", fiscal_end="2026-12-31", small_sincere=True)["결과"]["산출세액"] == 2_000_000
    assert clit(tax_base=100_000_000, fiscal_start="2025-01-01", fiscal_end="2025-12-31", small_sincere=True)["결과"]["산출세액"] == 1_900_000
    assert "error" in clit(tax_base=100_000_000, fiscal_start="2024-01-01", fiscal_end="2024-12-31", small_sincere=True)
    assert "error" in clit(tax_base=100_000_000, fiscal_start="2022-01-01", fiscal_end="2022-12-31")


def test_short_year_foreign_tax_and_payable():
    # 제103조의21②: 1억 ÷ 6 × 12 = 2억 → 2억 × 1% = 200만 → × 6/12 = 100만
    assert clit(tax_base=100_000_000, fiscal_start="2026-07-01", fiscal_end="2026-12-31", months=6)["결과"]["산출세액"] == 1_000_000
    # 제103조의19②: 과세표준 5억 − 외국법인세액 1억 = 4억 → 200만 + 2억 × 2% = 600만. 특별징수 100만 차감 → 500만, 100만원 초과라 분할납부 안내
    r = clit(tax_base=500_000_000, fiscal_start="2026-01-01", fiscal_end="2026-12-31", foreign_tax=100_000_000, withheld=1_000_000)
    assert (r["결과"]["과세표준"], r["결과"]["산출세액"], r["결과"]["납부할 세액"]) == (400_000_000, 6_000_000, 5_000_000) and "분할납부" in dumps(r["판단"])
    assert clit(tax_base=500_000_000, fiscal_start="2026-01-01", fiscal_end="2026-12-31", sincere_filing=True)["결과"]["신고·납부"]["기한"] == "2027-05-31"


def test_apportionment_among_municipalities():
    # 안분율 = (60/100 + 1000/4000) ÷ 2 = 42.5%, (40/100 + 3000/4000) ÷ 2 = 57.5% → 800만 × 42.5% = 340만, 460만
    r = clit(tax_base=500_000_000, fiscal_start="2026-01-01", fiscal_end="2026-12-31",
             sites=[{"name": "서울 강남구", "employees": 60, "floor_area": 1000}, {"name": "수원시", "employees": 40, "floor_area": 3000}])
    assert [(s["안분율"], s["산출세액"]) for s in r["결과"]["사업장별 안분"]] == [("42.500000%", 3_400_000), ("57.500000%", 4_600_000)]
    assert "시행령 제88조" in dumps(r["판단"]) and "error" in clit(tax_base=1, fiscal_start="2026-01-01", fiscal_end="2026-12-31", sites=[{"name": "한 곳", "employees": 1, "floor_area": 1}])


def test_resident_tax_site_levy():
    # 법인 자본금 40억(30억 초과 50억 이하) 10만원 + 1,000㎡ × 250원 = 25만원. 지방교육세는 기본세율분의 10% = 1만원. 납기 8.31.(월)
    r = rtb(kind="사업소분", year=2026, owner="법인", area=1000, capital=4_000_000_000)["결과"]
    assert (r["기본세율분"], r["연면적분"], r["지방교육세"], r["합계"], r["신고·납부"]["기한"]) == (100_000, 250_000, 10_000, 360_000, "2026-08-31")
    # 330㎡ 이하는 연면적분 없음(제82조 단서). 개인 5만원. 인구 50만 이상 시는 지방교육세 25%
    r = rtb(kind="사업소분", year=2026, owner="개인", area=330, big_city=True)["결과"]
    assert (r["기본세율분"], r["연면적분"], r["지방교육세"]) == (50_000, 0, 12_500)
    # 자본금 50억 초과 20만원, 오염물질 배출 사업소 ㎡당 500원: 331 × 500 = 165,500
    r = rtb(kind="사업소분", year=2025, owner="법인", area=331, capital=5_000_000_001, polluter=True)["결과"]
    assert (r["기본세율분"], r["연면적분"]) == (200_000, 165_500)
    # 2025.8.31.은 일요일 → 9.1.(월)
    assert (r["신고·납부"]["기한(이월 전)"], r["신고·납부"]["기한"]) == ("2025-08-31", "2025-09-01")
    assert "error" in rtb(kind="사업소분", year=2026, owner="법인")


def test_resident_tax_payroll_levy():
    # 급여총액 3억 × 0.5% = 150만. 월평균 2.5억 > 면세점 1.8억(360만 × 50). 12월분 기한 다음 해 1.10.(일) → 1.11.(월)
    r = rtb(kind="종업원분", pay_month="2026-12", payroll=300_000_000, avg_monthly_payroll=250_000_000)
    assert (r["결과"]["종업원분"], r["결과"]["신고·납부"]["기한(이월 전)"], r["결과"]["신고·납부"]["기한"]) == (1_500_000, "2027-01-10", "2027-01-11")
    # 월평균이 1.8억 이하면 부과하지 않음(제84조의4)
    r = rtb(kind="종업원분", pay_month="2026-03", payroll=300_000_000, avg_monthly_payroll=180_000_000)
    assert r["결과"]["종업원분"] == 0 and "부과하지 않음" in dumps(r["판단"])
    assert rtb(kind="종업원분", pay_month="2026-03", payroll=300_000_000, avg_monthly_payroll=180_000_001, deduction=100_000_000, employees=60)["결과"]["종업원분"] == 1_000_000
    assert "error" in rtb(kind="종업원분", pay_month="2024-12", payroll=1, avg_monthly_payroll=1)


def test_find_tool_routes():
    assert call("find_tool", {"query": "법인지방소득세 안분"})["결과"]["후보"][0]["도구"] == "corporate_local_income_tax"
    assert call("find_tool", {"query": "주민세 종업원분"})["결과"]["후보"][0]["도구"] == "resident_tax_business"


def test_missing_rules_found_in_article_check_1225b():
    """조문 대조에서 빠져 있던 것 — 월수와 기간, 공제 항목, 2027 알림, 자본금 필수, 고용지원 50명 문턱."""
    from datetime import date
    from korean_tax_calc_mcp.engine import calc_corp_local_income as E
    assert E._month_span(date(2026, 1, 1), date(2026, 12, 31)) == (12, 12) and E._month_span(date(2026, 7, 1), date(2026, 12, 31)) == (6, 6)
    assert E._month_span(date(2026, 1, 15), date(2026, 12, 31)) == (11, 12) and E._month_span(date(2024, 2, 29), date(2025, 2, 28)) == (12, 12)
    assert E._month_span(date(2026, 12, 20), date(2026, 12, 31)) == (0, 1)
    # 29·30·31일 개시: 달마다 개시일 기준으로 셈 — 3.31.~12.31.은 9개월 1일, 1.31.~12.31.은 11개월 1일, 1.30.~다음 해 1.29.은 꼭 1년
    assert E._month_span(date(2026, 3, 31), date(2026, 12, 31)) == (9, 10) and E._month_span(date(2026, 1, 31), date(2026, 12, 31)) == (11, 12)
    assert E._month_span(date(2026, 1, 30), date(2027, 1, 29)) == (12, 12) and E._month_span(date(2026, 5, 31), date(2027, 5, 30)) == (12, 12)
    assert E._month_span(date(2026, 10, 31), date(2026, 12, 31)) == (2, 3) and E._month_span(date(2026, 1, 31), date(2026, 2, 28)) == (1, 1)
    assert E._month_span(date(2026, 1, 31), date(2026, 3, 30)) == (2, 2) and E._month_span(date(2026, 1, 31), date(2026, 3, 31)) == (2, 3)
    late = dict(tax_base=300_000_000, fiscal_start="2026-03-31", fiscal_end="2026-12-31")
    # 월수는 역에 따라 계산하되 1월 미만의 일수는 1월(시행령 제100조의11) — 3.31.~12.31.은 10개월 하나만. 3억 ÷ 10 × 12 = 3.6억 → 200만 + 320만 = 520만 × 10 ÷ 12 = 4,333,330
    assert clit(**late)["결과"]["산출세액"] == 4_333_330 and clit(**late, months=10)["결과"]["산출세액"] == 4_333_330 and "error" in clit(**late, months=9) and "error" in clit(**late, months=6)
    assert "error" not in clit(tax_base=1, fiscal_start="2026-01-30", fiscal_end="2027-01-29") and "error" in clit(tax_base=1, fiscal_start="2026-01-30", fiscal_end="2027-01-30")
    # 6개월 사업연도(2026.7.1.~12.31.) 과세표준 3억: 3억 ÷ 6 × 12 = 6억 → 2억 × 1% + 4억 × 2% = 1,000만 × 6 ÷ 12 = 500만. months를 빼도 기간으로 6개월을 셈(전에는 400만)
    short = dict(tax_base=300_000_000, fiscal_start="2026-07-01", fiscal_end="2026-12-31")
    assert clit(**short)["결과"]["산출세액"] == 5_000_000 and clit(**short, months=6)["결과"]["산출세액"] == 5_000_000 and "error" in clit(**short, months=12)
    full = dict(tax_base=300_000_000, fiscal_start="2026-01-01", fiscal_end="2026-12-31")
    assert "error" in clit(**full, months=6) and clit(**full)["결과"]["산출세액"] == 4_000_000
    assert "error" in clit(tax_base=1, fiscal_start="2024-01-01", fiscal_end="2025-01-01") and "error" not in clit(tax_base=1, fiscal_start="2024-01-01", fiscal_end="2024-12-31")
    # 끝수가 있는 기간(1.15.~12.31.)은 11개월 17일 → 12개월
    odd = dict(tax_base=300_000_000, fiscal_start="2026-01-15", fiscal_end="2026-12-31")
    assert "error" in clit(**odd, months=11) and clit(**odd)["결과"]["산출세액"] == 4_000_000 and "error" in clit(**odd, months=10)
    # 산출세액 800만에서 공제·감면 100만, 수시부과 300만, 특별징수 100만, 예정신고납부 50만 → 250만(제103조의23③ 제1호~제4호)
    r = clit(tax_base=500_000_000, fiscal_start="2026-01-01", fiscal_end="2026-12-31", credits=1_000_000, occasional=3_000_000, withheld=1_000_000, preliminary=500_000)
    assert r["결과"]["납부할 세액"] == 2_500_000 and r["결과"]["수시부과세액"] == 3_000_000
    # 단서: 조세특례제한법 제104조의10①1호 특례를 적용받으면 특별징수세액을 공제하지 않음 → 800만 그대로
    r = clit(tax_base=500_000_000, fiscal_start="2026-01-01", fiscal_end="2026-12-31", withheld=1_000_000, no_withheld_credit=True)
    assert r["결과"]["납부할 세액"] == 8_000_000 and r["결과"]["특별징수세액"] == 0 and "제103조의23제3항 단서" in dumps(r["판단"])
    r = clit(tax_base=500_000_000, fiscal_start="2026-01-01", fiscal_end="2026-12-31", credits=9_000_000)
    assert r["결과"]["납부할 세액"] == 0 and "공제 초과" in dumps(r["판단"])
    assert "연결법인" in dumps(r["주의"]) and "제103조의19제2항 후단" in dumps(r["주의"]) and "한 곳으로 합쳐" not in dumps(r["주의"])
    # 2027 개시분에만 개정 확인 알림
    note = "2027년분은 개정 여부를 조문 MCP에서 확인"
    assert note in dumps(clit(tax_base=1, fiscal_start="2027-01-01", fiscal_end="2027-12-31")["주의"]) and note not in dumps(r["주의"])
    assert note in dumps(clit(tax_base=1, fiscal_start="2026-07-01", fiscal_end="2027-06-30")["주의"])
    assert rtb(kind="사업소분", year=2026, owner="개인", area=100, capital=0)["결과"]["기본세율분"] == 50_000
    assert note in dumps(rtb(kind="사업소분", year=2027, owner="개인", area=100)["주의"]) and note not in dumps(rtb(kind="사업소분", year=2026, owner="개인", area=100)["주의"])
    emp = dict(kind="종업원분", payroll=300_000_000, avg_monthly_payroll=250_000_000)
    assert note in dumps(rtb(pay_month="2027-03", **emp)["주의"]) and note not in dumps(rtb(pay_month="2026-12", **emp)["주의"])
    # 사업소분: 법인은 자본금 필수(빼면 5만원으로 나오던 길). 자본금 100억, 1,000㎡ → 20만 + 25만 + 지방교육세 2만 = 47만
    assert "error" in rtb(kind="사업소분", year=2026, owner="법인", area=1000) and "error" in rtb(kind="사업소분", year=2026, owner="개인", area=1000, capital=1)
    assert rtb(kind="사업소분", year=2026, owner="법인", area=1000, capital=10_000_000_000)["결과"]["합계"] == 470_000
    assert rtb(kind="사업소분", year=2026, owner="법인", area=100, capital=0)["결과"]["기본세율분"] == 50_000
    # 종업원분 고용지원(제84조의5①③): 60명, 직전 연도 40명(50명으로 간주), 급여 3억 → 월 적용급여액 500만 × 10명 = 5천만 공제 → 2.5억 × 0.5% = 125만
    r = rtb(pay_month="2026-03", employees=60, prior_avg_employees=40, **emp)
    assert (r["결과"]["중소기업 고용지원 공제액"], r["결과"]["종업원분"]) == (50_000_000, 1_250_000) and "50명으로 간주" in dumps(r["판단"])
    # 직전 연도 55명 → 5명분 2,500만 공제 → 137.5만. 51명 → 직전 50 간주 1명분. 50명 이하인 달은 공제 없음
    assert rtb(pay_month="2026-03", employees=60, prior_avg_employees=55, **emp)["결과"]["종업원분"] == 1_375_000
    assert rtb(pay_month="2026-03", employees=50, prior_avg_employees=40, **emp)["결과"]["종업원분"] == 1_500_000
    assert rtb(pay_month="2026-03", employees=60, prior_avg_employees=70, **emp)["결과"]["종업원분"] == 1_500_000
    for bad in (dict(deduction=1), dict(deduction=1, employees=50), dict(prior_avg_employees=40), dict(deduction=1, employees=60, prior_avg_employees=40)):
        assert "error" in rtb(pay_month="2026-03", **emp, **bad), bad
    # 직접 넣는 공제액의 위쪽 한도: 60명이면 월 적용급여액 500만 × 50명분 = 2.5억까지. 표시 금액은 더하면 급여총액
    assert "error" not in rtb(pay_month="2026-03", employees=60, deduction=250_000_000, **emp) and "error" in rtb(pay_month="2026-03", employees=60, deduction=250_000_001, **emp)
    r = rtb(pay_month="2026-03", employees=51, prior_avg_employees=50, **emp)
    assert r["결과"]["과세표준"] + r["결과"]["중소기업 고용지원 공제액"] == 300_000_000 and r["결과"]["종업원분"] == 1_470_580
