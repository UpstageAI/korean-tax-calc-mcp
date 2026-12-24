"""차량 매매 취득세를 법령 원문과 손계산으로 대조한다."""

import pytest

from tests._helpers import call


_STANDARD_SALE = {
    "acquired_on": "2026-06-15",
    "cause": "매매",
    "vehicle_type": "승용",
    "use": "비영업용",
    "standard_case": True,
    "acquisition_price": 12_345_678,
    "price_basis": "매매계약서 및 취득비용 명세",
    "standard_value": 10_000_000,
    "standard_value_basis": "취득일 차량 시가표준액 조회",
}


def _calculate(**overrides):
    return call("vehicle_acquisition_tax", _STANDARD_SALE | overrides)


@pytest.mark.parametrize(("cause", "price", "reported", "base", "kind", "tax", "payment"), [
    # 지방세법 제10조의5①2호: 신고가액 12,345,678원이 더 높음.
    # 제12조①2호가목: 12,345,678 × 70/1,000 = 864,197.46원 → 세액 864,197원, 납부 864,190원.
    ("매매", 12_345_678, True, 12_345_678, "사실상취득가격", 864_197, 864_190),
    # 신고가액이 더 낮거나 신고가액 표시가 없으면 10,000,000 × 70/1,000 = 700,000원.
    ("매매", 8_000_000, True, 10_000_000, "시가표준액", 700_000, 700_000),
    ("매매", None, False, 10_000_000, "시가표준액", 700_000, 700_000),
    # 제10조의5①1호의 무상취득은 별도 규칙이다. 일반 매매 세액을 반환하지 않는다.
    ("증여", None, None, None, None, None, None),
])
def test_vehicle_value_basis_by_cause(cause, price, reported, base, kind, tax, payment):
    out = _calculate(cause=cause, acquisition_price=price, price_reported=reported)
    result = out["결과"]
    assert result["과세표준"] == base
    assert result["채택_가액_종류"] == kind
    assert result["취득세"] == tax
    assert result["납부_합계"] == payment
    if cause == "증여":
        assert result["상태"] == "지원 범위 밖"
        assert any("제10조의5" in ref for ref in result["확인할_조"])
        return
    expected_evidence = "price_basis" if kind == "사실상취득가격" else "standard_value_basis"
    assert result["채택_가액_근거"] == _STANDARD_SALE[expected_evidence]
    # 지방세법 제150조의 취득분에 자동차가 없고, 농특세법 제4조제10호의2는 비과세.
    for surtax in ("지방교육세", "농어촌특별세"):
        assert result[surtax]["상태"] == "비적용"
        assert result[surtax]["금액"] == 0


@pytest.mark.parametrize(("acquired_on", "supported"), [
    ("2025-12-31", False), ("2026-01-01", True), ("2026-12-31", True), ("2027-01-01", True), ("2027-12-31", True),
    ("2028-01-01", False),
])
def test_vehicle_effective_date_boundary(acquired_on, supported):
    out = _calculate(acquired_on=acquired_on)
    result = out["결과"]
    assert out["as_of"] == acquired_on
    if supported:
        # 12,345,678 × 70/1,000, 10원 미만 절사 = 864,190원.
        assert result["납부_합계"] == 864_190
        year = acquired_on[:4]
        assert result["적용_규칙_시행구간"] == {"시작일": f"{year}-01-01", "종료일": f"{year}-12-31"}
        # 2027년 취득분에만 대조 기록(공포번호·대조일)이 근거에 붙는다.
        assert any("대조일 2026-12-24" in basis for basis in out["근거"]) is (year == "2027")
    else:
        assert result["상태"] == "지원 범위 밖"
        assert result["납부_합계"] is None
        assert result["적용_규칙_시행구간"] is None
        assert any("제12조" in ref for ref in result["확인할_조"])


