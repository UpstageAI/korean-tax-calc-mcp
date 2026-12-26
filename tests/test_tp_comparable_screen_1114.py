"""tp_comparable_screen — 합성 후보 20개사(tests/data/tp_screen_candidates_1114.csv, 가상 회사). Claude 작성(2026-11-14).
기댓값은 레포 밖 원형 스크립트로 먼저 계산한 값(A·B·C·E·F·G 시나리오)과 같아야 한다."""
import copy
import os

import pytest

from korean_tax_calc_mcp import server as S
from korean_tax_calc_mcp.engine import calc_tp_screen as T
from kr_example_rules import EX_SCREENS

CSV = os.path.join(os.path.dirname(__file__), "data", "tp_screen_candidates_1114.csv")
YEARS = [2022, 2023, 2024]


def _tp(**kw):
    ys = {}
    for y, rev, om in ((2022, 36e6, 0.024), (2023, 38e6, 0.019), (2024, 40e6, 0.018)):
        ys[y] = {"revenue": rev, "operating_profit": om * rev, "inventory": 0.30 * rev, "receivables": 0.20 * rev, "payables": 0.05 * rev}
    d = {"name": "US Sub", "is_resident": False, "years": ys}
    d.update(kw)
    return d


BASE = {**EX_SCREENS, "industry_codes": ["424210"], "size_min": 5e6, "size_max": 1e9,
        "loss_action": "exclude", "require_all_years": True,   # 0.61.0 기본(손실 사람 확인·연도 자료 필수 해제) 전 설정으로 기존 기댓값 유지
        "related_max": 0.25,   # 호출자가 S9 기준을 직접 준 경우(기본은 끔) — 이 파일의 기댓값을 그대로 확인하려고만 넘김
        "related_total_max": None,   # 합산(S9c, 기본 25%)은 끔 — 원형 스크립트(한쪽 비중 기준) 기댓값을 그대로 확인하려고만 넘김
        "practice_action": "exclude"}   # 관행 기준에 걸리면 탈락(기본은 확인 신호 — 2026-12-25) — 원형 스크립트 기댓값을 그대로 확인하려고만 넘김
# C09(최대주주 60%)는 지분만으로 빠지지 않는다(2026-12-25) — 원형 기댓값(8곳)을 그대로 확인하려고 사람이 뺀 것으로 넣음
C09_OUT = [{"company_id": "C09", "decision": "reject", "reason": "법인 지배주주의 계열 거래(가정)"}]


def run(**kw):
    a = dict(file_path=CSV, tested_party=_tp(), analysis_years=YEARS, tested_year=2025, screens=dict(BASE),
             multi_year_reason={"code": 1, "text": "경기 변동"}, search_log={"db": "가상"}, manual_decisions=C09_OUT)
    a.update(kw)
    return T.comparable_screen(**a)


def test_funnel_and_final():
    r = run()
    assert r["결과"]["후보_수"] == 20 and r["결과"]["최종_수"] == 8
    left = [f["남음"] for f in r["보고서_부록"]["단계별_탈락"]]
    assert left == [20, 18, 17, 16, 15, 14, 13, 12, 11, 10, 9, 8]       # S1b에서 C09·C10 둘(practice_action=exclude — 지분 50% 이상도 25% 이상과 같이 탈락)
    fin = {m["company_id"]: m["최종"] for m in r["탈락_매트릭스"]}
    assert all(fin[f"C0{i}"] == "선정" for i in range(1, 9))
    exp = {"C09": "S1b, S12", "C10": "S1b", "C11": "S2", "C12": "S3", "C13": "S4", "C14": "S5", "C15": "S6", "C16": "S7",
           "C17": "S9", "C18": "S10", "C19": "S11", "C20": "S12"}
    for cid, sc in exp.items():
        assert fin[cid] == f"탈락({sc})", cid


def test_range_and_weighted_average():
    r = run()
    g = r["결과"]["범위"]
    # 최종 8개 가중평균 [1.261, 1.687, 2.483, 2.88, 3.301, 4.243, 4.999, 13.583]% — 통칙 8-15…1 위치 2.5·6.5 → (1.687+2.483)/2, (4.243+4.999)/2
    assert (g["제1사분위%"], g["중위값%"], g["제3사분위%"]) == (2.085, 3.091, 4.621) and g["계산법"] == "nts" and "8-15…1" in g["근거"]
    assert r["결과"]["분석대상_값%"] == 2.023 and r["결과"]["범위_안"] is False
    w = {f["company_id"]: f["가중평균%"] for f in r["최종_비교대상"]}
    assert w["C01"] == 2.483 and w["C08"] == 13.583
    assert r["결과"]["이상치_표시"] == ["C08"]


