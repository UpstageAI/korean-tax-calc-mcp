"""tp_comparable_screen — 확인됨·미확인·제외 세 칸, 범위 두 줄, 못 한 검사, 제조·유통 가르기. 가상 회사. Claude 작성(2026-12-25).

배경: 탈락만 아니면 '선정'으로 내서, 자료가 없어 못 해 본 검사(건너뜀)와 사람이 확인할 신호(검토 필요)가 통과와 섞였다.
제조·유통 가르기는 매출 구성 자료가 없으면 조용히 건너뛰었다. 지분 50% 이상은 개인 소유까지 무조건 탈락했다."""
import json

from korean_tax_calc_mcp import server as S
from korean_tax_calc_mcp.engine import calc_tp_screen as T

YEARS = [2022, 2023, 2024]
FULL = {"cogs": 800, "related_party_revenue": 0, "related_party_purchase": 0, "related_party_other_expense": 0, "max_shareholder_pct": 10, "qualitative_review": "포함"}


def _rows(cid, name, om=0.05, **extra):
    return [{"company_id": cid, "company_name": name, "country": "KR", "industry_code": "46539", "currency": "KRW", "year": y,
             "revenue": 1000, "operating_profit": 1000 * om, "total_assets": 800, **extra} for y in YEARS]


def _dist(cid, name, om, **extra):
    return _rows(cid, name, om, **{**FULL, "share_merchandise": 0.9, "share_product": 0.1, "share_service": 0.0, **extra})


def run(rows, screens=None, function="유통", **kw):
    tp = {"name": "분석대상", "is_resident": True, "years": {y: {"revenue": 100, "operating_profit": 3} for y in YEARS}}
    if function:
        tp["function"] = function
    a = dict(rows=rows, tested_party=tp, analysis_years=YEARS, tested_year=2024, screens=screens,
             multi_year_reason={"code": 1, "text": "경기 변동"}, search_log={"db": "가상"},
             internal_comparable={"checked": True, "result": "특수관계 없는 자에게 판 같은 제품 거래 없음"})
    a.update(kw)
    return T.comparable_screen(**a)


def _mx(r):
    return {m["company_id"]: m for m in r["탈락_매트릭스"]}


GOOD = _dist("A", "가", 0.02) + _dist("B", "나", 0.04) + _dist("C", "다", 0.06)


def test_three_bins_and_two_range_lines():
    rows = (GOOD + _rows("M", "제조사", 0.20, **{**FULL, "share_product": 0.95, "share_merchandise": 0.05, "share_service": 0.0})   # 제조 — 제외
            + _dist("U", "특수관계 자료 없음", 0.10, related_party_revenue=None, related_party_purchase=None)                      # 미확인
            + _dist("Q", "정성 검토가 사람 확인", 0.12, qualitative_review="사람 확인", review_questions="판매채널(도매·소매)"))      # 미확인
    r = run(rows)
    res = r["결과"]
    assert res["세_칸"] == {"확인됨": 3, "미확인": 2, "제외": 1} and res["최종_수"] == 5 and res["확인됨_수"] == 3
    m = _mx(r)
    assert [m[c]["칸"] for c in "ABC"] == ["확인됨"] * 3 and m["M"]["칸"] == "제외" and m["U"]["칸"] == "미확인(S9c)" and m["Q"]["칸"] == "미확인(S0b)"
    assert m["M"]["S0"].startswith("탈락") and "후보 제조" in m["M"]["S0"] and "분석대상 유통" in m["M"]["S0"]
    two = res["범위_두_줄"]
    assert two["확인됨만"]["n"] == 3 and two["미확인 포함"]["n"] == 5
    assert two["확인됨만"]["제3사분위%"] < two["미확인 포함"]["제3사분위%"]              # 미확인 회사가 범위를 넓힘 — 두 줄이 따로 보임
    assert res["범위"]["n"] == 5 and res["범위"]["대상"].startswith("미확인 포함")
    ask = {x["company_id"]: x for x in res["미확인_회사"]}
    assert set(ask) == {"U", "Q"} and any("특수관계 매출" in q and "얼마인지" in q for q in ask["U"]["물을_것"]) and any("판매채널" in q for q in ask["Q"]["물을_것"])
    assert [x["company_id"] for x in res["확인됨_회사"]] == ["A", "B", "C"]
    out = res["제외_회사"]
    assert [x["company_id"] for x in out] == ["M"] and "accept" in out[0]["되살리려면"]
    assert r["arm_length_range_입력"]["대상_안내"] == "확인됨만" and len(r["arm_length_range_입력"]["comparables"]) == 3
    assert "확인됨 3개, 미확인 2개, 제외 1개" in r["판단"][0]["결론"] and "확인됨만 3개" in r["판단"][1]["결론"]
    assert res["못_한_검사"] == ["특수관계 거래 합산을 못 본 후보 1곳(남긴 5곳 가운데) — 모르는 갈래(특수관계 매출 1곳, 특수관계 매입 1곳)가 있어 독립성을 확인하지 못함"]   # 이미 뺀 회사(M)는 세지 않음
    assert list(res)[:2] == ["확인_요약", "못_한_검사"]                                                  # 결과 맨 위


