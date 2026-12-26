"""날짜·기한 도구를 조문 원문과 다시 대조해 빠져 있던 것 — 국외 체류 6개월, 선발급 세금계산서 6개월, 지정납부기한 후 가산세 성립시기, 상속·증여 거짓·누락신고 15년."""
from tests._helpers import call_raw, dumps


def pres(**a): return call_raw("collection_prescription", a)
def acc(**a): return call_raw("tax_accrual_date", a)
def lim(**a): return call_raw("assessment_limitation", a)
def R(d): return d.get("결과", d)


def _vat(supplied, issued):
    item = {"항목": "x", "증빙": "세금계산서", "공급가액": 10_000_000, "성격": "일반", "공급시기": supplied, "발급일": issued}
    return call_raw("vat_input_tax_deduction", {"period": "2026-2", "filing": "확정", "items": [item]})


def _vat22(supplied, issued):
    item = {"항목": "x", "증빙": "세금계산서", "공급가액": 10_000_000, "성격": "일반", "공급시기": supplied, "발급일": issued}
    return call_raw("vat_input_tax_deduction", {"period": "2022-1", "filing": "확정", "items": [item]})


def test_abroad_stay_must_be_six_months():
    base = dict(tax_amount=30_000_000, start="고지", due="2021-03-31")
    assert R(pres(**base))["완성일"] == "2026-03-31"
    # 2개월 체류는 정지 사유가 아님(제28조③6호 '6개월 이상 계속') — 전에는 59일 정지로 2026-05-29가 나왔음
    stay = lambda a, b: [{"kind": "국외 6개월 이상 체류", "start": a, "end": b}]
    assert "6개월" in dumps(pres(**base, suspensions=stay("2022-01-01", "2022-02-28")))
    assert "완성일" not in dumps(R(pres(**base, suspensions=stay("2022-01-01", "2022-02-28"))))
    # 첫날은 넣지 않고 셈(제4조·민법 제157조): 1.1. 출국이면 7.1.까지 있어야 6개월(182일) → 2026-03-31 + 182일 = 2026-09-29. 6.30.까지면 받지 않음
    assert R(pres(**base, suspensions=stay("2022-01-01", "2022-07-01")))["완성일"] == "2026-09-29"
    assert "완성일" not in dumps(R(pres(**base, suspensions=stay("2022-01-01", "2022-06-30"))))
    assert "완성일" in dumps(R(pres(**base, suspensions=stay("2023-02-28", "2023-08-31")))) and "완성일" not in dumps(R(pres(**base, suspensions=stay("2023-02-28", "2023-08-30"))))
    # 소송이 각하·기각·취하되면 정지 효력 없음(제28조④) 안내
    suit = pres(**base, suspensions=[{"kind": "사해행위 취소·채권자대위 소송", "start": "2022-01-01", "end": "2022-12-31"}])
    assert "제28조제4항" in dumps(suit["주의"]) and "제28조제4항" not in dumps(pres(**base)["주의"])
    # 2027년 기한에는 2027.1.1. 시행본 대조 알림, 2028년 기한은 받지 않음
    note = "2027.1.1. 시행본(법률 제22143호"
    assert note in dumps(pres(tax_amount=1, start="신고", due="2027-03-31")["주의"]) and note not in dumps(pres(**base)["주의"])
    assert "완성일" not in dumps(R(pres(tax_amount=1, start="신고", due="2028-03-31")))


