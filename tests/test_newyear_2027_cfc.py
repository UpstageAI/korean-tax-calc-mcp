"""특정외국법인 3종 2027 — 국제조세조정에 관한 법률 제27조제1항제1호 개정(법률 제22146호, 2026.12.22. 공포, 2027.1.1. 시행).
실제부담세액 기준: '법인세법 제55조 최고세율의 70퍼센트 이하' → '실제발생소득의 100분의 15 미만'.
부칙 제2조: 이 법 시행 이후 과세표준 및 세액을 신고하는 경우부터 — 특정외국법인 사업연도가 아니라 신고일로 가른다."""
from _helpers import call as c

M = 1_000_000
RE = {"unappropriated_retained_earnings": 3_000 * M}
BASE = {"pretax_incomes": [1_000 * M], "ownership_chains": [[1.0]], "distributable": RE}


def run(year, tax, **kw):
    return c("cfc_deemed_dividend", {**BASE, "year": year, "taxes_paid": [tax], **kw})


def test_2027_threshold_is_below_15_percent():
    r = run(2027, 150 * M - 1)
    g = r["결과"]
    assert g["특정외국법인_해당"] is True and g["기준세율_만분율"] == 1500 and g["저세율_개정기준_적용"] is True
    assert g["배당간주금액"] == 3_000 * M - 200 * M
    assert run(2027, 150 * M)["결과"]["특정외국법인_해당"] is False          # '미만' — 정확히 15%는 대상 아님
    assert "제22146호" in r["근거"] and "제55조" not in r["근거"]
    assert any("제22146호" in x for x in r["대조"]) and any("미만" in s for s in r["단계별_계산"] + r["주의"])
    assert "error" in run(2028, 0)


def test_2026_fiscal_year_filed_in_2027_uses_new_rule():
    # 2026.1.1.~12.31. 사업연도 → 기준일 2027.3.1. → 신고는 2027.1.1. 뒤
    g = run(2026, 160 * M, fy_end="2026-12-31")["결과"]
    assert g["기준세율_만분율"] == 1500 and g["특정외국법인_해당"] is False       # 종전 17.5% 이하면 대상이던 16%
    g = run(2026, 100 * M, fy_end="2026-12-31")["결과"]
    assert g["기준세율_만분율"] == 1500 and g["특정외국법인_해당"] is True


def test_filing_date_decides():
    # 2025 사업연도(기준일 2026.3.1.) 16% — 2026년 안 신고면 종전(16.8% 이하) 대상, 2027년 신고면 개정(15% 미만) 대상 아님
    old = run(2025, 160 * M, fy_end="2025-12-31", filing_date="2026-09-30")
    assert old["결과"]["기준세율_만분율"] == 1680 and old["결과"]["특정외국법인_해당"] is True
    assert "저세율_개정기준_적용" not in old["결과"] and any("2027.1.1. 전" in x for x in old["주의"])
    new = run(2025, 160 * M, fy_end="2025-12-31", filing_date="2027-03-31")
    assert new["결과"]["기준세율_만분율"] == 1500 and new["결과"]["특정외국법인_해당"] is False


def test_blocks_when_rule_cannot_be_decided_and_results_differ():
    r = run(2025, 160 * M, fy_end="2025-12-31")           # 신고일 없음, 기준일 2026 — 두 기준의 판정이 갈림
    assert "error" in r and "filing_date" in str(r) and "제22146호" in str(r)
    assert "error" in run(2026, 160 * M)                   # 종료일·신고일 없음
    assert "error" in run(2026, 150 * M)                   # 정확히 15%: 종전 이하(대상)·개정 미만(대상 아님)


def test_unchanged_when_both_rules_agree():
    r = run(2025, 100 * M, fy_end="2025-12-31")            # 10%: 두 기준 모두 대상 → 종전 결과 그대로
    g = r["결과"]
    assert g["기준세율_만분율"] == 1680 and g["특정외국법인_해당"] is True and g["개정_기준세율_만분율"] == 1500
    assert any("부칙 제2조" in x for x in r["주의"])
    g = run(2026, 300 * M)["결과"]                          # 30%: 두 기준 모두 대상 아님
    assert g["기준세율_만분율"] == 1750 and g["특정외국법인_해당"] is False


def test_earlier_years_unchanged_without_filing_date():
    g = run(2024, 168 * M, fy_end="2024-12-31")["결과"]
    assert g["기준세율_만분율"] == 1680 and g["특정외국법인_해당"] is True
    g = run(2021, 150 * M)["결과"]
    assert g["기준세율_만분율"] == 1500 and g["특정외국법인_해당"] is True      # 2021년 시행본은 15% '이하'


def test_filing_date_validation():
    assert "error" in run(2026, 100 * M, fy_end="2026-12-31", filing_date="2027-02-01")     # 기준일(2027-03-01)보다 앞
    assert "error" in run(2026, 100 * M, filing_date="2027-13-01")
    assert "error" in run(2026, 100 * M, filing_date="2025-03-31")


def test_form_template_uses_new_threshold():
    r = run(2027, 100 * M)
    inp = {x["이름"]: x["값"] for x in r["계산식_입력"]}
    assert inp["저세율기준"] == 0.15 and inp["개정기준"] == 1
    inp = {x["이름"]: x["값"] for x in run(2024, 100 * M)["계산식_입력"]}
    assert inp["저세율기준"] == 0.168 and inp["개정기준"] == 0


def test_followup_tools_accept_2027():
    r = c("cfc_actual_dividend", {"year": 2027, "actual_dividend": 500 * M, "ledger": [{"year": 2026, "amount": 300 * M, "used": 0}]})
    assert r["결과"]["익금불산입"] == 300 * M and r["결과"]["일반배당"] == 200 * M
    assert any("제22146호" in x for x in r["대조"]) and "제18조의4⑤" in str(r["판단"])
    old = c("cfc_actual_dividend", {"year": 2026, "actual_dividend": 500 * M, "ledger": [{"year": 2026, "amount": 300 * M, "used": 0}]})
    assert old["결과"] == r["결과"] and "대조" not in old
    assert "error" in c("cfc_actual_dividend", {"year": 2028, "actual_dividend": 1, "ledger": [{"year": 2026, "amount": 1, "used": 0}]})
    s = c("cfc_share_disposal", {"year": 2027, "deemed_total": 400 * M, "actual_paid": 100 * M, "gain": 250 * M})
    assert s["결과"]["익금불산입"] == 250 * M and any("의제배당" in x for x in s["주의"]) and "대조" in s
    s26 = c("cfc_share_disposal", {"year": 2026, "deemed_total": 400 * M, "actual_paid": 100 * M, "gain": 250 * M})
    assert s26["결과"] == s["결과"] and not any("의제배당" in x for x in s26["주의"])
    assert "error" in c("cfc_share_disposal", {"year": 2028, "deemed_total": 1, "actual_paid": 0, "gain": 1})
