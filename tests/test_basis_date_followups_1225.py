"""기준일 후속 묶음(12/25): 종합부동산세 신고분 기산일, 유형 전환·간이과세 포기 해의 과세기간, 폐업 과세기간 칸 이름, 지연수취 3호 문장."""
from tests._helpers import call_raw, dumps


def vp(**a): return call_raw("vat_period_due", a)
def lim(**a): return call_raw("assessment_limitation", a)


def test_comprehensive_real_estate_tax_counts_from_accrual_even_when_filed():
    # 신고하는 종합부동산세(종합부동산세법 제16조제3항)는 시행령 제12조의3제1항제1호에서 빠져 제2호(성립한 날)로 센다
    bad = lim(due_date="2026-12-15", tax="종합부동산세", accrual_base="2026-06-01")
    assert "error" in bad and "과세기준일" in dumps(bad) and "제16조제3항" in dumps(bad)
    ok = lim(due_date="2026-06-01", start="성립일", tax="종합부동산세", accrual_base="2026-06-01")
    assert ok["결과"]["만료일"] == "2031-06-02" and "신고하는 경우 모두" in dumps(ok["주의"])


def test_type_change_year_periods():
    # 일반→간이: 7.1.~12.31.이 간이과세자 과세기간(제5조제4항제1호) — 예정부과기간 없음, 기한 다음 해 1.25.
    r = vp(on="2026-08-10", change="일반→간이")["결과"]
    assert (r["사업자"], r["과세기간"]["기간"], r["확정신고"]["기한"]) == ("간이", "2026-07-01~2026-12-31", "2027-01-25") and "예정부과기간" not in r
    full = vp(on="2026-08-10", change="일반→간이")
    assert "제5조제4항제1호" in dumps(full["판단"]) and "전액" in dumps(full["주의"])
    # 같은 해 상반기는 평소 일반과세자 제1기
    r = vp(on="2026-03-10", change="일반→간이")["결과"]
    assert (r["사업자"], r["과세기간"]["기간"], r["예정신고기간"]["기한"]) == ("일반", "2026-01-01~2026-06-30", "2026-04-27")
    # 간이→일반: 1.1.~6.30.이 간이과세자 과세기간(제5조제4항제2호) — 예정부과로 징수하지 않음(제66조제1항제2호), 기한 7.25.(토) → 7.27.
    full = vp(on="2026-03-10", change="간이→일반")
    r = full["결과"]
    assert (r["사업자"], r["과세기간"]["기간"], r["확정신고"]["기한"], r["확정신고"]["납세의무 성립일"]) == ("간이", "2026-01-01~2026-06-30", "2026-07-27", "2026-06-30")
    assert "예정부과기간" not in r and "제66조제1항제2호" in dumps(full["판단"])
    r = vp(on="2026-08-10", change="간이→일반")["결과"]
    assert (r["사업자"], r["과세기간"]["기간"]) == ("일반", "2026-07-01~2026-12-31")