def test_invoice_issued_before_supply():
    # 발급 2026-01-10, 공급 2026-07-10(6개월 되는 날)까지는 공제하되 조건을 알림, 7.11.이면 불공제(영 제75조8호)
    ok, over = _vat("2026-07-10", "2026-01-10"), _vat("2026-07-11", "2026-01-10")
    assert R(ok)["공제매입세액"] == 1_000_000 and "제75조8호" in dumps(ok) and "법 제17조" in dumps(ok)
    assert "제75조8호" in dumps(ok["주의"]) and "폐업한 과세기간" not in dumps(ok["주의"]) and "폐업한 과세기간" not in dumps(over.get("주의", ""))
    assert R(over)["공제매입세액"] == 0 and R(over)["불공제매입세액"] == 1_000_000 and "6개월" in dumps(over)
    # 14개월 전에 발급받은 것 — 전에는 아무 말 없이 공제였음
    assert R(_vat("2026-09-10", "2025-07-10"))["공제매입세액"] == 0
    # 2022.2.14.까지 공급분은 종전 8호(영 제32419호 부칙 제10조) — 2019.2.12.~2022.2.14. 시행본: 발급일부터 30일 이내. 2.15. 공급분부터 6개월
    old = _vat22("2022-02-14", "2022-01-10")      # 35일 → 불공제
    assert R(old)["공제매입세액"] == 0 and "제32419호" in dumps(old) and "30일" in dumps(old)
    assert R(_vat22("2022-02-14", "2022-01-15"))["공제매입세액"] == 1_000_000    # 30일째
    assert R(_vat22("2022-02-15", "2022-01-10"))["공제매입세액"] == 1_000_000    # 개정 뒤 6개월
    # 8호는 2019.2.12. 이후 공급분부터(영 제29535호 부칙 제2조) — 그 전 공급분은 8호가 없어 불공제
    pre = call_raw("vat_input_tax_deduction", {"period": "2019-1", "filing": "확정", "items": [
        {"항목": "x", "증빙": "세금계산서", "공급가액": 10_000_000, "성격": "일반", "공급시기": "2019-02-11", "발급일": "2019-01-20"}]})
    assert R(pre)["공제매입세액"] == 0 and R(pre)["불공제매입세액"] == 1_000_000 and "제29535호 부칙 제2조" in dumps(pre)
    # 공급시기 당일·발급기한 안의 발급은 그대로 정상
    same = _vat("2026-11-20", "2026-11-20")
    assert R(same)["공제매입세액"] == 1_000_000 and "제75조8호" not in dumps(same)


def test_penalties_after_designated_due_date():
    # 제21조②11호 다목: 지정납부기한 8.31.(월) 다음 날부터 1개월(9.1.~9.30.)이 지난 때 = 10.1. / 라목: 기한이 지난 때 = 9.1.
    m = acc(tax="납부지연가산세(지정납부기한 후 월분)", base_date="2026-08-31")
    assert R(m)["성립일"] == "2026-10-01" and "제21조제2항제11호다목" in dumps(m) and R(m)["확정"]["방식"] == "성립과 동시에 확정"
    assert R(acc(tax="납부지연가산세(지정납부기한 후 3%분)", base_date="2026-08-31"))["성립일"] == "2026-09-01"
    # 기한이 추석 연휴(2026-09-24)면 9.28.(월)이 기한 → 월분 첫 성립 10.29., 3%분 9.29.
    assert R(acc(tax="납부지연가산세(지정납부기한 후 월분)", base_date="2026-09-24"))["성립일"] == "2026-10-29"
    assert R(acc(tax="납부지연가산세(지정납부기한 후 3%분)", base_date="2026-09-24"))["성립일"] == "2026-09-29"
    # 1.29. 기한 → 1.30.~2.28. 한 달(말일 처리) → 3.1.
    assert R(acc(tax="납부지연가산세(지정납부기한 후 월분)", base_date="2027-01-29"))["성립일"] == "2027-03-01"
    # 지정납부기한이 2026.7.1. 전이면 종전 규정(법률 제21212호 부칙 제4조) — 값을 내지 않음
    for t in ("납부지연가산세(지정납부기한 후 월분)", "납부지연가산세(지정납부기한 후 3%분)"):
        assert "제21212호" in acc(tax=t, base_date="2026-06-30")["error"] and "성립일" in R(acc(tax=t, base_date="2026-07-01"))
    # 제39조 단서 안내는 나~라목에만, 2027 시행본 알림은 2027 날짜에만
    assert "제39조" in dumps(acc(tax="납부지연가산세(일수분)", base_date="2026-05-31")) and "제39조" not in dumps(acc(tax="무신고·과소신고가산세", base_date="2026-05-31"))
    note = "2027.1.1. 시행본(법률 제22143호"
    assert note in dumps(acc(tax="부가가치세", base_date="2027-06-30")) and note not in dumps(acc(tax="부가가치세", base_date="2026-06-30"))
    assert note in dumps(acc(tax="무신고·과소신고가산세", base_date="2026-12-31"))       # 성립일이 2027-01-01(신정 이월 뒤 1.5.)
    assert "그날 시행본" in dumps(acc(tax="소득세", base_date="2015-12-31")) and "그날 시행본" not in dumps(acc(tax="소득세", base_date="2025-12-31"))


