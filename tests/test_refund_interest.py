from tests._helpers import call


def calculate(principal, end_date, *payments):
    return call("national_tax_refund_interest", {
        "refund_amount": principal,
        "end_date": end_date,
        "payments": [{"paid_on": paid_on, "amount": amount} for paid_on, amount in payments],
    })


def test_one_rate_period():
    # 4/11~4/20 양 끝 포함 10일. 3,650,000 × 3.1% × 10 ÷ 365 = 3,100원.
    response = calculate(3_650_000, "2026-04-20", ("2026-04-10", 3_650_000))
    result = response["결과"]
    assert result["국세환급가산금"] == 3_100
    assert result["납부별내역"][0]["기산일"] == "2026-04-11"
    assert "제52조" in response["근거"]
    assert "제43조의3" in response["근거"]
    assert "제19조의3" in response["근거"]


def test_rate_change_splits_on_effective_date():
    # 3/20은 3.5%, 3/21은 3.1%. 3,650,000 ÷ 365 × (0.035 + 0.031) = 660원.
    result = calculate(3_650_000, "2025-03-21", ("2025-03-19", 3_650_000))["결과"]
    assert result["국세환급가산금"] == 660
    assert result["납부별내역"][0]["구간"] == [
        {"시작일": "2025-03-20", "종료일": "2025-03-20", "일수": 1, "연이율": 0.035},
        {"시작일": "2025-03-21", "종료일": "2025-03-21", "일수": 1, "연이율": 0.031},
    ]


def test_installments_allocate_refund_from_most_recent_payment():
    # 4/8 납부액 365,000원 × 2일 × 3.1% ÷ 365 = 62원 (4/9~4/10).
    # 나머지 730,000원은 4/5 납부액에서 배정. 5일 × 3.1% ÷ 365 = 310원 (4/6~4/10).
    # 합산 372원에서 10원 미만 버림 → 370원.
    result = calculate(
        1_095_000, "2025-04-10", ("2025-04-05", 1_000_000), ("2025-04-08", 365_000)
    )["결과"]
    allocations = result["납부별내역"]
    assert [(row["환급원금"], row["기산일"], row["구간"][0]["일수"]) for row in allocations] == [
        (365_000, "2025-04-09", 2),
        (730_000, "2025-04-06", 5),
    ]
    assert result["국세환급가산금"] == 370


def test_unverified_rate_leaves_total_unknown():
    result = calculate(3_650_000, "2027-01-01", ("2026-12-30", 3_650_000))["결과"]
    assert result["국세환급가산금"] == "○○○"
    assert [segment["연이율"] for segment in result["납부별내역"][0]["구간"]] == [0.031, "○○○"]


def test_same_day_has_no_interest():
    result = calculate(3_650_000, "2026-04-10", ("2026-04-10", 3_650_000))["결과"]
    assert result["국세환급가산금"] == 0
    assert result["납부별내역"][0]["구간"] == []
