"""부양가족 소득금액은 지급 내역을 여러 줄로 나누어도 같다(소득세법 제50조①)."""
import pytest

from korean_tax_calc_mcp.engine import calc_income as income


def process(kind, amounts):
    items = [{"kind": kind, "amount": n} for n in amounts]
    return income._process_income_items(2025, items, income._load_income_rules())


@pytest.mark.parametrize("kind,amounts,reflected", [
    ("사업소득금액", [100, 200], [100, 200]),                              # 제14조②·제19조
    ("기타소득금액", [1_500_000, 1_500_001], [1_500_000, 1_500_001]),     # 제14조③8호
    ("양도소득금액", [400_000, 600_000], [400_000, 600_000]),              # 제4조①3호·제50조①
    ("퇴직소득금액", [400_000, 600_000], [400_000, 600_000]),              # 제4조①2호·제50조①
    ("전통주_제조소득_농어촌", [6_000_000, 6_000_001], [6_000_000, 6_000_001]),  # 영 제9조의2
    ("근로_총급여", [4_000_000, 6_000_000], [1_800_000, 2_700_000]),       # 제47조①
    ("이자", [10_000_000, 10_000_001], [10_000_000, 10_000_001]),          # 제14조③6호
    ("배당", [10_000_000, 10_000_001], [10_000_000, 10_000_001]),
    ("공적연금", [5_000_000, 5_000_000], [2_250_000, 2_250_000]),          # 제47조의2①
    ("사적연금", [10_000_000, 10_000_000], [6_550_000, 6_550_000]),
    ("기타소득금액", [1_500_000, 1_500_000], [0, 0]),
    ("전통주_제조소득_농어촌", [6_000_000, 6_000_000], [0, 0]),
    ("비과세", [100, 200], [0, 0]),
    ("공적연금_과세제외", [100, 200], [0, 0]),
])
def test_split_income(kind, amounts, reflected):
    split = process(kind, amounts)
    single = process(kind, [sum(amounts)])
    assert split["income"] == single["income"] == sum(reflected)
    assert [p["반영금액"] for p in split["processing"]] == reflected
    assert split["wage_only_gross"] == single["wage_only_gross"]


def test_wage_deduction_leaves_no_rounding_difference():
    amounts = [3_000_001, 0, 2, 1, 0]
    split = process("근로_총급여", amounts)
    rows = [p["반영금액"] for p in split["processing"]]
    assert sum(rows) == split["income"] == process("근로_총급여", [sum(amounts)])["income"]
    assert all(0 <= n <= gross for n, gross in zip(rows, amounts))


def test_spouse_at_annual_income_limit(call):
    result = call("personal_deduction", {
        "year": 2025, "taxpayer": {"sex": "남", "birth_year": 1980, "has_spouse": True},
        "persons": [{"name": "배우자", "relation": "배우자", "birth_year": 1980,
                     "income_items": [{"kind": "사업소득금액", "amount": 400_000},
                                      {"kind": "사업소득금액", "amount": 600_000}]}],
    })
    assert result["결과"]["기본공제"] == 3_000_000