def test_simplified_waiver_year_periods():
    # 3.10. 포기 신고: 1.1.~3.31. 간이(기한 4.25. 토 → 4.27.), 4.1.~6.30. 일반(예정신고기간 없음, 기한 7.27.), 하반기는 평소 제2기
    r = vp(on="2026-02-10", change="간이포기", waiver_filed_on="2026-03-10")["결과"]
    assert (r["사업자"], r["과세기간"]["기간"], r["확정신고"]["기한"], r["확정신고"]["납세의무 성립일"]) == ("간이", "2026-01-01~2026-03-31", "2026-04-27", "2026-03-31")
    r = vp(on="2026-05-10", change="간이포기", waiver_filed_on="2026-03-10")["결과"]
    assert (r["사업자"], r["과세기간"]["기간"], r["확정신고"]["기한"]) == ("일반", "2026-04-01~2026-06-30", "2026-07-27") and "예정신고기간" not in r
    r = vp(on="2026-10-10", change="간이포기", waiver_filed_on="2026-03-10")["결과"]
    assert r["과세기간"]["기간"] == "2026-07-01~2026-12-31" and r["예정신고기간"]["기간"] == "2026-07-01~2026-09-30"
    # 8.10. 포기 신고: 1.1.~8.31. 간이(예정부과기간 1.1.~6.30., 확정 기한 9.25. 추석 연휴 → 9.28.), 9.1.~12.31. 일반
    r = vp(on="2026-07-10", change="간이포기", waiver_filed_on="2026-08-10")["결과"]
    assert (r["과세기간"]["기간"], r["예정부과기간"]["기한"], r["확정신고"]["기한"]) == ("2026-01-01~2026-08-31", "2026-07-27", "2026-09-28")
    full = vp(on="2026-09-10", change="간이포기", waiver_filed_on="2026-08-10")
    assert full["결과"]["과세기간"]["기간"] == "2026-09-01~2026-12-31" and "확인하지 못함" in dumps(full["판단"]) and "제5조제5항" in dumps(full["판단"])
    # 12월 포기 신고는 그 해 전체가 간이과세자 과세기간
    assert vp(on="2026-06-10", change="간이포기", waiver_filed_on="2026-12-05")["결과"]["과세기간"]["기간"] == "2026-01-01~2026-12-31"
    # 입력 검사
    assert "error" in vp(on="2026-09-10", change="간이포기")
    assert "error" in vp(on="2026-09-10", waiver_filed_on="2026-08-10")
    assert "error" in vp(on="2026-09-10", change="간이포기", waiver_filed_on="2025-08-10")
    # change를 넣지 않으면 전과 같고, 넣을 수 있다는 것을 알린다
    assert "change" in dumps(vp(on="2026-05-20")["주의"])


def test_closure_period_label_in_supply_timing():
    def st(txs, closed, 사업자="일반"):
        return call_raw("vat_supply_timing", {"transactions": txs, "closed_on": closed, "business": 사업자} if 사업자 != "일반" else {"transactions": txs, "closed_on": closed})
    # 11.20. 폐업: 예정신고기간(7.1.~9.30.)분은 예정 칸, 그 뒤는 폐업 확정(10.1~11.20)
    r = st([{"종류": "일반판매", "인도일": "2026-08-10", "공급가액": 1_000_000}, {"종류": "일반판매", "인도일": "2026-10-15", "공급가액": 2_000_000}], "2026-11-20")
    assert r["결과"]["기간별_과세표준"] == {"2026-2기 예정(7.1~9.30)": 1_000_000, "2026-2기 폐업 확정(10.1~11.20)": 2_000_000}
    # 폐업일이 예정신고기간 안이면 전부 폐업 확정, 앞 과세기간은 그대로
    r = st([{"종류": "일반판매", "인도일": "2026-05-10", "공급가액": 1_000_000}, {"종류": "일반판매", "인도일": "2026-08-10", "공급가액": 2_000_000}], "2026-09-15")
    assert r["결과"]["기간별_과세표준"] == {"2026-1기 확정(4.1~6.30)": 1_000_000, "2026-2기 폐업 확정(7.1~9.15)": 2_000_000}
    # 폐업일을 넣지 않으면 칸 이름은 전과 같다
    r = call_raw("vat_supply_timing", {"transactions": [{"종류": "일반판매", "인도일": "2026-08-10", "공급가액": 2_000_000}]})
    assert r["결과"]["기간별_과세표준"] == {"2026-2기 예정(7.1~9.30)": 2_000_000}


def test_refund_claim_text_has_no_search_log_and_capital_gains_note_only_for_ordinary():
    r = call_raw("refund_claim_deadline", {"tax": "부가가치세", "vat_type": "예정", "period": "2024-1"})
    assert "2026-12-25" not in dumps(r["판단"]) and "찾지 못함" in dumps(r["판단"])
    late = call_raw("refund_claim_deadline", {"kind": "후발적", "tax": "양도소득세", "year": 2024, "event_date": "2026-03-10"})
    assert "양도소득세 예정신고분" not in dumps(late) and "토지거래허가" not in dumps(late)


