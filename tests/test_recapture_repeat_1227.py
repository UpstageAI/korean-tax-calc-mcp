"""자산 처분 재차 추징의 산입액·세액·이자와 시행본 경계."""
import pytest

from scripts.generate_tool_contract import call


def assessment(death="2023-03-02", event="2025-03-20", **facts):
    return call("inheritance_tax", {
        "year": int(death[:4]), "death_date": death,
        "estate_value": 25_600_000_000, "business_farm_deduction": 25_000_000_000,
        "recapture": {"reason": "자산 처분", "justified": False, "event_on": event,
                      "disposal_ratio": 0.70, **facts},
    })


def recaptured(**inputs):
    return assessment(**inputs)["결과"]["가업상속 사후관리 추징"]


def test_repeat_hand_calculation_includes_prior_assessment_in_tax_bracket():
    r = recaptured(prior_recaptured_ratio=0.45, assessed_on="2025-03-21")
    # 당초 과표 9,500만원. 종전 산입액 112.5억원을 더한 과표 113.45억원에서 시작.
    assert r["종전 과세가액 산입액"] == 11_250_000_000
    assert (r["처분비율"], r["종전 추징 처분비율"], r["이번 처분비율"]) == (0.70, 0.45, 0.25)
    assert r["과세가액 산입액"] == r["산입 후 과세가액"] - r["산입 전 과세가액"] == 6_250_000_000
    assert (r["산입 전 산출세액"], r["산입 후 산출세액"]) == (5_212_500_000, 8_337_500_000)
    assert r["추가 산출세액"] == r["이자 계산 기준세액"] == 3_125_000_000
    assert (r["이자 일수"], r["부과일 연이율"], r["이자상당액"]) == (533, 0.031, 141_464_041)
    assert r["추징 합계"] == 3_266_464_041
    assert "추징률은 시행령 제15조제15항" in r["근거"]
    assert "재차 산정은 시행령 제15조제10항 후단" in r["근거"]


def test_modern_repeat_uses_cumulative_threshold_and_discloses_interpretation():
    r = recaptured(disposal_ratio=0.50, prior_recaptured_ratio=0.45, prior_included_amount=11_250_000_000)
    assert r["판정"] == "추징 대상" and r["이번 처분비율"] == 0.05
    assert r["과세가액 산입액"] == 1_250_000_000 and r["추가 산출세액"] == 625_000_000
    assert any("40%" in note and "누적 처분비율" in note and "이번 처분분만" in note for note in r["확인 필요"])


@pytest.mark.parametrize("death,event,prior,percent", [
    ("2023-03-02", "2025-03-20", 0.39, 40),
    ("2020-03-02", "2021-03-20", 0.09, 10),
])
def test_prior_below_threshold_warns_without_changing_amount(death, event, prior, percent):
    r = recaptured(death=death, event=event, prior_recaptured_ratio=prior)
    assert any("종전 추징 처분비율" in note and f"{percent}% 기준보다 낮습니다" in note for note in r["확인 필요"])
    assert r["판정"] == "추징 대상"
    at_threshold = recaptured(death=death, event=event, prior_recaptured_ratio=percent / 100)
    assert not any("기준보다 낮습니다" in note for note in at_threshold["확인 필요"])


def test_lower_prior_ratio_can_qualify_under_old_five_year_threshold():
    r = recaptured(death="2020-03-02", event="2025-03-20", confirmed_rules=2020,
                   prior_recaptured_ratio=0.15, prior_included_amount=3_750_000_000)
    assert r["판정"] == "추징 대상"
    assert any("20% 기준" in note and "5년 이내의 기준은 10%" in note for note in r["확인 필요"])


@pytest.mark.parametrize("actual,warn", [(10_000_000_000, True), (11_249_999_999, False), (11_250_000_000, False)])
def test_check_reported_prior_amount_against_known_rate(actual, warn):
    r = recaptured(prior_recaptured_ratio=0.45, prior_included_amount=actual)
    assert r["종전 과세가액 산입액"] == actual and r["과세가액 산입액"] == 6_250_000_000
    assert any(f"{actual:,}원" in note and "추정액 11,250,000,000원" in note for note in r["확인 필요"]) == warn


def test_no_new_disposal_or_reversed_ratios():
    r = recaptured(prior_recaptured_ratio=0.70)
    assert r["과세가액 산입액"] == r["추가 산출세액"] == r["이자상당액"] == r["추징 합계"] == 0
    assert r["판정"] == "추가 처분분 없음"
    assert "초과" in assessment(prior_recaptured_ratio=0.71)["error"]
    assert "determined_tax" in assessment(prior_recaptured_ratio=0.70, determined_tax=1)["error"]


def test_prior_only_applies_to_previously_assessed_disposals():
    assert "자산 처분" in assessment(reason="지분 감소", disposal_ratio=None, prior_recaptured_ratio=0.45)["error"]
    assert "prior_recaptured_ratio" in assessment(prior_included_amount=100)["error"]
    assert "prior_included_amount" in assessment(prior_recaptured_ratio=0.45, prior_included_amount=11_250_000_001)["error"]
    r = recaptured(prior_recaptured_ratio=0.45, justified=True)
    assert r["과세가액 산입액"] == r["추가 산출세액"] == r["추징 합계"] == 0