def test_function_split_is_never_silently_skipped():
    """매출 구성 자료가 없거나 분석대상 기능을 안 넣으면 건너뛰지 않고 미확인 + 맨 위에 '못 함'."""
    r = run(GOOD, function=None)
    assert r["결과"]["세_칸"] == {"확인됨": 0, "미확인": 3, "제외": 0}
    assert r["결과"]["못_한_검사"][0].startswith("제조·유통 가르기 못 함 — 분석대상 기능")
    assert all(m["S0"].startswith("미확인") for m in r["탈락_매트릭스"])
    assert r["arm_length_range_입력"]["대상_안내"].startswith("미확인 포함(잠정)")
    assert r["결과"]["범위_두_줄"]["확인됨만"] == {"n": 0, "범위": "비교대상 둘 미만 — 산정하지 않음(시행령 제15조⑤)"}
    rows = GOOD + _rows("N", "매출 구성 없음", 0.05, **FULL) + _rows("X", "혼합", 0.05, **{**FULL, "share_product": 0.4, "share_merchandise": 0.3, "share_service": 0.3})
    r = run(rows)
    m = _mx(r)
    assert m["N"]["S0"].startswith("미확인") and "매출 구성 자료 없음" in m["N"]["S0"] and m["X"]["S0"].startswith("미확인") and "50% 미만" in m["X"]["S0"]
    assert r["결과"]["못_한_검사"][0].startswith("제조·유통 가르기 못 한 후보 2곳(남긴 5곳 가운데)")
    given = _mx(run(GOOD + _rows("G", "입력", 0.05, **{**FULL, "function_major": "도매", "function_basis": "상품 비율 90%"})))
    assert given["G"]["S0"] == "통과"                                                   # 도매·소매·판매는 유통으로 읽음
    assert "error" in run(GOOD, function="무역") and "error" in run(GOOD + _rows("Z", "잘못", **{**FULL, "function_major": "무역"}))
    seg = _mx(run(GOOD + _dist("L", "상품 60%", 0.05, share_merchandise=0.6, share_product=0.4), {"segment_min": 0.75}))
    assert seg["L"]["S10"].startswith("탈락") and "60%" in seg["L"]["S10"] and seg["A"]["S10"] == "통과"     # 부문 비중을 안 넣으면 매출 구성에서


def test_missing_review_and_internal_comparable_are_reported_on_top():
    rows = [dict(x, qualitative_review=None) for x in GOOD]
    r = run(rows, internal_comparable=None, multi_year_reason=None)
    top = r["결과"]["못_한_검사"]
    assert any(t.startswith("기능·품목 정성 검토 결과가 없는 후보 3곳(남긴 3곳 가운데)") for t in top)
    assert any(t.startswith("내부 비교대상 확인 여부 입력 없음") and "제7조①4호" in t for t in top)
    assert any(t.startswith("다년도 자료를 쓰는 사유 없음") and "제9조" in t for t in top)
    assert r["결과"]["세_칸"]["확인됨"] == 0 and all(m["칸"] == "미확인(S0b)" for m in r["탈락_매트릭스"])
    no = run(GOOD, internal_comparable={"checked": False, "result": "제3자 판매 자료를 아직 받지 못함"})
    assert any(t.startswith("내부 비교대상을 확인하지 않음 — 제3자 판매 자료") for t in no["결과"]["못_한_검사"])
    assert no["결과"]["내부_비교대상"]["checked"] is False
    assert "error" in run(GOOD, internal_comparable={"checked": "예"})
    out = _mx(run(GOOD + _dist("R", "앞 단계 제외", 0.05, qualitative_review="제외 후보", review_questions="품목과 거래단계가 함께 다름")))
    assert out["R"]["S0b"].startswith("탈락") and "품목과 거래단계" in out["R"]["S0b"]
    assert "error" in run(GOOD + _dist("Z", "잘못", 0.05, qualitative_review="보류"))


def test_practice_thresholds_are_signals_by_default():
    rows = GOOD + _dist("R", "연구개발 많음", 0.08, rnd_expense=50) + _dist("N", "연구개발 자료 없음", 0.09) + \
        [dict(x, rnd_expense=0) for x in _dist("Z", "연구개발 없음", 0.03)]
    rows = [dict(x, rnd_expense=x.get("rnd_expense", 0 if x["company_id"] in "ABC" else None)) for x in rows]
    m = _mx(run(rows, {"rnd_max": 0.03}))
    assert m["R"]["S6"].startswith("검토 필요") and "자동 탈락 아님" in m["R"]["S6"] and m["R"]["최종"] == "선정" and m["R"]["칸"] == "미확인(S6)"
    assert m["N"]["S6"].startswith("미확인") and m["Z"]["S6"] == "통과" and m["Z"]["칸"] == "확인됨"
    x = _mx(run(rows, {"rnd_max": 0.03, "practice_action": "exclude"}))
    assert x["R"]["S6"].startswith("탈락") and x["R"]["칸"] == "제외"
    assert "error" in run(rows, {"practice_action": "drop"})
    crit = {c["기준"]: c for c in run(rows, {"rnd_max": 0.03})["보고서_부록"]["탐색_조건"]["적용_기준"]}
    assert crit["관행 기준에 걸렸을 때"]["값"] == "flag" and "확인 신호" in crit["S6 연구개발비/매출 상한"]["성격"]


def test_manual_accept_confirms_and_reject_excludes():
    rows = GOOD + _dist("U", "특수관계 자료 없음", 0.10, related_party_revenue=None, related_party_purchase=None)
    r = run(rows, manual_decisions=[{"company_id": "U", "decision": "accept", "reason": "감사보고서 주석에서 특수관계자 거래 없음 확인"}])
    m = _mx(r)
    assert m["U"]["칸"] == "확인됨" and m["U"]["S9c"].startswith("통과(수동 확인)") and "사람 확인: 감사보고서" in m["U"]["S9c"]
    assert r["결과"]["세_칸"] == {"확인됨": 4, "미확인": 0, "제외": 0} and r["결과"]["못_한_검사"] == []
    r = run(rows, manual_decisions=[{"company_id": "U", "decision": "reject", "reason": "특수관계 매입이 대부분"}])
    assert _mx(r)["U"]["칸"] == "제외" and r["결과"]["세_칸"] == {"확인됨": 3, "미확인": 0, "제외": 1}


