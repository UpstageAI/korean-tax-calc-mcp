"""지방세 감면 세액(local_tax_relief)을 손계산·원문 판과 대조한다. 실조회 없음(판은 data/rates/local_relief.json).

원문 요지
- 지방세특례제한법 제177조의2①: 면제(세액감면율 100%·세율 전부 경감)면 100분의 85 감면율. 1호가목 취득세 200만원 이하·2호 목록 조문은 제외.
  2호 목록 판: 2018.1.1. / 2019.1.1.(제57조의2② '2020.12.31.까지로 한정') / 2022.1.1.(제74조① 더함, 제57조의3① 뺌, 1호 합산 신설)
  / 2023.1.1.(법률 제19232호 부칙 제2조 — 2023.3.14. 시행, 제11조①·제74조①·제84조① 뺌, 제44조②·제74조의2① 더함) / 2024.1.1.(제36조의5)
  / 2025.1.1.(제36조의3①1호 등) / 2025.12.31.(제34조⑧⑨).
- 법률 제15295호 부칙 제7조(조문별 적용 시작일): 1호 2019.1.1.(제22조의2 등), 2호 2020.1.1.(제22조①② 등),
  제15조②·제63조⑤는 판마다 2020.1.1. → 2022.1.1. → 2023.1.1. → 2026.1.1.(제15조②) / 2029.1.1.(제63조⑤), 그 밖 2018.1.1.
- 지방세법 제151조①1호: 본문 (세율 − 2%) × 20%(주택 유상거래는 세율 × 50% × 20%), 감면 목: 감면율로 감면하고 남은 금액.
- 농어촌특별세법 제5조①: 1호 감면세액 × 20%, 6호 2% 세액 × 10%.
- 제178조②·시행령 제123조의2: 감면세액 × 일수 × 1일 10만분의 25(2023.12.31.까지 기간)·22(2024.1.1.부터 기간), 2020.1.15. 이후 감면분부터.
"""
from datetime import date, timedelta

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from korean_tax_calc_mcp.engine import calc_local_relief as LR
from korean_tax_calc_mcp.engine.rate_table import rate_rows
from tests._helpers import call, dumps

TOOL = "local_tax_relief"
FREE = "제57조의2제1항"   # 어느 판의 제외 목록에도 없고 시작일이 2018.1.1.인 조문


def run(**kw):
    args = {"acquired_on": "2026-03-10", "tax_base": 100_000_000, "rate_percent": 4, "object_class": "부동산",
            "relief_type": "면제", "relief_article": FREE, **kw}
    return call(TOOL, args)


def res(**kw):
    out = run(**kw)
    assert "error" not in out, out
    return out["결과"]


def applied(**kw):
    r = res(**kw)
    assert r["상태"] == "계산", r
    return r["최소납부세제"]["적용"]


# ================================================================================================================
# 손계산 대조(설계메모 예시 포함) — 1~6
# ================================================================================================================

def test_hand_1_vehicle_three_children_same_as_vehicle_tool():
    # 비영업용 승용 7%, 과세표준 50,000,000 → 산출세액 3,500,000. 3자녀 면제(제22조의2①)지만 200만원 초과 → 85%
    #   감면액 3,500,000 × 85% = 2,975,000, 감면 후 525,000. 자동차는 지방교육세 없음(제150조1호), 농특세 비과세(입력)
    r = res(tax_base=50_000_000, rate_percent=7, object_class="자동차", relief_article="제22조의2제1항", rural_exempt_relief=True)
    assert (r["감면_전_취득세"], r["감면액"], r["감면_후_취득세"]) == (3_500_000, 2_975_000, 525_000)
    assert r["납부"] == {"취득세": 525_000, "지방교육세": 0, "농어촌특별세": 0, "합계": 525_000}
    v = call("vehicle_acquisition_tax", {"acquired_on": "2026-06-15", "cause": "매매", "vehicle_type": "승용", "use": "비영업용",
                                         "standard_case": True, "acquisition_price": 50_000_000, "price_basis": "계약서",
                                         "standard_value": 40_000_000, "standard_value_basis": "조회",
                                         "confirmed_family_relief": "3자녀 이상", "relief_vehicle_class": "7~10인승 승용"})["결과"]
    assert (v["감면_전_취득세"], v["감면액"], v["감면_후_취득세"], v["납부_합계"]) == (3_500_000, 2_975_000, 525_000, 525_000)


