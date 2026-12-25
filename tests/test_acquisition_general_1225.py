"""부동산 취득세(일반)와 과점주주 간주취득 — 조문에서 손으로 계산한 금액과 대조."""
from tests._helpers import call_raw, dumps


def acq(**a): return call_raw("acquisition_tax", a)
def deemed(**a): return call_raw("deemed_acquisition_majority_shareholder", a)
def amounts(r): return tuple(r["결과"][k] for k in ("취득세", "지방교육세", "농어촌특별세", "합계"))


def test_purchase_of_non_farmland_and_farmland():
    # 지방세법 제11조①7호나목 4%: 10억 × 4% = 4,000만. 지방교육세 (4%−2%)×20% = 0.4% → 400만(제151조①1호). 농특세 2%×10% = 0.2% → 200만(농특세법 제5조①6호)
    r = acq(cause="매매·교환", asset="농지 외 부동산", tax_base=1_000_000_000, acquired_on="2026-03-10")
    assert amounts(r) == (40_000_000, 4_000_000, 2_000_000, 46_000_000)
    # 취득일부터 60일: 3.10. + 60일 = 5.9.(토) → 5.11.(월) (지방세법 제20조①, 지방세기본법 제24조①)
    assert (r["결과"]["기한(이월 전)"], r["결과"]["신고·납부기한"], r["결과"]["납세의무 성립일"]) == ("2026-05-09", "2026-05-11", "2026-03-10")
    # 7호가목 농지 3%: 2억 × 3% = 600만, 지방교육세 2억 × 1% × 20% = 40만, 농특세 2억 × 0.2% = 40만
    r = acq(cause="매매·교환", asset="농지", tax_base=200_000_000, acquired_on="2026-10-26")
    assert amounts(r) == (6_000_000, 400_000, 400_000, 6_800_000)
    assert (r["결과"]["기한(이월 전)"], r["결과"]["신고·납부기한"]) == ("2026-12-25", "2026-12-28")     # 12.25.(금) 성탄절 → 12.28.(월)


def test_inheritance_gift_and_original_acquisition():
    # 1호나목 상속 2.8%: 5억 → 1,400만, 지방교육세 5억 × 0.8% × 20% = 80만, 농특세 100만. 기한: 상속개시일이 속하는 달의 말일(1.31.)부터 6개월 → 7.31.
    r = acq(cause="상속", asset="농지 외 부동산", tax_base=500_000_000, acquired_on="2026-01-15")
    assert amounts(r) == (14_000_000, 800_000, 1_000_000, 15_800_000) and r["결과"]["신고·납부기한"] == "2026-07-31"
    assert acq(cause="상속", asset="농지 외 부동산", tax_base=500_000_000, acquired_on="2026-01-15", heir_abroad=True)["결과"]["기한(이월 전)"] == "2026-10-31"
    # 1호가목 상속 농지 2.3%: 1억 → 230만, 지방교육세 1억 × 0.3% × 20% = 6만, 농특세 20만
    assert amounts(acq(cause="상속", asset="농지", tax_base=100_000_000, acquired_on="2026-01-15")) == (2_300_000, 60_000, 200_000, 2_560_000)
    # 2호 증여 3.5%: 3억 → 1,050만, 지방교육세 3억 × 1.5% × 20% = 90만, 농특세 60만. 기한: 취득일이 속하는 달의 말일(5.31.)부터 3개월 → 8.31.
    r = acq(cause="증여", asset="주택", tax_base=300_000_000, acquired_on="2026-05-20")
    assert amounts(r) == (10_500_000, 900_000, 600_000, 12_000_000) and r["결과"]["신고·납부기한"] == "2026-08-31"
    # 2호 단서 비영리사업자 2.8%
    assert amounts(acq(cause="증여", asset="농지 외 부동산", tax_base=300_000_000, acquired_on="2026-05-20", nonprofit=True))[:2] == (8_400_000, 480_000)
    # 3호 원시취득 2.8%: 8억 → 2,240만, 128만, 160만
    assert amounts(acq(cause="원시취득", asset="농지 외 부동산", tax_base=800_000_000, acquired_on="2026-08-03")) == (22_400_000, 1_280_000, 1_600_000, 25_280_000)


