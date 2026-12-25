"""지방우대권역 문구(시행령 전체 훑기), 추계 사업소득 2027 열기, 법인 정기예금이자율 표 분리, 과세연도 개시일로 2027.1.1. 경계 가르기.

조문 근거(법제처 시행본, 조회일 2026-12-26):
- 조세특례제한법 시행령 2027.1.1. 시행본의 조문 450개(조 제목·본문)·별표 18개·부칙 284개에 '지방우대' 글자 0건.
- 소득세법 시행령 제143조·제208조, 시행규칙 제67조: 2026-12-26·2027-01-01·2027-12-31 기준 본문 같음. 소득세법 제19조·제80조·제160조: 2026-12-26·2027-01-01 기준 본문 같음.
- 법인세법 시행규칙 제6조: 2016~2025 각 12월 31일 기준 시행본의 이율 1.8·1.6·1.8·2.1·1.8·1.2·1.2·2.9·3.5·3.1%, 2026·2027.1.1. 시행본 3.1%.
  개정 부칙(2020 제774호 제6조, 2021 제844호 제5조, 2023 제965호 제5조, 2024 제1041호 제3조, 2025 제1112호 제5조): 그 해 1월 1일 전에 개시한 사업연도는 종전 규정.
- 법률 제22152호 부칙 제41조(시행 전에 개시한 과세연도에 발생한 연구·인력개발비는 종전 규정)·제44조(시행 전에 개시한 과세연도에 투자한 경우의 기본공제금액은 종전 규정).
  제24조제1항제2호나목(추가공제)은 2026 시행본과 2027.1.1. 시행본의 글자가 같음.
"""
import pytest

from _helpers import call
from korean_tax_calc_mcp.engine import calc_cit as C, calc_incentive as INC, calc_vat as V

RND = {"size": "중소기업", "current": 100_000_000, "prior4": [80_000_000, 0, 0, 0]}
IIC = {"size": "중소기업", "investments": [{"kind": "일반", "amount": 100_000_000}], "prior3_total": 150_000_000}
EIC = {"size": "중소기업", "headcounts": [{"year": 2026, "total": 10, "youth": 2}, {"year": 2027, "total": 12, "youth": 3}]}
EST = {"industry_group": "나", "prior_year_revenue": 100_000_000, "revenues": [{"구분": "매출", "금액": 100_000_000}], "expenses": [],
       "base_rate": 0.2, "simple_rate": 0.6}
RENT = [{"구분": "비주택", "보증금": 1_000_000_000, "건설비": 300_000_000}]
STARTUP = {"region": "수도권 밖", "year": 2027, "first_income_year": 2027, "tax": 10_000_000, "taxable_base": 100_000_000}


def _why(tool, args):
    r = call(tool, args)
    assert r["error"] == "입력 확인 필요 — 계산하지 않음", r
    assert len(r["문제"]) == 1
    return r["문제"][0]


# ── 지방우대권역 문구 ──────────────────────────────────────────────
def test_zone_wording_is_one_sentence_everywhere():
    z = INC.ZONE_2027
    assert "시행령 2027.1.1. 시행본에서 찾지 못해 계산하지 않음" in z and "조문 450개(조 제목·본문)·별표 18개·부칙 284개" in z and "'지방우대'라는 글자가 없음" in z and "조회일 2026-12-26" in z
    assert "공포되지 않" not in z
    for tool, args in (("rnd_tax_credit", {"year": 2027, **RND}), ("integrated_investment_credit", {"year": 2027, **IIC}),
                       ("startup_tax_reduction", {"founded_on": "2027-02-01", **STARTUP})):
        why = _why(tool, args)
        assert z in why and "공포되지 않아" not in why and "제5조·제9조·제21조에서" not in why, why
    why = _why("startup_tax_reduction", {"founded_on": "2025-06-01", "region": "수도권과밀억제권역", "year": 2026, "first_income_year": 2026,
                                         "tax": 10_000_000, "taxable_base": 100_000_000, "venture_confirmed_on": "2027-01-01"})
    assert z in why and "부칙 제40조제2항" in why