@pytest.mark.parametrize(("query", "target"), [
    ("차량 취득세", "vehicle_acquisition_tax"),
    ("중고차 매매 취득세", "vehicle_acquisition_tax"),
    ("vehicle acquisition tax", "vehicle_acquisition_tax"),
    ("자동차세", "vehicle_ownership_tax"),
    ("전기차 자동차세 연납", "vehicle_ownership_tax"),
])
def test_vehicle_acquisition_discovery(query, target):
    result = call("find_tool", {"query": query})["결과"]
    assert result["후보"][0]["도구"] == target


def test_vehicle_missing_value():
    result = _calculate(acquisition_price=None, price_basis=None)["결과"]
    assert result["상태"] == "입력 확인 필요"
    assert result["필요한_추가_입력"] == ["acquisition_price", "price_basis"]
    assert result["과세표준"] is None
    assert result["농어촌특별세"] == {"상태": "판정 필요", "금액": None}


@pytest.mark.parametrize(("reported", "price", "price_fields"), [
    (None, None, ["acquisition_price", "price_basis"]),
    (True, None, ["acquisition_price", "price_basis"]),
    (True, 0, ["price_basis"]),
    (False, None, []),
    (False, 0, ["acquisition_price", "price_reported"]),
])
def test_vehicle_required_inputs_are_unique(reported, price, price_fields):
    result = _calculate(
        standard_case=None, acquisition_price=price, price_basis=" ",
        price_reported=reported, standard_value=None, standard_value_basis=None,
    )["결과"]
    assert result["상태"] == "입력 확인 필요"
    assert result["필요한_추가_입력"] == [
        "standard_case", *price_fields, "standard_value", "standard_value_basis",
    ]


def test_vehicle_unsupported_type():
    result = _calculate(vehicle_type="이륜자동차")["결과"]
    assert result["상태"] == "지원 범위 밖"
    assert result["납부_합계"] is None
    assert any("제23조" in ref for ref in result["확인할_조"])


@pytest.mark.parametrize(("vehicle_type", "use", "rate", "tax"), [
    # 제12조①2호가목 단서: 10,000,000 × 40/1,000 = 400,000원.
    ("경형 승용", "비영업용", 0.04, 400_000),
    # 제12조①2호다목1) 본문·단서: 10,000,000 × 50/1,000 또는 40/1,000.
    ("기타 자동차", "비영업용", 0.05, 500_000),
    ("경형 기타 자동차", "비영업용", 0.04, 400_000),
    # 제12조①2호다목2): 영업용은 10,000,000 × 40/1,000 = 400,000원.
    ("승용", "영업용", 0.04, 400_000),
    ("기타 자동차", "영업용", 0.04, 400_000),
])
def test_vehicle_standard_rates(vehicle_type, use, rate, tax):
    result = _calculate(vehicle_type=vehicle_type, use=use, acquisition_price=10_000_000)["결과"]
    assert result["세율"] == rate
    assert result["납부_합계"] == tax


@pytest.mark.parametrize(("price", "amount"), [
    (500_000, 0),       # 제17조①: 50만원 이하이면 취득세 0원.
    (500_001, 35_000),  # 500,001 × 70/1,000 = 35,000.07원, 납부 35,000원.
])
def test_vehicle_minimum_exemption(price, amount):
    result = _calculate(acquisition_price=price, standard_value=400_000)["결과"]
    assert result["취득세"] == amount
    assert result["납부_합계"] == amount


def test_vehicle_special_case_requires_review():
    result = _calculate(standard_case=False)["결과"]
    assert result["상태"] == "지원 범위 밖"
    assert result["납부_합계"] is None
    assert any("제18조의3" in ref for ref in result["확인할_조"])