def test_one_house_inheritance_special_rate_and_exemptions():
    # 제15조①2호가목: 2.8% − 2% = 0.8% → 4억 × 0.8% = 320만. 지방교육세는 표준세율 기준 4억 × 0.8% × 20% = 64만. 농특세는 비과세(농특세법 제4조10호의4)
    r = acq(cause="상속", asset="주택", tax_base=400_000_000, acquired_on="2026-02-10", one_house_inheritance=True)
    assert amounts(r) == (3_200_000, 640_000, 0, 3_840_000) and "제4조제10호의4" in dumps(r["판단"])
    # 면세점: 취득가액 50만원 이하(제17조①)
    r = acq(cause="매매·교환", asset="농지 외 부동산", tax_base=500_000, acquired_on="2026-03-10")
    assert amounts(r) == (0, 0, 0, 0) and "제17조" in dumps(r["판단"])
    assert amounts(acq(cause="매매·교환", asset="농지 외 부동산", tax_base=500_010, acquired_on="2026-03-10"))[0] == 20_000
    # 등기 접수일이 기한보다 빠르면 그 날까지(제20조④)
    assert acq(cause="매매·교환", asset="농지 외 부동산", tax_base=1_000_000_000, acquired_on="2026-03-10", registered_on="2026-03-20")["결과"]["신고·납부기한"] == "2026-03-20"


def test_scope_and_notices():
    r = acq(cause="매매·교환", asset="농지 외 부동산", tax_base=1_000_000_000, acquired_on="2026-03-10")
    assert "제13조" in dumps(r["주의"]) and "조문 MCP" in dumps(r["주의"])
    assert "calc_acquisition_house" in acq(cause="매매·교환", asset="주택", tax_base=500_000_000, acquired_on="2026-03-10")["error"]
    assert "error" in acq(cause="매매·교환", asset="농지 외 부동산", tax_base=1_000_000_000, acquired_on="2022-12-31")
    assert "error" in acq(cause="상속", asset="농지", tax_base=1, acquired_on="2026-03-10", nonprofit=True)


def test_deemed_acquisition_of_majority_shareholder():
    # 최초(시행령 제11조①): 60% 전부. 과세표준 50억 × 60% = 30억(제10조의6④), 취득세 2%(제15조②3호) = 6,000만, 농특세 = 취득세 × 10% = 600만(농특세법 제5조⑤), 지방교육세 없음(제151조①1호 괄호)
    r = deemed(case="최초", ratio_after=0.6, property_total=5_000_000_000, acquired_on="2026-03-10")
    assert (r["결과"]["과세표준"],) + amounts(r) == (3_000_000_000, 60_000_000, 0, 6_000_000, 66_000_000) and r["결과"]["신고·납부기한"] == "2026-05-11"
    # 지분 증가(시행령 제11조②): 60% → 70%는 증가분 10%만
    r = deemed(case="지분 증가", ratio_after=0.7, ratio_before_max=0.6, property_total=5_000_000_000, acquired_on="2026-03-10")
    assert (r["결과"]["과세표준"],) + amounts(r) == (500_000_000, 10_000_000, 0, 1_000_000, 11_000_000)
    # 이전 최고비율(70%)보다 늘지 않으면 부과하지 않음(같은 항 단서)
    r = deemed(case="지분 증가", ratio_after=0.65, ratio_before_max=0.7, property_total=5_000_000_000, acquired_on="2026-03-10")
    assert amounts(r) == (0, 0, 0, 0) and "부과하지 않음" in dumps(r["판단"])
    # 다시 과점주주(시행령 제11조③): 이전에 과점주주가 된 당시 55% → 다시 62%면 7%만
    r = deemed(case="다시 과점주주", ratio_after=0.62, ratio_before_max=0.55, property_total=5_000_000_000, acquired_on="2026-03-10")
    assert r["결과"]["과세표준"] == 350_000_000 and r["결과"]["취득세"] == 7_000_000
    # 법인설립 때 취득은 취득으로 보지 않음(법 제7조⑤ 괄호)
    assert amounts(deemed(case="최초", ratio_after=1.0, property_total=5_000_000_000, acquired_on="2026-03-10", at_incorporation=True)) == (0, 0, 0, 0)
    assert "error" in deemed(case="최초", ratio_after=0.5, property_total=1, acquired_on="2026-03-10")
    assert "error" in deemed(case="지분 증가", ratio_after=0.7, ratio_before_max=0.4, property_total=1, acquired_on="2026-03-10")
    # 다시 과점주주: 비교하는 비율은 이전에 과점주주가 된 당시의 비율(50% 초과) — 직전 비율 30%를 넣으면 오류
    assert "50% 초과" in deemed(case="다시 과점주주", ratio_after=0.6, ratio_before_max=0.3, property_total=5_000_000_000, acquired_on="2026-03-10")["error"]
    assert amounts(deemed(case="다시 과점주주", ratio_after=0.6, ratio_before_max=0.6, property_total=5_000_000_000, acquired_on="2026-03-10")) == (0, 0, 0, 0)