# ── 추계 사업소득 2027 ────────────────────────────────────────────
def test_estimated_2027_opens_with_records():
    # 기준경비율: 1억 − 1억 × 20% = 8,000만원(비교: 단순경비율 소득 4,000만 × 2.8 = 1억1,200만원보다 작음)
    r = call("estimated_business_income", {"year": 2027, **EST})
    assert r["결과"]["사업소득금액"] == 80_000_000
    rec = r["대조"]
    assert len(rec) == 5
    assert rec[0].startswith("소득세법 제19조(사업소득)·제80조(결정과 경정)·제160조(장부의 비치·기록) — ")
    assert "제143조" in rec[1] and "제208조제5항" in rec[1] and "대통령령 제35947호" in rec[1] and "조회일 2026-12-26" in rec[1]
    assert "시행규칙 제67조" in rec[2] and "3.4" in rec[2] and "2.8" in rec[2]
    assert "국세청 고시" in rec[3]
    assert rec[4].startswith("조회일(2026-12-26) 뒤에 공포되는 개정")
    # 2026과 같은 식 — 대조 칸만 다름
    r26 = call("estimated_business_income", {"year": 2026, **EST})
    assert r26["결과"] == r["결과"] and r26["계산"] == r["계산"] and "대조" not in r26


def test_estimated_2027_simple_rate_personal_service():
    # 다군 인적용역: 직전 3,000만원 < 3,600만원(2023 과세기간부터 나목 기준) → 단순경비율, 4,000만 × (1 − 0.6) = 1,600만원
    r = call("estimated_business_income", {"year": 2027, "industry_group": "다", "prior_year_revenue": 30_000_000,
                                           "revenues": [{"구분": "매출", "금액": 40_000_000}], "expenses": [], "base_rate": 0.2, "simple_rate": 0.6,
                                           "personal_service": True})
    assert r["계산"]["적용방법"] == "단순경비율" and r["결과"]["사업소득금액"] == 16_000_000 and "대조" in r


def test_estimated_2028_refused():
    assert _why("estimated_business_income", {"year": 2028, **EST}) == "year=2028 — 2016~2027 귀속연도"


# ── 법인 정기예금이자율 표 ─────────────────────────────────────────
def test_corp_deemed_rent_rate_table_values():
    assert C.CORP_DEEMED_RENT_RATE == {2016: 0.018, 2017: 0.016, 2018: 0.018, 2019: 0.021, 2020: 0.018, 2021: 0.012, 2022: 0.012,
                                        2023: 0.029, 2024: 0.035, 2025: 0.031, 2026: 0.031}
    assert C.CORP_DEEMED_RENT_RATE is not V.DEEMED_RENT_RATE


def test_corp_deemed_rent_does_not_borrow_vat_table(monkeypatch):
    """부가가치세 쪽 표만 바뀌어도 법인 간주익금은 그대로, 법인세 쪽 표가 바뀌면 따라 바뀐다."""
    base = call("corporate_deemed_rent_income", {"year": 2026, "rentals": RENT})["결과"]["간주익금"]
    assert base == 21_700_000
    monkeypatch.setitem(V.DEEMED_RENT_RATE, 2026, 0.05)
    assert call("corporate_deemed_rent_income", {"year": 2026, "rentals": RENT})["결과"]["간주익금"] == 21_700_000
    monkeypatch.setitem(V.DEEMED_RENT_RATE, 2027, 0.05)          # 부가가치세 표에 2027이 생겨도 법인 쪽은 rate 없이는 멈춤
    assert "법인세법 시행규칙 제6조" in _why("corporate_deemed_rent_income", {"year": 2027, "rentals": RENT})
    monkeypatch.setitem(C.CORP_DEEMED_RENT_RATE, 2026, 0.04)     # (10억 − 3억) × 4% = 2,800만원
    assert call("corporate_deemed_rent_income", {"year": 2026, "rentals": RENT})["결과"]["간주익금"] == 28_000_000


