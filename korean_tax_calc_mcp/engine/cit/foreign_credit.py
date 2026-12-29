"""법인세 외국납부세액공제의 자회사 간접세액과 국가별 공제한도·이월액을 계산한다."""

from .. import errors
from ..rate_table import rate_applies, rate_bounds
from ... import vocab
from ..inputs import is_ymd
from .dividends import _date_key
from .rates import VERIFIED_2027_TABLE_YEAR, corp_tax


_PARTICIPATION_FROM = rate_bounds("cit.foreign_participation")[0].isoformat()


def _check_foreign_income(subsidiaries, ci, foreign_income):
    # ── 국외원천소득 < 자회사 배당금 합계 검사 (익금불산입 배당 제외) ──
    과세대상배당금합계 = 0
    for si, s in enumerate(subsidiaries):
        dividend = s.get("dividend", 0) or 0
        if dividend <= 0:
            continue
        received_on = s.get("received_on", "")
        if received_on and not is_ymd(received_on):
            field = f"countries[{ci}].subsidiaries[{si}].received_on"
            return errors.with_kind({
                "error": "입력 확인 필요 — 계산하지 않음",
                "필요 입력": {field: ["배당 받은 날 — YYYY-MM-DD 형식의 실제 날짜"]},
                "안내": "배당을 받은 날로 적용 규정을 판정하므로 실제 수령일이 필요함",
            })
        pe = s.get("participation_exempt", None)
        if received_on >= _PARTICIPATION_FROM:
            if pe is None:
                누락키 = f"countries[{ci}].subsidiaries[{si}].participation_exempt"
                return errors.with_kind({
                    "error": "입력 확인 필요 — 계산하지 않음",
                    "필요 입력": {누락키: [
                        "제18조의4 익금불산입 적용 여부 (2023.1.1. 이후 받은 배당 필수)"
                    ]},
                    "안내": "2023년 이후 받은 배당은 participation_exempt(적용 여부) 입력이 필요함"
                })
            if not pe:
                과세대상배당금합계 += dividend
        else:
            과세대상배당금합계 += dividend
    if subsidiaries and foreign_income < 과세대상배당금합계:
        return errors.with_kind({
            "error": "입력 확인 필요 — 계산하지 않음",
            "필요 입력": {f"countries[{ci}].foreign_income": [
                f"국외원천소득({foreign_income:,}원)이 과세 대상 수입배당금 합({과세대상배당금합계:,}원)보다 작음 (익금불산입 배당 제외)"
            ]},
            "안내": "국외원천소득에 수입배당금이 포함되어야 함 (영 §94②). 익금불산입(participation_exempt) 배당은 제외됨"
        })


