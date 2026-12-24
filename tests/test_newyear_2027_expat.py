"""해외 파견 인건비 2027 — 법인세법 제15조·제19조, 시행령 제19조제3호·제106조, 국조법 제7조, 소득세법 제12조제3호 거목·시행령 제16조가
2027.1.1. 시행본에서 그대로라 2026과 같은 결과에 대조 기록만 붙는다."""
import pytest

from tests._helpers import call

M = 1_000_000
A = {"이름": "갑", "급여": 80 * M, "사회보험": 8 * M, "체재비": 12 * M, "귀속": "현지법인", "국외근로_개월": 12}
CASES = [
    [A],
    [{**A, "귀속": "공통", "공통비율": 0.5, "청구액": 30 * M}],
    [{**A, "청구액": 50 * M, "국외근로_유형": "건설·선박"}],
    [{**A, "완전자회사": True, "현지법인_지급인건비": 120 * M, "근로소득_원천징수": True}, {**A, "이름": "을", "귀속": "본사", "거주자": False}],
]


@pytest.mark.parametrize("items", CASES)
def test_2027_equals_2026(items):
    old = call("expat_cost_recharge", {"year": 2026, "items": items})
    new = call("expat_cost_recharge", {"year": 2027, "items": items})
    assert "error" not in old and "error" not in new
    assert old["결과"] == new["결과"] and old.get("세무조정") == new.get("세무조정")
    text = " ".join(new["대조"])
    assert "대조" not in old and "제22148호" in text and "제22146호" in text and "제22151호" in text and "2026-12-24" in text


def test_hand_calculation_2027():
    # 원가 1억(급여 8천만+사회보험 800만+체재비 1,200만) 전부 현지법인 귀속, 마크업 5% → 정상청구액 1억 500만. 청구 없음 → 전액 손금불산입
    # 국외근로 비과세 일반 월 100만원 × 12개월 = 1,200만원
    it = call("expat_cost_recharge", {"year": 2027, "items": [A]})["결과"]["항목별"][0]
    assert it["원가"] == 100 * M and it["정상청구액"] == 105 * M and it["본사_손금불산입"] == 100 * M and it["근로자_비과세"] == 12 * M


def test_2028_rejected():
    with pytest.raises(Exception, match="2027"):
        call("expat_cost_recharge", {"year": 2028, "items": [A]})