@pytest.mark.parametrize("death,event,article", [
    ("2016-03-01", "2016-09-20", "제11항"),
    ("2017-01-01", "2018-02-12", "제11항"),
    ("2018-02-13", "2018-07-02", "제13항"),
    ("2019-01-01", "2019-02-11", "제13항"),
    ("2019-02-12", "2019-09-20", "제13항 단서"),
])
def test_edition_without_previous_disposal_exclusion(death, event, article):
    error = assessment(death, event, prior_recaptured_ratio=0.45)["error"]
    assert article in error and "제외한다는 규정이 없습니다" in error


@pytest.mark.parametrize("death,event", [
    ("2019-02-11", "2019-02-12"), ("2019-12-31", "2020-02-11"),
    ("2020-02-10", "2020-02-11"), ("2020-02-11", "2023-01-01"),
    ("2023-02-27", "2023-02-28"),
])
def test_boundary_requires_addenda(death, event):
    error = assessment(death, event, prior_recaptured_ratio=0.45)["error"]
    assert "부칙 적용례 원문 필요" in error


@pytest.mark.parametrize("death,event,confirmed", [
    ("2026-10-01", "2027-01-01", 2023),
    ("2019-03-02", "2020-02-10", 2020), ("2023-01-02", "2023-02-27", 2023),
])
def test_missing_or_not_yet_effective_text(death, event, confirmed):
    assert "원문 필요" in assessment(death, event, prior_recaptured_ratio=0.45, confirmed_rules=confirmed)["error"]


@pytest.mark.parametrize("death,event,article", [
    ("2020-02-11", "2020-10-01", "제15조제15항 단서"),
    ("2023-02-28", "2023-10-01", "제15조제10항 후단"),
    ("2025-09-30", "2025-10-01", "제15조제10항 후단"),
    ("2025-12-31", "2026-01-01", "제15조제10항 후단"),
    ("2026-01-01", "2026-01-02", "제15조제10항 후단"),
    ("2026-01-01", "2026-10-01", "제15조제10항 후단"),
    ("2023-02-28", "2026-12-31", "제15조제10항 후단"),
])
def test_effective_clause_on_case_dates(death, event, article):
    r = recaptured(death=death, event=event, prior_recaptured_ratio=0.45)
    assert r["과세가액 산입액"] == 6_250_000_000 and article in r["근거"]


def test_confirmed_old_rules_use_actual_prior_amount_and_current_period_rate():
    # 종전 45%는 100% 추징, 이번 25%는 5년 이상 7년 미만 구간의 80% 추징.
    inputs = dict(death="2020-03-02", event="2025-03-20", prior_recaptured_ratio=0.45, confirmed_rules=2020)
    assert "prior_included_amount" in assessment(**inputs)["error"]
    r = recaptured(**inputs, prior_included_amount=11_250_000_000)
    assert r["기간별 추징률"] == 0.8 and r["과세가액 산입액"] == 5_000_000_000
    assert r["산입 전 산출세액"] == 5_212_500_000 and r["추가 산출세액"] == 2_500_000_000
    assert "제15조제15항 단서" in r["근거"]


@pytest.mark.parametrize("actual,warn", [(8_000_000_000, True), (9_000_000_000, False), (10_000_000_000, False)])
def test_prior_amount_can_combine_historical_rates(actual, warn):
    r = recaptured(death="2020-03-02", event="2025-03-20", confirmed_rules=2020,
                   prior_recaptured_ratio=0.45, prior_included_amount=actual)
    assert r["종전 과세가액 산입액"] == actual
    assert any("추정액 9,000,000,000~11,250,000,000원" in note for note in r["확인 필요"]) == warn


def test_omitted_prior_keeps_first_recapture_output():
    first = recaptured(disposal_ratio=0.45, assessed_on="2025-03-21")
    assert first == recaptured(disposal_ratio=0.45, assessed_on="2025-03-21", prior_recaptured_ratio=None)
    assert first["과세가액 산입액"] == 11_250_000_000
    assert (first["산입 전 산출세액"], first["산입 후 산출세액"]) == (9_500_000, 5_212_500_000)
    assert "종전 추징 처분비율" not in first and "제10항 후단" not in first["근거"]


@pytest.mark.parametrize("event,cumulative,amount", [
    ("2021-03-20", 0.12, 500_000_000),  # 누적 12%, 이번 2%, 추징률 100%
    ("2025-03-20", 0.20, 2_000_000_000),  # 누적 20%, 이번 10%, 추징률 80%
])
def test_old_repeat_discloses_cumulative_threshold(event, cumulative, amount):
    inputs = dict(death="2020-03-02", event=event, confirmed_rules=2020, disposal_ratio=cumulative)
    r = recaptured(**inputs, prior_recaptured_ratio=0.10, prior_included_amount=2_500_000_000)
    assert r["판정"] == "추징 대상" and r["과세가액 산입액"] == amount
    note, = (s for s in r["확인 필요"] if "누적 처분비율" in s)
    for text in ("5년 이내 10%", "5년 초과 7년 이내 20%", "제18조제6항제1호가목", "제15조제15항 단서", "이번 처분분만"):
        assert text in note
    first = recaptured(**inputs)
    assert not any("누적 처분비율" in s for s in first["확인 필요"])
