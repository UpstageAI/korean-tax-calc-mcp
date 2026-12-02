import pytest

from _helpers import call

M = 1_000_000


def test_g02_c2022_32_first_preliminary_return():
    response = call("vat_supply_timing", {
        "period": "2022-1기 예정",
        "transactions": [
            {"종류": "할부", "인도일": "2022-01-05", "대가": [
                {"약정일": "2022-01-05", "금액": 10 * M},
                *[{"약정일": f"2022-{month:02d}-05", "금액": 5 * M} for month in range(2, 10)],
            ]},
            {"종류": "직매장반출", "반출일": "2022-02-08", "취득가액": 10 * M, "반출가액": 12 * M},
            {"종류": "일반판매", "인도일": "2022-04-08", "공급가액": 3 * M,
             "세금계산서": {"발급일": "2022-03-27", "수령일": "2022-04-01"}},
        ],
    })
    assert response["결과"]["조회기간_과세표준"] == 65 * M
    assert list(response["결과"]["기간별_과세표준"].values()) == [65 * M]
    parts = [row["공급시기별"][0] for row in response["거래별"]]
    assert [p["공급시기"] for p in parts] == ["2022-01-05", "2022-02-08", "2022-03-27"]
    assert "제60조①" in parts[1]["근거"]


def test_g02_domestic_gift_and_transfer_exclusions():
    response = call("vat_supply_timing", {
        "period": "2025-1기 확정",
        "transactions": [
            {"종류": "사업상증여", "증여일": "2025-03-31", "시가": 2 * M, "매입세액공제": True},
            {"종류": "사업상증여", "증여일": "2025-04-01", "매입세액공제": True,
             "감가상각": {"구분": "기타", "취득가액": 4 * M, "취득일": "2024-07-01"}},
            {"종류": "직매장반출", "반출일": "2025-04-01", "주사업장_총괄납부": True},
            {"종류": "직매장반출", "반출일": "2025-04-01", "주사업장_총괄납부": True,
             "세금계산서_발급및신고": True, "취득가액": M, "가산액": M},
            {"종류": "사업상증여", "증여일": "2025-04-01", "견본_광고선전물": True},
            {"종류": "사업상증여", "증여일": "2025-04-01", "매입세액공제": False},
            {"종류": "사업상증여", "증여일": "2025-04-01", "주된거래_대가포함": True},
        ],
    })
    assert response["결과"]["조회기간_과세표준"] == 5 * M
    assert response["결과"]["거래_합계"] == 7 * M
    assert "제28조④ 표 3" in response["거래별"][1]["공급시기별"][0]["근거"]
    assert len(response["판단"]) == 4


def test_g03_c2023_18_total_credit():
    credit = call("corporate_tax", {
        "base": None, "year": 2023,
        "accounting_correction": {"overpaid_tax": 40 * M, "available_tax": [159_600_000]},
    })
    disaster = call("disaster_loss_credit", {
        "year": 2023, "assets": [
            {"구분": "사업용", "장부가액": 500 * M, "상실액": 140 * M},
            {"구분": "타인소유_변상책임있음", "장부가액": 100 * M, "상실액": 100 * M},
        ],
        "current_tax": 300 * M,
        "credit_items": [{"종류": "조세특례제한법", "금액": 30 * M}],
        "penalty_items": [{"근거": "국세기본법 제47조의5", "금액": 6 * M}],
    })
    current_credit = credit["결과"]["사업연도별"][0]["공제액"]
    assert current_credit == 8 * M
    assert disaster["결과"]["재해손실세액공제"] + current_credit == 118_400_000
    assert credit["결과"]["이월잔액"] == 32 * M
    assert "제58조의3" in credit["근거"] and "제59조①4호" in credit["근거"]


def test_g03_prior_amendment_original_cap_and_exhaustion():
    result = call("corporate_tax", {
        "base": 500 * M, "year": 2021, "accounting_correction": {
            "overpaid_tax": 20 * M, "prior_amended_tax": 7 * M,
            "available_tax": [M, 0, 20 * M, 20 * M, 20 * M, 20 * M],
        },
    })["결과"]["사실과다른회계처리_경정공제"]
    assert result["수정신고_우선공제"] == 4 * M
    assert result["수정신고_공제후세액"] == 3 * M
    assert [row["공제액"] for row in result["사업연도별"]] == [M, 0, 4 * M, 4 * M, 4 * M, 3 * M]
    assert result["이월잔액"] == 0


def test_g87_c2023_09_gold_disallowance_and_inverse():
    gold = {"year": 2023, "method": "무신고", "asset_class": "건축물외_유형자산", "acquisition_cost": 100 * M,
            "booked_depreciation": 15 * M, "accumulated_dep_begin": 72_500_000,
            "rate": 0.3, "prior_book_value": 27_500_000, "prior_disallowed": 4 * M}
    forward = call("depreciation_adjustment", {**gold, "expensed_capex": M})
    assert forward["결과"]["상각부인액"] == 5_550_000
    inverse = call("depreciation_adjustment", {**gold, "observed_disallowed": 5_550_000})
    assert inverse["결과"] == {
        "판정": "복수 가능", "수선비": None, "가능_최소": 0, "가능_최대": 5_999_999,
    }
    assert "제31조②·③" in inverse["근거"]


@pytest.mark.parametrize(("method", "observed", "expected"), [
    ("정액법", 6_800_000, ("금액 확정", 6 * M, 6 * M)),
    ("정액법", 6_800_004, ("복수 가능", 6_000_004, 6_000_005)),
    ("정액법", 5 * M, ("해 없음", None, None)),
    ("정률법", 12_400_000, ("금액 확정", 6 * M, 6 * M)),
])
def test_g87_inverse_matches_won_rounding_and_repair_threshold(method, observed, expected):
    response = call("depreciation_adjustment", {
        "year": 2025, "method": method, "acquisition_cost": 50 * M, "booked_depreciation": 12 * M,
        "accumulated_dep_begin": 28 * M, "prior_book_value": 22 * M,
        "rate": 0.2, "observed_disallowed": observed,
    })
    result = response["결과"]
    assert (result["판정"], result["가능_최소"], result["가능_최대"]) == expected
