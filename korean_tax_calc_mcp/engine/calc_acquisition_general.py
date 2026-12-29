"""부동산 취득세(일반) — 취득 원인별 표준세율과 지방교육세·농어촌특별세, 신고기한. 과점주주 간주취득.

근거: 지방세법 제10조~제10조의6(과세표준), 제11조(세율), 제15조(세율의 특례), 제17조(면세점), 제20조(신고·납부),
제151조제1항제1호(지방교육세), 농어촌특별세법 제4조·제5조, 지방세기본법 제24조(기한의 특례)·제34조(성립).
요건 판단(중과·감면·1가구 1주택·과점주주 해당 여부)은 하지 않는다 — 조문 MCP(korean-tax-mcp)에서 확인한 값을 받는다.
중과(제13조·제13조의2·제13조의3), 조례 가감(제14조), 감면(지방세특례제한법)은 반영하지 않고 알린다.
"""
from datetime import date, timedelta
from fractions import Fraction
from typing import TYPE_CHECKING, Any

from . import errors
from . import calc_deadline as DL
from . import metro_dormant
from .inputs import need
from .rate_table import rate_applies, rate_bounds, rate_rows, select_rate
from .periods import period_end_excluding_first_day

CAUSES = ("매매·교환", "상속", "증여", "원시취득", "합병·분할", "공유물·합유물 분할", "개수·지목변경")
# 세율의 특례(지방세법 제15조제1항 — 제11조 세율에서 중과기준세율을 뺌) 가운데 플래그가 따로 없는 호: 입력값 → (호, 농어촌특별세 비과세 여부)
SPECIAL_CASES = {"환매": ("제1호", True), "공유물 분할": ("제4호", False), "건축물 이전": ("제5호", False), "재산분할": ("제6호", False), "형식적 취득": ("제7호", False)}
_VERIFIED_UNTIL = date(2026, 12, 31)     # 이 날까지 시행되는 조문을 대조함(2026-07-01 시행본) — 그 뒤 취득분은 개정 미확인 알림
ASSETS = ("농지", "농지 외 부동산", "주택")

# 표준세율(만분율) — 적용 구간의 첫날. 지방세법 제11조제1항(2026-07-01 시행본 대조): 상속 농지 23/1000·그 밖 28/1000,
# 그 밖의 무상취득 35/1000(비영리사업자 28/1000), 원시취득 28/1000, 그 밖의 원인 농지 30/1000·그 밖 40/1000.
# 과세표준 체계(제10조의2~제10조의6, 2021.12.28. 개정)는 2023.1.1. 시행. 제11조·제7조제5항은 2023.3.14.(법률 제19230호, 공포일 시행·시행 이후 성립분부터) 개정됐고
# 그 전 조문을 대조하지 못해 2023.3.14. 전 취득분은 받지 않는다(원문 확인되면 표에 줄을 더해 연다).
_RATES = {row.start: row.value for row in rate_rows("adj_local.acquisition")}
_FIRST, _LAST = rate_bounds("adj_local.acquisition")