def test_same_yardstick_alerts():
    rows = (GOOD + _dist("H", "특수관계 매출 60%", 0.05, related_party_revenue=600)
            + _dist("U", "특수관계 자료 없음", 0.10, related_party_revenue=None, related_party_purchase=None)
            + _dist("L", "손실 한 해", 0.01) + _dist("J", "사람이 뺌", 0.07))
    for x in rows:
        if x["company_id"] == "L" and x["year"] == 2022:
            x["operating_profit"] = -10
    r = run(rows, manual_decisions=[{"company_id": "J", "decision": "reject", "reason": "2022년 영업손실이 커서 제외"}])
    yard = r["결과"]["같은_잣대_점검"]
    blind = [y for y in yard if y["검사"].startswith("S9c ")]
    assert blind and "못 해 봄" in blind[0]["알림"] and blind[0]["남긴_회사"] == ["특수관계 자료 없음"]
    loss = [y for y in yard if "S5" in y["검사"]]
    assert loss and "손실 한 해" in loss[0]["남긴_회사"] and "같은 잣대인지" in loss[0]["알림"]
    clean = run(GOOD)["결과"]["같은_잣대_점검"]
    assert clean == [{"검사": "전체", "알림": "뺀 사유가 남긴 회사에도 있는 경우를 찾지 못함(숫자 기준은 모든 후보에 같은 값으로 적용)"}]


def test_evidence_per_stage_without_case_numbers():
    r = run(GOOD)
    ev = r["결과"]["단계별_근거"]
    by = {e["단계"]: e["근거"] for e in ev["표"]}
    assert "제14조②" in by["S0 기능 대분류"] and "3.46" in by["S0 기능 대분류"]
    assert "해외 통례" in by["S9c 특수관계 거래 합산"] and "법령 기준 아님" in by["S9c 특수관계 거래 합산"] and "숫자 문턱 없음" in by["S9c 특수관계 거래 합산"]
    assert "제2조②3호 다목" in by["S9·S9b 실질 지배 신호"] and "판정에 쓰지 않음" in by["S9·S9b 실질 지배 신호"]
    assert "제7조①4호" in by["내부 비교대상 확인"] and "3.64·3.65" in by["S5 지속 손실"] and "찾지 못함" in by["최종 곳 수"]
    assert "조문 MCP transfer_pricing_cases" in ev["읽는 법"]                           # 판례는 조문 MCP에서(계산 MCP에 판례 번호를 두지 않음)
    assert any("지분율은 확인 신호" in x for x in r["주의"]) and any("목표" in e["근거"] or "수를 맞추려고" in x for e in ev["표"] for x in r["주의"])


def test_server_tool_passes_new_inputs():
    tp = {"name": "분석대상", "is_resident": True, "function": "유통", "years": {y: {"revenue": 100, "operating_profit": 3} for y in YEARS}}
    r = S.tp_comparable_screen(tested_party=tp, analysis_years=YEARS, tested_year=2024, rows=GOOD, multi_year_reason={"code": 1, "text": "경기 변동"},
                               search_log={"db": "가상"}, internal_comparable={"checked": True, "result": "없음"})
    assert r["결과"]["세_칸"] == {"확인됨": 3, "미확인": 0, "제외": 0} and r["결과"]["못_한_검사"] == [] and r["결과"]["내부_비교대상"]["checked"] is True
    two = S.tp_comparable_screen(tested_party=tp, analysis_years=YEARS, tested_year=2024, rows=GOOD[:6])
    assert "error" not in two and two["결과"]["최종_수"] == 2
    one = S.tp_comparable_screen(tested_party=tp, analysis_years=YEARS, tested_year=2024, rows=GOOD[:3])
    assert "둘 미만" in one["error"] and one["세_칸"] == {"확인됨": 1, "미확인": 0, "제외": 0} and "못_한_검사" in one


def test_industry_code_vs_function_warning():
    rows = GOOD + [dict(x, industry_code="2922") for x in _dist("K", "제조 코드", 0.05)] + [dict(x, industry_code="424210", country="US") for x in _dist("F", "외국 코드", 0.05)]
    r = run(rows)
    w = [x for x in r["경고"] if x.startswith("등록 업종이 제조업인 후보 1곳(전체 5곳)")]
    assert w and "45~47" in w[0] and "등록 코드만으로 빼지는 않고" in w[0]
    assert _mx(r)["K"]["S0"] == "통과"                                       # 코드가 제조여도 매출 구성이 유통이면 빼지 않음
    assert not any(x.startswith("등록 업종이") for x in run(GOOD)["경고"])
    assert T._ksic_function("292") == "제조" and T._ksic_function("46539") == "유통" and T._ksic_function("62") is None and T._ksic_function("") is None


def test_qualitative_exclusion_is_flagged_as_judgment():
    r = run(GOOD + _dist("Q", "정성 제외", 0.05, qualitative_review="제외 후보", review_questions="품목이 다름"))
    assert _mx(r)["Q"]["S0b"].startswith("탈락")
    w = [x for x in r["경고"] if x.startswith("앞 단계 정성 검토(품목·거래단계 판정)로 뺀 후보 1곳")]
    assert w and "달라질 수 있음" in w[0] and "accept" in w[0]
    assert not any(x.startswith("앞 단계 정성 검토(품목") for x in run(GOOD)["경고"])


