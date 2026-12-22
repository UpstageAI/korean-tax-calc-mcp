"""README '비교대상 선정 기준' 문단이 설명하는 동작을 고정한다. 가상 회사.

1. kr_comparable_profile_compare — 제외 사유가 [C2]보다 앞선다. 제외 후보는 사람_확인_목록에 없고 사유에 [C2]가 남는다.
2. tp_comparable_screen — 특수관계 자료가 없으면 null, 금액 0을 넣으면 0%. 둘은 다르다.
   영업이익이 빈 해는 비중 계산에서 빠지고, 표시는 소수 첫째 자리 반올림이라 아주 작은 비중도 0.0으로 보인다.
3. 공시에서 만든 프로필 — 매출원가가 없으면 매입 ÷ 매출, '거래 없음' 문장이면 매출을 몰라도 매출 비중 0,
   매입 비중이 150%를 넘으면 단위·열 확인 필요로 비우고 [C2]도 붙지 않는다.
"""
import pytest

from korean_tax_calc_mcp.engine import calc_tp_screen as T
from korean_tax_calc_mcp.engine.kr_comparables import candidates as C
from korean_tax_calc_mcp.engine.kr_comparables import compare as P
from korean_tax_calc_mcp.engine.kr_comparables import statements as ST
from korean_tax_calc_mcp.engine.kr_comparables.schema import empty_profile, value

TESTED = {"main_category": "merchandise", "main_share": 0.9, "inventory_basis": "ratio", "inv_to_sales": 0.15, "ppe_ratio": 0.05}
YEARS = [2022, 2023, 2024]


def _prof(cid, max_pct):
    p = empty_profile(company_id=cid, company_name=cid)
    p.update({"main_category": value("merchandise"), "main_share": value(0.9), "inv_to_sales": value(0.15), "ppe_ratio": value(0.05),
              "raw_material_inv": value(False), "related_sales_ratio": value(0.5), "max_shareholder_pct": value(max_pct)})
    return p


def test_exclusion_reason_takes_priority_over_c2():
    below = P.run_tool(TESTED, [_prof("가", 49)])["결과"]
    row = below["비교표"][0]
    assert row["종합"] == "사람 확인" and any(x.startswith("[C2]") for x in row["사유"])
    assert [x["company_id"] for x in below["사람_확인_목록"]] == ["가"]

    at = P.run_tool(TESTED, [_prof("가", 50)])["결과"]
    row = at["비교표"][0]
    assert row["종합"] == "제외 후보"
    assert any(x.startswith("[I1]") for x in row["사유"]) and any(x.startswith("[C2]") for x in row["사유"])   # [C2]는 사유에 남음
    assert at["사람_확인_목록"] == []                                                                         # 목록에는 없음
    assert [x["company_id"] for x in at["manual_decisions_초안"]] == ["가"]


def _rows(cid, **extra):
    return [{"company_id": cid, "company_name": cid, "country": "KR", "industry_code": "46539", "currency": "KRW", "year": y,
             "revenue": 1000, "cogs": 800, "operating_profit": 50, "total_assets": 800, "max_shareholder_pct": 10, **extra} for y in YEARS]


def test_missing_related_share_is_null_not_zero():
    tp = {"name": "분석대상", "is_resident": True, "years": {y: {"revenue": 100, "operating_profit": 3} for y in YEARS}}
    rows = _rows("N") + _rows("Z", related_party_revenue=0, related_party_purchase=0) + _rows("A") + _rows("B")
    r = T.comparable_screen(rows=rows, tested_party=tp, analysis_years=YEARS, tested_year=2024,
                            multi_year_reason={"code": 1, "text": "경기 변동"}, search_log={"db": "가상"})
    m = {x["company_id"]: x for x in r["탈락_매트릭스"]}
    assert m["N"]["최종"] == "선정" and m["N"]["특수관계_매출%"] is None and m["N"]["특수관계_매입%"] is None   # 자료 없음
    assert m["Z"]["특수관계_매출%"] == 0 and m["Z"]["특수관계_매입%"] == 0                                      # 확인된 0%


def _screen(rows):
    tp = {"name": "분석대상", "is_resident": True, "years": {y: {"revenue": 100, "operating_profit": 3} for y in YEARS}}
    return T.comparable_screen(rows=rows, tested_party=tp, analysis_years=YEARS, tested_year=2024,
                               multi_year_reason={"code": 1, "text": "경기 변동"}, search_log={"db": "가상"})