def test_late_invoice_item3_sentence_does_not_carry_item7_text():
    # 2027년 1기 공급분: 확정신고기한 2027-07-25(일) → 7.26.(월). 그 날 발급분은 3호 — 7호의 '1년이 되는 날'·2028년 공휴일표 알림은 붙지 않는다
    def ded(issued, supplied="2027-05-10", period="2027-1"):
        item = {"항목": "원재료", "증빙": "세금계산서", "공급가액": 10_000_000, "성격": "일반", "공급시기": supplied, "발급일": issued}
        return call_raw("vat_input_tax_deduction", {"period": period, "filing": "확정", "items": [item]})
    s = ded("2027-07-26")["판단"][0]["결론"]
    assert "영 제75조3호" in s and "2027-07-26로 넘어감" in s and "1년이 되는 날" not in s and "2028" not in s
    # 7호 판단에는 1년 끝날과 공휴일표 밖 알림이 그대로 붙는다(1년이 되는 날 2028-07-26)
    s7 = ded("2027-08-10")["판단"][0]["결론"]
    assert "영 제75조7호" in s7 and "2028년은 내장 공휴일표" in s7
    # 1년이 되는 날이 휴일: 2025년 1기 공급분 — 확정신고기한 2025-07-25(금), 1년이 되는 날 2026-07-25(토) → 7.27.(월)까지, 근거는 기간 말일 규정
    last = ded("2026-07-27", "2025-05-10", "2025-1")
    assert last["결과"]["공제매입세액"] == 1_000_000 and "민법 제161조" in last["판단"][0]["결론"]
    assert ded("2026-07-28", "2025-05-10", "2025-1")["결과"]["공제매입세액"] == 0


def test_no_preliminary_notice_after_switch_to_general():
    # 간이→일반으로 바뀐 해의 하반기(일반 제2기): 과세기간 개시일 현재 일반과세자로 변경된 경우라 예정고지로 징수하지 않음(제48조제3항제2호)
    full = vp(on="2026-08-10", change="간이→일반")
    t = dumps(full["판단"])
    assert full["결과"]["사업자"] == "일반" and "제48조제3항제2호" in t and "징수하지 않음" in t and "50%" not in t
    # 간이과세 포기 뒤 첫 일반 과세기간도 50% 징수 문장을 붙이지 않는다
    t = dumps(vp(on="2026-10-10", change="간이포기", waiver_filed_on="2026-08-10")["판단"])
    assert "제48조제3항제2호" in t and "50%" not in t and "확인하지 못함" in t
    # 평소 일반과세자는 그대로 50% 예정고지 안내
    assert "50%" in dumps(vp(on="2026-08-10")["판단"])
    # 폐업일이 포기 신고일보다 앞서면 앞뒤가 맞지 않는 입력
    assert "error" in vp(on="2026-07-05", change="간이포기", waiver_filed_on="2026-08-10", closed_on="2026-07-20")
    # 폐업하면 다음 해가 없으므로 '다음 해 예정부과 전액' 주의를 붙이지 않는다
    assert "전액" not in dumps(vp(on="2026-08-10", change="일반→간이", closed_on="2026-10-20").get("주의", []))
    # 폐업일이 그 과세기간 뒤(다음 해 7월 이후)면 다음 해 예정부과가 있으므로 주의를 남긴다
    assert "전액" in dumps(vp(on="2025-08-10", change="일반→간이", closed_on="2026-12-31").get("주의", []))


def test_simplified_closure_bin_and_late_invoice_basis_names_the_act():
    r = call_raw("vat_supply_timing", {"transactions": [{"종류": "일반판매", "인도일": "2026-08-10", "공급가액": 2_000_000}], "closed_on": "2026-09-15", "business": "간이"})
    assert list(r["결과"]["기간별_과세표준"].values()) == [2_000_000] and "폐업 확정" in list(r["결과"]["기간별_과세표준"])[0]
    import inspect
    from korean_tax_calc_mcp.engine import calc_vat
    src = inspect.getsource(calc_vat._is_late_invoice_deduction)
    assert "민법 제161조, 국세기본법 제5조①" in src and "같은 법 제5조①" not in src
