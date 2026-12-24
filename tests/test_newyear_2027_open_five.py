"""2027년을 새로 받는 5종 — 2026 결과와 대조, 대조 기록, 2028 거부, 손계산."""
import pytest

from tests._helpers import call
from tests.test_newyear_2027_cit_adjust import shift

SUB = {"name": "s", "dividend": 100_000_000, "withholding_tax": 10_000_000, "received_on": "2026-06-30", "ownership": 0.3,
       "holding_months": 12, "resource_dev": False, "sub_income": 500_000_000, "sub_tax": 100_000_000, "participation_exempt": False}
CASES = {
    "foreign_tax_credit": {"year": 2026, "base": 1_000_000_000, "base_includes_grossup": False, "method": "세액공제",
                           "countries": [{"country": "US", "foreign_income": 300_000_000, "direct_tax": 40_000_000, "subsidiaries": [SUB]}]},
    "individual_foreign_tax_credit": {"year": 2026, "calculated_tax": 10_000_000, "total_income": 100_000_000,
                                      "countries": [{"country": "US", "foreign_income": 30_000_000, "foreign_tax": 4_000_000}]},
    "common_input_tax": {"year": 2026, "period": "1기", "filing": "확정",
                         "supplies": {"예정": {"taxable": 600_000_000, "exempt": 400_000_000}, "확정": {"taxable": 700_000_000, "exempt": 300_000_000}},
                         "ledger": [{"항목": "임차료", "매입세액": 10_000_000, "사용처": "공통"}], "prior_nondeductible": 2_000_000},
    "vat_reverse_charge": {"year": 2026, "items": [{"공급자": "국내사업장_없음", "대가": 10_000_000, "지급일": "2026-02-10", "용도": "면세"}]},
    "sme_status": {"year": 2026, "industry_code": "C20", "revenue": 130_000_000_000, "total_assets": 50_000_000_000, "first_exceeded_year": 2024},
}
MARKS = {"foreign_tax_credit": "법률 제22148호", "individual_foreign_tax_credit": "법률 제22151호", "common_input_tax": "법률 제22149호",
         "vat_reverse_charge": "법률 제22149호", "sme_status": "중소기업기본법 시행령 별표 1"}


def year_free(obj):
    """연도가 들어간 글자(이월기간·기한)는 빼고 숫자 값만 비교."""
    if isinstance(obj, dict):
        return {k: year_free(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [year_free(v) for v in obj]
    return obj if isinstance(obj, (int, float, bool)) or obj is None else None


@pytest.mark.parametrize("tool", sorted(CASES))
def test_2027_equals_2026(tool):
    old = call(tool, CASES[tool])
    new = call(tool, shift(CASES[tool], 1))
    assert "error" not in old and "error" not in new, (old, new)
    assert "대조" not in old
    assert year_free(old["결과"]) == year_free(new["결과"])
    text = " ".join(new["대조"])
    assert "2026-12-24" in text and MARKS[tool] in text


@pytest.mark.parametrize("tool", sorted(CASES))
def test_2028_is_refused(tool):
    try:
        out = call(tool, shift(CASES[tool], 2))
    except Exception as exc:
        assert "2027" in str(exc)
    else:
        assert "error" in out


def test_hand_calculations_2027():
    f = call("foreign_tax_credit", shift(CASES["foreign_tax_credit"], 1))["결과"]
    # 간접외국납부세액 = 1억 × 1억 ÷ (5억 − 1억) = 2,500만 → 과세표준 10.25억, 산출세액 2억 × 10% + 8.25억 × 20% = 1.85억
    # 한도 = 1.85억 × (3억 + 0.25억) ÷ 10.25억 = 58,658,536
    assert (f["간접외국납부세액"], f["과세표준"], f["산출세액"], f["외국납부세액공제액"]) == (25_000_000, 1_025_000_000, 185_000_000, 58_658_536)
    assert f["이월공제기간"] == "2028~2037"
    i = call("individual_foreign_tax_credit", shift(CASES["individual_foreign_tax_credit"], 1))["결과"]
    # 한도 = 1,000만 × 3,000만 ÷ 1억 = 300만, 이월 100만
    assert (i["외국납부세액공제액"], i["이월액"], i["이월기간"]) == (3_000_000, 1_000_000, "2028~2037")
    v = call("vat_reverse_charge", shift(CASES["vat_reverse_charge"], 1))["결과"]
    assert v["대리납부세액_합계"] == 1_000_000 and v["항목별"][0]["기한_법정"] == "2027-04-25"
    s = call("sme_status", shift(CASES["sme_status"], 1))
    assert s["결과"] == {"중소기업": True, "구분": "유예기간 중"}          # 2024년에 처음 넘음 → 2029년까지 유예


def test_participation_exemption_note_only_in_2027():
    new = call("foreign_tax_credit", shift(CASES["foreign_tax_credit"], 1))
    assert any("제18조의4제5항" in x and "부칙 제4조" in x for x in new["대조"])