def _subsidiary_tax_credit(ci, si, sub, indirect_rule, method):
    # ── 자회사 필수 사실 검사 ─────────────────────────────
    name = sub.get("name", f"자회사{si+1}")
    missing = []
    dividend = sub.get("dividend", None)
    if dividend is None or dividend == 0:
        missing.append("dividend — 수입배당금(원천징수 전)")
    dividend = dividend or 0

    received_on = sub.get("received_on", None)
    if not received_on:
        missing.append("received_on — 배당 받은 날")
    received_on = received_on or ""

    ownership = sub.get("ownership", None)
    if ownership is None:
        missing.append("ownership — 직접 보유비율(소수)")
    ownership = ownership or 0

    holding_months = sub.get("holding_months", None)
    if holding_months is None:
        missing.append("holding_months — 배당기준일 현재 보유 개월수")
    holding_months = holding_months or 0

    resource_dev = sub.get("resource_dev", None)
    if resource_dev is None:
        missing.append("resource_dev — 해외자원개발사업 법인 여부")
    resource_dev = bool(resource_dev)

    sub_income = sub.get("sub_income", None)
    if sub_income is None:
        missing.append("sub_income — 자회사 소득금액")
    sub_income = sub_income or 0

    sub_tax = sub.get("sub_tax", None)
    if sub_tax is None:
        missing.append("sub_tax — 자회사 법인세액")
    sub_tax = sub_tax or 0

    withholding_tax = sub.get("withholding_tax", 0) or 0

    participation_exempt = sub.get("participation_exempt", None)
    # 받은 날의 시행 구간은 누락 항목을 반환하기 전에 검사한다.
    if received_on >= _PARTICIPATION_FROM and participation_exempt is None:
        participation_exempt = False
    else:
        participation_exempt = bool(participation_exempt)

    if missing:
        return errors.with_kind({
            "error": "입력 확인 필요 — 계산하지 않음",
            "필요 입력": {f"countries[{ci}].subsidiaries[{si}]": missing},
            "안내": "자회사 필수 사실이 누락됨 — 계산하지 않음"
        })

    # ── 요건 판정 ──────────────────────────────────────────
    # 지분율 요건은 배당 받은 날(received_on) 기준(2022.12.31.까지 25%, 2023.1.1.~ 10%)
    if received_on:
        ymd = _date_key(received_on, f"countries[{ci}].subsidiaries[{si}].received_on")
        date_rule = vocab.rule_on("간접외국납부세액", ymd)
    else:
        date_rule = indirect_rule
    기준지분율 = date_rule.get("지분율", 0.1)
    해외자원지분율 = date_rule.get("해외자원개발_지분율", 0.05)
    보유기간_개월 = date_rule.get("보유기간_개월", 6)
    익금불산입배당공제제외 = date_rule.get("익금불산입배당_공제제외", False)

    요구지분율 = 해외자원지분율 if resource_dev else 기준지분율
    요건충족 = (ownership >= 요구지분율 and holding_months >= 보유기간_개월)

    # participation_exempt 처리
    익금불산입 = False
    if participation_exempt and 익금불산입배당공제제외:
        요건충족 = False
        익금불산입 = True

    간접세액 = 0
    처리 = ""
    산식 = ""

    if sub_income > 0 and sub_tax > 0 and dividend > 0 and (sub_income - sub_tax) > 0:
        if method == "손금산입":
            # 손금산입 method: 간접세액 0, Gross-up 0
            처리 = "손금산입 방법 — 간접외국납부세액 공제 대상 아님"
            산식 = "손금산입 방법 선택 → 간접외국납부세액·Gross-up 없음"
        elif 요건충족:
            분자 = sub_tax * dividend
            분모2 = sub_income - sub_tax
            간접세액 = int(분자 / 분모2)
            처리 = "간접외국납부세액 공제대상·익금산입(Gross-up)"
            산식 = f"{sub_tax:,} × {dividend:,} ÷ ({sub_income:,} − {sub_tax:,}) = {간접세액:,}"
        else:
            처리 = "요건 미충족 — 간접외국납부세액 공제 제외"
            산식 = f"지분율 {ownership:.0%} < {요구지분율:.0%} 또는 보유 {holding_months}개월 < {보유기간_개월}개월"
            if participation_exempt and 익금불산입배당공제제외:
                처리 = "제18조의4 익금불산입 대상 — 간접외국납부세액 공제 제외"
                산식 = f"수입배당금 익금불산입(법 §18조의4) 적용 → 간접외국납부세액 제외"
            익금불산입 = True
    elif dividend > 0 and sub_income <= 0:
        처리 = "자회사 소득금액 없음 — 간접외국납부세액 계산 불가"
        산식 = "자회사 소득금액 ≤ 0 → 계산 불가"
        익금불산입 = True
    elif sub_tax <= 0:
        처리 = "자회사 법인세액 없음 — 간접외국납부세액 없음"
        산식 = "자회사 법인세액 ≤ 0 → 간접외국납부세액 0"
        익금불산입 = True
    else:
        처리 = "입력 확인 — 간접외국납부세액 계산 불가"
        산식 = "배당금·자회사소득·법인세액 확인 필요"

    # withholding_tax: 간접요건 무관, participation_exempt 여부에 따라 공제 대상 포함
    if participation_exempt and 익금불산입배당공제제외:
        공제대상원천징수세 = 0  # 익금불산입 배당의 원천징수세는 공제 대상 아님
    else:
        공제대상원천징수세 = withholding_tax

    return {
        "외국자회사": name,
        "수입배당금": dividend,
        "받은날": received_on,
        "요건": f"지분율 {ownership:.0%} (≥{요구지분율:.0%}), 보유 {holding_months}개월 (≥{보유기간_개월}개월)" + (", 해외자원개발" if resource_dev else ""),
        "요건충족": 요건충족,
        "간접외국납부세액": 간접세액,
        "공제대상_원천징수세": 공제대상원천징수세,
        "산식": 산식,
        "처리": 처리,
        "익금불산입": 익금불산입,
    }