def test_hand_2_clawback_interest_split_2024():
    # 감면율 50%, 과세표준 500,000,000 × 4% = 20,000,000 → 감면액 10,000,000
    # 당초 납부기한 2023-06-30, 사유 발생 2024-06-30:
    #   2023-07-01~12-31 184일 × 10,000,000 × 25/100,000 = 460,000
    #   2024-01-01~06-30 182일 × 10,000,000 × 22/100,000 = 400,400   → 860,400
    # 지방교육세 본문 500,000,000 × 2% × 20% = 2,000,000 → 50% 감면 → 1,000,000. 추징 때 1,000,000 더(추정)
    # 농특세 1호 10,000,000 × 20% = 2,000,000, 6호 2% 세액 10,000,000에 50% 감면 → 5,000,000 × 10% = 500,000
    r = res(acquired_on="2023-05-01", tax_base=500_000_000, relief_type="감면율", relief_percent=50,
            clawback_on="2024-06-30", payment_due="2023-06-30")
    c = r["추징"]
    assert c["추징세액"] == 10_000_000
    assert [(p["시작"], p["끝"], p["일수"], p["이율"]) for p in c["이자_기간"]] == [
        ("2023-07-01", "2023-12-31", 184, "1일 10만분의 25"), ("2024-01-01", "2024-06-30", 182, "1일 10만분의 22")]
    assert c["이자상당액"] == 860_400
    assert c["납부"]["취득세(추징세액 + 이자상당액)"] == 10_860_400
    assert r["납부"] == {"취득세": 10_000_000, "지방교육세": 1_000_000, "농어촌특별세": 2_500_000, "합계": 13_500_000}
    assert c["함께_바뀌는_세액(추정)"]["지방교육세_추가"] == 1_000_000
    # 6호 다른 읽기(2% 세액 − 실제 감면액): max(10,000,000 − 10,000,000, 0) = 0 → 농특세 2,000,000
    alt = r["농어촌특별세"]["다른_읽기"]["2% 세액에서 실제 감면액을 빼는 경우"]
    assert (alt["본세분(제6호)"], alt["금액"], alt["납부_합계"]) == (0, 2_000_000, 13_000_000)


def test_hand_3_childbirth_rural_6_two_readings_and_house_tool():
    # 85㎡ 초과 주택 400,000,000 × 1% = 4,000,000, 출산·양육 500만원 공제형(제36조의5①) → 감면액 4,000,000(면제)
    # 2024.1.1.부터 제36조의5는 제177조의2 목록 → 85% 아님. 교육세: 감면율 = 4,000,000/4,000,000 = 100% → 0
    # 6호(기본, 감면 규정을 2% 세액에 다시 적용): 8,000,000 − min(8,000,000, 5,000,000) = 3,000,000 × 10% = 300,000
    #   + 1호 4,000,000 × 20% = 800,000 → 1,100,000
    # 다른 읽기(2% 세액 − 실제 감면액): (8,000,000 − 4,000,000) × 10% = 400,000 + 800,000 = 1,200,000 = 주택 도구
    r = res(tax_base=400_000_000, rate_percent=1, object_class="주택 유상거래", relief_type="공제", relief_amount=5_000_000,
            relief_article="제36조의5제1항")
    assert (r["감면_전_취득세"], r["감면액"], r["감면_후_취득세"]) == (4_000_000, 4_000_000, 0)
    assert r["최소납부세제"]["적용"] is False and "제36조의5" in r["최소납부세제"]["이유"]
    assert r["농어촌특별세"]["금액"] == 1_100_000
    assert r["농어촌특별세"]["다른_읽기"]["2% 세액에서 실제 감면액을 빼는 경우"]["금액"] == 1_200_000
    assert r["지방교육세"]["금액"] == 0 and r["지방교육세"]["다른_읽기"]["교육세를 줄이지 않는 경우"]["금액"] == 400_000
    house = call("calc_acquisition_house", {"acquisition_date": "2026-03-10", "acquisition_price": 400_000_000, "adjusted_area": False,
                                            "house_count": 1, "over_85sqm": True, "childbirth_eligible": True})["결과"]
    assert (house["취득세"], house["지방교육세"], house["농어촌특별세"]) == (0, 0, 1_200_000)