def test_qualified_merger_and_burdened_gift():
    # 합병(제11조⑤ → 7호나목 4%): 10억 → 4,000만·400만·200만. 특례 안내가 주의에 있어야 함
    r = acq(cause="합병·분할", asset="농지 외 부동산", tax_base=1_000_000_000, acquired_on="2026-03-10")
    assert amounts(r) == (40_000_000, 4_000_000, 2_000_000, 46_000_000) and "제15조제1항제3호" in dumps(r["주의"])
    # 합병·분할의 신고기한 구분(60일 / 말일부터 3개월)은 원문으로 확인하지 못해 내지 않음 — 세액만
    assert r["결과"]["신고·납부기한"] is None and "계산하지 않음" in r["결과"]["계산"] and "기한(이월 전)" not in r["결과"]
    assert "error" in acq(cause="합병·분할", asset="농지 외 부동산", tax_base=1, acquired_on="2026-03-10", registered_on="2026-03-20")
    assert "제10조의5제3항제2호" in dumps(r["판단"]) and "시행령 제18조의4제1항제2호" in dumps(r["판단"]) and "60일인지" in r["결과"]["기한을 내지 않는 까닭"]
    # 법인세법 제44조제2항·제3항의 합병(제15조①3호): 4% − 2% = 2% → 2,000만. 지방교육세는 표준세율 기준 400만(제151조①1호), 농특세 비과세(농특세법 제4조10호의4)
    r = acq(cause="합병·분할", asset="농지 외 부동산", tax_base=1_000_000_000, acquired_on="2026-03-10", qualified_merger=True)
    assert amounts(r) == (20_000_000, 4_000_000, 0, 24_000_000) and "제15조제1항제3호" in dumps(r["판단"])
    assert "error" in acq(cause="합병·분할", asset="농지 외 부동산", tax_base=1, acquired_on="2023-03-13")
    assert "error" in acq(cause="매매·교환", asset="농지 외 부동산", tax_base=1, acquired_on="2026-03-10", qualified_merger=True)
    # 부담부 증여의 채무 부분: 세율은 유상(4%), 기한은 부담부 증여 전체와 같이 말일부터 3개월(제20조①) — 5.20. 취득 → 8.31.(월)
    r = acq(cause="매매·교환", asset="농지 외 부동산", tax_base=200_000_000, acquired_on="2026-05-20", burdened_gift=True)
    assert amounts(r)[0] == 8_000_000 and r["결과"]["신고·납부기한"] == "2026-08-31" and "부담부" in r["결과"]["계산"]
    assert acq(cause="매매·교환", asset="농지 외 부동산", tax_base=200_000_000, acquired_on="2026-05-20")["결과"]["기한(이월 전)"] == "2026-07-19"
    assert "burdened_gift" in dumps(acq(cause="증여", asset="농지 외 부동산", tax_base=1_000_000, acquired_on="2026-05-20")["주의"])
    # 등기 접수일로 기한이 바뀌면 휴일 이월 줄을 남기지 않는다
    r = acq(cause="매매·교환", asset="농지", tax_base=200_000_000, acquired_on="2026-10-26", registered_on="2026-12-26")["결과"]
    assert r["신고·납부기한"] == "2026-12-26" and "기한 이월" not in r


def test_find_tool_routes_to_new_tools():
    from tests._helpers import call
    assert call("find_tool", {"query": "상가 매매 취득세"})["결과"]["후보"][0]["도구"] == "acquisition_tax"
    assert call("find_tool", {"query": "과점주주 간주취득세"})["결과"]["후보"][0]["도구"] == "deemed_acquisition_majority_shareholder"
    assert call("find_tool", {"query": "중고차 취득세"})["결과"]["후보"][0]["도구"] == "vehicle_acquisition_tax"