@pytest.mark.parametrize("year,amount", [(2016, 12_600_000), (2017, 11_200_000), (2018, 12_600_000), (2019, 14_700_000), (2020, 12_600_000),
                                         (2021, 8_400_000), (2022, 8_400_000), (2023, 20_300_000), (2024, 24_500_000), (2025, 21_700_000), (2026, 21_700_000)])
def test_corp_deemed_rent_by_year(year, amount):
    # (10억 − 3억) × 그 해 이율 — 윤년(2016·2024)도 적수 ÷ 366이라 같은 금액
    assert call("corporate_deemed_rent_income", {"year": year, "rentals": RENT})["결과"]["간주익금"] == amount


# ── 과세연도 개시일(fy_start) ──────────────────────────────────────
def test_rnd_2027_fy_started_in_2026_uses_old_rule():
    r = call("rnd_tax_credit", {"year": 2027, **RND, "fy_start": "2026-07-01"})
    r26 = call("rnd_tax_credit", {"year": 2026, **RND})
    assert r["결과"] == r26["결과"] and r["결과"]["공제_대상_세액"] == 25_000_000
    assert r["판단"][0].startswith("과세연도 개시일 2026-07-01 — ") and "부칙 제41조" in r["판단"][0] and r["판단"][1:] == r26["판단"]


def test_iic_2027_fy_started_in_2026_uses_old_rule():
    # 기본공제 1억 × 10% = 1,000만원, 추가공제 (1억 − 1.5억 ÷ 3) × 10% = 500만원
    r = call("integrated_investment_credit", {"year": 2027, **IIC, "fy_start": "2026-12-31"})
    r26 = call("integrated_investment_credit", {"year": 2026, **IIC})
    assert r["결과"] == r26["결과"] and r["결과"]["기본공제"] == 10_000_000 and r["결과"]["추가공제"] == 5_000_000
    assert "부칙 제44조" in r["판단"][0] and "기본공제금액은 종전 규정" in r["판단"][0] and "추가공제" in r["판단"][0]


@pytest.mark.parametrize("fy", ["2027-01-01", "2027-07-01"])
def test_2027_fy_started_in_2027_still_stops(fy):
    for tool, args in (("rnd_tax_credit", RND), ("integrated_investment_credit", IIC)):
        why = _why(tool, {"year": 2027, **args, "fy_start": fy})
        assert INC.ZONE_2027 in why and why.endswith(f"(fy_start={fy} — 2027.1.1. 이후 개시)")
    why = _why("employment_increase_credit", {"year": 2027, **EIC, "fy_start": fy})
    assert why == INC.EIC_2027_FY_NEW and "2027.1.1. 이후 개시하는 과세연도에는" in why and "사업연도가 모두 12개월이면 늦어도 2026년에 개시한 과세연도에서 끝남" in why
    assert "12개월이 아닌 사업연도" in why and "제29조의7제1항·제2항 원문으로 확인" in why


def test_eic_2027_fy_started_in_2026_tells_how_to_recount():
    why = _why("employment_increase_credit", {"year": 2027, **EIC, "fy_start": "2026-07-01"})
    assert why == INC.EIC_2027_FY_OLD
    for w in ["2026년 12월 31일이 속하는 과세연도", "3차 공제·사후관리", "과세연도 개시일이 속하는 연도로 바꿔", "이 과세연도는 2026", "부칙 제13조", "부칙 제17조"]:
        assert w in why


def test_no_fy_start_is_unchanged():
    for tool, args, const in (("rnd_tax_credit", RND, INC.RND_2027), ("integrated_investment_credit", IIC, INC.IIC_2027),
                              ("employment_increase_credit", EIC, INC.EIC_2027)):
        assert _why(tool, {"year": 2027, **args}) == const
        assert _why(tool, {"year": 2027, **args, "fy_start": None}) == const


@pytest.mark.parametrize("fy,word", [("2025-07-01", "2026.1.2.~2027.12.31."), ("2026-01-01", "2026.1.2.~2027.12.31."), ("2028-01-01", "2026.1.2.~2027.12.31."),
                                     ("2026-13-01", "YYYY-MM-DD")])