def test_review_fixes_edge_cases():
    """검토에서 나온 경계: 지분 50% 이상도 practice_action=exclude면 탈락, 자기주식 비율은 관행 지분 기준에 쓰지 않음, 매출 구성 일부만 있으면 0으로 치지 않음, 50:50은 혼합."""
    sc = {"practice_action": "exclude", "independence_pct": 25}
    r = run(GOOD + _dist("H", "법인 60", 0.05, max_shareholder_pct=60, owner_kind="법인") + _dist("L", "법인 30", 0.05, max_shareholder_pct=30, owner_kind="법인")
            + _dist("TS", "자기주식 30", 0.05, max_shareholder_pct=30, owner_kind="자기주식"), screens=sc)
    mx = _mx(r)
    assert mx["H"]["S1b"].startswith("탈락") and mx["L"]["S1b"].startswith("탈락")          # 50% 이상이 25~49%보다 느슨하지 않게
    assert mx["TS"]["S1b"].startswith("건너뜀") and mx["TS"]["S1a"].startswith("미확인")
    part = [dict(x, share_product=None, share_merchandise=None, share_service=0.1) for x in _dist("P", "일부", 0.05)]
    half = [dict(x, share_product=0.5, share_merchandise=0.5, share_service=0) for x in _dist("HF", "반반", 0.05)]
    only = [dict(x, share_product=None, share_merchandise=1.0, share_service=None) for x in _dist("O", "상품만", 0.05)]
    mx = _mx(run(GOOD + part + half + only))
    assert mx["P"]["S0"].startswith("미확인") and mx["HF"]["S0"].startswith("미확인") and "50%씩" in mx["HF"]["S0"] and mx["O"]["S0"] == "통과"
    mx = _mx(run(GOOD + part + only, screens={"segment_min": 0.5}))
    assert mx["P"]["S10"].startswith("미확인") and mx["O"]["S10"] == "통과"                # 모르는 칸을 0%로 읽어 빼지 않음
    try:
        bad = run(GOOD, internal_comparable={"checked": True, "result": None})
    except ValueError:
        bad = {"error": "ValueError"}
    assert "error" in bad                                                          # 결과 글이 없으면(None) 받지 않음


# ---------- 판정 갈림 칸 · 표본 민감도 · 넓히는 길 · 연도 상한 ----------
GOOD_IDS = ["A", "B", "C"]
def test_split_judgment_is_its_own_bin():
    """앞 단계 판정을 여러 번 받았는데 제외와 제외 아님이 갈리면 자동으로 넣지도 빼지도 않는다."""
    rows = (GOOD + _dist("SP", "갈림", 0.30, qualitative_review="사람 확인|제외 후보|제외 후보", review_questions="품목 근거 문장 확인")
            + _dist("AO", "모두 제외", 0.05, qualitative_review="제외 후보|제외 후보") + _dist("AK", "포함·확인", 0.05, qualitative_review="포함|사람 확인")
            + _dist("SL", "갈림 글자", 0.05, qualitative_review="판정 갈림"))
    r = run(rows)
    res, mx = r["결과"], _mx(r)
    assert mx["SP"]["S0b"].startswith("판정 갈림") and mx["SP"]["칸"] == "판정 갈림" and mx["SL"]["칸"] == "판정 갈림"
    assert mx["AO"]["S0b"].startswith("탈락") and mx["AK"]["S0b"].startswith("검토 필요")
    assert res["세_칸"]["판정 갈림"] == 2 and res["세_칸"]["제외"] == 1 and sum(res["세_칸"].values()) == res["후보_수"]
    ids = {x["company_id"] for x in res["판정_갈림_회사"]}
    assert ids == {"SP", "SL"} and res["판정_갈림_회사"][-1]["갈린_판정"] == ["사람 확인", "제외 후보", "제외 후보"]
    assert "품목 근거 문장 확인" in res["판정_갈림_회사"][-1]["물을_것"][0]
    two = res["범위_두_줄"]
    assert two["미확인 포함"]["n"] == len(GOOD_IDS) + 1 and two["판정 갈림까지 포함"]["n"] == len(GOOD_IDS) + 3     # 범위에는 넣지 않고 참고 줄만
    assert "SP" not in {x["company_id"] for x in r["최종_비교대상"]}
    assert any(w.startswith("판정 갈림 2곳") for w in r["경고"])
    assert _mx(r)["SP"]["최종"].startswith("판정 갈림") and r["보고서_부록"]["단계별_탈락"][-1]["남음"] == r["결과"]["최종_수"] == len(r["최종_비교대상"])
    assert r["보고서_부록"]["단계별_탈락"][-1]["따로_둠"] == 2
    r2 = run(rows, manual_decisions=[{"company_id": "SP", "decision": "accept", "reason": "원문 확인 — 같은 품목"}, {"company_id": "SL", "decision": "reject", "reason": "원문 확인 — 다른 품목"}])
    assert _mx(r2)["SP"]["칸"] == "확인됨" and _mx(r2)["SL"]["칸"] == "제외" and "판정 갈림" not in r2["결과"]["세_칸"]
    assert "판정 갈림" not in run(GOOD)["결과"]["세_칸"] and "판정 갈림까지 포함" not in run(GOOD)["결과"]["범위_두_줄"]
    bad = run(GOOD + _dist("BD", "틀린 값", 0.05, qualitative_review="포함|몰라"))
    assert "error" in bad and "qualitative_review" in bad["문제"][0]