def test_partition_repair_special_cases_1225b():
    """조문 대조에서 빠져 있던 것: 공유물 분할 2.3%(제11조①5·6호), 세율 특례(제15조①1·4·5·6·7호), 중과기준세율만(제15조②1·2호)."""
    base = dict(asset="농지 외 부동산", acquired_on="2026-03-10")
    # 공유물 분할 3억: 2.3% → 690만, 지방교육세 3억×(2.3%−2%)×20% = 18만, 농특세 3억×2%×10% = 60만
    assert amounts(acq(cause="공유물·합유물 분할", tax_base=300_000_000, **base)) == (6_900_000, 180_000, 600_000, 7_680_000)
    # 제15조①4호 특례: 2.3% − 2% = 0.3% → 90만. 농특세 비과세는 제1호~제3호뿐이라 60만 그대로
    r = acq(cause="공유물·합유물 분할", tax_base=300_000_000, special_case="공유물 분할", **base)
    assert amounts(r) == (900_000, 180_000, 600_000, 1_680_000) and "제15조제1항제4호" in dumps(r["판단"])
    # 공유물 분할의 신고기한 구분(60일 / 말일부터 3개월)도 원문으로 확인하지 못해 합병·분할처럼 내지 않음
    assert r["결과"]["신고·납부기한"] is None and "공유물·합유물의 분할" in r["결과"]["기한을 내지 않는 까닭"]
    assert "error" in acq(cause="공유물·합유물 분할", tax_base=1_000_000, registered_on="2026-03-20", **base)
    # 이혼 재산분할(제15조①6호): 무상취득 3.5% − 2% = 1.5% → 450만, 지방교육세 90만, 농특세 60만. 기한은 말일부터 3개월
    r = acq(cause="증여", tax_base=300_000_000, special_case="재산분할", **base)
    assert amounts(r) == (4_500_000, 900_000, 600_000, 6_000_000) and r["결과"]["신고·납부기한"] == "2026-06-30"
    # 환매(제15조①1호): 4% − 2% = 2%, 농특세 비과세(농어촌특별세법 제4조제10호의4)
    assert amounts(acq(cause="매매·교환", tax_base=300_000_000, special_case="환매", **base)) == (6_000_000, 1_200_000, 0, 7_200_000)
    # 면적이 늘지 않는 개수·지목변경(제15조②): 2%만, 지방교육세 없음(제151조①1호 괄호), 농특세 2%×10%
    r = acq(cause="개수·지목변경", tax_base=100_000_000, **base)
    assert amounts(r) == (2_000_000, 0, 200_000, 2_200_000) and "제15조제2항" in dumps(r["판단"])
    for bad in (dict(cause="매매·교환", special_case="공유물 분할"), dict(cause="증여", special_case="환매"), dict(cause="개수·지목변경", special_case="건축물 이전"),
                dict(cause="상속", asset="주택", special_case="재산분할", one_house_inheritance=True)):
        assert "error" in acq(**({"tax_base": 1_000_000, **base} | bad)), bad
    assert "special_case='재산분할'" in dumps(acq(cause="증여", tax_base=1_000_000, **base)["주의"])
    assert "cause='개수·지목변경'" in dumps(acq(cause="원시취득", tax_base=1_000_000, **base)["주의"])


