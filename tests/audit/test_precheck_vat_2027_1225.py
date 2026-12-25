"""사전검토 부가 규칙의 2027 과세기간 — 2027.1.1. 시행본과 대조해 기준이 같은 것만 연다."""
import pytest

from korean_tax_calc_mcp.audit.agents.precheck import REGISTRY, Data, Missing

R = {r.id: r for r in REGISTRY}


def res(rid, data):
    try:
        return R[rid].fn(Data(data))["결과"]
    except Missing:
        return "자료 부족"


CASES = [
    ("V-P03", {"신고서.신용카드발행공제": 1_300_000, "신고서.신용카드발행금액": 100_000_000}, {"신고서.신용카드발행공제": 1_400_000}),
    ("V-P23", {"신고서.전자신고세액공제": 5_000, "사업자.과세유형": "간이"}, {"신고서.전자신고세액공제": 10_000}),
    ("V-X01", {"간이.공급대가": 60_000_000, "간이.부가가치율": 0.15, "간이.세금계산서수취공급대가": 10_000_000, "간이.납부세액": 850_000}, {"간이.납부세액": 800_000}),
    ("V-X02", {"간이.납부면제신고": True, "간이.공급대가": 47_999_999, "간이.사업개월수": 12}, {"간이.공급대가": 48_000_000}),
    ("V-P24", {"외부.병캔포장식료품면세매출": 0}, {"외부.병캔포장식료품면세매출": 1_000_000}),
]


@pytest.mark.parametrize("rid, good, change", CASES)
@pytest.mark.parametrize("period", ["2026-2", "2027-1", "2027-2"])
def test_opened_rules(rid, good, change, period):
    base = {"신고.과세기간": period, **good}
    assert res(rid, base) == "이상 없음"
    assert res(rid, {**base, **change}) == "오류 의심"


def test_deemed_input_rate_2027():
    a = {"사업자.업종": "음식점", "사업자.구분": "개인", "의제매입.공제대상가액": 10_900_000, "의제매입.공제세액": 900_000, "의제매입.과세표준": 100_000_000}
    for p in ("2026-1", "2027-1"):
        assert res("V-P04", {"신고.과세기간": p, **a}) == "이상 없음"


def test_deemed_rent_waits_for_the_2027_rate():
    a = {"부동산임대.보증금": 100_000_000, "부동산임대.임대일수": 181, "부동산임대.간주임대료": 1}
    assert res("V-P09", {"신고.과세기간": "2027-1", **a}) == "자료 부족"
    assert res("V-P03", {"신고.과세기간": "2028-1", "신고서.신용카드발행공제": 0, "신고서.신용카드발행금액": 0}) == "자료 부족"