def test_sample_sensitivity_and_widening_guide():
    r = run(GOOD)["결과"]
    s = r["표본_민감도"]
    assert s["n"] == len(GOOD_IDS) and len(s["표"]) == len(GOOD_IDS) and "숫자 기준은 법령·지침에서 찾지 못함" in s["읽는 법"]
    lo, hi = s["한_곳_빠질_때_중위값%"]
    assert lo <= s["중위값%"] <= hi and abs(s["가장_크게_바꾸는_회사"]["중위값_변화%p"]) == max(abs(x["중위값_변화%p"]) for x in s["표"])
    assert s["결론_뒤집힘"] == bool(s["뒤집는_회사"])
    mid = run(sum((_dist(f"M{i}", f"가운데{i}", om) for i, om in enumerate((0.01, 0.02, 0.03, 0.04, 0.05))), []))["결과"]   # 분석대상 3%가 범위 한가운데
    assert not mid["표본_민감도"]["결론_뒤집힘"] and "넓히는_길" not in mid and mid["범위_판정"].startswith("산정")   # 확인됨 둘 이상이고 결론이 안 흔들리면 안내하지 않음
    assert s["결론_뒤집힘"] and "넓히는_길" in r and r["범위_판정"].startswith("잠정")                                # 분석대상이 사분위 경계에 걸린 묶음은 한 곳만 빠져도 뒤집힘
    two = run([x for x in GOOD if x["company_id"] in GOOD_IDS[:2]])["결과"]
    assert two["표본_민감도"]["n"] == 2 and two["표본_민감도"]["결론_뒤집힘"] and "넓히는_길" in two
    w = two["넓히는_길"]
    assert [x["근거"] for x in w["길"]] == ["OECD 지침 3.38", "OECD 지침 3.35·3.38", "OECD 지침 3.38", "시행규칙 제9조, OECD 지침 3.75"]
    assert "정해져 있지 않음" in w["주의"] and "먼저" in w and "미확인_회사" in w["먼저"]
    unc = run([dict(x, related_party_revenue=None, related_party_purchase=None) for x in GOOD])["결과"]     # 확인됨 0 → 안내
    assert unc["세_칸"]["확인됨"] == 0 and "넓히는_길" in unc
    assert unc["범위_판정"].startswith("잠정 — 범위와 범위 안/밖을 단정하지 않음: 확인된 회사가 0곳")
    full = run(GOOD)
    assert full["결과"]["범위_판정"].startswith("산정" if "넓히는_길" not in full["결과"] else "잠정")
    assert full["판단"][1]["결론"].startswith("[잠정") == ("넓히는_길" in full["결과"])
    one = run([x for x in GOOD if x["company_id"] == GOOD_IDS[0]])
    assert "error" in one and "넓히는_길" in one


def test_tested_year_upper_bound_follows_today(monkeypatch):
    import datetime
    from korean_tax_calc_mcp import kst
    monkeypatch.setattr(kst, "today", lambda: datetime.date(2028, 3, 2))
    r = run(GOOD, tested_year=2028)
    assert "error" not in r and any(w.startswith("2028 사업연도 — 근거 조문은 2026년 시행본까지") for w in r["경고"])
    assert "자료 없음" in " ".join(run(GOOD, tested_year=2029)["문제"]) and "error" in run(GOOD, tested_year=2015)


def test_two_tools_answer_differently_is_explained():
    r = run(GOOD)
    assert any("tp_comparability_review는 '사람 확인'으로, 이 도구는 '제외'로" in x for x in r["주의"])
def test_second_review_fixes():
    """두 번째 검토 지적: 비율로 가를 수 없는 분석대상 기능은 탈락이 아니라 미확인, 일부 칸만 있는 50%는 확정하지 않음, 비중 기준은 0~1, 두 줄의 결론이 다르면 알림."""
    r = run(GOOD + [dict(x, function_major="무형자산·플랫폼") for x in _dist("IP", "플랫폼", 0.05)], function="무형자산·플랫폼")
    mx = _mx(r)
    assert mx["A"]["S0"].startswith("미확인") and "function_major" in mx["A"]["S0"] and mx["IP"]["S0"] == "통과"
    half = [dict(x, share_product=0.5, share_merchandise=None, share_service=None) for x in _dist("H5", "제품 50만", 0.05)]
    assert _mx(run(GOOD + half, function="제조"))["H5"]["S0"].startswith("미확인")
    for bad in (50, 1.5, 0, -0.1, True):
        e = run(GOOD, screens={"related_max": bad})
        assert "error" in e and "0보다 크고 1 이하" in e["문제"][0], bad
    assert "error" not in run(GOOD, screens={"related_max": 1}) and "error" not in run(GOOD, screens={"related_max": None})
    rows = GOOD + _dist("U1", "미확인 높음", 0.30, related_party_revenue=None) + _dist("U2", "미확인 높음2", 0.32, related_party_revenue=None) + _dist("U3", "미확인 높음3", 0.34, related_party_revenue=None)
    tp_years = {y: {"revenue": 100, "operating_profit": 20} for y in YEARS}
    r = run(rows, tested_party={"name": "분석대상", "is_resident": True, "function": "유통", "years": tp_years})
    two = r["결과"]["범위_두_줄"]
    assert two["확인됨만"]["범위_안"] != two["미확인 포함"]["범위_안"]
    assert r["경고"][0].startswith("범위 안/밖 결론이 대상에 따라 다름") and "arm_length_range_입력은 확인됨만" in r["경고"][0]
    assert not any(w.startswith("범위 안/밖 결론이 대상에 따라 다름") for w in run(GOOD)["경고"])