def test_inheritance_false_or_omitted_filing_is_15_years():
    # 신고기한 2026-03-31 → 4.1.부터 10년: 2036-03-31 / 거짓·누락신고 부분은 15년: 2041-03-31(일) → 4.1.
    assert R(lim(due_date="2026-03-31", inheritance_gift=True))["만료일"] == "2036-03-31"
    r = lim(due_date="2026-03-31", inheritance_gift=True, case="거짓·누락신고")
    assert R(r)["만료일"] == "2041-04-01" and "제26조의2제4항제3호" in dumps(r)
    assert "거짓·누락신고" in dumps(lim(due_date="2026-03-31", inheritance_gift=True)["주의"])
    assert "error" in lim(due_date="2026-03-31", case="거짓·누락신고")
    for t in ("납부지연가산세(지정납부기한 후 월분)", "납부지연가산세(지정납부기한 후 3%분)"):      # 가산세는 따로 제척기간을 세지 않음
        assert "error" in lim(due_date="2026-10-01", tax=t, accrual_base="2026-08-31")
    assert "제26조의2제2항제3호" in dumps(lim(due_date="2026-03-31", case="부정행위", offshore=True)["주의"])


def test_vat_period_2027_note():
    vp = lambda on: call_raw("vat_period_due", {"on": on})
    assert "2027.1.1.·2027.7.1. 시행예정본에서 바뀌지 않음" in dumps(vp("2027-03-10")["주의"]) and "2027.1.1. 시행본" not in dumps(vp("2026-03-10")["주의"])


def test_closed_business_final_return_due_date_for_late_invoices():
    # 공급 2026-05-10, 폐업 2026-05-20 → 확정신고기한은 6.25.(법 제49조①). 7.1. 발급분은 3호(바로 공제)가 아니라 7호(수정신고·경정청구·결정·경정 때만)
    item = {"항목": "x", "증빙": "세금계산서", "공급가액": 10_000_000, "성격": "일반", "공급시기": "2026-05-10", "발급일": "2026-07-01"}
    run = lambda **kw: call_raw("vat_input_tax_deduction", {"period": "2026-1", "filing": "확정", "items": [item | kw]})
    plain, closed = run(), run(폐업일="2026-05-20")
    assert "영 제75조3호" in dumps(plain["판단"]) and "폐업한 과세기간" in dumps(plain["주의"])
    assert "영 제75조7호" in dumps(closed["판단"]) and "영 제75조7호" in dumps(closed["주의"]) and "폐업한 과세기간" not in dumps(closed["주의"])
    assert "영 제75조3호" in dumps(run(폐업일="2026-05-20", 발급일="2026-06-25")["판단"])          # 기한 당일
    # 폐업일은 공급시기와 같은 과세기간 안의 공급시기 이후 날만
    assert "error" in run(폐업일="2026-05-01") and "error" in run(폐업일="2026-08-01") and "error" in run(폐업일="5월 20일")


def test_new_business_notes_do_not_contradict():
    vp = lambda **a: call_raw("vat_period_due", a)
    new = dumps(vp(on="2026-03-10", opened_on="2026-02-01")["판단"])
    assert "예정고지가 없음" in new and "50%를" not in new
    simple = dumps(vp(on="2026-05-10", business="간이", opened_on="2026-05-01")["판단"])
    assert "예정부과 고지가 없음" in simple and "50%를" not in simple
    assert "50%를" in dumps(vp(on="2026-03-10")["판단"])                       # 계속 사업자는 그대로
    # 과세기간 첫날(7.1.·1.1.)에 개업한 경우도 직전 과세기간이 없음
    assert "50%를" not in dumps(vp(on="2026-07-10", opened_on="2026-07-01")["판단"])
    first = dumps(vp(on="2026-05-10", business="간이", opened_on="2026-01-01")["판단"])
    assert "50%를" not in first and "예정부과 고지가 없음" in first and "세금계산서를 발급했으면" in first


def test_skipped_days_are_named_one_by_one():
    from korean_tax_calc_mcp.engine import calc_deadline as DL
    from datetime import date
    r = DL.roll(date(2021, 5, 1))
    assert len(r["건너뜀"]) == 2 and DL.skip_reasons(r["건너뜀"]) == r["건너뜀"][0]["사유"] + ", " + r["건너뜀"][1]["날짜"] + " " + r["건너뜀"][1]["사유"]
    assert DL.skip_reasons(DL.roll(date(2026, 5, 31))["건너뜀"]) == "일요일"


def test_export_delivered_abroad_cites_the_timing_article():
    r = call_raw("vat_supply_timing", {"transactions": [{"종류": "외국인도수출", "인도일": "2026-03-10", "공급가액": 1_000_000}]})
    assert "제28조제6항" in dumps(r["거래별"])