def test_hand_4_first_home_education_two_readings_same_as_house_tool():
    # 주택 200,000,000 × 1% = 2,000,000, 생애최초 200만원 공제형(제36조의3①2호) → 감면액 2,000,000(면제, 200만원 이하라 85% 아님)
    # 교육세 본문 200,000,000 × 1% × 50% × 20% = 200,000 → 감면율 100% → 0 (주택 도구와 같음). 줄이지 않으면 200,000
    # 농특세 1호 400,000 + 6호 (4,000,000 − min(4,000,000, 2,000,000)) × 10% = 200,000 → 600,000 (두 읽기 같음)
    r = res(tax_base=200_000_000, rate_percent=1, object_class="주택 유상거래", relief_type="공제", relief_amount=2_000_000,
            relief_article="제36조의3제1항제2호")
    assert r["최소납부세제"]["적용"] is False and "2,000,000원 이하" in r["최소납부세제"]["이유"]
    assert r["지방교육세"]["본문_금액"] == 200_000 and r["지방교육세"]["금액"] == 0
    assert r["지방교육세"]["다른_읽기"]["교육세를 줄이지 않는 경우"] == {"금액": 200_000, "납부_합계": 800_000}
    assert r["농어촌특별세"]["금액"] == 600_000 and "다른_읽기" not in r["농어촌특별세"]
    house = call("calc_acquisition_house", {"acquisition_date": "2026-03-10", "acquisition_price": 200_000_000, "adjusted_area": False,
                                            "house_count": 1, "over_85sqm": True, "first_home_eligible": True, "first_home_special": False})["결과"]
    assert (house["취득세"], house["지방교육세"], house["농어촌특별세"], house["납부_합계"]) == (0, 0, 600_000, 600_000)
    assert r["납부"]["합계"] == 600_000


def test_hand_5_surcharge_two_amounts():
    # 과세표준 1,000,000,000, 일반 4% = 40,000,000, 중과 8% = 80,000,000. 일반세율분 85% 감면 34,000,000
    #   중과 제외 일반세율 85%만 감면: 40,000,000 − 34,000,000 = 6,000,000
    #   일반세율분만 감면, 중과분 전액 납부: 80,000,000 − 34,000,000 = 46,000,000
    out = run(tax_base=1_000_000_000, surcharge_rate_percent=8)
    r = out["결과"]
    assert r["상태"] == "판정 필요"
    a, b = r["경우별"]["중과 제외 일반세율 85%만 감면"], r["경우별"]["일반세율분만 감면, 중과분 전액 납부"]
    assert (a["감면_후_취득세"], b["감면_후_취득세"]) == (6_000_000, 46_000_000)
    assert (a["감면액"], b["감면액"]) == (74_000_000, 34_000_000)
    assert "지방교육세" in dumps(out["확인할 것"])


def test_hand_6_cap_type_education_readings():
    # 50% 경감, 한도 1,000,000. 100,000,000 × 4% = 4,000,000 → min(2,000,000, 1,000,000) = 1,000,000
    # 교육세 본문 100,000,000 × 2% × 20% = 400,000 → 감면율 1,000,000/4,000,000 = 25% → 300,000. 정한 50%면 200,000
    # 농특세 1호 200,000 + 6호 2% 세액 2,000,000 → min(1,000,000, 1,000,000) = 1,000,000 감면 → 100,000 → 300,000 (두 읽기 같음)
    r = res(relief_type="한도", relief_percent=50, relief_cap=1_000_000)
    assert (r["감면액"], r["지방교육세"]["감면율"], r["지방교육세"]["금액"]) == (1_000_000, "25%", 300_000)
    assert r["지방교육세"]["다른_읽기"]["정한 감면율을 그대로 쓰는 경우"]["금액"] == 200_000
    assert r["농어촌특별세"]["금액"] == 300_000 and "다른_읽기" not in r["농어촌특별세"]
    assert r["납부"] == {"취득세": 3_000_000, "지방교육세": 300_000, "농어촌특별세": 300_000, "합계": 3_600_000}