def test_sensitivity_flips():
    r = run()
    sc = {s["시나리오"][0]: s for s in r["민감도"]}
    assert (sc["B"]["최종_수"], sc["B"]["제3사분위%"]) == (9, 5.502)         # n=9 위 위치 7.25 → (4.999+6.004)/2
    assert sc["C"]["범위_안"] is True and sc["C"]["제1사분위%"] == 1.474     # n=9 아래 위치 2.75 → 두 값 평균
    F = {s["시나리오"]: s for s in r["민감도"] if s["시나리오"].startswith("F")}
    assert F["F 사분위 계산법 excel_inc"]["제1사분위%"] == 2.284 and F["F 사분위 계산법 excel_inc"]["제3사분위%"] == 4.432   # 이전 기본값
    assert (sc["G"]["최종_수"], sc["G"]["제3사분위%"]) == (7, 3.772)         # n=7은 통칙·INC 같음(위치 5.75 → (3.301+4.243)/2)
    assert r["경고"][0].startswith("선정 기준에 민감")


def test_feeds_arm_length_range_same_quartiles():
    r = run()
    a = r["arm_length_range_입력"]
    out = S.arm_length_range(a["comparables"], a["tested_value"], tested_is_resident=a["tested_is_resident"], quartile_method=a["quartile_method"], year=a["year"])
    assert round(out["결과"]["제1사분위"] * 100, 3) == 2.085 and round(out["결과"]["제3사분위"] * 100, 3) == 4.621
    assert out["결과"]["거주자_소득"] == "과다"


def test_independence_over_50_is_error():
    r = run(screens={**BASE, "independence_pct": 60})
    assert "error" in r and any("50 이하" in p for p in r["문제"])


def test_manual_reason_required():
    r = run(manual_decisions=[{"company_id": "C01", "decision": "reject", "reason": ""}])
    assert "error" in r


def test_ownership_is_signal_not_exclusion_1225():
    """지분 50% 이상은 지분만으로 빼지 않는다 — 법인·구분 모름이면 검토 필요(미확인), 사람이 사유를 달면 확인됨."""
    r = run(manual_decisions=[], screens=dict(BASE, practice_action="flag"))      # 기본(flag): 지분은 확인 신호
    m = {x["company_id"]: x for x in r["탈락_매트릭스"]}
    assert m["C09"]["S1a"].startswith("검토 필요") and "자동 탈락 아님" in m["C09"]["S1a"] and m["C09"]["최종"] == "선정" and m["C09"]["칸"].startswith("미확인")
    r = run(manual_decisions=[{"company_id": "C09", "decision": "accept", "reason": "지배주주와 거래 없음 확인"}, {"company_id": "C10", "decision": "accept", "reason": "실질 독립 확인"}])
    m = {x["company_id"]: x for x in r["탈락_매트릭스"]}
    assert m["C09"]["칸"] == "확인됨" and m["C10"]["최종"] == "선정" and m["C10"]["칸"] == "확인됨"


def test_warnings_multi_year_and_period_mismatch():
    r = run(multi_year_reason=None, tested_years=[2024])
    assert any("multi_year_reason" in w for w in r["경고"]) and any("기간" in w for w in r["경고"])


def test_too_few_is_error():
    r = run(screens={**BASE, "rnd_max": 0.0, "adv_max": 0.0})
    assert "error" in r and "둘 미만" in r["error"]


def test_crisis_exception_marks_review():
    r = run(screens={**BASE, "crisis_exception": True})
    m = {x["company_id"]: x for x in r["탈락_매트릭스"]}
    assert m["C14"]["S5"].startswith("검토 필요") and m["C14"]["최종"] == "선정"


def test_basis_by_period():
    assert "구 시행령 제4조" in run(tested_year=2019)["근거"]
    b = run(tested_year=2023)["근거"]
    assert "시행령 제8조①" in b and "별지 제1호서식 작성방법 10" in b and "⑦" in b
    assert "별지 제1호서식" not in run(tested_year=2021)["근거"]