def _foreign_country_tax(ci, c, indirect_rule, method):
    country = c.get("country", f"국가{ci+1}")
    foreign_income = c.get("foreign_income", 0) or 0
    direct_tax = c.get("direct_tax", 0) or 0
    deemed_tax = c.get("deemed_tax", 0) or 0
    related_costs = c.get("related_costs", 0) or 0
    reduction_excluded = c.get("reduction_excluded", 0) or 0
    subsidiaries = c.get("subsidiaries", []) or []

    error = _check_foreign_income(subsidiaries, ci, foreign_income)
    if error is not None:
        return error

    간접외국납부세액_국가 = 0
    국가원천징수세합계 = 0
    자회사결과목록 = []

    for si, sub in enumerate(subsidiaries):
        row = _subsidiary_tax_credit(ci, si, sub, indirect_rule, method)
        if "error" in row:
            return row
        자회사결과목록.append(row)
        간접외국납부세액_국가 += row["간접외국납부세액"]
        국가원천징수세합계 += row["공제대상_원천징수세"]

    # ── 국가별 외국납부세액 계 ────────────────────────────────────
    직접세액_합산 = direct_tax + 국가원천징수세합계
    외국납부세액_계 = 직접세액_합산 + deemed_tax + (간접외국납부세액_국가 if method == "세액공제" else 0)

    return {
        "country": country,
        "foreign_income": foreign_income,
        "deemed_tax": deemed_tax,
        "related_costs": related_costs,
        "reduction_excluded": reduction_excluded,
        "간접외국납부세액_국가": 간접외국납부세액_국가,
        "Grossup익금산입액_국가": 간접외국납부세액_국가,
        "직접세액_합산": 직접세액_합산,
        "외국납부세액_계": 외국납부세액_계,
        "자회사결과목록": 자회사결과목록,
    }


def _country_credit_limits(country_intermediate, method, 산출세액, 분모, 산식목록, 과세표준):
    # ── 2차 패스: 한도·공제액·이월액 계산 (세액공제 method만) ──────
    국가별결과 = []
    총공제한도 = 0
    총공제액 = 0
    총한도초과이월액 = 0
    총이월배제액 = 0

    for 중간 in country_intermediate:
        country = 중간["country"]
        foreign_income = 중간["foreign_income"]
        related_costs = 중간["related_costs"]
        reduction_excluded = 중간["reduction_excluded"]
        Grossup익금산입액_국가 = 중간["Grossup익금산입액_국가"]
        외국납부세액_계 = 중간["외국납부세액_계"]
        직접세액_합산 = 중간["직접세액_합산"]
        deemed_tax = 중간["deemed_tax"]
        간접외국납부세액_국가 = 중간["간접외국납부세액_국가"]
        자회사결과목록 = 중간["자회사결과목록"]

        if method == "손금산입":
            # 손금산입: 공제액 0, 한도 0, 모든 이월액 0
            국가별결과.append({
                "국가": country,
                "직접외국납부세액": 직접세액_합산,
                "간주외국납부세액": deemed_tax,
                "간접외국납부세액": 0,
                "Gross-up_익금산입액": 0,
                "외국납부세액_계": 외국납부세액_계,
                "외국자회사": 자회사결과목록,
                "국외원천소득": foreign_income + Grossup익금산입액_국가,
                "공제한도": 0,
                "공제액": 0,
                "한도초과액": 0,
                "이월배제액(대응비용 관련)": 0,
                "한도초과_이월액": 0,
                "손금산입_대상(직접)": 직접세액_합산 + deemed_tax,
            })
            continue

        # ── 한도 계산 ──────────────────────────────────────────────────
        분자 = foreign_income - related_costs - reduction_excluded + Grossup익금산입액_국가
        if 산출세액 > 0 and 분모 > 0:
            공제한도 = (산출세액 * 분자) // 분모
            공제한도 = min(공제한도, 산출세액)  # 비율 1.0 상한 (과세표준 한도)
        else:
            공제한도 = 0

        분자_전 = foreign_income
        if 산출세액 > 0 and 분모 > 0:
            한도_대응비용차감전 = (산출세액 * 분자_전) // 분모
            한도_대응비용차감전 = min(한도_대응비용차감전, 산출세액)
        else:
            한도_대응비용차감전 = 0

        공제액 = min(외국납부세액_계, 공제한도)
        한도초과액 = 외국납부세액_계 - 공제액
        이월배제액_국가 = max(0, min(외국납부세액_계, 한도_대응비용차감전) - 공제액)
        한도초과_이월액 = 한도초과액 - 이월배제액_국가  # 이월배제액을 뺀 나머지만 이월

        국가별결과.append({
            "국가": country,
            "직접외국납부세액": 직접세액_합산,
            "간주외국납부세액": deemed_tax,
            "간접외국납부세액": 간접외국납부세액_국가,
            "Gross-up_익금산입액": Grossup익금산입액_국가,
            "외국납부세액_계": 외국납부세액_계,
            "외국자회사": 자회사결과목록,
            "국외원천소득": foreign_income + Grossup익금산입액_국가,
            "공제한도": 공제한도,
            "공제액": 공제액,
            "한도초과액": 한도초과액,
            "이월배제액(대응비용 관련)": 이월배제액_국가,
            "한도초과_이월액": 한도초과_이월액,
            "손금산입_대상(직접)": 0,
        })

        총공제한도 += 공제한도
        총공제액 += 공제액
        총한도초과이월액 += 한도초과_이월액
        총이월배제액 += 이월배제액_국가

        산식목록.append(
            f"{country}: 한도 = {산출세액:,} × ({foreign_income:,} − {related_costs:,} − {reduction_excluded:,} + {Grossup익금산입액_국가:,}) ÷ {과세표준:,} = {공제한도:,}원, "
            f"공제액 = min({외국납부세액_계:,}, {공제한도:,}) = {공제액:,}원"
        )
        if 한도_대응비용차감전 > 공제한도:
            산식목록.append(
                f"{country}: 대응비용 차감 전 한도 = {산출세액:,} × {foreign_income:,} ÷ {과세표준:,} = {한도_대응비용차감전:,}원, "
                f"이월배제액 = min({외국납부세액_계:,}, {한도_대응비용차감전:,}) − {공제액:,} = {이월배제액_국가:,}원 (영 §94⑮)"
            )
    return 국가별결과, 총공제한도, 총공제액, 총한도초과이월액, 총이월배제액


