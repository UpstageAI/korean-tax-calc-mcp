"""기준일이 숨어 있던 곳 — 상속개시일, 연도 대신 날짜가 들어가던 규칙 조회, 넣지 않은 연도 알림, 매입세액 지연수취의 확정신고기한."""
import pytest

from korean_tax_calc_mcp import vocab
from tests._helpers import call_raw, dumps

EST = {"estate_value": 2_000_000_000, "children": 2}


def test_inheritance_tax_death_date_gives_accrual_and_rolled_due_date():
    # 상속개시일 2025-02-10 → 성립일 그 날, 신고기한은 2월 말일부터 6개월 = 2025-08-31(일) → 9.1.(월)
    r = call_raw("inheritance_tax", {"year": 2025, "death_date": "2025-02-10", **EST})
    b = r["기준일"]
    assert (b["상속개시일"], b["납세의무 성립일"], b["신고기한(이월 전)"], b["신고기한"]) == ("2025-02-10", "2025-02-10", "2025-08-31", "2025-09-01")
    assert "제67조제1항" in b["근거"] and "제5조제1항" in b["근거"]
    # 외국에 주소가 있으면 9개월 — 2025-11-30(일) → 12.1.(월)
    b9 = call_raw("inheritance_tax", {"year": 2025, "death_date": "2025-02-10", "abroad": True, **EST})["기준일"]
    assert (b9["신고기한(이월 전)"], b9["신고기한"]) == ("2025-11-30", "2025-12-01") and "제67조제4항" in b9["근거"]
    # 연도와 상속개시일이 다르면 멈춘다(세율·공제는 상속개시일 현재 법령)
    assert "상속개시일의 연도" in dumps(call_raw("inheritance_tax", {"year": 2024, "death_date": "2025-02-10", **EST}))
    # 넣지 않으면 전과 같다
    plain = call_raw("inheritance_tax", {"year": 2025, **EST})
    assert "기준일" not in plain and plain["결과"] == r["결과"]


def test_rule_lookup_refuses_a_date_where_a_year_is_expected():
    with pytest.raises(ValueError, match="rule_on"):
        vocab.rule("증여재산공제", 20240501)
    assert vocab.rule_on("혼인출산_증여재산공제", 20240501)["한도"] == 100_000_000


def test_arm_length_range_says_which_statute_when_year_is_missing():
    args = {"comparables": [0.01, 0.02, 0.03], "tested_value": 0.02, "tested_is_resident": True}
    no_year = call_raw("arm_length_range", args)
    assert "year(사업연도 개시연도)를 넣지 않아" in no_year["주의"][0]
    with_year = call_raw("arm_length_range", args | {"year": 2024})
    assert not any("넣지 않아" in x for x in with_year.get("주의", [])) and with_year["결과"] == no_year["결과"]


def test_late_invoice_deadline_follows_rolled_final_return_due_date():
    # 2026년 1기 확정신고기한 7.25.은 토요일 → 7.27.(월). 그 날 발급받은 세금계산서는 '확정신고기한까지'(영 제75조3호)
    def ded(issued):
        item = {"항목": "원재료", "증빙": "세금계산서", "공급가액": 10_000_000, "성격": "일반", "공급시기": "2026-05-10", "발급일": issued}
        return call_raw("vat_input_tax_deduction", {"period": "2026-1", "filing": "확정", "items": [item]})
    on_due, after = ded("2026-07-27"), ded("2026-07-28")
    assert "영 제75조3호" in on_due["판단"][0]["결론"] and "영 제75조7호" not in str(on_due.get("주의", ""))
    assert "영 제75조7호" in after["판단"][0]["결론"] and after["주의"]
    assert ded("2027-07-27")["결과"]["공제매입세액"] == 1_000_000 and ded("2027-07-28")["결과"]["공제매입세액"] == 0
    assert "휴일이라 다음 날 2026-07-27로 넘어감(국세기본법 제5조①)" in on_due["판단"][0]["결론"]
    assert "넘어감" not in ded("2026-07-20")["판단"][0]["결론"]            # 7.25. 전 발급분에는 붙이지 않는다
    # 6개월·1년이 되는 날이 휴일이면 그 다음 날까지: 2019년 1기 공급(확정신고기한 2019-07-25 목) → 6개월 2020-01-25(토·설 연휴) → 1.28.(화)
    def old(issued):
        item = {"항목": "임차료", "증빙": "세금계산서", "공급가액": 10_000_000, "성격": "일반", "공급시기": "2019-05-10", "발급일": issued}
        return call_raw("vat_input_tax_deduction", {"period": "2019-1", "filing": "확정", "items": [item]})
    assert old("2020-01-28")["결과"]["공제매입세액"] == 1_000_000 and "2020-01-28까지" in old("2020-01-28")["판단"][0]["결론"]
    assert old("2020-01-29")["결과"]["공제매입세액"] == 0


def test_late_invoice_says_when_the_due_date_year_is_outside_the_holiday_table():
    # 2027년 2기 공급분 — 확정신고기한 2028-01-25는 공휴일표(2016~2027) 밖이라 그 사실을 판단에 알린다
    item = {"항목": "원재료", "증빙": "세금계산서", "공급가액": 10_000_000, "성격": "일반", "공급시기": "2027-11-10", "발급일": "2028-01-20"}
    r = call_raw("vat_input_tax_deduction", {"period": "2027-2", "filing": "확정", "items": [item]})
    assert "2028" in r["판단"][0]["결론"] and "공휴일" in r["판단"][0]["결론"]


def test_overseas_investment_statement_due_date_rolls():
    # 해외직접투자명세 기한 2024-06-30(일) → 7.1.(월)(국제조세조정에 관한 법률 제58조, 국세기본법 제5조제1항)
    r = call_raw("foreign_exchange_reporting", {"event": "내용변경", "ownership_ratio_after": 1.0, "event_date": "2023-06-01"})
    assert r["결과"]["세무"]["해외직접투자명세_기한"] == "2024-07-01" and "2024-06-30(일)" in dumps(r["결과"]["세무"]["안내"])
    # 2017 사업연도분은 종전 기한(법인세 신고기한 2018-03-31 토 → 4.2.) — 2021.1.1. 전에 지난 분(법률 제17651호 부칙 제28조)
    r = call_raw("foreign_exchange_reporting", {"event": "내용변경", "ownership_ratio_after": 1.0, "event_date": "2017-06-01"})
    assert r["결과"]["세무"]["해외직접투자명세_기한"] == "2018-04-02" and "부칙 제28조" in dumps(r["결과"]["세무"]["안내"])
    # 2020 사업연도분부터 6개월(종전 기한 2021-03-31이 2021.1.1. 현재 지나지 않음)
    r = call_raw("foreign_exchange_reporting", {"event": "내용변경", "ownership_ratio_after": 1.0, "event_date": "2020-06-01"})
    assert r["결과"]["세무"]["해외직접투자명세_기한"] == "2021-06-30"
