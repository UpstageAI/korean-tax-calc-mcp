"""cfc_deemed_dividend listed_industry 설명의 업종명이 엔진 허용값과 글자 그대로 같은지. Claude 작성(2026-12-26).
전에는 설명이 '전문,과학·기술 서비스업'처럼 쉼표로 적혀 그 글자로 넣으면 '허용값 밖' 오류가 났다."""
from korean_tax_calc_mcp import server as S
from korean_tax_calc_mcp.engine import calc_cfc as CF


def _desc():
    t = next(t for t in S.mcp._tool_manager.list_tools() if t.name == "cfc_deemed_dividend")
    return t.parameters["properties"]["listed_industry"]["description"]


def test_description_lists_accepted_values_verbatim():
    d = _desc()
    for name in CF._LISTED_INDUSTRY:
        assert name in d, name
    assert "전문,과학" not in d and "사업시설관리,사업지원" not in d


def test_every_listed_value_accepted():
    base = dict(year=2024, pretax_incomes=[1_000_000_000], taxes_paid=[50_000_000], ownership_chains=[[1.0]],
                fixed_facility_active_business=True, listed_industry_share=0.9, listed_industry_related_share=0.9)
    for name in CF._LISTED_INDUSTRY:
        r = CF.cfc_deemed_dividend(**base, listed_industry=name)
        assert "error" not in r, (name, r)


def test_filing_year_hint_when_undecided():
    """신고일 없이 기준이 갈릴 때 — 제31조 귀속 과세연도와 내국인 과세연도가 역년이면 신고 연도를 함께 알린다(기본 추론은 그대로)."""
    base = dict(year=2025, pretax_incomes=[1_000_000_000], ownership_chains=[[1.0]], fy_end="2025-12-31")
    r = CF.cfc_deemed_dividend(**base, taxes_paid=[160_000_000])
    msg = r["문제"][0]
    assert "2026-03-01이 속하는 내국인 과세연도(법 제31조)" in msg and "2026 과세연도분이라 신고가 2027년이어서 개정 기준" in msg
    same = CF.cfc_deemed_dividend(**base, taxes_paid=[130_000_000])
    assert "error" not in same and any("거주자는 늘 역년" in x for x in same["주의"])
    assert CF.cfc_deemed_dividend(**base, taxes_paid=[160_000_000], filing_date="2027-03-31")["결과"]["특정외국법인_해당"] is False
    assert CF.cfc_deemed_dividend(**base, taxes_paid=[160_000_000], filing_date="2026-09-30")["결과"]["특정외국법인_해당"] is True