def test_hand_7_minimum_tax_on_two_percent_world():
    # 공제 3,000,000, 과세표준 150,000,000 × 4% = 6,000,000 → 공제 3,000,000(면제 아님)
    # 2% 세액 3,000,000 ≤ 공제 3,000,000 → 2% 세계에서는 면제 → 3,000,000 > 200만원 → 85% = 2,550,000 감면 → 6호 45,000
    r = res(tax_base=150_000_000, relief_type="공제", relief_amount=3_000_000)
    assert (r["감면액"], r["최소납부세제"]["적용"]) == (3_000_000, False)
    assert (r["농어촌특별세"]["2%_세액"], r["농어촌특별세"]["2%_세액의_감면액"], r["농어촌특별세"]["본세분(제6호)"]) == (3_000_000, 2_550_000, 45_000)
    # 과세표준 100,000,000: 2% 세액 2,000,000 → 200만원 이하라 전액 감면 → 6호 0
    r = res(relief_type="공제", relief_amount=3_000_000)
    assert r["농어촌특별세"]["본세분(제6호)"] == 0


# ================================================================================================================
# 판 경계 — 경계마다 3건 이상
# ================================================================================================================

def test_support_bounds():
    for day in ("2017-12-31", "2029-01-01", "2015-06-01"):
        out = run(acquired_on=day)
        assert out["오류 종류"] == "범위 밖", out
    for day in ("2018-01-01", "2028-12-31", "2022-07-01"):
        assert res(acquired_on=day)["상태"] == "계산"


@pytest.mark.parametrize("day,expected", [("2018-01-01", False), ("2018-12-31", False), ("2019-01-01", True), ("2019-06-01", True)])
def test_boundary_2019_start_of_article_22_2(day, expected):
    # 부칙 제7조1호: 제22조의2는 2019.1.1.부터. 그 전 면제는 85% 제한 없이 전액
    r = res(acquired_on=day, relief_article="제22조의2제1항")
    assert r["최소납부세제"]["적용"] is expected
    assert r["감면액"] == (3_400_000 if expected else 4_000_000)


@pytest.mark.parametrize("day,expected", [("2019-12-31", False), ("2020-01-01", True), ("2020-01-14", True), ("2021-05-01", True)])
def test_boundary_2020_start_of_article_22_1(day, expected):
    out = run(acquired_on=day, relief_article="제22조제1항")
    assert out["결과"]["최소납부세제"]["적용"] is expected
    retro = any(j["항목"].startswith("시행일 전 적용") for j in out["판단"])
    assert retro is (day < "2020-01-15" and day >= "2020-01-01")


@pytest.mark.parametrize("day,expected", [("2018-06-01", False), ("2019-01-01", False), ("2020-12-31", False), ("2021-01-01", True), ("2021-06-30", True)])
def test_boundary_2021_article_57_2_2_limited(day, expected):
    # 2019.1.1. 판부터 제57조의2②는 '2020년 12월 31일까지로 한정' — 그 뒤 취득은 목록에서 빠져 85%
    out = run(acquired_on=day, relief_article="제57조의2제2항")
    assert out["결과"]["최소납부세제"]["적용"] is expected
    if expected:
        assert "2020.12.31.까지로 한정" in dumps(out["판단"])


@pytest.mark.parametrize("day,a74,a57_3", [("2021-12-31", True, False), ("2022-01-01", False, True), ("2022-12-31", False, True), ("2023-01-01", True, True)])
def test_boundary_2022_and_2023_list_changes(day, a74, a57_3):
    # 제74조①: 시작 2020.1.1., 2022.1.1. 판에 목록 → 2023.1.1. 판에서 빠짐. 제57조의3①: 2021.12.31.까지 목록, 2022.1.1. 판에서 빠짐
    assert applied(acquired_on=day, relief_article="제74조제1항") is a74
    assert applied(acquired_on=day, relief_article="제57조의3제1항") is a57_3


@pytest.mark.parametrize("day,expected", [("2021-12-31", False), ("2022-01-01", True), ("2023-05-01", True)])
def test_boundary_2022_aggregation(day, expected):
    # 30,000,000 × 4% = 1,200,000(200만원 이하). 합산 세액 3,000,000은 2022.1.1. 이후만 씀 → 85%: 1,200,000 × 85% = 1,020,000
    out = run(acquired_on=day, tax_base=30_000_000, aggregated_tax=3_000_000)
    r = out["결과"]
    assert r["최소납부세제"]["적용"] is expected
    assert r["감면액"] == (1_020_000 if expected else 1_200_000)
    assert ("aggregated_tax를 쓰지 않았습니다" in dumps(out["가정"])) is (not expected)


