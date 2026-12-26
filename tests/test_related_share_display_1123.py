"""특수관계 거래 비중 — 수익·비용 합산 ÷ 매출 25% 이상은 기본으로 뺌(해외 통례, 법령 기준 아님, 되살릴 수 있음), 늘 숫자로 표시. 가상 회사.
Claude 작성(2026-11-23, 2026-12-25·12-26 고침).

2026-12-26 결정: 특수관계 수익(매출 + 그 밖의 수익)과 비용(매입 + 외주비·지급수수료·로열티 등 그 밖의 비용)을 모두 더해 매출로 나눈 값으로 보고,
기본 문턱은 25%(해외 통례 — 인도 판례: 특수관계 거래 필터 문턱 15% 또는 25%(비교대상 수에 따라) — 예: U.L. India v. Dy. CIT, ITAT 방갈로르, (2022) 96 ITR 191 수록, 판례 요약으로만 확인). OECD 지침에는 숫자 문턱이 없고 국내 관행은 확인하지 못했다고 결과에 적는다.
시행령 제2조②3호 다목의 50%는 실질 지배 신호로 표시만 한다. 기준을 끄려면 null, 다른 값을 주면 그 값.
"""
from korean_tax_calc_mcp.engine import calc_tp_screen as T
from korean_tax_calc_mcp.engine.kr_comparables import compare as P
from korean_tax_calc_mcp.engine.kr_comparables.schema import empty_profile, value

YEARS = [2022, 2023, 2024]
NONE_OTHER = {"related_party_revenue": 0, "related_party_purchase": 0, "related_party_other_expense": 0}   # 세 갈래를 다 읽었고 거래 없음


def _rows(cid, name, om=0.05, **extra):
    return [{"company_id": cid, "company_name": name, "country": "KR", "industry_code": "46539", "currency": "KRW", "year": y,
             "revenue": 1000, "cogs": 800, "operating_profit": 1000 * om, "total_assets": 800, "max_shareholder_pct": 10, **extra} for y in YEARS]


def _run(rows, screens=None, **kw):
    tp = {"name": "분석대상", "is_resident": True, "years": {y: {"revenue": 100, "operating_profit": 3} for y in YEARS}}
    return T.comparable_screen(rows=rows, tested_party=tp, analysis_years=YEARS, tested_year=2024, screens=screens,
                               multi_year_reason={"code": 1, "text": "경기 변동"}, search_log={"db": "가상"}, **kw)


ROWS = (_rows("A", "가", 0.04, **NONE_OTHER) + _rows("B", "나", 0.05, **NONE_OTHER)
        + _rows("H", "다", 0.06, **{**NONE_OTHER, "related_party_revenue": 600})      # 매출 쪽 60%
        + _rows("Q", "라", 0.07, **{**NONE_OTHER, "related_party_purchase": 480})     # 비용 쪽 48%(매입 ÷ 매출원가는 60%)
        + _rows("N", "마", 0.08))                                                     # 자료 없음
# 조문 MCP '넘길 값'의 screens(특수관계 기준 없음 — 기본값을 씀)
NEW_LAW_SCREENS = {"independence_pct": 25, "independence_bvd_reject": ["C", "D", "U"], "loss_years": 2, "crisis_exception": False,
                   "rnd_max": 0.03, "adv_max": 0.05, "segment_min": 0.75, "size_min": None, "size_max": None, "outlier_k": 1.5}


def _mx(r):
    return {m["company_id"]: m for m in r["탈락_매트릭스"]}


