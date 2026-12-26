"""2026-12-26 — 운전자본 조정 문서화(OECD 3.54), 부호가 바뀌면 사람 확인(3.51), 이자율 없으면 조정 안 함, 자료 없는 회사는 빼지 않음. 가상 회사."""
from tests.test_tp_screen_three_bins_1225 import YEARS, _dist, _mx, run

WC = {"inventory": 100, "receivables": 100, "payables": 50}          # 운전자본/매출 15%
TP = {"name": "분석대상", "is_resident": True, "function": "유통",
      "years": {y: {"revenue": 100, "operating_profit": 3, "inventory": 10, "receivables": 5, "payables": 5} for y in YEARS}}   # 10%
RATE = {"rate": 0.05, "rate_basis": "가상 금리(시험용)"}


def _set():
    return (_dist("A", "가", 0.02, **WC) + _dist("B", "나", 0.04, **WC) + _dist("C", "다", 0.06, **WC)
            + _dist("F", "뒤집힘", 0.004, inventory=500, receivables=300, payables=0)      # 운전자본/매출 80% → 0.4% − 0.05×70% = −3.1%
            + _dist("N", "자료 없음", 0.05))


def test_wca_documents_each_company_and_flags_sign_flip():
    r = run(_set(), tested_party=TP, wca=RATE)
    doc = r["결과"]["운전자본_조정_문서"]
    by = {d["이름"]: d for d in doc["회사"]}
    a = by["가"]
    assert a["조정_전%"] == 2.0 and a["조정_후%"] == 1.75 and a["조정_크기%p"] == -0.25 and a["조정_전_대비%"] == 12.5
    assert a["이자율"] == 0.05 and a["이자율_출처"] == "가상 금리(시험용)" and "15.0%" in a["조정_이유"] and "=" in a["계산식"]
    f = by["뒤집힘"]
    assert f["상태"].startswith("조정이 결과를 뒤집음") and doc["부호_바뀐_회사"] == ["뒤집힘"]
    mx = _mx(r)
    assert mx["F"]["S8"].startswith("검토 필요") and mx["F"]["칸"].startswith("미확인")
    blk = next(c for c in r["결과"]["미확인_회사"] if c["이름"] == "뒤집힘")["막는_사유"]
    assert any(b["사유"] == "운전자본 조정이 결과를 뒤집음" and "3.51" in b["받으면_풀리는_것"] for b in blk)
    assert "3.54" in doc["읽는 법"] and "문턱" in doc["읽는 법"]


def test_wca_keeps_company_without_data_unadjusted():
    r = run(_set(), tested_party=TP, wca=RATE)
    mx = _mx(r)
    assert not mx["N"]["칸"].startswith("제외") and mx["N"]["S8"].startswith("미확인")
    d = next(d for d in r["결과"]["운전자본_조정_문서"]["회사"] if d["이름"] == "자료 없음")
    assert d["조정_전%"] == d["조정_후%"] == 5.0 and "조정 못 함" in d["상태"]
    blk = next(c for c in r["결과"]["미확인_회사"] if c["이름"] == "자료 없음")["막는_사유"]
    assert any(b["사유"] == "운전자본 자료" for b in blk)


def test_wca_without_rate_does_not_adjust():
    r = run(_set(), tested_party=TP, wca={"rate_basis": "근거만"})
    assert "error" not in r and r["결과"]["운전자본_조정_문서"].startswith("이자율 입력 필요")
    assert r["보고서_부록"]["차이_조정"].startswith("이자율 입력 필요")
    base = run(_set(), tested_party=TP)
    assert [f["가중평균%"] for f in r["최종_비교대상"]] == [f["가중평균%"] for f in base["최종_비교대상"]]
    assert "error" in run(_set(), tested_party=TP, wca={"rate": 0.05})                # 이자율은 있는데 출처가 없으면 그대로 오류


def test_accept_clears_new_wca_states_and_tested_without_wc():
    acc = [{"company_id": c, "decision": "accept", "reason": "회사 확인함"} for c in ("F", "N")]
    mx = _mx(run(_set(), tested_party=TP, wca=RATE, manual_decisions=acc))
    assert mx["F"]["S8"].startswith("통과(수동 확인)") and mx["N"]["S8"].startswith("통과(수동 확인)")
    assert not mx["F"]["칸"].startswith("미확인") and not mx["N"]["칸"].startswith("미확인")
    tp0 = {**TP, "years": {y: {"revenue": 100, "operating_profit": 3} for y in YEARS}}
    r = run(_set(), tested_party=tp0, wca=RATE)
    assert all("분석대상 운전자본 자료 없음" in d["상태"] for d in r["결과"]["운전자본_조정_문서"]["회사"])
    assert len(r["결과"]["운전자본_조정_문서"]["자료_없는_회사"]) == len(r["결과"]["운전자본_조정_문서"]["회사"])


def test_tested_without_wc_is_not_asked_of_candidates_and_rate_must_be_finite():
    tp0 = {**TP, "years": {y: {"revenue": 100, "operating_profit": 3} for y in YEARS}}
    r = run(_set(), tested_party=tp0, wca=RATE)["결과"]
    blk = next(c for c in r["미확인_회사"] if c["이름"] == "가")["막는_사유"]
    b = next(b for b in blk if b["사유"] == "분석대상 운전자본 자료")
    assert b["상태"] == "분석대상 입력에 없음" and "tested_party" in b["받으면_풀리는_것"]
    asked = [a["사유"] for c in (r.get("회사별_확인_질문지") or {}).get("회사", []) for a in c["요청_자료"]]
    assert "분석대상 운전자본 자료" not in asked
    for bad in (float("nan"), float("inf"), -0.01, 1.5):
        assert "error" in run(_set(), tested_party=TP, wca={"rate": bad, "rate_basis": "x"}), bad