@pytest.mark.parametrize("day,a11,a44", [("2022-12-31", False, True), ("2023-01-01", True, False), ("2023-03-13", True, False), ("2023-03-14", True, False)])
def test_boundary_2023_retroactive_list(day, a11, a44):
    # 법률 제19232호(2023.3.14. 시행) 부칙 제2조: 2023.1.1. 이후 성립분부터 — 제11조① 빠짐, 제44조② 더함
    out11 = run(acquired_on=day, relief_article="제11조제1항")
    assert out11["결과"]["최소납부세제"]["적용"] is a11
    assert ("결과가 다릅니다" in dumps(out11["확인할 것"])) is ("2023-01-01" <= day < "2023-03-14")
    assert applied(acquired_on=day, relief_article="제44조제2항") is a44


@pytest.mark.parametrize("day,expected", [("2023-12-31", True), ("2024-01-01", False), ("2024-06-01", False)])
def test_boundary_2024_article_36_5(day, expected):
    assert applied(acquired_on=day, relief_article="제36조의5제1항") is expected


@pytest.mark.parametrize("day,expected", [("2024-12-31", True), ("2025-01-01", False), ("2025-07-01", False)])
def test_boundary_2025_article_36_3_1_1(day, expected):
    assert applied(acquired_on=day, relief_article="제36조의3제1항제1호") is expected
    # 제36조의3①2호는 어느 판에도 목록에 없음
    assert applied(acquired_on=day, relief_article="제36조의3제1항제2호") is True


@pytest.mark.parametrize("day,expected", [("2025-12-30", True), ("2025-12-31", False), ("2026-06-01", False)])
def test_boundary_20251231_article_34_8(day, expected):
    # 법률 제21309호: 제177조의2제1항제2호 개정은 공포한 날(2025.12.31.) 시행, 제34조⑧⑨ 더함
    assert applied(acquired_on=day, relief_article="제34조제8항") is expected


@pytest.mark.parametrize("day,a15,a63", [("2023-06-01", False, False), ("2025-12-31", False, False), ("2026-01-01", True, False), ("2028-12-31", True, False)])
def test_boundary_2026_article_15_2_and_63_5(day, a15, a63):
    assert applied(acquired_on=day, relief_article="제15조제2항") is a15
    assert applied(acquired_on=day, relief_article="제63조제5항") is a63


def test_start_dates_every_edition_agree_with_current_text():
    # 판마다 늦춘 날(2020 → 2022 → 2023 → 2026/2029)은 늦춘 판이 그 앞 기간을 덮어, 지원 기간 어느 날이든 현행 문언과 결론이 같음
    cur = rate_rows("local_relief.start_dates")[-1].value
    for ref, now in ((LR.parse_ref("제15조제2항"), date(2026, 1, 1)), (LR.parse_ref("제63조제5항"), date(2029, 1, 1))):
        assert LR.start_date(cur, ref)[1][0][0] == now
        day = LR.SUPPORT_FROM
        while day <= LR.SUPPORT_TO:
            row = LR.known_rate("local_relief.start_dates", day)
            start = LR.start_date(row.value, ref)[1][0][0]
            assert (day >= start) is (day >= now), (ref, day, start)
            day += timedelta(days=30)


@pytest.mark.parametrize("day,label", [("2019-01-01", "나목1)"), ("2020-08-11", "나목1)"), ("2020-08-12", "다목1)"), ("2026-03-10", "다목1)")])
def test_boundary_education_item_label(day, label):
    assert label in res(acquired_on=day, relief_type="감면율", relief_percent=50)["지방교육세"]["근거"]


# 이자상당액 판 ------------------------------------------------------------------------------------------------

def _claw(**kw):
    base = dict(acquired_on="2020-01-10", tax_base=500_000_000, relief_type="감면율", relief_percent=50,
                payment_due="2020-03-10", clawback_on="2021-03-10")
    return run(**{**base, **kw})


def test_boundary_interest_2020_01_15():
    # 2020-03-11~2021-03-10 365일 × 10,000,000 × 25/100,000 = 912,500
    assert _claw(relief_granted_on="2020-01-14")["결과"]["추징"]["이자상당액"] == 0
    assert _claw(relief_granted_on="2020-01-15")["결과"]["추징"]["이자상당액"] == 912_500
    out = _claw()
    c = out["결과"]["추징"]
    assert c["이자상당액"] is None and c["이자상당액_경우별"] == {"2020.1.15. 이후 감면받은 경우": 912_500, "2020.1.14. 이전에 감면받은 경우": 0}
    assert "relief_granted_on" in out["필요한 입력"]
    assert _claw(acquired_on="2020-01-15")["결과"]["추징"]["이자상당액"] == 912_500