def test_op_reconciliation_flag():
    import csv
    rows = list(csv.DictReader(open(CSV, encoding="utf-8")))
    rows = copy.deepcopy(rows)
    rows[0]["operating_profit"] = str(float(rows[0]["operating_profit"]) + 0.01 * float(rows[0]["revenue"]))
    r = run(file_path=None, rows=rows)
    assert any(d["company_id"] == "C01" and d["연도"] == 2022 for d in r["영업이익_대사"])


def test_mixed_currency_skips_size():
    import csv
    rows = list(csv.DictReader(open(CSV, encoding="utf-8")))
    for x in rows:
        if x["company_id"] == "C02":
            x["currency"] = "EUR"
    r = run(file_path=None, rows=rows)
    assert any("환율" in w for w in r["경고"])
    m = {x["company_id"]: x for x in r["탈락_매트릭스"]}
    assert m["C13"]["S4"].startswith("건너뜀")


def test_server_tool():
    r = S.tp_comparable_screen(tested_party=_tp(), analysis_years=YEARS, tested_year=2025, file_path=CSV, screens=dict(BASE), manual_decisions=C09_OUT)
    assert r["결과"]["최종_수"] == 8 and "탈락_매트릭스" in r


def test_wca_requires_basis():
    assert "error" in run(wca={"rate": 0.05})
    r = run(wca={"rate": 0.05, "rate_basis": "예시"})
    assert r["결과"]["범위"]["제1사분위%"] == 3.035


def test_codesolar_fixes_1114():
    import csv
    # loss_years 0은 오류
    assert "error" in run(screens={**BASE, "loss_years": 0})
    rows = list(csv.DictReader(open(CSV, encoding="utf-8")))
    # 특수 상황 대소문자 무시
    for x in rows:
        if x["company_id"] == "C19":
            x["special_flag"] = "Bankruptcy"
    m = {x["company_id"]: x for x in run(file_path=None, rows=rows)["탈락_매트릭스"]}
    assert m["C19"]["최종"] == "탈락(S11)"
    # 잘못된 manual_decision 값은 오류
    rows2 = [dict(x) for x in rows]
    for x in rows2:
        if x["company_id"] == "C01":
            x["manual_decision"] = "maybe"; x["manual_reason"] = "x"
    assert "error" in run(file_path=None, rows=rows2)
    # 혼합 통화: 환율이 없는 통화의 회사만 규모 기준을 건너뜀
    rows3 = [dict(x) for x in rows]
    for x in rows3:
        if x["company_id"] == "C13":
            x["currency"] = "EUR"
    m = {x["company_id"]: x for x in run(file_path=None, rows=rows3, fx={"USD": 1})["탈락_매트릭스"]}
    assert m["C13"]["S4"].startswith("건너뜀") and m["C01"]["S4"].startswith("통과")
    # 둘 미만이어도 경고는 돌려줌
    r = run(screens={**BASE, "rnd_max": 0.0, "adv_max": 0.0}, multi_year_reason=None)
    assert "error" in r and any("multi_year_reason" in w for w in r["경고"])


def test_filing_no_contradiction_1114():
    from korean_tax_calc_mcp.engine import calc_cit
    r = calc_cit.corporate_filing_obligations(dict(year=2022, revenue=2000 * 10**8, related_goods=600 * 10**8, party_max_goods=600 * 10**8))
    assert not any("5억·용역 1억·무형자산 1억 모두 이하" in p["결론"] for p in r["판단"])


def test_wca_changes_values_and_int_ids_1114():
    base = {f["company_id"]: f["가중평균%"] for f in run()["최종_비교대상"]}
    adj = {f["company_id"]: f["가중평균%"] for f in run(wca={"rate": 0.05, "rate_basis": "예시"})["최종_비교대상"]}
    assert base != adj and adj["C01"] != base["C01"]          # 운전자본 조정이 실제로 적용됨
    import csv
    rows = list(csv.DictReader(open(CSV, encoding="utf-8")))
    for x in rows:
        x["company_id"] = x["company_id"].replace("C", "")      # 숫자 id
    r = run(file_path=None, rows=[dict(x, manual_decision="", manual_reason="") for x in rows], manual_decisions=[{"company_id": 20, "decision": "reject", "reason": "소매"}, {"company_id": 9, "decision": "reject", "reason": "계열 거래(가정)"}])
    assert {m["company_id"]: m["최종"] for m in r["탈락_매트릭스"]}["20"] == "탈락(S12)"