def test_screen_year_without_operating_profit_is_left_out():
    """금액과 나눌 값이 모두 있어도 영업이익이 빈 해는 비중 계산에서 빠진다 — 모든 해가 그렇면 null."""
    no_op = [{k: v for k, v in r.items() if k != "operating_profit"} for r in _rows("N", related_party_revenue=100, related_party_purchase=200)]
    m = {x["company_id"]: x for x in _screen(no_op + _rows("A") + _rows("B") + _rows("C"))["탈락_매트릭스"]}
    assert m["N"]["특수관계_매출%"] is None and m["N"]["특수관계_매입%"] is None


def test_screen_tiny_share_displays_as_zero():
    """표시는 퍼센트 소수 첫째 자리 반올림 — 실제 0.01%도 0.0으로 보이므로 0.0만으로 거래 없음이라 볼 수 없다."""
    tiny = [{**r, "revenue": 10000, "cogs": 9450, "operating_profit": 500} for r in _rows("T", related_party_revenue=1)]
    r = _screen(tiny + _rows("A") + _rows("B") + _rows("C"))
    m = {x["company_id"]: x for x in r["탈락_매트릭스"]}
    fin = {x["company_id"]: x for x in r["최종_비교대상"]}
    assert m["T"]["특수관계_매출%"] == 0.0 and fin["T"]["특수관계_매출%"] == 0.0


def _tr(*cells, th=False):
    tag = "TH" if th else "TD"
    return "<TR>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</TR>"


def _disclosure(inv_buy):
    """가상 감사보고서 특수관계자 주석(단위 백만원) — 재고매입 열과 합계 행."""
    rows = [_tr("구분", "회사명", "매출", "재고매입", "기타매입", th=True),
            _tr("지배기업", "본사", "1,000", inv_buy, "40"), _tr("합계", "", "1,000", inv_buy, "40")]
    return f"<P>25. 특수관계자 등</P><P>(단위:백만원)</P><TABLE>{''.join(rows)}</TABLE><P>26. 유형자산</P>"


def _disclosed_profile(cid, sales=None, purchases=None):
    """공시에서 만든 프로필과 같은 방식(_related_cell)으로 특수관계 칸을 채운다."""
    p = _prof(cid, 10)
    p["related_sales_ratio"] = C._related_cell(sales, "가상") if sales else value(note="자료 없음")
    p["related_purchase_ratio"] = C._related_cell(purchases, "가상") if purchases else value(note="자료 없음")
    return p


def _table(*profiles):
    return {r["company_id"]: r for r in P.run_tool(TESTED, list(profiles))["결과"]["비교표"]}


def test_profile_purchase_uses_revenue_when_cogs_missing():
    """매출원가가 없으면 매입 ÷ 매출 — 매입 8천만 원 ÷ 매출 1억 원 = 0.8, 50% 이상이라 [C2]."""
    d = ST.related_purchases_detail(_disclosure("80"), False, cogs=None, revenue=100_000_000)
    row = _table(_disclosed_profile("가", purchases=d))["가"]
    assert row["특수관계_거래_비중"]["매입"] == pytest.approx(0.8)
    assert any(x.startswith("[C2]") and "매입" in x for x in row["사유"])


def test_profile_no_transaction_sentence_gives_zero_sales_without_revenue():
    """주석에 '특수관계자와의 거래는 없습니다'가 있으면 매출을 몰라도 매출 비중 0."""
    s = "<P>25. 특수관계자</P><P>당기 중 특수관계자와의 거래는 없습니다.</P><P>26. 유형자산</P>"
    d = ST.related_sales_detail(s, False, None)
    assert d["base"] is None and "거래 없음" in d["why"]
    row = _table(_disclosed_profile("나", sales=d))["나"]
    assert row["특수관계_거래_비중"]["매출"] == 0


def test_profile_purchase_over_150pct_is_blank_without_c2():
    """금액·분모를 모두 읽어도 매입 ÷ 매출원가가 150%를 넘으면(1억 6천만 ÷ 1억) 단위·열 확인 필요로 보고 비운다 — [C2]도 없음."""
    d = ST.related_purchases_detail(_disclosure("160"), False, cogs=100_000_000)
    assert "단위·열 확인" in d["why"]
    row = _table(_disclosed_profile("다", purchases=d))["다"]
    assert row["특수관계_거래_비중"]["매입"] is None
    assert not any(x.startswith("[C2]") for x in row["사유"])