@pytest.mark.parametrize("due,on,expected", [
    ("2023-06-30", "2023-12-31", 460_000),             # 184일 × 25
    ("2023-06-30", "2024-01-01", 462_200),             # 184일 × 25 + 1일 × 22 (2,200)
    ("2023-12-31", "2024-06-30", 400_400),             # 182일 × 22
    ("2023-06-30", "2023-06-30", 0),                   # 기간 없음
])
def test_boundary_interest_rate_2024(due, on, expected):
    out = run(acquired_on="2023-05-01", tax_base=500_000_000, relief_type="감면율", relief_percent=50, payment_due=due, clawback_on=on)
    assert out["결과"]["추징"]["이자상당액"] == expected


def test_interest_not_for_non_real_estate_or_unavoidable():
    assert _claw(acquired_on="2021-01-10", payment_due="2021-03-10", clawback_on="2022-03-10", object_class="부동산 외")["결과"]["추징"]["이자상당액"] == 0
    assert _claw(acquired_on="2021-01-10", payment_due="2021-03-10", clawback_on="2022-03-10", unavoidable=True)["결과"]["추징"]["이자상당액"] == 0
    # 부분 추징 40%: 10,000,000 × 0.4 = 4,000,000 × 365일 × 25/100,000 = 365,000
    c = _claw(acquired_on="2021-01-10", payment_due="2021-03-10", clawback_on="2022-03-10", clawback_ratio=0.4)["결과"]["추징"]
    assert (c["추징세액"], c["이자상당액"]) == (4_000_000, 365_000)


def test_interest_after_checked_date_is_assumption():
    out = _claw(acquired_on="2026-06-01", payment_due="2026-07-31", clawback_on="2027-07-31")
    assert "바뀌지 않았다고 보고" in dumps(out["가정"])
    assert out["결과"]["추징"]["이자상당액"] == 10_000_000 * 365 * 22 // 100_000


# ================================================================================================================
# 제177조의2 판단의 나머지 길
# ================================================================================================================

def test_threshold_exactly_two_million():
    # 50,000,000 × 4% = 2,000,000 → 200만원 이하 → 전액 면제. 50,000,025 × 4% = 2,000,001 → 85% = 1,700,000(원 미만 버림)
    r = res(tax_base=50_000_000)
    assert (r["감면액"], r["최소납부세제"]["적용"]) == (2_000_000, False)
    r = res(tax_base=50_000_025)
    assert (r["감면_전_취득세"], r["감면액"], r["감면_후_취득세"], r["납부"]["취득세"]) == (2_000_001, 1_700_000, 300_001, 300_000)


def test_rate_type_and_partial_rate_never_minimum():
    r = res(relief_type="감면율", relief_percent=75)
    assert (r["감면액"], r["최소납부세제"]["적용"]) == (3_000_000, False) and "면제 아님" in r["최소납부세제"]["이유"]
    r = res(relief_type="감면율", relief_percent=100)
    assert (r["감면액"], r["최소납부세제"]["적용"]) == (3_400_000, True)


def test_article_too_coarse_gives_two_cases():
    # 2025.1.1. 판 목록은 제36조의3제1항제1호만 — '제36조의3제1항'으로는 판정 못 함
    out = run(acquired_on="2025-03-01", relief_article="제36조의3제1항")
    r = out["결과"]
    assert r["상태"] == "판정 필요" and "제36조의3제1항제1호" in dumps(r["판정 필요"])
    cases = r["경우별"]
    assert cases["제177조의2를 적용하는 경우"]["감면액"] == 3_400_000 and cases["제177조의2를 적용하지 않는 경우"]["감면액"] == 4_000_000
    # 200만원 이하면 두 경우가 같아 한 값
    r = res(acquired_on="2025-03-01", relief_article="제36조의3제1항", tax_base=40_000_000)
    assert r["상태"] == "계산" and "상관없이 같은 금액" in r["최소납부세제"]["이유"]


def test_start_date_split_but_same_conclusion():
    # 제57조의2③은 5호·7호만 2019.1.1., 나머지 2018.1.1. — 2019년 뒤 취득이면 어느 쪽이든 적용
    out = run(acquired_on="2020-05-01", relief_article="제57조의2제3항")
    assert out["결과"]["상태"] == "계산" and out["결과"]["최소납부세제"]["적용"] is True
    assert "어느 쪽이든 적용" in dumps(out["판단"])
    out = run(acquired_on="2018-05-01", relief_article="제57조의2제3항")
    assert out["결과"]["상태"] == "판정 필요"