def test_revenue_mix_shares_must_be_fractions():
    """매출 구성 비율을 백분율로 넣으면 한쪽 기능으로 굳지 않게 입력 오류로 돌려준다."""
    for bad in ({"share_product": 40, "share_merchandise": None, "share_service": None},
                {"share_product": -0.1, "share_merchandise": 0.9, "share_service": 0.0},
                {"share_product": 0.7, "share_merchandise": 0.6, "share_service": 0.0}):
        e = run(GOOD + [dict(x, **bad) for x in _dist("P", "백분율", 0.05)])
        assert "error" in e and any("0~1 소수" in m for m in e["문제"]), bad
    assert "error" not in run(GOOD + [dict(x, share_product=0.3334, share_merchandise=0.3333, share_service=0.3334) for x in _dist("R", "반올림", 0.05)])



def test_year_after_next_tool_limit_is_not_passed_on(monkeypatch):
    """다음 도구가 아직 받지 않는 해는 arm_length_range 입력에 year를 넣지 않는다 — 그대로 넘겨도 오류가 나지 않게."""
    import datetime
    from korean_tax_calc_mcp.engine import calc_tp

    from korean_tax_calc_mcp import kst
    monkeypatch.setattr(kst, "today", lambda: datetime.date(calc_tp.YEAR_MAX + 1, 3, 1))
    y = calc_tp.YEAR_MAX + 1
    yrs = [y - 2, y - 1, y]
    rows = [dict(x, year=x["year"] + (y - YEARS[-1])) for x in GOOD]
    tp = {"name": "분석대상", "is_resident": True, "function": "유통", "years": {v: {"revenue": 100, "operating_profit": 3} for v in yrs}}
    r = T.comparable_screen(rows=rows, tested_party=tp, analysis_years=yrs, tested_year=y, multi_year_reason={"code": 1, "text": "경기 변동"}, search_log={"db": "가상"})
    a = r["arm_length_range_입력"] if "arm_length_range_입력" in r else r["결과"]["arm_length_range_입력"]
    assert "year" not in a and str(y) in a["year_안내"]


def test_share_and_ownership_units_checked_1225():
    """해당 부문 비중은 0~1 소수, 최대주주 지분율은 0~100 백분율 — 단위가 틀리면 계산하지 않거나(범위 밖) 경고(0과 1 사이 지분율)."""
    base = [{"company_id": f"c{i}", "company_name": f"가상{i}", "year": y, "revenue": 100 + i, "operating_profit": 3 + i, "is_listed": True, "country": "KR", "industry_code": "46539"}
            for i in range(4) for y in (2022, 2023, 2024)]
    tp = {"name": "가상 분석대상", "is_resident": True, "years": {y: {"revenue": 100, "operating_profit": 3} for y in (2022, 2023, 2024)}}
    kw = dict(tested_party=tp, analysis_years=[2022, 2023, 2024], tested_year=2024, multi_year_reason={"code": 1, "text": "가정"})
    bad = [{**r, "relevant_segment_share": 70} if r["company_id"] == "c0" else r for r in base]
    out = T.comparable_screen(rows=bad, **kw)
    assert "error" in out and any("relevant_segment_share는 0~1 소수" in m for m in out["문제"])
    bad = [{**r, "max_shareholder_pct": 120} if r["company_id"] == "c1" else r for r in base]
    out = T.comparable_screen(rows=bad, **kw)
    assert "error" in out and any("max_shareholder_pct는 0~100 백분율" in m for m in out["문제"])
    small = [{**r, "max_shareholder_pct": 0.6} if r["company_id"] == "c2" else r for r in base]
    out = T.comparable_screen(rows=small, **kw)
    assert "error" not in out and any("max_shareholder_pct가 0과 1 사이" in w and "c2" in w for w in out["경고"])
    one = [{**r, "max_shareholder_pct": 1} if r["company_id"] == "c3" else r for r in base]       # 100%를 1로 적은 경우도 알림
    assert any("max_shareholder_pct가 0과 1 사이" in w and "c3" in w for w in T.comparable_screen(rows=one, **kw)["경고"])
    ok = [{**r, "max_shareholder_pct": 60, "relevant_segment_share": 0.7} for r in base]
    out = T.comparable_screen(rows=ok, **kw)
    assert "error" not in out and not any("max_shareholder_pct가 0과 1 사이" in w for w in out["경고"])
    w1 = json.dumps(T.WIDEN, ensure_ascii=False)
    assert "사유를 적으라는 조문은 찾지 못함" in w1 and "제14조①1호가목" in w1 and "사유를 적어 채택(시행령 제15조④)" not in w1