def _foreign_credit_references(fta_basis, indirect_basis):
    근거목록 = list(fta_basis) + list(indirect_basis)
    _seen = set()
    _uniq = []
    for _x in 근거목록:
        _key = tuple(_x) if isinstance(_x, list) else _x
        if _key not in _seen:
            _seen.add(_key)
            _uniq.append(_x)
    return _uniq


def foreign_tax_credit(year, base, base_includes_grossup, method, countries, months=12):
    """법인세 외국납부세액공제(직접·간주·간접, 국가별 한도, 한도초과 이월).

    입력:
      year — 사업연도(2016~2026)
      base — 과세표준(원). base_includes_grossup — base에 Gross-up 포함 여부.
      method — '세액공제'|'손금산입'(2020년까지).
      countries — 국가별 [{country, foreign_income, direct_tax, deemed_tax?, related_costs?, reduction_excluded?,
                             subsidiaries?}]
      months — 사업연도 월수.

    반환: 결과 dict (국가별, 산출세액, 공제액, 이월액 등).
    """

    # ── 입력 검증 ───────────────────────────────────────────────────
    if not countries or len(countries) == 0:
        return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                "필요 입력": {"countries": ["국가별 foreign_income, direct_tax 등"]},
                "안내": "최소 1개 이상 국가 정보가 필요합니다"})

    # ── 연도별 규칙·근거 ──────────────────────────────────────────
    fta_rule = vocab.rule("외국납부세액공제", year)       # 방법, 이월공제기간 등
    indirect_rule = vocab.rule("간접외국납부세액", year)  # 지분율, 보유기간, 익금불산입 배당 제외 여부
    fta_basis = vocab.basis("외국납부세액공제", year)
    indirect_basis = vocab.basis("간접외국납부세액", year)

    # ── method 검증 ────────────────────────────────────────────────
    허용방법 = fta_rule.get("방법", ["세액공제"])
    if method not in 허용방법:
        return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                "필요 입력": {"method": 허용방법},
                "안내": f"{year} 사업연도부터 손금산입방법은 삭제됨 — method='세액공제' 사용"})

    # 이월공제기간: 발생 사업연도 다음 사업연도부터 10년
    # 2021.1.1. 이후 개시 사업연도 발생분 → 10년 (법 제57조②, 법률 17652)
    # 2020년 이전 개시 사업연도 발생분 중 2021년 이후까지 남은 금액 → 부칙으로 10년
    start_year = year + 1
    end_year = year + 10
    이월공제기간_str = f"{start_year}~{end_year}"

    # ── 1차 패스: 국가별 중간 정보 수집 (Gross-up·간접세액·원천징수세 합산 등) ──
    country_intermediate = []
    총간접외국납부세액 = 0
    총Grossup익금산입액 = 0
    총손금산입대상직접 = 0
    산식목록 = []
    세무조정목록 = []

    for ci, c in enumerate(countries):
        중간 = _foreign_country_tax(ci, c, indirect_rule, method)
        if "error" in 중간:
            return 중간
        country_intermediate.append(중간)

        총간접외국납부세액 += 중간["간접외국납부세액_국가"]
        총Grossup익금산입액 += 중간["Grossup익금산입액_국가"]
        총손금산입대상직접 += 중간["직접세액_합산"] + 중간["deemed_tax"] if method == "손금산입" else 0

    # ── 과세표준·산출세액 결정 (방법별) ─────────────────────────────
    # 2027 사업연도: 제55조가 2027.1.1. 시행본에서 그대로라 2026 세율표로 계산(법인세 연도표는 늘리지 않음 — engine/verified2027.py)
    rate_year = min(year, VERIFIED_2027_TABLE_YEAR)
    if method == "손금산입":
        과세표준 = base
        산출세액 = corp_tax(base, rate_year, months) if base > 0 else 0
        분모 = 과세표준 if 과세표준 > 0 else 1
    else:
        # 세액공제 method: base_includes_grossup=false면 Gross-up합산액을 더함
        과세표준 = base + (총Grossup익금산입액 if not base_includes_grossup else 0)
        산출세액 = corp_tax(과세표준, rate_year, months) if 과세표준 > 0 else 0
        분모 = 과세표준 if 과세표준 > 0 else 1

    국가별결과, 총공제한도, 총공제액, 총한도초과이월액, 총이월배제액 = _country_credit_limits(
        country_intermediate, method, 산출세액, 분모, 산식목록, 과세표준
    )

    # ── Gross-up 익금산입 세무조정 ───────────────────────────────────
    if method == "세액공제" and 총Grossup익금산입액 > 0 and not base_includes_grossup:
        세무조정목록.append({
            "구분": "간접외국납부세액 익금산입(Gross-up)",
            "조정": "익금산입",
            "금액": 총Grossup익금산입액,
            "소득처분": "기타사외유출",
        })
        산식목록.insert(0, f"Gross-up 익금산입액 = {총Grossup익금산입액:,}원 (간접외국납부세액, 법 §15②2호·§57④)")

    # ── 결과 조립 ─────────────────────────────────────────────────────
    if method == "손금산입":
        확인필요문장 = "손금산입액은 과세표준 계산 전에 각 사업연도 소득에서 빼야 함 (법 §57②)"
        결과 = {
            "외국납부세액공제액": 0,
            "산출세액": 산출세액,
            "과세표준": base,
            "간접외국납부세액": 0,
            "Gross-up_익금산입액": 0,
            "공제한도_합계": 0,
            "한도초과_이월액": 0,
            "이월배제액": 0,
            "이월공제기간": 이월공제기간_str,
            "국가별": 국가별결과,
            "이월기간경과분": "",
            "산식": 산식목록,
            "세무조정": [],
            "이월공제기간_참고": "발생 당시 5년 — 법률 제17652호 부칙으로 10년",
            "손금산입_대상(직접)": 총손금산입대상직접,
            "확인 필요": 확인필요문장,
        }
    else:
        결과 = {
            "외국납부세액공제액": 총공제액,
            "산출세액": 산출세액,
            "과세표준": 과세표준,
            "간접외국납부세액": 총간접외국납부세액,
            "Gross-up_익금산입액": 총Grossup익금산입액,
            "공제한도_합계": 총공제한도,
            "한도초과_이월액": 총한도초과이월액,
            "이월배제액": 총이월배제액,
            "이월공제기간": 이월공제기간_str,
            "국가별": 국가별결과,
            "이월기간경과분": "",
            "산식": 산식목록,
            "세무조정": 세무조정목록,
            "이월공제기간_참고": ("발생 당시 5년 — 법률 제17652호 부칙으로 10년" if fta_rule.get("이월공제기간", 5) == 5
                              else "10년 (법 제57조②, 법률 제17652호)"),
            "손금산입_대상(직접)": 0,
            "확인 필요": (f"2023.1.1. 이후 발생한 국외원천소득분이면 이월배제액 {총이월배제액:,}원은 공제받지 못한 사업연도의 다음 사업연도 소득금액 계산 때 손금 산입 가능"
                         "(법인세법 시행령 제94조제15항 후단, 대통령령 제33265호 부칙 제10조). 2023.1.1. 전 발생분은 종전 규정에 따름(같은 부칙 제10조제2항)"
                         if 총이월배제액 > 0 and rate_applies("cit.foreign_excluded_cost_note", year) else ""),
        }

    if not 결과.get("확인 필요"):     # 해당 사항이 없으면 빈 '확인 필요' 칸을 내지 않음
        결과.pop("확인 필요", None)
    _uniq = _foreign_credit_references(fta_basis, indirect_basis)

    return {
        "결과": 결과,
        "근거": _uniq,
        "연도별_근거": {
            "외국납부세액공제": fta_basis,
        },
    }