def test_ordinance_and_other_bases():
    out = run(relief_basis="감면조례", relief_article="○○시 감면조례 제5조")
    assert out["결과"]["최소납부세제"]["적용"] is True and "제3항" in dumps(out["확인할 것"])
    assert applied(relief_basis="감면조례", relief_article="○○시 감면조례 제5조", ordinance_minimum_tax=False) is False
    assert applied(relief_basis="감면조례(조세특례제한법 위임)", relief_article="○○시 감면조례 제7조") is False
    assert applied(relief_basis="조세특례제한법", relief_article="조세특례제한법 제120조") is False


def test_override_minimum_tax_applies():
    assert applied(relief_article="제73조제1항") is False          # 목록(제73조)
    assert applied(relief_article="제73조제1항", minimum_tax_applies=True) is True
    assert applied(relief_article="아무 글", minimum_tax_applies=False) is False


def test_list_parser_reads_every_edition():
    for row in rate_rows("local_relief.exclusions"):
        entries = LR.parse_list(row.value["text"])
        assert entries and all(e.first[0] > 0 for e in entries)
    cur = rate_rows("local_relief.exclusions")[-1].value["text"]
    day = date(2026, 3, 10)
    assert LR.lookup(cur, LR.parse_ref("제8조"), day)[0] == "yes"                # 제7조부터 제9조까지
    assert LR.lookup(cur, LR.parse_ref("제41조제6항"), day)[0] == "yes"          # 제41조제1항부터 제6항까지
    assert LR.lookup(cur, LR.parse_ref("제41조제7항"), day)[0] == "no"
    assert LR.lookup(cur, LR.parse_ref("제41조"), day)[0] == "partial"
    assert LR.lookup(cur, LR.parse_ref("제85조의2제1항제5호"), day)[0] == "yes"  # 제4호ㆍ제5호
    assert LR.lookup(cur, LR.parse_ref("제13조제4항"), day)[0] == "yes"          # 제13조제3항ㆍ제4항
    assert LR.parse_ref("지방세특례제한법 제22조의2①") == (22, 2, 1, None, 0)
    assert LR.parse_ref("제60조제3항제1호의2") == (60, 0, 3, 1, 2)


# ================================================================================================================
# 지방교육세·농특세 입력
# ================================================================================================================

def test_rural_flags_and_vehicle_defaults():
    r = res(relief_type="감면율", relief_percent=50, rural_exempt_relief=True, rural_exempt_base=True)
    assert r["농어촌특별세"]["금액"] == 0
    r = res(relief_type="감면율", relief_percent=50, rural_exempt_relief=True)
    assert (r["농어촌특별세"]["감면분(제1호)"], r["농어촌특별세"]["본세분(제6호)"]) == (0, 100_000)
    out = run(tax_base=50_000_000, rate_percent=7, object_class="자동차", relief_article="제22조의2제1항")
    r = out["결과"]
    assert r["지방교육세"]["금액"] == 0 and r["농어촌특별세"]["본세분(제6호)"] == 0
    assert r["농어촌특별세"]["감면분(제1호)"] == 595_000 and "rural_exempt_relief" in dumps(out["확인할 것"])


def test_general_rate_below_two_percent_has_no_education_base():
    r = res(object_class="부동산 외", rate_percent=1.5, relief_type="감면율", relief_percent=50)
    assert r["지방교육세"]["본문_금액"] == 0


# ================================================================================================================
# 입력 오류·범위 밖
# ================================================================================================================

@pytest.mark.parametrize("kw,text", [
    ({"relief_type": "감면율"}, "relief_percent가 필요"),
    ({"relief_type": "한도", "relief_percent": 50}, "relief_cap가 필요"),
    ({"relief_percent": 50}, "넣지 않습니다"),
    ({"relief_article": "스물두조"}, "조·항·호로"),
    ({"clawback_on": "2026-12-01"}, "payment_due"),
    ({"payment_due": "2026-05-01"}, "추징(clawback_on)을 넣을 때만"),
    ({"surcharge_rate_percent": 4}, "보다 커야"),
    ({"aggregated_tax": 1}, "이상이어야"),
    ({"minimum_tax_applies": True, "relief_basis": "감면조례"}, "relief_basis='지방세특례제한법'일 때만"),
    ({"ordinance_minimum_tax": True}, "relief_basis='감면조례'일 때만"),
    ({"rate_percent": 1.23456}, "소수 넷째 자리"),
    ({"clawback_on": "2026-01-01", "payment_due": "2026-05-10"}, "취득일보다 이릅니다"),
    ({"clawback_on": "2026-06-01", "payment_due": "2026-05-10", "relief_granted_on": "2026-07-01"}, "보다 늦습니다"),
])
def test_input_errors(kw, text):
    out = run(**kw)
    assert out.get("오류 종류") == "입력" and text in dumps(out), out


