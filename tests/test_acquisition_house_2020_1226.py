"""주택 매매 취득세 2020~2024 — 지방세법 제11조(2020.1.1. 법률 제16855호)·제13조의2(2020.8.12. 법률 제17473호)와 두 부칙 경과조치."""
from tests._helpers import call


def calc(**kw):
    base = {"acquisition_date": "2021-06-01", "acquisition_price": 500_000_000, "adjusted_area": False, "house_count": 1, "over_85sqm": False}
    return call("calc_acquisition_house", base | kw)["결과"]


def test_standard_rates_same_from_2020():
    # 7억: (7억×2/3억 − 3)/100 = 1.67% → 11,690,000 / 지방교육세 1/10
    for d in ("2020-01-02", "2022-07-01", "2024-06-03"):
        r = calc(acquisition_date=d, acquisition_price=700_000_000)
        assert (r["취득세"], r["지방교육세"], r["농어촌특별세"]) == (11_690_000, 1_169_000, 0)


def test_four_homes_before_surcharge_law():
    # 2020.3.2. 취득, 4주택째: 제11조제4항제2호 → 제7호나목 4%. 5억 × 4% = 2천만, 지방교육세 5억 × 2% × 20% = 2백만, 농특세 5억 × 2% × 10% = 1백만(85㎡ 초과)
    r = calc(acquisition_date="2020-03-02", house_count=4, adjusted_area=True, over_85sqm=True)
    assert (r["취득세"], r["지방교육세"], r["농어촌특별세"]) == (20_000_000, 2_000_000, 1_000_000)
    assert "제11조제4항제2호" in str(r["안내"])
    # 같은 날 3주택째는 일반 1%(중과 조문 시행 전)
    assert calc(acquisition_date="2020-03-02", house_count=3, adjusted_area=True)["취득세"] == 5_000_000


def test_surcharge_from_2020_08_12():
    # 조정 2주택 8%: 5억 × 8% = 4천만, 지방교육세 0.4% = 2백만, 농특세 (2%+4%) × 10% = 0.6% = 3백만
    r = calc(acquisition_date="2020-08-12", house_count=2, adjusted_area=True, over_85sqm=True, surcharge_exception=False, contract_date="2020-08-01")
    assert (r["취득세"], r["지방교육세"], r["농어촌특별세"]) == (40_000_000, 2_000_000, 3_000_000)
    # 하루 전 취득은 종전 규정 1%
    assert calc(acquisition_date="2020-08-11", house_count=2, adjusted_area=True, surcharge_exception=False)["취득세"] == 5_000_000


def test_contract_before_2020_07_10_keeps_old_rule():
    # 법률 제17473호 부칙 제6조: 2020.7.10. 계약 → 2021 취득이라도 중과 없음, 4주택이면 4%
    r = calc(house_count=2, adjusted_area=True, surcharge_exception=False, contract_date="2020-07-10")
    assert r["취득세"] == 5_000_000 and "부칙 제6조" in str(r["안내"])
    assert calc(house_count=4, adjusted_area=True, surcharge_exception=False, contract_date="2020-07-10")["취득세"] == 20_000_000
    assert calc(house_count=2, adjusted_area=True, surcharge_exception=False, contract_date="2020-07-11")["취득세"] == 40_000_000
    # 계약일을 모르면 판정 필요 + 두 금액
    p = calc(house_count=2, adjusted_area=True, surcharge_exception=False)
    assert p["상태"] == "판정 필요" and p["조건부_계산"]["취득세"] == 40_000_000
    assert p["다른_조건의_계산"]["2020.7.10. 이전 계약(종전 규정)인 경우"]["취득세"] == 5_000_000


def test_contract_before_2020_old_two_percent():
    # 법률 제16855호 부칙 제14조: 2019.12. 계약, 8억, 2020.3.31.까지 취득 → 종전 2% = 1,600만. 산식이면 (8×2/3−3)% = 0.023333 → 소수 넷째 자리 0.0233 → 18,640,000
    old = calc(acquisition_date="2020-03-31", acquisition_price=800_000_000, contract_date="2019-12-20")
    assert old["취득세"] == 16_000_000 and "부칙 제14조" in str(old["안내"])
    assert calc(acquisition_date="2020-04-01", acquisition_price=800_000_000, contract_date="2019-12-20", presale=False)["취득세"] == 18_640_000
    # 분양계약은 3년: 2022.12.31. 취득까지 종전
    assert calc(acquisition_date="2022-12-30", acquisition_price=800_000_000, contract_date="2019-12-20", presale=True)["취득세"] == 16_000_000
    # 7.5억 이하는 경과조치 대상 아님(산식과 종전이 다를 뿐 부칙이 7.5억 초과만)
    assert calc(acquisition_date="2020-03-31", acquisition_price=700_000_000, contract_date="2019-12-20")["취득세"] == 11_690_000
    # 계약일 모름 → 판정 필요
    p = calc(acquisition_date="2020-02-03", acquisition_price=800_000_000)
    assert p["상태"] == "판정 필요" and p["다른_조건의_계산"]["2019.12.31. 이전 계약(부칙 제14조 종전 1천분의 20)인 경우"]["취득세"] == 16_000_000
    # 2023 취득은 묻지 않음
    assert calc(acquisition_date="2023-03-02", acquisition_price=800_000_000)["상태"] == "계산"