def test_bad_fy_start_for_2027(fy, word):
    for tool, args in (("rnd_tax_credit", RND), ("integrated_investment_credit", IIC), ("employment_increase_credit", EIC)):
        assert word in _why(tool, {"year": 2027, **args, "fy_start": fy})


def test_fy_start_other_years():
    # 같은 해에 개시 — 그대로 계산
    assert call("rnd_tax_credit", {"year": 2026, **RND, "fy_start": "2026-07-01"})["결과"]["공제_대상_세액"] == 25_000_000
    assert call("integrated_investment_credit", {"year": 2025, **IIC, "fy_start": "2025-04-01"})["결과"] == call("integrated_investment_credit", {"year": 2025, **IIC})["결과"]
    # 연도가 다르면 가르지 않고 알림
    for tool, args in (("rnd_tax_credit", RND), ("integrated_investment_credit", IIC)):
        why = _why(tool, {"year": 2026, **args, "fy_start": "2025-07-01"})
        assert "개시일의 연도가 year=2026와 다름" in why and "2027.1.1. 경계" in why


def test_corp_table_equals_vat_table_2016_2026():
    """표를 나눴을 때 2016~2026 결과가 그대로라는 것 — 두 표의 값이 지금은 같다(한쪽만 바뀌면 이 시험을 그 해부터 고친다)."""
    for y in range(2016, 2027):
        assert C.CORP_DEEMED_RENT_RATE[y] == V.DEEMED_RENT_RATE[y], y


@pytest.mark.parametrize("fy,branch", [("2026-01-02", "종전"), ("2026-12-31", "종전"), ("2027-01-01", "개정"), ("2027-12-31", "개정")])
def test_fy_2027_boundaries(fy, branch):
    assert INC._fy_2027(2027, fy) == (branch, None)


def test_fy_start_empty_and_compact_form():
    assert INC._fy_2027(2027, "") == (None, None) and INC._fy_2027(2027, None) == (None, None)
    assert _why("rnd_tax_credit", {"year": 2027, **RND, "fy_start": ""}) == INC.RND_2027
    # 'YYYYMMDD'는 파이썬 판에 따라 받아들여지지 않게 형식을 먼저 본다
    branch, bad = INC._fy_2027(2027, "20260701")
    assert branch is None and "YYYY-MM-DD" in bad


def test_eic_fy_start_same_year_is_unchanged():
    # 2027이 아닌 해에 같은 해 개시일을 넣으면 넣지 않은 것과 같은 계산
    hc = {"size": "중소기업", "headcounts": [{"year": 2023, "total": 10, "youth": 2}, {"year": 2024, "total": 12, "youth": 3}]}
    r = call("employment_increase_credit", {"year": 2024, **hc, "fy_start": "2024-07-01"})
    assert r["결과"] == call("employment_increase_credit", {"year": 2024, **hc})["결과"] and r["결과"]["공제_대상_세액"] == 18_000_000


def test_where_wording_does_not_imply_promulgation():
    assert "공포되면" not in INC._Y2027_WHERE and "시행령 시행본에 권역 규정이 들어오면" in INC._Y2027_WHERE
    why = _why("startup_tax_reduction", {"founded_on": "2027-02-01", **STARTUP})
    assert "권역 규정이 공포되면" not in why and "시행령 시행본에 권역 규정이 들어오면" in why


def test_estimated_2027_record_names_no_unseen_act():
    rec = call("estimated_business_income", {"year": 2027, **EST})["대조"]
    assert "제22151호" not in rec[0] and "2027-01-01 기준(2027.1.1. 시행본)의 본문이 같음" in rec[0]


def test_eic_fy_start_other_year_mismatch():
    why = _why("employment_increase_credit", {"year": 2026, **EIC, "fy_start": "2025-07-01"})
    assert "개시일의 연도가 year=2026와 다름" in why


def test_old_branch_notes_and_twelve_month_caveat():
    assert "제3호(임시 투자 세액공제)는 2025년 12월 31일이 속하는 과세연도까지" in INC.IIC_2027_OLD
    assert "12개월이 아닌 사업연도" in INC.EIC_2027_FY_OLD and "부칙 제69조" in INC.EIC_2027_FY_NEW