def test_grade_only_independence_and_owner_row_1225():
    """독립성 지표 등급만 켜면 지분율 기준은 쓰지 않는다(설정하지 않은 50%가 같이 켜지지 않음). 주주 종류는 가장 큰 지분율이 적힌 행의 것."""
    base = [{"company_id": f"c{i}", "company_name": f"가상{i}", "year": y, "revenue": 100 + i, "operating_profit": 3 + i, "is_listed": True, "country": "KR", "industry_code": "46539"}
            for i in range(4) for y in (2022, 2023, 2024)]
    tp = {"name": "가상 분석대상", "is_resident": True, "years": {y: {"revenue": 100, "operating_profit": 3} for y in (2022, 2023, 2024)}}
    kw = dict(tested_party=tp, analysis_years=[2022, 2023, 2024], tested_year=2024, multi_year_reason={"code": 1, "text": "가정"})
    rows = [{**r, "max_shareholder_pct": 60, "owner_kind": "개인", "bvd_independence": "A"} if r["company_id"] == "c0" else
            {**r, "max_shareholder_pct": 10, "bvd_independence": "D"} if r["company_id"] == "c1" else r for r in base]
    out = T.comparable_screen(rows=rows, screens={"independence_bvd_reject": ["C", "D"], "practice_action": "exclude"}, **kw)
    m = {x["company_id"]: x for x in out["탈락_매트릭스"]}
    assert m["c0"]["S1b"] == "통과"                                          # 등급 A, 지분 60% 개인 — 지분 기준은 꺼져 있음
    assert m["c1"]["S1b"].startswith("탈락") and "지분 기준은 꺼짐" in m["c1"]["S1b"] and "관행 기준 50%" not in m["c1"]["S1b"]
    rows = [{**r, **({"max_shareholder_pct": 30, "owner_kind": "개인", "owner_name": "가상 개인"} if r["year"] == 2022 else {"max_shareholder_pct": 70, "owner_kind": "법인", "owner_name": "가상 모회사"} if r["year"] == 2023 else {})}
            if r["company_id"] == "c2" else r for r in base]
    out = T.comparable_screen(rows=rows, **kw)
    s1a = {x["company_id"]: x for x in out["탈락_매트릭스"]}["c2"]["S1a"]
    assert s1a.startswith("검토 필요") and "가상 모회사" in s1a and "개인" not in s1a.split("—")[0]                # 70%는 2023년 법인 주주 — 2022년의 개인 주주로 읽지 않음
    # 가장 큰 지분율 행에 주주 종류가 없으면 다른 해의 주주로 채우지 않음 — 같은 지분율 행의 것은 받음
    rows = [{**r, **({"max_shareholder_pct": 70} if r["year"] == 2022 else {"max_shareholder_pct": 30, "owner_kind": "개인", "owner_name": "가상 개인"} if r["year"] == 2023 else {})}
            if r["company_id"] == "c2" else
            {**r, **({"max_shareholder_pct": 70} if r["year"] == 2022 else {"max_shareholder_pct": 70, "owner_kind": "법인", "owner_name": "가상 모회사"} if r["year"] == 2023 else {})}
            if r["company_id"] == "c3" else r for r in base]
    m = {x["company_id"]: x for x in T.comparable_screen(rows=rows, **kw)["탈락_매트릭스"]}
    assert "가상 개인" not in m["c2"]["S1a"] and "구분 모름" in m["c2"]["S1a"] and "가상 모회사" in m["c3"]["S1a"]
    rows = [{**r, "max_shareholder_pct": 80} if r["company_id"] == "c0" else {**r, "max_shareholder_pct": 80, "owner_kind": "자기주식", "bvd_independence": "A"} if r["company_id"] == "c1" else r for r in base]
    m = {x["company_id"]: x for x in T.comparable_screen(rows=rows, screens={"independence_bvd_reject": ["C", "D"]}, **kw)["탈락_매트릭스"]}
    assert m["c0"]["S1b"].startswith("건너뜀") and "등급으로만" in m["c0"]["S1b"] and m["c1"]["S1b"] == "통과"   # 등급이 없으면 건너뜀, 등급 A면 자기주식이어도 통과


def test_unconfirmed_blockers_all_listed_and_sorted_1225():
    """미확인 회사마다 막는 사유를 전부 적고(한 가지만 보이지 않게), 사유마다 무엇을 받으면 풀리는지와 공개 자료에 없는지·있는데 못 읽었는지·사람 판단인지를 나눠 적는다.
    막는 사유가 적은 순으로 줄 세우고, 맨 위 요약에 확인된 곳 수와 까닭 분포를 한 줄로. 칸 수·범위는 그대로."""
    rb = [{"사유": "품목", "상태": "공개 자료에 있으나 불명", "까닭": "품목 서술에 분석대상 제품군 낱말이 없음", "받으면_풀리는_것": "제품별 매출 구성"},
          {"사유": "거래단계", "상태": "공개 자료에 없음(판매 상대가 적힌 문장 0)", "까닭": "판매 상대 서술 없음", "받으면_풀리는_것": "주요 매출처 유형"}]
    base = (GOOD + _dist("U", "특수관계 자료 없음", 0.10, related_party_revenue=None, related_party_purchase=None,
                         data_gaps={"related_party_revenue": "특수관계자 절 못 찾음", "related_party_purchase": "매입 열 못 찾음"}, qualitative_review="사람 확인", review_blockers=rb)
            + _dist("Q", "정성 검토만", 0.12, qualitative_review="사람 확인", review_questions="판매채널(도매·소매)")
            + _dist("V", "자료 까닭 모름", 0.11, related_party_revenue=None))
    res = run(base)["결과"]
    plain = run([{k: v for k, v in r.items() if k not in ("data_gaps", "review_blockers")} for r in base])["결과"]
    assert res["세_칸"] == plain["세_칸"] == {"확인됨": 3, "미확인": 3, "제외": 0} and res["범위_두_줄"] == plain["범위_두_줄"] and res["범위"] == plain["범위"]
    u = res["미확인_회사"]
    assert [x["company_id"] for x in u] == ["V", "Q", "U"] and [x["막는_사유_수"] for x in u] == [1, 1, 4]       # 적은 순, 같으면 지표 순
    by = {x["company_id"]: {b["사유"]: b for b in x["막는_사유"]} for x in u}
    assert set(by["U"]) == {"품목", "거래단계", "특수관계 매출", "특수관계 매입"}
    assert by["U"]["특수관계 매출"]["상태"].startswith("공개 자료에 없음") and by["U"]["특수관계 매입"]["상태"].startswith("공개 자료에 있으나 값을 읽지 못함")
    assert "특수관계자와의 거래" in by["U"]["특수관계 매출"]["받으면_풀리는_것"] and by["U"]["거래단계"]["받으면_풀리는_것"] == "주요 매출처 유형"
    assert by["V"]["특수관계 매출"]["상태"].startswith("받은 자료에 없음") and by["Q"]["기능·품목 정성 검토"]["상태"].startswith("자료는 있음")
    assert all(b["받으면_풀리는_것"] and b["까닭"] for x in u for b in x["막는_사유"])
    top = res["확인_요약"]
    assert top.startswith("받은 자료만으로 확인된 곳 3곳") and "특수관계 매출 2" in top and "한 가지만 풀면 확인됨이 되는 곳 2곳" in top
    assert run(GOOD)["결과"]["확인_요약"] == "받은 자료만으로 확인된 곳 3곳"
    import json as _j
    assert run([{**r, "data_gaps": _j.dumps(r["data_gaps"], ensure_ascii=False)} if r.get("data_gaps") else r for r in base])["결과"]["미확인_회사"][2]["막는_사유"] == u[2]["막는_사유"]


