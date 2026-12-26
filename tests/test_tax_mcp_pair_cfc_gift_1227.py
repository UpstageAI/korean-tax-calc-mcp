"""세법 MCP cfc_requirements_guide → cfc_deemed_dividend, foreign_gift_requirements_guide → foreign_gift_tax 등 연결 시험.

고정본은 세법 MCP 출력을 그대로 옮긴 것(scripts/make_tax_mcp_handoff.py). 요건 판정은 세법 MCP가 정하고,
계산 MCP는 넘겨받은 인자(와 같은 사실로 채운 금액)로 같은 쪽 결론을 내야 한다.
"""
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from tests import _tax_mcp_pair as P
from tests._helpers import call_raw

CFC = P.load("cfc")
GIFT = P.load("foreign_gift")


def _ids(c):
    return c["이름"]


# ── CFC ──────────────────────────────────────────────────────────────
# 요건 항목은 '해당'이 갖춤, 적용 배제 항목은 '해당 없음'이 갖춤(배제되지 않음). 예외적 적용·수동소득은 '해당'이면 다시 적용.
CFC_RULES = {"저세율": {"해당"}, "특수관계": {"해당"}, "10% 보유": {"해당"},
             "소액 배제": {"해당 없음"}, "해외지주회사": {"해당 없음"}, "고정시설·실제 사업": {"해당 없음"},
             "예외적 적용(주된 사업)": {"해당"}, "예외적 적용(업종)": {"해당"}, "수동소득": {"해당"}}


def _cfc_law(case):
    """세법 MCP 판정 → '전부'(배당간주) | '수동소득'(그 소득만) | '배제'(특정외국법인이나 적용 배제) | '아님'(특정외국법인 아님) | '?'."""
    r = P.read(case, CFC_RULES)
    req = [r[k] for k in ("저세율", "특수관계", "10% 보유")]
    if "no" in req:
        return "아님"
    if "?" in req:
        return "?"
    if r.get("소액 배제") == "no" or r.get("해외지주회사") == "no":
        return "배제"
    if r.get("고정시설·실제 사업") == "no":            # 고정시설·실제 사업으로 빠졌으나
        if "ok" in (r.get("예외적 적용(주된 사업)"), r.get("예외적 적용(업종)")):
            return "전부"
        return "수동소득" if r.get("수동소득") == "ok" else "배제"
    return "?" if "?" in r.values() else "전부"


def _cfc_call(case, **extra):
    i = case["입력"]
    income = i["actual_income"]
    filled = {"pretax_incomes": [income], "taxes_paid": [round(income * i["burden_ratio"])],
              "ownership_chains": [[i["ownership_with_related_ratio"]]],
              "distributable": {"unappropriated_retained_earnings": 3_000_000_000}}
    assert set(case["채울 인자"]) <= set(filled) | {"filing_date"}
    return call_raw("cfc_deemed_dividend", {**case["인자"], **filled, **extra})


@pytest.mark.parametrize("case", CFC, ids=_ids)
def test_cfc_handoff_args_fit_calc_inputs(case):
    assert P.tool_name(case) == "cfc_deemed_dividend"
    P.check_args(case)


@pytest.mark.parametrize("case", [c for c in CFC if _cfc_law(c) != "?"], ids=_ids)
def test_cfc_calc_reaches_same_conclusion(case):
    r = _cfc_call(case)["결과"]
    law = _cfc_law(case)
    if law == "아님":
        assert r["특정외국법인_해당"] is False and r["배당간주_적용"] is False, (case["이름"], r)
    elif law == "배제":
        assert r["특정외국법인_해당"] is True and r["배당간주_적용"] is False, (case["이름"], r)
    else:
        assert r["배당간주_적용"] is True and r["적용방식"] == law and r["배당간주금액"] > 0, (case["이름"], r)


def test_cfc_low_tax_left_to_calc():
    """2022~2026 신고분의 '최고세율 70% 이하'는 세법 MCP가 숫자로 판정하지 않고 넘김 — 계산 MCP가 그해 최고세율로 판정."""
    by = {c["이름"]: c for c in CFC}
    for name, rate in (("2026 신고 부담률 16%(최고세율 70% 기준 — 계산 MCP가 판정)", 1680), ("2022 개시 부담률 16%(최고세율 70% 기준)", 1750),
                       ("2026-12-31 신고 부담률 16%(개정 전 기준)", 1680)):
        c = by[name]
        assert c["판정"]["저세율"] == "확인 필요" and _cfc_law(c) == "?"
        r = _cfc_call(c)["결과"]
        assert r["기준세율_만분율"] == rate and r["배당간주_적용"] is True, (name, r)


def test_cfc_pre_2021_and_missing_burden():
    by = {c["이름"]: c for c in CFC}
    old = by["2020 개시(구 조문, 확인 필요)"]
    assert old["결론"].startswith("확인 필요") and old["인자"]["current_year_income"] == old["입력"]["actual_income"]
    assert "error" not in _cfc_call(old)            # 계산 MCP는 2016~2020 개시분도 구 조문으로 계산
    miss = by["부담률 미입력(확인 필요)"]
    assert miss["판정"]["저세율"] == "확인 필요" and "taxes_paid" in miss["채울 인자"]