def test_contract_after_acquisition_rejected():
    assert calc(contract_date="2021-06-02")["상태"] == "입력 확인"


def test_presale_unknown_with_old_contract_asks():
    # 계약 2019.12.20., 8억, 2021 취득, presale 모름 → 판정 필요, 분양이면 1,600만
    p = calc(acquisition_price=800_000_000, contract_date="2019-12-20")
    assert p["상태"] == "판정 필요" and p["조건부_계산"]["취득세"] == 18_640_000
    assert p["다른_조건의_계산"]["2019.12.31. 이전 계약(부칙 제14조 종전 1천분의 20)인 경우"]["취득세"] == 16_000_000
    # 2020.3.31.까지는 분양 여부와 무관하게 종전
    assert calc(acquisition_date="2020-02-03", acquisition_price=800_000_000, contract_date="2019-12-20")["상태"] == "계산"


def test_four_homes_with_old_contract_both_amounts():
    p = calc(acquisition_date="2020-03-02", acquisition_price=800_000_000, house_count=4, contract_date="2019-12-20")
    assert p["상태"] == "판정 필요" and p["조건부_계산"]["취득세"] == 32_000_000 and p["계산_가정"] == "제11조제4항제2호(1천분의 40) 적용"
    assert p["다른_조건의_계산"]["부칙 제14조로 종전 제8호(1천분의 20)를 적용하는 경우"]["취득세"] == 16_000_000


def test_old_6_advice_mentions_proof():
    r = calc(house_count=2, adjusted_area=True, surcharge_exception=False, contract_date="2020-07-10")
    assert "증빙서류" in str(r["안내"]) and "계약 당시" in str(r["안내"])


def test_four_homes_unknown_contract_has_two_percent_amount():
    p = calc(acquisition_date="2020-03-02", acquisition_price=800_000_000, house_count=4)
    assert p["상태"] == "판정 필요" and p["조건부_계산"]["취득세"] == 32_000_000
    assert p["다른_조건의_계산"]["부칙 제14조로 종전 제8호(1천분의 20)를 적용하는 경우"]["취득세"] == 16_000_000


def test_surcharge_case_offers_2019_contract_amount():
    # 2021 조정 2주택 8억, 계약일 모름: 2019 계약이면 부칙 제14조(2%)와 제6조(중과 없음)가 함께 → 1,600만도 냄
    for exc in (False, None):
        p = calc(acquisition_price=800_000_000, house_count=2, adjusted_area=True, surcharge_exception=exc)
        assert p["조건부_계산"]["취득세"] == 64_000_000 and "부칙 제6조" in str(p["판정 필요"]) and "부칙 제14조" in str(p["판정 필요"])
        assert p["다른_조건의_계산"]["2019.12.31. 이전 계약(부칙 제14조 종전 1천분의 20, 부칙 제6조 종전 규정)인 경우"]["취득세"] == 16_000_000
    # 계약일이 2020년이면 부칙 제14조는 묻지 않음
    q = calc(acquisition_price=800_000_000, house_count=2, adjusted_area=True, surcharge_exception=False, contract_date="2020-09-01")
    assert q["상태"] == "계산" and q["취득세"] == 64_000_000


def test_four_homes_after_surcharge_law_unknown_contract_two_old_amounts():
    # 2021-06-01, 8억, 조정 4주택, 계약일 모름: 조건부는 중과 12%, 2019 계약이면 4%(3,200만)·2%(1,600만) 두 금액과 갈리는 이유
    p = calc(acquisition_price=800_000_000, house_count=4, adjusted_area=True, surcharge_exception=False, presale=True)
    alt = p["다른_조건의_계산"]
    assert p["조건부_계산"]["취득세"] == 96_000_000
    assert alt["2019.12.31. 이전 계약 — 부칙 제6조 종전 규정 중 제11조제4항제2호(1천분의 40)인 경우"]["취득세"] == 32_000_000
    assert alt["2019.12.31. 이전 계약 — 부칙 제6조 종전 규정 중 부칙 제14조 종전 제8호(1천분의 20)인 경우"]["취득세"] == 16_000_000
    assert not any("1천분의 20" in k and v["취득세"] == 32_000_000 for k, v in alt.items())
    assert "확인할 것" in str(p["판정 필요"]) and "두 규정의 관계" in str(p["판정 필요"])