def test_disappearance_installment_and_scope_1225b():
    # 실종으로 인한 상속(제20조①): 실종선고일(2026-03-15)이 속하는 달의 말일부터 6개월 → 9.30.(수). 성립일은 상속개시일 그대로
    r = acq(cause="상속", asset="농지 외 부동산", tax_base=100_000_000, acquired_on="2025-06-30", disappearance_declared_on="2026-03-15")
    assert r["결과"]["신고·납부기한"] == "2026-09-30" and r["결과"]["납세의무 성립일"] == "2025-06-30" and "실종선고일" in r["결과"]["계산"]
    assert acq(cause="상속", asset="농지 외 부동산", tax_base=100_000_000, acquired_on="2025-06-30")["결과"]["신고·납부기한"] == "2025-12-31"
    r = acq(cause="상속", asset="농지 외 부동산", tax_base=1, acquired_on="2025-06-30", disappearance_declared_on="2026-03-15", heir_abroad=True)
    assert r["결과"]["신고·납부기한"] == "2026-12-31"
    assert "error" in acq(cause="증여", asset="농지 외 부동산", tax_base=1, acquired_on="2026-03-10", disappearance_declared_on="2026-03-15")
    assert "error" in acq(cause="상속", asset="농지 외 부동산", tax_base=1, acquired_on="2026-03-10", disappearance_declared_on="2026-03-09")
    # 연부취득(제10조 단서·제17조): 총 1억원 상가의 1회분 40만원 — 면세점은 취득가액 1억원으로 봄 → 16,000 + 1,600 + 800
    base = dict(cause="매매·교환", asset="농지 외 부동산", acquired_on="2026-03-10")
    assert amounts(acq(tax_base=400_000, total_price=100_000_000, **base)) == (16_000, 1_600, 800, 18_400)
    assert amounts(acq(tax_base=400_000, **base)) == (0, 0, 0, 0) and amounts(acq(tax_base=400_000, total_price=500_000, **base)) == (0, 0, 0, 0)
    assert amounts(acq(tax_base=400_000, total_price=500_001, **base))[0] == 16_000 and "error" in acq(tax_base=400_000, total_price=399_999, **base)
    # 연부는 매매·교환만 — 다른 원인으로 넣어 면세점을 넘기는 길을 막음. 연부 안내도 매매·교환 결과에만
    for c in ("상속", "증여", "원시취득", "공유물·합유물 분할", "개수·지목변경", "합병·분할"):
        assert "error" in acq(cause=c, asset="농지 외 부동산", tax_base=400_000, total_price=100_000_000, acquired_on="2026-03-10"), c
        assert "total_price" not in dumps(acq(cause=c, asset="농지 외 부동산", tax_base=400_000, acquired_on="2026-03-10")["주의"]), c
    assert "error" in acq(tax_base=400_000, total_price=100_000_000, burdened_gift=True, **base) and "total_price" in dumps(acq(tax_base=400_000, **base)["주의"])
    # 세율 특례와 취득 원인의 짝
    for c, sc in (("매매·교환", "재산분할"), ("공유물·합유물 분할", "재산분할"), ("상속", "건축물 이전"), ("증여", "건축물 이전"), ("합병·분할", "형식적 취득"), ("상속", "형식적 취득")):
        assert "error" in acq(cause=c, asset="농지 외 부동산", tax_base=1_000_000, acquired_on="2026-03-10", special_case=sc), (c, sc)
    assert "error" in acq(tax_base=1_000_000, special_case="환매", burdened_gift=True, **base)
    assert amounts(acq(cause="원시취득", asset="농지 외 부동산", tax_base=100_000_000, acquired_on="2026-03-10", special_case="건축물 이전")) == (800_000, 160_000, 200_000, 1_160_000)
    # 합병·분할은 기한을 내지 않으므로 공휴일표 밖 안내도 붙지 않음
    assert "공휴일표" not in dumps(acq(cause="합병·분할", asset="농지 외 부동산", tax_base=1_000_000, acquired_on="2027-12-20")["주의"])
    assert acq(cause="개수·지목변경", asset="농지 외 부동산", tax_base=1_000_000, acquired_on="2026-03-10")["계산"]["지방교육세"].startswith("부과하지 않음")
    # 지원 범위: 2023.3.14. 개정 전 조문은 다루지 않음. 2027년 취득분은 개정 미확인 알림(두 도구), 2026년분에는 없음
    assert "error" in acq(cause="매매·교환", asset="농지 외 부동산", tax_base=1, acquired_on="2023-03-13")
    assert "error" not in acq(cause="매매·교환", asset="농지 외 부동산", tax_base=1, acquired_on="2023-03-14")
    assert "error" not in acq(cause="매매·교환", asset="농지 외 부동산", tax_base=1, acquired_on="2027-12-31")
    assert "error" in acq(cause="매매·교환", asset="농지 외 부동산", tax_base=1, acquired_on="2028-01-01")
    note = "2027년 취득분은 개정 여부를 조문 MCP에서 확인"
    assert note in dumps(acq(tax_base=1_000_000, **(base | {"acquired_on": "2027-01-01"}))["주의"]) and note not in dumps(acq(tax_base=1_000_000, **(base | {"acquired_on": "2026-12-31"}))["주의"])
    d = dict(case="최초", ratio_after=0.6, property_total=5_000_000_000)
    assert note in dumps(deemed(acquired_on="2027-03-02", **d)["주의"]) and note not in dumps(deemed(acquired_on="2026-03-10", **d)["주의"])
    assert "error" in deemed(acquired_on="2023-03-13", **d) and "의결권 없는 주식" in dumps(deemed(acquired_on="2026-03-10", **d)["주의"])
    # 기한 경계: 8월 상속 → 2027-02-28(일) → 3.1.(삼일절) → 3.2. / 9월 상속 → 2027-03-31 / 노동절 5.1.(금) → 5.4.
    assert acq(cause="상속", asset="농지 외 부동산", tax_base=1_000_000, acquired_on="2026-08-10")["결과"]["신고·납부기한"] == "2027-03-02"
    assert acq(cause="상속", asset="농지 외 부동산", tax_base=1_000_000, acquired_on="2026-09-10")["결과"]["신고·납부기한"] == "2027-03-31"
    assert acq(tax_base=1_000_000, **(base | {"acquired_on": "2026-03-02"}))["결과"]["신고·납부기한"] == "2026-05-04"
