"""README '비교대상 선정 기준' 문단이 설명하는 동작을 고정한다. 가상 회사.

1. kr_comparable_profile_compare — 제외 사유가 [C2]보다 앞선다. 제외 후보는 사람_확인_목록에 없고 사유에 [C2]가 남는다.
2. tp_comparable_screen — 특수관계 자료가 없으면 null, 금액 0을 넣으면 0%. 둘은 다르다.
"""
from korean_tax_calc_mcp.engine import calc_tp_screen as T
from korean_tax_calc_mcp.engine.kr_comparables import compare as P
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