@pytest.mark.parametrize("kw", [
    {"relief_type": "감면율", "relief_percent": 50, "surcharge_rate_percent": 8},
    {"surcharge_rate_percent": 8, "clawback_on": "2027-01-01", "payment_due": "2026-05-09"},
    {"clawback_on": "2027-01-01", "payment_due": "2026-05-09", "refunded_before_clawback": True},
])
def test_out_of_range(kw):
    assert run(**kw)["오류 종류"] == "범위 밖"


def test_schema_rejects_bad_values():
    for kw in ({"rate_percent": 0}, {"relief_type": "세율경감"}, {"clawback_ratio": 1.5}, {"tax_base": True}, {"relief_percent": 120}):
        with pytest.raises(ToolError):
            run(**kw)


def test_scope_out_and_handoff_always_present():
    out = run()
    assert any("2015.1.1.~2017.12.31." in x for x in out["범위 밖"]) and any("재산세·등록면허세" in x for x in out["범위 밖"])
    assert any("환급·충당" in x for x in out["범위 밖"]) and any("가산세" in x for x in out["범위 밖"])
    assert [h["도구"] for h in out["감면_요건_확인"]] == ["local_tax_relief_guide", "law_article", "law_article"]
    assert out["감면_요건_확인"][2]["article"] == "57의2"


@pytest.mark.parametrize("day,article,expected", [
    # 2018~2024년 판 목록의 '제20조제1호'는 항이 없는 제20조의 제1호만 — 제2호·제3호는 목록 밖이라 85%
    ("2023-05-01", "제20조제1호", False), ("2023-05-01", "제20조제2호", True), ("2023-05-01", "제20조제3호", True),
    ("2018-06-01", "제20조제2호", True), ("2024-06-01", "제20조제1호", False),
])
def test_article_without_paragraph_item(day, article, expected):
    assert applied(acquired_on=day, relief_article=article) is expected


def test_article_without_paragraph_needs_item():
    r = res(acquired_on="2023-05-01", relief_article="제20조")
    assert r["상태"] == "판정 필요" and "제20조제1호" in dumps(r["판정 필요"])
    cur = rate_rows("local_relief.exclusions")[4].value["text"]   # 2024.1.1. 판
    assert LR.lookup(cur, LR.parse_ref("제20조제2호"), date(2024, 6, 1))[0] == "no"


def test_rural_6_threshold_reading_by_actual_tax():
    # 80,000,000 × 4% = 3,200,000(200만원 초과) → 85% 2,720,000 감면, 1호 544,000
    # 기본: 2% 세액 1,600,000 ≤ 200만원 → 2% 세액 전액 감면 → 6호 0 → 농특세 544,000
    # 다른 읽기(200만원을 산출세액 3,200,000으로 판단): 2% 세액에도 85% → 240,000 × 10% = 24,000 → 568,000
    out = run(tax_base=80_000_000)
    rural = out["결과"]["농어촌특별세"]
    assert (rural["금액"], rural["본세분(제6호)"]) == (544_000, 0)
    alt = rural["다른_읽기"]["2% 세액에 다시 적용하되 200만원은 산출세액으로 판단하는 경우"]
    assert (alt["본세분(제6호)"], alt["금액"]) == (24_000, 568_000)
    assert "산출세액 3,200,000원으로 판단하면" in dumps(out["확인할 것"])
    # 2% 세액도 200만원 초과(과세표준 2억, 2% 세액 4,000,000)면 두 판단이 같아 이 다른 읽기는 없음
    alts = res(tax_base=200_000_000)["농어촌특별세"].get("다른_읽기", {})
    assert "2% 세액에 다시 적용하되 200만원은 산출세액으로 판단하는 경우" not in alts