@pytest.mark.parametrize(("family", "vehicle_class", "price", "gross", "relief", "net", "pay"), [
    # 승용(7~10인승 외): 산출세액 140만원 직전·같음·직후.
    ("2자녀", "그 밖의 승용", 19_999_990, 1_399_999, 699_999, 700_000, 700_000),
    ("2자녀", "그 밖의 승용", 20_000_000, 1_400_000, 700_000, 700_000, 700_000),
    ("2자녀", "그 밖의 승용", 20_000_015, 1_400_001, 700_000, 700_001, 700_000),
    ("3자녀 이상", "그 밖의 승용", 19_999_990, 1_399_999, 1_399_999, 0, 0),
    ("3자녀 이상", "그 밖의 승용", 20_000_000, 1_400_000, 1_400_000, 0, 0),
    ("3자녀 이상", "그 밖의 승용", 20_000_015, 1_400_001, 1_400_000, 1, 0),
    # 7~10인승 승용은 한도 공제와 구별. 200만원 초과 시 전체 산출세액에 최소납부세제.
    ("2자녀", "7~10인승 승용", 40_000_000, 2_800_000, 1_400_000, 1_400_000, 1_400_000),
    ("3자녀 이상", "7~10인승 승용", 28_571_428, 1_999_999, 1_999_999, 0, 0),
    ("3자녀 이상", "7~10인승 승용", 28_571_429, 2_000_000, 2_000_000, 0, 0),
    ("3자녀 이상", "7~10인승 승용", 28_571_443, 2_000_001, 1_700_000, 300_001, 300_000),
])
def test_family_relief_boundaries(family, vehicle_class, price, gross, relief, net, pay):
    out = _calculate(acquisition_price=price, confirmed_family_relief=family,
                     relief_vehicle_class=vehicle_class)
    res = out["결과"]
    assert (res["감면_전_취득세"], res["감면액"], res["취득세"], res["납부_합계"]) == (gross, relief, net, pay)
    assert res["감면_후_취득세"] == net
    assert res["농어촌특별세"]["금액"] == res["지방교육세"]["금액"] == 0
    assert "제4조제7항제5호" in res["농어촌특별세"]["근거"]
    lookup = out["감면_요건_확인"]
    assert (lookup["도구"], lookup["law_name"], lookup["article"], lookup["as_of"]) == (
        "law_article", "지방세특례제한법", "22의2", "20260615")


@pytest.mark.parametrize("vehicle_class", ["15인승 이하 승합", "1톤 이하 화물"])
def test_confirmed_other_family_vehicle(vehicle_class):
    result = _calculate(vehicle_type="기타 자동차", acquisition_price=60_000_000,
                        confirmed_family_relief="2자녀", relief_vehicle_class=vehicle_class)["결과"]
    assert (result["감면_전_취득세"], result["감면액"], result["취득세"]) == (3_000_000, 1_500_000, 1_500_000)


@pytest.mark.parametrize(("family", "vehicle_class", "missing"), [
    ("미확인", "7~10인승 승용", "confirmed_family_relief"),
    (None, "그 밖의 승용", "confirmed_family_relief"),
    ("3자녀 이상", None, "relief_vehicle_class"),
    ("2자녀", "1톤 이하 화물", "relief_vehicle_class"),
])
def test_unconfirmed_or_inconsistent_family_class(family, vehicle_class, missing):
    result = _calculate(confirmed_family_relief=family, relief_vehicle_class=vehicle_class)["결과"]
    assert result["필요한_추가_입력"] == [missing]
    assert result["납부_합계"] is None


@pytest.mark.parametrize(("date", "supported"), [
    ("2025-12-31", False), ("2026-01-01", True), ("2026-12-31", True), ("2027-01-01", True), ("2027-12-31", True),
    ("2028-01-01", False),
])
def test_family_relief_uses_verified_acquisition_year(date, supported):
    out = _calculate(acquired_on=date, confirmed_family_relief="3자녀 이상", relief_vehicle_class="그 밖의 승용")
    assert out["감면_요건_확인"]["as_of"] == date.replace("-", "")
    assert out["결과"]["납부_합계"] == (0 if supported else None)


def test_family_relief_preserves_review_for_other_special_cases():
    result = _calculate(standard_case=False, confirmed_family_relief="2자녀", relief_vehicle_class="그 밖의 승용")["결과"]
    assert result["상태"] == "지원 범위 밖"
    assert result["납부_합계"] is None