def test_default_excludes_at_25_combined_with_basis_and_revival():
    for screens in (None, NEW_LAW_SCREENS):
        r = _run(ROWS, screens)
        m = _mx(r)
        assert r["결과"]["최종_수"] == 3 and all(m[c]["최종"] == "선정" for c in "ABN")
        assert m["H"]["S9c"].startswith("탈락") and m["Q"]["S9c"].startswith("탈락")
        for why in (m["H"]["S9c"], m["Q"]["S9c"]):
            assert "해외 통례" in why and "인도 판례" in why and "법령 기준이 아님" in why and "숫자 문턱이 없고" in why and "국내 관행은 확인하지 못함" in why and "accept" in why
        assert "매출 쪽 60.0%" in m["H"]["S9c"] and "비용 쪽 48.0%" in m["Q"]["S9c"]       # 어느 항목이 몇 %인지
        assert m["H"]["S9"].startswith("표시") and "실질 지배 신호" in m["H"]["S9"] and m["Q"]["S9b"].startswith("표시")   # 한쪽 50% 이상 — 표시만
        assert m["A"]["S9c"].startswith("통과") and m["N"]["S9c"].startswith("미확인") and m["N"]["칸"].startswith("미확인")   # 자료가 없으면 통과가 아니라 미확인
        out = {x["company_id"]: x for x in r["결과"]["제외_회사"]}
        assert set(out) == {"H", "Q"} and "accept" in out["H"]["되살리려면"]
    assert T.DEFAULT_SCREENS["related_total_max"] == 0.25 and T.DEFAULT_SCREENS["related_max"] is None and T.DEFAULT_SCREENS["related_purchase_max"] is None
    back = _run(ROWS + _rows("H2", "사", 0.03, **{**NONE_OTHER, "related_party_revenue": 700}), None,
                manual_decisions=[{"company_id": "H", "decision": "accept", "reason": "특수관계 매출은 제3자 가격 그대로(계약서 확인)"}])
    m = _mx(back)
    assert m["H"]["최종"] == "선정" and m["H"]["S9c"].startswith("통과(수동 채택)") and m["H2"]["S9c"].startswith("탈락") and back["결과"]["최종_수"] == 4
    assert any("되살림" in y["알림"] for y in back["결과"]["같은_잣대_점검"])                # 같은 사유로 뺀 회사가 있는데 되살렸음을 알림
    off = _run(ROWS, {"related_total_max": None})
    assert off["결과"]["최종_수"] == 5 and _mx(off)["H"]["S9c"].startswith("건너뜀")
    edge = _mx(_run(ROWS + _rows("E", "바", 0.09, **{**NONE_OTHER, "related_party_revenue": 100, "related_party_purchase": 150})
                    + _rows("E2", "아", 0.09, **{**NONE_OTHER, "related_party_revenue": 100, "related_party_purchase": 149})))
    assert edge["E"]["S9c"].startswith("탈락") and "합산 25.0%" in edge["E"]["S9c"] and "≥ 25%" in edge["E"]["S9c"]   # 25% '이상'
    assert edge["E2"]["S9c"].startswith("통과")
    assert "error" in _run(ROWS, {"related_total_max": 0}) and "error" in _run(ROWS, {"related_total_max": 3})
    assert "error" not in _run(ROWS, {"related_total_max": 0.15})


def test_service_fees_count_as_related_cost():
    """외주비·지급수수료 같은 용역 대가도 특수관계 비용 — 매입 줄이 없어도 합산에 들어감. 수익인지 비용인지 모르는 거래는 합산에만."""
    rows = ROWS + (_rows("F", "수수료", 0.05, related_party_revenue=0, related_party_purchase=0, related_party_other_expense=260)
                   + _rows("U", "방향 모름", 0.05, related_party_revenue=0, related_party_purchase=0, related_party_other=300)
                   + _rows("I", "그 밖의 수익", 0.05, related_party_revenue=100, related_party_purchase=0, related_party_other_income=200))
    m = _mx(_run(rows))
    assert m["F"]["S9c"].startswith("탈락") and "비용 쪽 26.0%" in m["F"]["S9c"]
    assert m["U"]["S9c"].startswith("탈락") and "방향 모름 30.0%" in m["U"]["S9c"] and "합산 30.0%" in m["U"]["S9c"]
    assert m["I"]["S9c"].startswith("탈락") and "매출 쪽 30.0%" in m["I"]["S9c"]
    assert m["F"]["특수관계_비용쪽%"] == 26.0 and m["F"]["특수관계_합산%"] == 26.0 and m["U"]["특수관계_수익비용_방향모름%"] == 30.0