def test_candidate_rows_carry_data_gaps_1225():
    from korean_tax_calc_mcp.engine.kr_comparables import candidates as C
    prof = {"related_sales_ratio": {"value": None, "note": "특수관계자 절 못 찾음"}, "related_purchase_ratio": {"value": 0.1}, "mix_coverage": {"value": None, "note": "매출 하위 행 없음"},
            "owner_pct": {"value": None, "note": "주주 표 못 찾음"}, "max_shareholder_pct": {"value": 30.0}}
    assert C.gap_cells(prof) == {"related_party_revenue": "특수관계자 절 못 찾음", "relevant_segment_share": "매출 하위 행 없음"}


def test_unconfirmed_blockers_review_fixes_1225():
    """검토 반영: 까닭 글에 '없음'이 있다고 공개 자료에 없다고 단정하지 않음, 분석대상 기능이 없어 막힌 곳은 분석대상 입력이 풀리는 것, 사람 판단으로 넣은 곳은 따로 셈, 이름이 같은 사유는 하나로."""
    for note, head in (("합계 행이 둘 이상(당기·전기 묶음 구분 없음) — 사람 확인", "받은 자료에 없음"), ("매출 없음", "받은 자료에 없음"), ("특수관계자 절 못 찾음", "공개 자료에 없음"),
                       ("매출 열 못 찾음", "공개 자료에 있으나 값을 읽지 못함")):
        res = run(GOOD + _dist("U", "자료 없음", 0.10, related_party_revenue=None, data_gaps={"related_party_revenue": note}))["결과"]
        assert res["미확인_회사"][0]["막는_사유"][0]["상태"].startswith(head), note
    res = run(GOOD, function=None)["결과"]
    assert all("tested_party.function" in b["받으면_풀리는_것"] for x in res["미확인_회사"] for b in x["막는_사유"] if b["기준"] == "S0")
    res = run(GOOD + _dist("U", "자료 없음", 0.10, related_party_revenue=None), manual_decisions=[{"company_id": "U", "decision": "accept", "reason": "주석을 직접 확인"}])["결과"]
    assert res["확인_요약"].startswith("받은 자료만으로 확인된 곳 3곳(따로, 사람 판단으로 확인됨에 넣은 곳 1곳)")
    res = run(GOOD + _dist("P", "법인 지배주주", 0.10, max_shareholder_pct=80, owner_kind="법인", related_party_revenue=None, related_party_purchase=None),
              screens={"independence_pct": 50, "related_max": None, "related_purchase_max": None, "related_total_max": None})["결과"]
    p = res["미확인_회사"][0]
    assert p["막는_사유_수"] == 1 and p["막는_사유"][0]["기준"] == "S1a·S1b" and "한 가지만 풀면 확인됨이 되는 곳 1곳" in res["확인_요약"]
    rb = [{"사유": "품목"}]
    res = run(GOOD + _dist("Q", "정성", 0.12, qualitative_review="사람 확인", review_questions="품목 확인", review_blockers=rb))["결과"]
    assert res["미확인_회사"][0]["막는_사유"][0]["까닭"]
    # 재검토 반영: 자료만으로 통과한 회사에 단 accept는 사람 판단으로 세지 않음, 앞 단계 사유 이름이 스크린 이름과 같으면 하나로
    assert run(GOOD, manual_decisions=[{"company_id": "A", "decision": "accept", "reason": "중복 확인"}])["결과"]["확인_요약"] == "받은 자료만으로 확인된 곳 3곳"
    res = run(GOOD + _dist("U", "겹침", 0.10, related_party_revenue=None, qualitative_review="사람 확인", review_blockers=[{"사유": "특수관계 매출", "까닭": "앞 단계"}]))["결과"]
    u = res["미확인_회사"][0]
    assert u["막는_사유_수"] == 1 and u["막는_사유"][0]["기준"] == "S0b·S9c" and "특수관계 매출 1" in res["확인_요약"]
    assert run(GOOD, function=None)["결과"]["미확인_회사"][0]["막는_사유"][0]["상태"] == "분석대상 입력에 없음"