# ── 국외 증여 ─────────────────────────────────────────────────────────
GIFT_RULES = {"적용 조문": {"해당"}, "증여자가 거주자": {"충족"}, "수증자가 비거주자": {"충족"}, "국외에 있는 재산": {"충족"},
              "사인증여 아님": {"충족"}, "면제 ① 특수관계인 아님": {"충족"}, "면제 ② 외국 증여세 부과": {"충족"}}
_REQ = ("적용 조문", "증여자가 거주자", "수증자가 비거주자", "국외에 있는 재산", "사인증여 아님")


def _gift_law(case):
    """'있음' | '면제' | '대상 아님' | '?'."""
    r = P.read(case, GIFT_RULES)
    req = [r[k] for k in _REQ if k in r]
    if "no" in req:
        return "대상 아님"
    if "?" in req or len(req) < len(_REQ):
        return "?"
    ex = [r.get("면제 ① 특수관계인 아님"), r.get("면제 ② 외국 증여세 부과")]
    if "no" in ex:
        return "있음"
    return "면제" if ex == ["ok", "ok"] else "?"


def _gift_args(case):
    """세법 MCP가 넘긴 인자 — 넘기지 않은 경우(2021~2022 증여, 아래)는 같은 사실로 채움."""
    if case["인자"]:
        return case["인자"]
    i = case["입력"]
    keys = ("gift_date", "relation", "gift_value", "recipient_minor", "generation_skip", "foreign_tax_paid", "foreign_tax_base")
    return {**{k: i[k] for k in keys if k in i}, "exempt": _gift_law(case) == "면제"}


@pytest.mark.parametrize("case", [c for c in GIFT if c["도구"]], ids=_ids)
def test_gift_handoff_args_fit_calc_inputs(case):
    P.check_args(case)


@pytest.mark.parametrize("case", [c for c in GIFT if _gift_law(c) in ("있음", "면제") and not c["채울 인자"]], ids=_ids)
def test_gift_calc_reaches_same_conclusion(case):
    if case["도구"]:
        assert P.tool_name(case) == "foreign_gift_tax"
    r = call_raw("foreign_gift_tax", _gift_args(case))
    d = case["입력"]["gift_date"]
    if d < "2021-01-01":                          # 구 제21조 — 계산 MCP도 계산하지 않음
        assert "확인 필요" in r["문제"][0]
        return
    if d < "2021-02-17" and case["입력"].get("foreign_tax_paid"):
        assert "시행령 제72조" in r["문제"][0]     # 그때 시행령 대조 전 — 외국납부세액공제만 확인 필요
        return
    assert "error" not in r, (case["이름"], r)
    want = {"있음": "있음(증여자)", "면제": "면제"}[_gift_law(case)]
    assert r["결과"]["납세의무"] == want, (case["이름"], r["결과"]["납세의무"])


def test_gift_2021_2022_calc_ahead_of_law_mcp():
    """세법 MCP 0.73.0은 2021~2022 증여분에 '계산 MCP는 2023년 증여분부터'라며 인자를 넘기지 않음 — 계산 MCP는 0.107.0부터 계산함.
    세법 MCP가 인자를 넘기게 되면 고정본을 다시 만들고 이 시험의 기대도 바꾼다."""
    lag = [c for c in GIFT if "2021-01-01" <= c["입력"]["gift_date"] < "2023-01-01" and _gift_law(c) == "있음"]
    assert lag and all(not c["도구"] and "2023년 증여분부터" in c["결론"] for c in lag)


def test_gift_routes_to_other_calc_tools():
    by = {c["이름"]: c for c in GIFT}
    dom = by["국내 재산(비거주자 수증)"]
    assert _gift_law(dom) == "대상 아님" and P.tool_name(dom) == "nonresident_inheritance_gift"
    r = call_raw("nonresident_inheritance_gift", dom["인자"])
    assert "error" not in r, r
    res = by["수증자 거주자"]
    assert _gift_law(res) == "대상 아님" and P.tool_name(res) == "gift_tax" and P.tool_name(res) in P.CONTRACT
    for name in ("면제(특수관계 없음·외국 증여세 부과)", "증여자 비거주자", "사인증여"):
        assert not by[name]["도구"] and _gift_law(by[name]) in ("면제", "대상 아님")


def test_gift_unsettled_cases():
    by = {c["이름"]: c for c in GIFT}
    assert _gift_law(by["거주 여부 미입력(확인 필요)"]) == "?" and not by["거주 여부 미입력(확인 필요)"]["도구"]
    miss = by["금액 미입력"]
    assert miss["채울 인자"] == ["gift_value"]
    with pytest.raises(ToolError) as e:
        call_raw("foreign_gift_tax", miss["인자"])
    assert "gift_value" in str(e.value)


def test_every_judgement_name_has_a_rule():
    for c in CFC:
        P.read(c, CFC_RULES)
    for c in GIFT:
        P.read(c, GIFT_RULES)


def test_cfc_filing_date_edge_2027():
    by = {c["이름"]: c for c in CFC}
    assert _cfc_law(by["2027-01-01 신고 부담률 16%(15% 미만 기준)"]) == "아님"
    assert _cfc_call(by["2027-01-01 신고 부담률 16%(15% 미만 기준)"])["결과"]["기준세율_만분율"] == 1500
