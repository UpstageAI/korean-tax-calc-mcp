"""지방세 납부기한이 토·일·공휴일이면 그 다음 날(지방세기본법 제24조제1항 — 2026-12-26 원문 확인).
자동차세 연납 신고납부기간 말일, 주택 재산세 납기 말일.
연납 공제 일수는 조문에 적힌 말일 기준 그대로 두고(제128조제3항·시행령 제125조제3항 문언으로 가르지 못함), 넘어간 날 기준 금액은 `달리_볼_때`."""
from datetime import date

from korean_tax_calc_mcp.engine import calc_vehicle_tax
from tests._helpers import call

CAR = {"displacement_cc": 1998, "age_start_on": "2020-03-01"}
HOME = {"official_price": 500_000_000, "one_household_one_home": False, "taxed_before_2024": False, "prior_official_price": None}


def test_january_prepay_due_rolls_past_the_weekend():
    out = call("vehicle_ownership_tax", CAR | {"year": 2027, "prepay_month": 1})
    r = out["결과"]
    assert r["연납_납부기한"] == "2027-02-01" and r["연납_납부기한(이월 전)"] == "2027-01-31"      # 1.31. 일요일
    # 금액은 전과 같음: 연세액 279,720 × 334/365 × 5% = 12,798
    assert (r["연납_공제일수"], r["자동차세_연납공제액"], r["공제_후_연간_합계"]) == (334, 12_798, 346_997)
    # 넘어간 날 기준: 279,720 × 333/365 × 5% = 12,759.8… → 공제 후 266,960 + 80,088
    alt = r["달리_볼_때"]
    assert (alt["연납_공제일수"], alt["자동차세_연납공제액"], alt["공제_후_연간_합계"]) == (333, 12_759, 347_048)
    assert any("지방세기본법 제24조제1항" in n and "2027-01-31(일) 일요일" in n and "2027-02-01" in n for n in out["주의"])
    # 어느 쪽이 기본인지와 까닭이 한 문장 묶음으로 읽힌다
    why = next(n for n in out["주의"] if n.startswith("연납 공제액은 두 가지로"))
    assert "기본값(결과의 `자동차세_연납공제액`)은 조문에 적힌 신고납부기간 말일(2027-01-31)의 다음 날부터 12월 31일까지 334일" in why
    assert "넘어간 납부기한(2027-02-01)의 다음 날부터 333일" in why and "조문 원문에 없습니다" in why and "납부서" in why
    assert "기본값은 조문에 적힌 말일(2027-01-31)의 다음 날부터" in alt["보는_방법"]

    r26 = call("vehicle_ownership_tax", CAR | {"year": 2026, "prepay_month": 1})["결과"]
    out26 = call("vehicle_ownership_tax", CAR | {"year": 2026, "prepay_month": 1})
    r26 = out26["결과"]
    assert r26["연납_납부기한"] == "2026-02-02" and r26["달리_볼_때"]["연납_공제일수"] == 332      # 1.31. 토요일, 2.1. 일요일
    assert any("2026-01-31(토) 토요일·2026-02-01(일) 일요일" in n for n in out26["주의"])


def test_prepay_due_on_a_business_day_is_unchanged():
    for year, month, due in ((2026, 3, "2026-03-31"), (2026, 6, "2026-06-30"), (2026, 9, "2026-09-30"),
                             (2027, 3, "2027-03-31"), (2027, 6, "2027-06-30"), (2027, 9, "2027-09-30")):
        r = call("vehicle_ownership_tax", CAR | {"year": year, "prepay_month": month})["결과"]
        assert r["연납_납부기한"] == due and "달리_볼_때" not in r and "연납_납부기한(이월 전)" not in r


def _roll_one_day(monkeypatch):
    """지원 연도(2026·2027)에는 3·6·9월 말일이 휴일인 해가 없어, 기한이 하루 넘어간 것으로 바꿔 그 분기를 고정한다."""
    def fake(d, 이름="납부기한"):
        nxt = date.fromordinal(d.toordinal() + 1)
        return nxt, f"{이름} {d.isoformat()}이 휴일이라 {nxt.isoformat()}이 기한(지방세기본법 제24조제1항)", None
    monkeypatch.setattr(calc_vehicle_tax.DL, "local_due", fake)


def test_september_prepay_alternative_uses_second_half_base(monkeypatch):
    base = call("vehicle_ownership_tax", CAR | {"year": 2026, "prepay_month": 9})["결과"]
    _roll_one_day(monkeypatch)
    r = call("vehicle_ownership_tax", CAR | {"year": 2026, "prepay_month": 9, "electric": False})["결과"]
    assert r["연납_납부기한"] == "2026-10-01" and r["연납_납부기한(이월 전)"] == "2026-09-30"
    # 그대로: 제2기분 149,850 × 92/184 × 5% = 3,746.25
    assert (r["연납_공제일수"], r["연납_기준일수"], r["자동차세_연납공제액"]) == (92, 184, 3_746) == (base["연납_공제일수"], base["연납_기준일수"], base["자동차세_연납공제액"])
    # 넘어간 날 기준: 149,850 × 91/184 × 5% = 3,705.5… → 공제 후 299,700 − 3,705.5… = 295,994 + 지방교육세 88,798
    alt = r["달리_볼_때"]
    assert (alt["연납_공제일수"], alt["자동차세_연납공제액"], alt["자동차세_공제_후_연세액"], alt["공제_후_연간_합계"]) == (91, 3_705, 295_994, 384_792)


def test_june_prepay_has_no_alternative_even_when_the_due_date_rolls(monkeypatch):
    _roll_one_day(monkeypatch)
    out = call("vehicle_ownership_tax", CAR | {"year": 2027, "prepay_month": 6, "electric": False})
    assert out["결과"]["연납_납부기한"] == "2027-07-01" and "달리_볼_때" not in out["결과"]
    assert sum("2027-07-01이 기한" in n for n in out["주의"]) == 1 and not any("달리_볼_때" in n for n in out["주의"])


def test_property_tax_due_rolls_past_the_weekend():
    out = call("residential_property_tax", HOME | {"year": 2027})
    july, september = out["결과"]["정기분_안분"]
    assert july["법정납기"] == "2027-07-16 ~ 2027-07-31" and july["납부기한"] == "2027-08-02"      # 7.31. 토요일
    assert september["납부기한"] == "2027-09-30"
    assert sum("지방세기본법 제24조제1항" in n for n in out["주의"]) == 1
    assert any("2027-07-31(토) 토요일·2027-08-01(일) 일요일" in n and "2027-08-02(월)이 기한" in n for n in out["주의"])

    lump = call("residential_property_tax", HOME | {"year": 2027, "official_price": 60_000_000, "july_lump_sum": True})   # 20만원 이하 7월 한 번
    assert [n["납부기한"] for n in lump["결과"]["정기분_안분"]] == ["2027-08-02"]
    assert sum("지방세기본법 제24조제1항" in n for n in lump["주의"]) == 1

    outside = call("residential_property_tax", HOME | {"year": 2028})            # 내장 공휴일표(2016~2027) 밖
    assert any("공휴일표" in n for n in outside["주의"])

    out = call("residential_property_tax", HOME | {"year": 2026})
    assert [n["납부기한"] for n in out["결과"]["정기분_안분"]] == ["2026-07-31", "2026-09-30"]
    assert not any("지방세기본법 제24조제1항" in n for n in out["주의"])