def test_unknown_part_lower_bound_excludes_only_when_already_over():
    """한 갈래라도 모르면 아는 것만 더한 하한이 문턱 이상일 때만 빼고, 아니면 미확인 — 빠진 갈래를 막는 사유로."""
    rows = ROWS + _rows("K", "하한 넘음", 0.05, related_party_revenue=300) + _rows("L", "하한 낮음", 0.05, related_party_revenue=100, related_party_purchase=50)
    r = _run(rows)
    m = _mx(r)
    assert m["K"]["S9c"].startswith("탈락") and "하한" in m["K"]["S9c"] and "그 밖의 수익·비용" in m["K"]["S9c"]
    assert m["L"]["S9c"].startswith("미확인") and "합산 15.0%" in m["L"]["S9c"] and m["L"]["특수관계_합산_빠진_갈래"] == ["특수관계 그 밖의 수익·비용"]
    unc = {x["company_id"]: x for x in r["결과"]["미확인_회사"]}
    rel = lambda c: [b for b in unc[c]["막는_사유"] if b["기준"] == "S9c"]
    assert [b["사유"] for b in rel("L")] == ["특수관계 그 밖의 수익·비용"] and "외주비" in rel("L")[0]["받으면_풀리는_것"]
    assert [b["사유"] for b in rel("N")] == ["특수관계 매출", "특수관계 매입", "특수관계 그 밖의 수익·비용"]


def test_shares_always_shown_as_numbers():
    r = _run(ROWS, {**NEW_LAW_SCREENS, "related_total_max": None})
    m = _mx(r)
    assert m["H"]["특수관계_매출%"] == 60.0 and m["H"]["특수관계_매입%"] == 0.0 and m["H"]["특수관계_합산%"] == 60.0 and m["H"]["특수관계_매출쪽%"] == 60.0
    assert m["Q"]["특수관계_매입%"] == 60.0 and m["Q"]["특수관계_비용쪽%"] == 48.0 and m["Q"]["특수관계_합산%"] == 48.0
    assert m["N"]["특수관계_매출%"] is None and m["N"]["특수관계_합산%"] is None and len(m["N"]["특수관계_합산_빠진_갈래"]) == 3
    fin = {x["company_id"]: x for x in r["최종_비교대상"]}
    assert fin["H"]["특수관계_합산%"] == 60.0 and fin["Q"]["특수관계_비용쪽%"] == 48.0


def test_explicit_cap_still_excludes_backward_compatible():
    """옛 조문 MCP가 related_max·related_purchase_max를 넘기면 그 값으로도 탈락 — 오류 없이(합산 25%와 함께)."""
    r = _run(ROWS, {**NEW_LAW_SCREENS, "related_max": 0.25, "related_purchase_max": 0.25, "related_total_max": None})
    m = _mx(r)
    assert m["H"]["S9"].startswith("탈락") and m["Q"]["S9b"].startswith("탈락") and r["결과"]["최종_수"] == 3
    assert m["H"]["특수관계_매출%"] == 60.0                  # 탈락해도 숫자는 표시
    crit = {c["기준"]: c for c in r["보고서_부록"]["탐색_조건"]["적용_기준"]}
    assert crit["S9 특수관계 매출 상한"]["입력"] == "사용자 입력" and "사용자 기준" in crit["S9 특수관계 매출 상한"]["성격"]
    assert "사용자 입력 기준" in m["H"]["S9"]
    crit = {c["기준"]: c for c in _run(ROWS, NEW_LAW_SCREENS)["보고서_부록"]["탐색_조건"]["적용_기준"]}
    c = crit["S9c 특수관계 (수익+비용) 합산/매출 상한"]
    assert c["값"] == 0.25 and c["입력"].startswith("기본값 25%") and "해외 통례" in c["성격"]
    assert crit["S9 특수관계 매출 상한"]["값"] == "꺼짐"


def _prof(cid, rs=None, rp=None, amounts=None):
    p = empty_profile(company_id=cid, company_name=cid)
    p.update({"main_category": value("merchandise"), "main_share": value(0.9), "inv_to_sales": value(0.15), "ppe_ratio": value(0.05),
              "raw_material_inv": value(False)})
    if rs is not None:
        p["related_sales_ratio"] = value(rs)
    if rp is not None:
        p["related_purchase_ratio"] = value(rp)
    if amounts is not None:
        p["related_amounts"] = value(amounts)
    return p


TESTED = {"main_category": "merchandise", "main_share": 0.9, "inventory_basis": "ratio", "inv_to_sales": 0.15, "ppe_ratio": 0.05}
NEW_LAW_RULES = {"mix_max_diff": 0.2, "ratio_low": 0.5, "ratio_high": 2.0, "ppe_abs_tol": 0.05, "rnd_abs_tol": 0.01, "advert_abs_tol": 0.01,
                 "coverage_min": 0.8, "coverage_max": 1.2, "independence_legal_pct": 50.0, "control_dependence": 0.5, "related_total_max": 0.25,
                 "unknown_review_count": 3, "mix_unverified_review": 0.1}