def _won(x: Fraction) -> int:
    return int(x // 10 * 10)          # 10원 미만 버림(국고금 관리법 제47조)


def _due(raw: date, 주의: list) -> dict:
    r = DL.roll(raw)
    out = {"신고·납부기한": r["날짜"].isoformat(), "기한(이월 전)": raw.isoformat()}
    if r["날짜"] != raw:
        out["기한 이월"] = f"{DL.fmt(raw)}이 토·일·공휴일·대체공휴일·노동절이라 그 다음 날(지방세기본법 제24조제1항)"
    if r["표_밖_연도"]:
        주의.append(DL.outside_note(r["표_밖_연도"]))
    return out


def _metro_judgment(facts, acquired_on):
    """법인 설립·설치·전입(제1호)과 공장 신설·증설(제2호). 제16조제4항 위임기간은 확인된 사실로 받는다."""
    event, event_on = facts["event"], facts["event_on"]
    if event == metro_dormant.EVENT:
        return metro_dormant.judgment(facts, acquired_on)
    need(facts.get("dormant_basis") is None and facts.get("shareholder_event") is None,
         "metro.dormant_basis·metro.shareholder_event는 휴면법인 인수에만 입력하세요")
    prior = event_on is not None and acquired_on < event_on
    factory = event == "대도시 공장 신설·증설"
    if factory:
        need(event_on is None or prior, "공장 취득의 event_on은 취득 후 중과대상이 된 경우에만 넣으세요")
    else:
        need((event_on is None) == (event == "해당 없음"), "metro.event가 설립·설치·전입이면 event_on을 넣고, 해당 없음이면 생략하세요")
    need((facts["direct_office_use"] is not None) == (prior and not factory), "metro.direct_office_use는 설립·설치·전입 전 취득에만 필요합니다")
    need((facts["within_recapture_period"] is not None) == prior, "metro.within_recapture_period는 취득 후 중과 사유가 발생한 경우에만 필요합니다")
    applies = False
    if not facts["property_in_metro"] or event == "해당 없음":
        reason = "해당 대도시 소재지 또는 법정 취득 사유 요건을 충족하지 않음"
    elif facts["exempt_industry_direct_use"]:
        reason = "대도시 중과 제외 업종에 직접 사용할 목적으로 취득(제13조제2항 단서)"
    elif factory:
        applies = not prior or facts["within_recapture_period"]
        reason = "해당 대도시에서 공장을 신설·증설함에 따른 취득으로 확인"
        if prior:
            reason += f", 취득 후 {event_on} 중과대상 성립, 제16조제4항 추징기간 요건 {facts['within_recapture_period']}"
    elif prior:
        applies = facts["direct_office_use"] and facts["within_recapture_period"]
        reason = f"{event_on} {event} 전 취득. 사무소 직접 사용 요건 {facts['direct_office_use']}, 제16조제4항 추징기간 요건 {facts['within_recapture_period']}"
    else:
        last = period_end_excluding_first_day(event_on, 5 * 12)
        applies = acquired_on <= last
        reason = f"{event_on} {event}, 취득일 {acquired_on}, 설립·설치·전입 후 5년 말일 {last}"
    basis = "지방세법 제13조제2항제2호·제16조제4항, 시행령 제26조" if factory else "지방세법 제13조제2항제1호·제16조제4항, 시행령 제26조·제27조제3항"
    return {"적용": applies, "사후 추징": applies and prior, "결론": reason, "근거": basis, "원문 기준일": "2024-11-01"}


def acquisition_tax(cause: str, asset: str, tax_base: int, acquired_on: date, nonprofit: bool = False,
                    one_house_inheritance: bool = False, rural_exempt: bool = False, heir_abroad: bool = False,
                    registered_on: date | None = None, qualified_merger: bool = False, burdened_gift: bool = False,
                    special_case: str | None = None, disappearance_declared_on: date | None = None, total_price: int | None = None,
                    *, metro: dict | None = None) -> dict:
    need(cause in CAUSES, f"cause는 {' | '.join(CAUSES)}")
    need(asset in ASSETS, f"asset은 {' | '.join(ASSETS)}")
    need(type(tax_base) is int and tax_base >= 0, "tax_base(과세표준, 원)는 0 이상의 정수")
    rule = select_rate("adj_local.acquisition", acquired_on)
    if rule is None and metro is not None and metro["event"] == metro_dormant.EVENT:
        raise ValueError(f"취득일 {acquired_on}의 일반 취득세 표준세율·부가세목 원문 필요")
    errors.require_range(rule is not None, f"acquired_on={acquired_on.isoformat()} — {_FIRST.isoformat()}~{_LAST.isoformat()} 취득분만 지원(2023.3.14. 개정 전 조문은 이 도구가 다루지 않음 — 조문 MCP에서 확인)")
    need(not (asset == "주택" and cause == "매매·교환"), "주택의 유상취득은 가액별 세율(1~3%)과 다주택·법인 중과가 걸림 — 개인의 주택 매매는 calc_acquisition_house, "
         "법인의 주택 취득(지방세법 제13조의2)은 조문 MCP에서 요건을 확인")
    need(not nonprofit or cause == "증여", "nonprofit(비영리사업자)은 cause='증여'일 때만(지방세법 제11조제1항제2호 단서)")
    need(not one_house_inheritance or (cause == "상속" and asset == "주택"), "one_house_inheritance(1가구 1주택 상속)는 cause='상속', asset='주택'일 때만(지방세법 제15조제1항제2호가목)")
    need(not heir_abroad or cause == "상속", "heir_abroad(외국에 주소를 둔 상속인)는 cause='상속'일 때만")
    need(registered_on is None or registered_on >= acquired_on, "registered_on(등기·등록 신청서 접수일)이 취득일보다 앞섬")
    need(not qualified_merger or cause == "합병·분할", "qualified_merger(법인세법 제44조제2항·제3항의 합병)는 cause='합병·분할'일 때만(지방세법 제15조제1항제3호)")
    need(not burdened_gift or cause == "매매·교환", "burdened_gift(부담부 증여의 채무 부분)는 cause='매매·교환'일 때만 — 채무액 부분을 유상취득으로 계산할 때 넣음")
    errors.require_range(not burdened_gift or rate_applies("adj_local.burdened_gift", acquired_on), "burdened_gift는 2024-01-01 이후 취득분만 — 부담부 증여의 신고기한 문구(지방세법 제20조제1항, 2023.12.29. 개정)는 2024.1.1. 시행본부터 있음. 그 전의 취득은 조문 MCP에서 확인")
    errors.require_range(cause != "합병·분할" or rate_applies("adj_local.merger", acquired_on), "합병·분할은 2023-03-14 이후 취득분만 — 지방세법 제11조제5항(2023.3.14. 신설) 전의 취득은 부칙을 조문 MCP에서 확인")
    need(special_case is None or special_case in SPECIAL_CASES, f"special_case는 {' | '.join(SPECIAL_CASES)}")
    need(special_case is None or not (one_house_inheritance or qualified_merger), "special_case는 one_house_inheritance·qualified_merger와 함께 쓸 수 없음(제15조제1항의 호가 다름)")
    need(special_case is None or cause != "개수·지목변경", "cause='개수·지목변경'은 중과기준세율만 적용(제15조제2항) — special_case를 넣지 않음")
    need((special_case == "공유물 분할") <= (cause == "공유물·합유물 분할"), "special_case='공유물 분할'은 cause='공유물·합유물 분할'일 때만(제15조제1항제4호)")
    need(special_case != "환매" or cause == "매매·교환", "special_case='환매'는 cause='매매·교환'일 때만(제15조제1항제1호)")
    need(special_case != "환매" or not burdened_gift, "special_case='환매'와 burdened_gift는 함께 쓸 수 없음")
    need(special_case != "재산분할" or cause == "증여", "special_case='재산분할'은 cause='증여'일 때만 — 이혼에 따른 재산분할은 무상취득 세율에서 2%를 뺌(제15조제1항제6호)")
    need(special_case != "건축물 이전" or cause == "원시취득", "special_case='건축물 이전'은 cause='원시취득'일 때만(제15조제1항제5호)")
    need(special_case != "형식적 취득" or cause in ("매매·교환", "증여", "원시취득"), "special_case='형식적 취득'은 cause가 매매·교환 | 증여 | 원시취득일 때만(제15조제1항제7호)")
    need(total_price is None or (cause == "매매·교환" and not burdened_gift), "total_price(연부취득의 총 취득가액)는 cause='매매·교환'일 때만(burdened_gift와 함께 쓸 수 없음) — 연부는 대금을 나누어 지급하는 취득(지방세법 제10조 단서)")
    need(disappearance_declared_on is None or cause == "상속", "disappearance_declared_on(실종선고일)은 cause='상속'일 때만")
    need(disappearance_declared_on is None or acquired_on <= disappearance_declared_on <= _LAST, "disappearance_declared_on(실종선고일)은 상속개시일 이후 2027-12-31 이전")
    need(total_price is None or (type(total_price) is int and total_price >= tax_base), "total_price(연부로 취득하는 물건의 총 취득가액, 원)는 tax_base(이번 연부금액) 이상의 정수")
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert rule is not None  # 위 require_range에서 None이면 이미 예외
    R = rule.value
    농지 = asset == "농지"
    판단: list[dict[str, Any]] = []
    주의: list[str] = []

    if cause == "상속":
        rate, 조 = (R["상속_농지"], "제11조제1항제1호가목") if 농지 else (R["상속"], "제11조제1항제1호나목")
        기준 = "시가표준액(지방세법 제10조의2제2항제1호)"
    elif cause == "증여":
        rate, 조 = (R["증여_비영리"], "제11조제1항제2호 단서") if nonprofit else (R["증여"], "제11조제1항제2호")
        기준 = "시가인정액(매매사례가액·감정가액·공매가액 등) — 대통령령으로 정하는 가액 이하면 시가인정액과 시가표준액 중 납세자가 정하는 가액, 시가인정액을 산정하기 어려우면 시가표준액(지방세법 제10조의2)"
    elif cause == "원시취득":
        rate, 조 = R["원시취득"], "제11조제1항제3호"
        기준 = "사실상취득가격 — 법인이 아닌 자가 건축물을 건축해 사실상취득가격을 확인할 수 없으면 시가표준액(지방세법 제10조의4)"
    elif cause == "공유물·합유물 분할":
        rate, 조 = R["분할"], "제11조제1항제5호·제6호"
        기준 = "분할로 취득하는 부분의 가액 — 공유물 분할에서 등기부등본상 본인 지분을 초과하는 부분은 이 세율 대상이 아님(제11조제1항제5호 괄호). 총유물의 분할도 같은 세율(제6호)"
    elif cause == "개수·지목변경":
        rate, 조 = R["중과기준"], "제15조제2항제1호·제2호(중과기준세율)"
        기준 = "개수는 지방세법 제10조의6제3항, 토지의 지목변경 등 가액 증가는 제10조의6제1항에 따른 과세표준"
    else:
        rate, 조 = (R["유상_농지"], "제11조제1항제7호가목") if 농지 else (R["유상"], "제11조제1항제7호나목")
        기준 = ("사실상취득가격 — 취득하려고 거래 상대방이나 제3자에게 지급했거나 지급할 일체의 비용(지방세법 제10조의3)" if cause == "매매·교환"
              else "법인의 합병·분할에 따른 취득은 제11조제1항제7호 세율(같은 조 제5항) — 과세표준(취득당시가액)은 시가인정액, 시가인정액을 산정하기 어려우면 시가표준액(지방세법 제10조의5제3항제2호, 시행령 제18조의4제1항제2호). "
                   "이 도구는 넣은 tax_base에 세율만 곱하므로 과세표준은 조문 MCP에서 확인한 값을 넣을 것")
    표준 = rate
    중과기준만 = cause == "개수·지목변경"
    특례 = one_house_inheritance or qualified_merger or special_case is not None
    if 특례:                                    # 제15조제1항: 제11조 세율에서 중과기준세율을 뺀 세율
        rate -= R["중과기준"]
    if qualified_merger:
        판단.append({"항목": "세율의 특례", "결론": f"법인세법 제44조제2항·제3항에 해당하는 합병 — 표준세율 {표준 / 100:g}%에서 중과기준세율 {R['중과기준'] / 100:g}%를 뺀 {rate / 100:g}%. "
                     "합병 뒤 제16조 과세물건이 되거나 합병등기일부터 3년 안에 법인세법 제44조의3제3항 사유가 생기면 특례를 적용하지 않음", "근거": "지방세법 제15조제1항제3호"})
    elif special_case:
        판단.append({"항목": "세율의 특례", "결론": f"{special_case} — 표준세율 {표준 / 100:g}%에서 중과기준세율 {R['중과기준'] / 100:g}%를 뺀 {rate / 100:g}%. 해당 여부는 조문 MCP에서 확인"
                     + (" (이전한 건축물의 가액이 종전 건축물 가액을 넘는 부분은 특례 대상이 아님)" if special_case == "건축물 이전" else ""),
                     "근거": f"지방세법 제15조제1항{SPECIAL_CASES[special_case][0]}"})
    elif 특례:
        판단.append({"항목": "세율의 특례", "결론": f"1가구 1주택 상속 — 표준세율 {표준 / 100:g}%에서 중과기준세율 {R['중과기준'] / 100:g}%를 뺀 {rate / 100:g}%",
                     "근거": "지방세법 제15조제1항제2호가목"})
    metro_judgment = None
    if metro is not None:
        need(asset != "주택" and cause in ("매매·교환", "증여", "원시취득") and not 특례,
             "metro는 비주택의 매매·교환, 증여, 원시취득 중 제13조제2항 단독 적용 여부를 계산합니다")
        metro_judgment = _metro_judgment(metro, acquired_on)
        판단.append({"항목": "대도시 중과", **metro_judgment})
        if metro_judgment["적용"]:
            rate = 표준 * 3 - R["중과기준"] * 2
    취득가액 = tax_base if total_price is None else total_price     # 연부취득: 과세표준은 연부금액(제10조 단서), 면세점은 취득가액(제17조)
    면세 = 취득가액 <= R["면세점"]
    if total_price is not None:
        판단.append({"항목": "연부취득", "결론": f"과세표준은 이번 연부금액 {tax_base:,}원, 면세점은 총 취득가액 {total_price:,}원으로 봄", "근거": "지방세법 제10조 단서·제17조"})
    if 면세:
        판단.append({"항목": "면세점", "결론": f"취득가액 {취득가액:,}원이 50만원 이하 — 취득세를 부과하지 않음(1년 안에 인접한 토지·건축물을 취득하면 합쳐서 봄)", "근거": "지방세법 제17조"})
    b = Fraction(tax_base)
    취득세 = Fraction(0) if 면세 else b * rate / 10_000
    # 지방교육세: 과세표준 × (제11조제1항제1호~제7호 세율 − 2%) × 20% (제151조제1항제1호)
    교육 = Fraction(0) if 면세 or 중과기준만 else b * (표준 - R["중과기준"]) / 10_000 / 5     # 제15조제2항 취득은 지방교육세 과세표준에서 빠짐(제151조제1항제1호 괄호)
    if 중과기준만 and not 면세:
        판단.append({"항목": "지방교육세", "결론": "지방세법 제15조제2항에 해당하는 취득은 지방교육세 과세표준에서 빠짐", "근거": "지방세법 제151조제1항제1호 괄호"})
    if metro_judgment and metro_judgment["적용"]:
        교육 *= 3  # 제151조제1항제1호가목. 세액 끝수 처리는 세 배를 곱한 뒤에 한다.
    # 농어촌특별세: 표준세율을 2%로 적용해 산출한 취득세액의 10% (농어촌특별세법 제5조제1항제6호). 제15조제1항제1호~제3호 취득은 비과세(제4조제10호의4)
    농특_특례 = one_house_inheritance or qualified_merger or (special_case is not None and SPECIAL_CASES[special_case][1])     # 제15조제1항제1호~제3호만
    농특_비과세 = 면세 or 농특_특례 or rural_exempt
    농특 = Fraction(0) if 농특_비과세 else b * R["농특_기준"] / 10_000 / 10
    if 농특_특례 and not 면세:
        판단.append({"항목": "농어촌특별세", "결론": "지방세법 제15조제1항제1호~제3호에 따른 취득세에는 부과하지 않음", "근거": "농어촌특별세법 제4조제10호의4"})
    elif rural_exempt:
        판단.append({"항목": "농어촌특별세", "결론": "비과세 대상이라고 넣은 대로 0원 — 서민주택·농가주택(제4조제11호), 자경농민의 감면 대상 농지(제4조제10호) 등 해당 여부는 조문 MCP에서 확인",
                     "근거": "농어촌특별세법 제4조"})
    세 = {"취득세": _won(취득세), "지방교육세": _won(교육), "농어촌특별세": _won(농특)}

    if cause == "상속":
        raw = DL.month_end_plus(disappearance_declared_on or acquired_on, 9 if heir_abroad else 6)
        기한설명 = f"{'실종선고일' if disappearance_declared_on else '상속개시일'}이 속하는 달의 말일부터 {'9개월(외국에 주소를 둔 상속인이 있는 경우)' if heir_abroad else '6개월'}"
    elif cause == "증여" or burdened_gift:
        raw = DL.month_end_plus(acquired_on, 3)
        기한설명 = "취득일이 속하는 달의 말일부터 3개월" + ("(증여자의 채무를 인수하는 부담부 증여로 인한 취득)" if burdened_gift else "(상속 외의 무상취득)")
    else:
        raw = acquired_on + timedelta(days=60)
        기한설명 = "취득한 날부터 60일"
    기한_미확인 = cause in ("합병·분할", "공유물·합유물 분할")
    if not 기한_미확인:
        기한 = _due(raw, 주의)
        기한["계산"] = 기한설명
    if 기한_미확인:
        # 이 취득이 제20조제1항의 무상취득(말일부터 3개월)인지 그 밖의 취득(60일)인지 원문으로 확인하지 못해 기한을 내지 않는다
        이름 = "합병·분할" if cause == "합병·분할" else "공유물·합유물의 분할"
        need(registered_on is None, f"cause='{cause}'은 신고·납부기한을 계산하지 않아 registered_on을 받지 않음")
        기한 = {"신고·납부기한": None, "기한을 내지 않는 까닭": f"{이름}로 인한 취득이 취득일부터 60일인지 취득일이 속하는 달의 말일부터 3개월(무상취득)인지 조문 원문으로 확인하지 못함 — 세액만 계산",
              "계산": f"이 도구가 계산하지 않음 — {이름}로 인한 취득의 신고기한 구분(지방세법 제20조제1항)은 조문 MCP에서 확인"}
        주의.append("신고기한 전에 등기·등록하려면 신청서를 접수하는 날까지 신고·납부해야 함(지방세법 제20조제4항) — 기한 구분과 상관없이 적용")
    elif registered_on is not None and registered_on < date.fromisoformat(기한["신고·납부기한"]):
        기한["신고·납부기한"] = registered_on.isoformat()
        기한.pop("기한 이월", None)
        기한["계산"] += " — 그 전에 등기·등록하므로 신청서를 접수하는 날까지(지방세법 제20조제4항)"
    elif registered_on is None:
        주의.append("신고·납부기한 전에 등기·등록하려면 신청서를 접수하는 날까지 신고·납부해야 함(지방세법 제20조제4항) — 그 날을 registered_on으로 넣으면 기한에 반영")

    주의.insert(0, "표준세율로 계산함 — 과밀억제권역·대도시 법인 중과와 사치성 재산(지방세법 제13조), 법인·다주택의 주택 취득과 조정대상지역 안 시가표준액 3억원 이상 주택 증여(제13조의2), "
                   "조례에 따른 세율 가감(제14조), 지방세특례제한법 감면은 반영하지 않음. 해당 여부는 조문 MCP(korean-tax-mcp)에서 확인")
    if cause == "증여":
        주의.append("증여자의 채무를 인수하는 부담부 증여는 채무액 부분을 유상취득의 과세표준·세율로 따로 계산(지방세법 제10조의2제6항) — cause='매매·교환', burdened_gift=true로 넣으면 "
                  "신고·납부기한을 부담부 증여 전체와 같은 '말일부터 3개월'로 냄(주택이면 채무 부분 세액은 calc_acquisition_house). "
                  "배우자·직계존비속에게서 받는 부담부 증여는 대가를 지급한 사실이 증명되는 경우 등이 아니면 전체가 증여(제7조제11항·제12항 단서) — 조문 MCP에서 확인")
    if cause == "상속" and 농지:
        주의.append("지방세특례제한법 제6조제1항 감면 대상 농지의 상속은 세율의 특례(지방세법 제15조제1항제2호나목) 대상 — 이 도구는 계산하지 않음")
    if cause == "합병·분할" and not qualified_merger:
        주의.append("법인세법 제44조제2항·제3항에 해당하는 합병이면 세율의 특례(지방세법 제15조제1항제3호 — 표준세율에서 2%를 뺀 세율, 농어촌특별세 비과세) 대상 — "
                  "조문 MCP에서 요건을 확인한 뒤 qualified_merger=true. 분할의 감면(지방세특례제한법 제57조의2)은 이 도구가 계산하지 않음")
    if cause == "매매·교환" and not burdened_gift:
        주의.append("토지거래허가구역의 토지를 허가 전에 대금을 완납해 취득한 경우 60일은 허가일(또는 허가구역 지정 해제일·축소일)부터 셈(지방세법 제20조제1항 괄호) — 그 날을 acquired_on으로 넣어 기한을 확인")
    if cause == "원시취득":
        주의.append("건축(신축·재축 제외)·개수로 건축물 면적이 늘면 그 늘어난 부분만 원시취득으로 봄(지방세법 제11조제3항). 취득일은 사용승인서를 내주는 날과 사실상 사용일 중 빠른 날 등 — 조문 MCP에서 확인")
    if cause == "상속" and disappearance_declared_on is None:
        주의.append("실종으로 인한 상속은 실종선고일이 속하는 달의 말일부터 6개월(외국 주소 상속인이 있으면 9개월) — 실종선고일을 disappearance_declared_on으로 넣으면 기한에 반영(지방세법 제20조제1항)")
    if cause == "증여" and special_case is None:
        주의.append("이혼에 따른 재산분할(민법 제834조·제839조의2·제840조)로 취득하면 세율의 특례(지방세법 제15조제1항제6호) 대상 — 해당하면 special_case='재산분할'")
    if cause == "공유물·합유물 분할" and special_case is None:
        주의.append("공유물·합유물의 분할(본인 지분 초과분 제외)은 세율의 특례(지방세법 제15조제1항제4호 — 2.3%에서 2%를 뺀 0.3%) 대상 — 해당하면 special_case='공유물 분할'. 총유물의 분할은 제15조제1항제4호에 적혀 있지 않음")
    if cause == "원시취득":
        주의.append("면적이 늘지 않는 개수와 토지의 지목변경 등 가액 증가는 중과기준세율 2%만 적용하고 지방교육세가 없음(지방세법 제15조제2항제1호·제2호) — cause='개수·지목변경'으로 계산")
    if cause == "매매·교환" and not burdened_gift and total_price is None:
        주의.append("연부로 취득하면 회차마다 연부금액을 과세표준으로 계산하고(지방세법 제10조 단서) 면세점은 취득가액으로 봄 — 총 취득가액을 total_price로, 이번 연부금 지급일을 acquired_on으로 넣으면 반영")
    if acquired_on > _VERIFIED_UNTIL:
        주의.append(f"{_VERIFIED_UNTIL.isoformat()}까지 시행되는 조문으로 계산함 — 지방세법 제10조의2·제11조·제15조·제20조는 2027.1.1. 이후 시행예정본까지 바뀌지 않음(2026.12.26. 조문 이력 대조). 제151조·농어촌특별세법 제5조도 그대로이고 지방세법 시행령 제10조의2·제11조·제18조의4는 2026.12.26. 현재 시행예정 개정이 없음(조문 이력 대조, 그 밖의 시행령 조문은 확인하지 않음). 제10조의3~제10조의6·제17조는 확인하지 않았으므로 2027년 취득분은 개정 여부를 조문 MCP에서 확인")
    out: dict[str, Any] = {
        "결과": {"과세표준": tax_base, "세율": {"취득세": f"{rate / 100:g}%", "표준세율": f"{표준 / 100:g}%"}, **세, "합계": sum(세.values()),
                 "납세의무 성립일": acquired_on.isoformat(), **기한},
        "판단": [{"항목": "표준세율", "결론": f"{cause} · {asset} — {표준 / 100:g}%", "근거": "지방세법 " + 조},
                 {"항목": "과세표준에 넣을 가액", "결론": 기준, "근거": "지방세법 제10조~제10조의5"}] + 판단,
        "계산": {"취득세": f"{tax_base:,} × {rate / 100:g}%", "지방교육세": "부과하지 않음(제15조제2항 취득)" if 중과기준만 else f"{tax_base:,} × ({표준 / 100:g}% − 2%) × 20%",
                 "농어촌특별세": "부과하지 않음" if 농특_비과세 else f"{tax_base:,} × 2% × 10%"},
        "주의": 주의,
        "근거": "지방세법 제11조·제15조·제17조·제20조·제151조제1항제1호, 농어촌특별세법 제4조·제5조제1항제6호, 지방세기본법 제24조·제34조제1항제1호",
    }
    if metro_judgment is not None:
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert metro is not None  # metro_judgment는 metro가 있을 때만 정해짐
        out["결과"]["대도시 중과"] = metro_judgment
        원문 = "인수일·취득일별 대조 원문" if metro["event"] == metro_dormant.EVENT else "2024-11-01 원문"
        주의[0] = f"{원문}의 제13조제2항 단독 적용 기준. 제외 업종 직접 사용은 입력값이며, 제13조제3항의 사후 사용·매각과 중복 중과·조례 세율·감면은 별도 확인"
        out["근거"] += ", " + metro_judgment["근거"] + ", 지방세법 제151조제1항제1호가목"
        if metro_judgment["적용"]:
            out["계산"]["취득세"] = f"과세표준 × (표준세율 {표준 / 100:g}% × 3 − 중과기준세율 2% × 2)"
            out["계산"]["지방교육세"] += " × 3"
        if metro_judgment["사후 추징"]:
            ordinary = 0 if 면세 else _won(b * 표준 / 10_000) + _won(b * (표준 - R["중과기준"]) / 50_000)
            metro_judgment["표준세율 납부 시 추가세액"] = 세["취득세"] + 세["지방교육세"] - ordinary
            주의.append("신고·납부기한은 당초 취득분 기준. 추가세액은 표준세율로 납부한 경우의 차액이며 가산세는 별도")
    return out


MAJORITY_CASES = ("최초", "지분 증가", "다시 과점주주")


def deemed_acquisition(case: str, ratio_after: float, property_total: int, acquired_on: date, ratio_before_max: float = 0.0,
                       at_incorporation: bool = False) -> dict:
    """과점주주 간주취득(지방세법 제7조제5항, 시행령 제11조) — 취득으로 보는 지분과 취득세·농어촌특별세."""
    need(case in MAJORITY_CASES, f"case는 {' | '.join(MAJORITY_CASES)}")
    need(0.5 < ratio_after <= 1, f"ratio_after={ratio_after} — 과점주주는 주식·출자 비율이 50%를 넘어야 함(0.5 초과 1 이하의 소수, 지방세기본법 제46조제2호)")
    need(0 <= ratio_before_max <= 1, "ratio_before_max는 0~1의 소수")
    need(type(property_total) is int and property_total >= 0, "property_total(법인 장부상 부동산등 총가액, 원)은 0 이상의 정수")
    rule = select_rate("adj_local.acquisition", acquired_on)
    errors.require_range(rule is not None, f"acquired_on={acquired_on.isoformat()} — {_FIRST.isoformat()}~{_LAST.isoformat()}만 지원(지방세법 제7조제5항 2023.3.14. 개정 전 취득은 이 도구가 다루지 않음)")
    need(case == "최초" or ratio_before_max > 0, f"case='{case}'는 ratio_before_max(이전 비율)가 필요")
    need(case != "지분 증가" or ratio_before_max > 0.5, "case='지분 증가'는 이미 과점주주였던 경우 — ratio_before_max(이전 최고비율)가 50%를 넘어야 함")
    need(case != "다시 과점주주" or ratio_before_max > 0.5, "case='다시 과점주주'의 ratio_before_max는 그 이전에 과점주주가 된 당시의 비율(50% 초과) — 지금 비율 직전의 비율이 아님")
    need(not at_incorporation or case == "최초", "at_incorporation(법인설립 때 취득)은 case='최초'일 때만")
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert rule is not None  # 위 require_range에서 None이면 이미 예외
    R = rule.value
    after, before = Fraction(str(ratio_after)), Fraction(str(ratio_before_max))
    판단: list[dict[str, Any]] = []
    주의: list[str] = []
    if at_incorporation:
        간주 = Fraction(0)
        판단.append({"항목": "취득으로 보는 지분", "결론": "법인설립 시에 발행하는 주식·지분을 취득해 과점주주가 된 경우는 취득으로 보지 않음", "근거": "지방세법 제7조제5항 괄호"})
    elif case == "최초":
        간주 = after
        판단.append({"항목": "취득으로 보는 지분", "결론": f"최초로 과점주주가 된 날 현재 가진 주식등 전부 — {float(after):.2%}", "근거": "지방세법 시행령 제11조제1항"})
    elif case == "지분 증가":
        간주 = max(after - before, Fraction(0))
        판단.append({"항목": "취득으로 보는 지분", "결론": (f"늘어난 비율 {float(간주):.2%}(이전 최고비율 {float(before):.2%} → {float(after):.2%})" if 간주
                     else f"늘어난 뒤 비율 {float(after):.2%}가 이전 최고비율 {float(before):.2%}보다 높지 않아 취득세를 부과하지 않음"), "근거": "지방세법 시행령 제11조제2항"})
    else:
        간주 = max(after - before, Fraction(0))
        판단.append({"항목": "취득으로 보는 지분", "결론": (f"다시 과점주주가 된 당시 비율 {float(after):.2%}가 그 이전에 과점주주가 된 당시 비율 {float(before):.2%}보다 늘어난 부분 {float(간주):.2%}" if 간주
                     else f"다시 과점주주가 된 당시 비율 {float(after):.2%}가 그 이전에 과점주주가 된 당시 비율 {float(before):.2%}보다 늘지 않아 취득세를 부과하지 않음"),
                     "근거": "지방세법 시행령 제11조제3항"})
    과표 = Fraction(property_total) * 간주
    면세 = 과표 <= R["면세점"]
    취득세 = Fraction(0) if 면세 else 과표 * R["중과기준"] / 10_000
    농특 = 취득세 / 10                            # 제15조제2항에 따라 계산한 취득세액이 과세표준(농어촌특별세법 제5조제5항)
    세 = {"취득세": _won(취득세), "지방교육세": 0, "농어촌특별세": _won(농특)}
    기한 = _due(acquired_on + timedelta(days=60), 주의)
    기한["계산"] = "과점주주가 된 날(지분이 늘어난 날)부터 60일"
    주의 += ["과점주주 해당 여부(특수관계인 범위, 실질적 권리 행사, 상장법인 제외 등 — 지방세기본법 제46조제2호, 지방세법 시행령 제10조의2)는 조문 MCP(korean-tax-mcp)에서 확인하고 그 비율을 넣음",
             "과세표준에 넣는 것은 법인의 결산서·장부상 취득세 과세대상(부동산·차량·기계장비·회원권 등, 신탁한 재산 포함)의 총가액 — 과밀억제권역 본점용 부동산 등 중과 대상(지방세법 제13조제1항·제5항)이 있으면 그 부분 세율은 중과기준세율의 3배·5배(제15조제2항 단서)라 이 도구는 계산하지 않음",
             "지방세특례제한법 감면(예: 제57조의2제5항)은 반영하지 않음",
             "비율은 넣은 소수 그대로 곱함 — 3분의 2처럼 나누어떨어지지 않는 지분은 자릿수를 넉넉히 넣거나(예: 0.6666666667) 과세표준을 '총가액 ÷ 주식 총수 × 취득 주식 수'로 직접 확인"]
    return {
        "결과": {"취득으로 보는 지분": f"{float(간주):.4%}", "과세표준": int(과표), "세율": {"취득세": f"{R['중과기준'] / 100:g}%(중과기준세율)"}, **세, "합계": sum(세.values()),
                 "납세의무 성립일": acquired_on.isoformat(), **기한},
        "판단": 판단 + [{"항목": "지방교육세", "결론": "지방세법 제15조제2항에 해당하는 취득은 지방교육세 과세표준에서 빠짐", "근거": "지방세법 제151조제1항제1호 괄호"}],
        "계산": {"과세표준": f"법인 부동산등 총가액 {property_total:,} × 취득으로 보는 지분 {float(간주):.4%}(주식 총수로 나눈 가액 × 취득한 주식 수 — 지방세법 제10조의6제4항)",
                 "취득세": "과세표준 × 2%(지방세법 제15조제2항제3호)", "농어촌특별세": "취득세액 × 10%(농어촌특별세법 제5조제1항제6호·제5항)"},
        "주의": 주의 + ([f"{_VERIFIED_UNTIL.isoformat()}까지 시행되는 조문으로 계산함 — 지방세법 제10조의2·제11조·제15조·제20조는 2027.1.1. 이후 시행예정본까지 바뀌지 않음(2026.12.26. 조문 이력 대조). 제151조·농어촌특별세법 제5조도 그대로이고 지방세법 시행령 제10조의2·제11조·제18조의4는 2026.12.26. 현재 시행예정 개정이 없음(조문 이력 대조, 그 밖의 시행령 조문은 확인하지 않음). 제10조의3~제10조의6·제17조는 확인하지 않았으므로 2027년 취득분은 개정 여부를 조문 MCP에서 확인"] if acquired_on > _VERIFIED_UNTIL else []) + [
                    "과점주주 판정은 의결권 없는 주식을 뺀 발행주식총수 기준(지방세기본법 제46조), 과세표준은 '주식 또는 출자의 총수'로 나눈 가액 × 취득한 주식 수(지방세법 제10조의6제4항) — "
                    "의결권 없는 주식이 있으면 두 비율이 다를 수 있으니 조문 MCP에서 확인(이 도구는 넣은 비율 하나로 계산)",
                    "주식·출자 비율이 특수관계인 지분을 합친 것인지, 법인설립 때 취득한 것인지는 사실 확인이 필요 — 과점주주 범위(지방세기본법 제46조제2호)와 "
                    "간주취득 요건(지방세법 제7조제5항)은 조문 MCP(korean-tax-mcp)에서 확인"],
        "근거": "지방세법 제7조제5항·제10조의6제4항·제15조제2항제3호·제17조·제20조·제151조제1항제1호, 지방세법 시행령 제11조, 농어촌특별세법 제5조, 지방세기본법 제24조",
    }