def test_profile_table_shows_shares_and_combined_lower_bound():
    out = P.run_tool(TESTED, [_prof("저", 0.1, 0.2), _prof("매출", 0.3), _prof("매입", 0.05, 0.6), _prof("금액", 0.05, 0.6, {"매출액": 1000, "특수관계 매출": 50, "특수관계 매입": 480}),
                              _prof("없음")], NEW_LAW_RULES)
    t = {r["company_id"]: r for r in out["결과"]["비교표"]}
    assert t["저"]["특수관계_거래_비중"]["매출"] == 0.1 and t["저"]["특수관계_거래_비중"]["매입"] == 0.2 and t["저"]["특수관계_거래_비중"]["합산_하한"] == 0.1
    assert not any(x.startswith(("[C2]", "[C3]", "[I2]")) for x in t["저"]["사유"])          # 문턱 아래 — 숫자만
    assert t["없음"]["특수관계_거래_비중"]["매출"] is None
    assert t["매출"]["종합"] == "제외 후보" and any(x.startswith("[C3]") and "해외 통례" in x and "하한" in x for x in t["매출"]["사유"])
    assert t["매입"]["종합"] != "제외 후보" and any(x.startswith("[C2]") and "실질 지배 신호" in x for x in t["매입"]["표시"])   # ÷ 매출원가 60% — 표시만
    assert t["금액"]["종합"] == "제외 후보" and t["금액"]["특수관계_거래_비중"]["합산_하한"] == 0.53
    assert {x["company_id"] for x in out["결과"]["되살릴_수_있는_제외"]} == {"매출", "금액"}
    off = P.run_tool(TESTED, [_prof("매출", 0.3)], {**NEW_LAW_RULES, "related_total_max": None})
    assert off["결과"]["비교표"][0]["종합"] != "제외 후보"


def test_old_handoff_keys_still_accepted():
    """옛 조문 MCP 이름(related_sales_review·related_purchase_review)도 받음 — 배포 순서와 상관없이 오류 없음."""
    out = P.run_tool(TESTED, [_prof("가", 0.2)], {**NEW_LAW_RULES, "related_sales_review": 0.15, "related_purchase_review": 0.25})
    row = out["결과"]["비교표"][0]
    assert row["종합"] == "사람 확인" and any("[I2]" in x and "입력한 검토선" in x for x in row["사유"])


def test_india_case_named_and_unknown_side_not_zero():
    # 인도 판례 대표 사건(재판소·연도)을 결과 문구에 — 실무자가 근거를 바로 찾게
    for txt in (T.REL_TOTAL_BASIS, P.REL_TOTAL_BASIS):          # 사건은 15%/25% 문턱의 예 — 판례 요약으로만 확인, 합산은 2차 요약뿐
        assert "U.L. India" in txt and "ITAT" in txt and "96 ITR 191 수록" in txt and "결정문 원문은 보지 못함" in txt and "2차 요약에서만" in txt and "합산 15%" not in txt
    # 특수관계 매출을 모르는데 매출 쪽에 더한 것이 0이면 '매출 쪽 0.0%'가 아니라 모름
    yd = {2024: {"revenue": 1000, "operating_profit": 10, "related_party_purchase": 300, "related_party_other_expense": 10, "related_party_other_income": 0}}
    t = T._rel_total(yd, [2024])
    assert t["매출쪽"] is None and "특수관계 매출" in t["빠진"] and abs(t["합산"] - 0.31) < 1e-9 and abs(t["비용쪽"] - 0.31) < 1e-9
    assert "매출 쪽 모름" in T._rel_total_txt(t) and "0.0%" not in T._rel_total_txt(t)
    sh = T._related_shares(yd, [2024])                           # 탈락_매트릭스에 실리는 값도 null
    assert sh["특수관계_매출쪽%"] is None and sh["특수관계_비용쪽%"] == 31.0 and sh["특수관계_합산%"] == 31.0
    yd[2024]["related_party_other_income"] = 20
    assert abs(T._rel_total(yd, [2024])["매출쪽"] - 0.02) < 1e-9
