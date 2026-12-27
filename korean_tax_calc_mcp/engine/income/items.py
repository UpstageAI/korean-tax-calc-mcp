"""인적공제에서 가족의 소득 항목별 과세 구분과 소득금액 합계액을 계산한다."""

from ..inputs import numeric_bool_issue
from ..rate_table import rate_years
from ._data import income_value
from .pension import _pension_deduction
from .rates import earned_deduction


def _interest_dividend_income(processing, 이자합계, 배당합계, separate_이자배당):
    소득 = 0
    # 1) 이자·배당
    if separate_이자배당:
        for proc in processing:
            if proc["kind"] in ("이자", "배당"):
                proc["처리"] = f"분리과세(소득세법 제14조③6호, 이자·배당 합계 2천만 이하)"
                proc["반영금액"] = 0
                proc["근거"] = "소득세법 제14조③6호"
        # 소득에는 포함 안 함
    else:
        for proc in processing:
            if ((proc["kind"] == "이자" and 이자합계 > 0)
                    or (proc["kind"] == "배당" and 배당합계 > 0)):
                proc["처리"] = "종합과세(이자·배당 합계 2천만 초과)"
                proc["반영금액"] = proc["amount"]
                proc["근거"] = "소득세법 제14조③6호"
                소득 += proc["amount"]
    return 소득


def _pension_item_income(year, processing, 요약, 사적연금금액, separate_사적연금):
    # 4)·5) 연금소득 — 연금소득공제는 종합과세되는 연금소득 합계(공적연금 + 종합과세 사적연금)에
    #   한 번만 적용(소득세법 제47조의2①, 한도 900만원). 항목별 반영금액은 금액 비율로 나눔.
    한도_만원 = income_value("income.pension_threshold", year) // 10_000
    공적연금금액 = 요약["공적연금"]
    종합_사적연금 = 사적연금금액 if (사적연금금액 > 0 and not separate_사적연금) else 0
    연금합계 = 공적연금금액 + 종합_사적연금
    연금공제 = _pension_deduction(연금합계) if 연금합계 > 0 else 0
    연금_대상 = [proc for proc in processing
               if proc["kind"] == "공적연금" or (proc["kind"] == "사적연금" and 종합_사적연금 > 0)]
    남은공제 = 연금공제
    for i, proc in enumerate(연금_대상):
        몫 = 남은공제 if i == len(연금_대상) - 1 else (연금공제 * proc["amount"] // 연금합계 if 연금합계 else 0)
        남은공제 -= 몫
        proc["반영금액"] = proc["amount"] - 몫
        합계문 = (f"연금소득공제(제47조의2①)는 종합과세 연금소득 합계 {연금합계:,}원에 한 번 적용 → 공제 {연금공제:,}원"
                 f"(한도 900만원), 이 항목 몫 {몫:,}원 → {proc['반영금액']:,}원")
        if proc["kind"] == "공적연금":
            proc["처리"] = 합계문
            proc["근거"] = "소득세법 제47조의2①"
        else:
            proc["처리"] = f"종합과세(분리과세 기준 {한도_만원:,}만 초과) — " + 합계문
            proc["근거"] = "소득세법 제14조③9호다목, 제47조의2①"

    if 사적연금금액 > 0 and separate_사적연금:
        for proc in processing:
            if proc["kind"] == "사적연금":
                proc["처리"] = f"분리과세 선택(기본 분리, {한도_만원:,}만 이하)"
                proc["반영금액"] = 0
                proc["근거"] = "소득세법 제14조③9호다목"
    return 연금합계 - 연금공제


def _miscellaneous_income(processing, 기타금액, separate_기타):
    소득 = 0
    # 6) 기타소득
    if 기타금액 > 0:
        if separate_기타:
            for proc in processing:
                if proc["kind"] == "기타소득금액":
                    proc["처리"] = f"분리과세 선택(기본 분리, 300만 이하)"
                    proc["반영금액"] = 0
                    proc["근거"] = "소득세법 제14조③8호"
        else:
            for proc in processing:
                if proc["kind"] == "기타소득금액":
                    proc["처리"] = f"종합과세(300만 초과)"
                    proc["반영금액"] = proc["amount"]
                    proc["근거"] = "소득세법 제14조③8호"
                    소득 += proc["amount"]

    return 소득


def _classified_income(processing, 요약):
    소득 = 0
    # 7) 양도소득금액
    if 요약["양도소득금액"] > 0:
        for proc in processing:
            if proc["kind"] == "양도소득금액":
                # 양도소득은 분류과세(제4조①3호) — 종합소득에 합산하지 않지만 기본공제의 '소득금액 합계액'에는 들어감
                proc["처리"] = "양도소득금액 — 종합소득과 별도(양도소득, 분류과세)지만 기본공제 판정용 소득금액 합계에 포함"
                proc["반영금액"] = proc["amount"]
                proc["근거"] = "소득세법 제50조①2호·3호(소득금액 합계액), 제4조①3호"
                소득 += proc["amount"]

    # 8) 퇴직소득금액
    if 요약["퇴직소득금액"] > 0:
        for proc in processing:
            if proc["kind"] == "퇴직소득금액":
                # 퇴직소득은 분류과세(제4조①2호) — 종합소득에 합산하지 않지만 기본공제의 '소득금액 합계액'에는 들어감
                proc["처리"] = "퇴직소득금액 — 종합소득과 별도(퇴직소득, 분류과세)지만 기본공제 판정용 소득금액 합계에 포함"
                proc["반영금액"] = proc["amount"]
                proc["근거"] = "소득세법 제50조①2호·3호(소득금액 합계액), 제4조①2호"
                소득 += proc["amount"]

    return 소득


def _traditional_liquor_income(processing, 전통주금액, 전통주한도, 전통주비과세):
    소득 = 0
    # 9) 전통주 제조소득
    if 전통주금액 > 0:
        if 전통주비과세:
            for proc in processing:
                if proc["kind"] == "전통주_제조소득_농어촌":
                    proc["처리"] = f"비과세(수도권 밖 읍·면 제조, 연 {전통주한도//10000}만 이하)"
                    proc["반영금액"] = 0
                    proc["근거"] = "소득세법 제12조2호라목, 시행령 제9조의2"
        else:
            for proc in processing:
                if proc["kind"] == "전통주_제조소득_농어촌":
                    proc["처리"] = f"비과세 한도({전통주한도//10000}만) 초과 → 전액 과세(질의회신 소득세과-1354) — {proc['amount']:,}원 전액 종합 합산"
                    proc["반영금액"] = proc["amount"]
                    proc["근거"] = "소득세법 제12조2호라목, 시행령 제9조의2, 제14조①, 질의회신 소득세과-1354"
                    소득 += proc["amount"]

    return 소득


def _mark_exempt_items(processing, 요약):
    # 10) 비과세
    if 요약["비과세"] > 0:
        for proc in processing:
            if proc["kind"] == "비과세":
                proc["처리"] = "비과세 → 소득금액 0"
                proc["반영금액"] = 0
                proc["근거"] = "소득세법 제12조"

    # 11) 공적연금_과세제외 (소득세법 시행령 제40조 — 소득공제 받지 않은 기여금 기초 연금)
    과세제외금액 = 요약.get("공적연금_과세제외", 0)
    if 과세제외금액 > 0:
        for proc in processing:
            if proc["kind"] == "공적연금_과세제외":
                proc["처리"] = "과세 제외 — 소득공제 받지 않은 기여금 기초 연금 (소득세법 시행령 제40조)"
                proc["반영금액"] = 0
                proc["근거"] = "소득세법 시행령 제40조"


def _process_income_items(year, income_items, rules):
    """income_items: [{kind, amount}] → 처리 후 소득금액, wage_only_gross, 항목별 처리 내역.

    반환: {"income": Effective 소득금액, "wage_only_gross": 총급여(근로소득만 있을 때) or None,
           "processing": [{kind, amount, 처리, 반영금액, 근거}]}
    """
    if not income_items:
        return {"income": 0, "wage_only_gross": None, "processing": []}

    VALID_KINDS = set(rules["rules"].keys())
    요약 = {k: 0 for k in VALID_KINDS}
    processing = []
    근로소득만_총급여 = None  # 근로소득 항목만 있고 다른 항목 없으면 총급여 저장

    for i, item in enumerate(income_items):
        kind = item["kind"]
        issue = numeric_bool_issue(item, ("amount",), f"income_items[{i}]")
        if issue:
            raise ValueError(issue)
        amount = int(item["amount"])
        if kind not in VALID_KINDS:
            raise ValueError(f"지원하지 않는 income_items kind='{kind}' — 허용: {sorted(VALID_KINDS)}")
        요약[kind] += amount
        processing.append({"kind": kind, "amount": amount, "처리": "", "반영금액": 0, "근거": ""})

    # 이자·배당 합산 분리과세 판단 (제14조③6호)
    이자합계 = 요약["이자"]
    배당합계 = 요약["배당"]
    이자배당합계 = 이자합계 + 배당합계
    separate_이자배당 = 이자배당합계 > 0 and 이자배당합계 <= rules["rules"]["이자"]["분리과세_기준금액"]

    # 기타소득 분리과세 판단 (제14조③8호)
    기타금액 = 요약["기타소득금액"]
    separate_기타 = 기타금액 > 0 and 기타금액 <= rules["rules"]["기타소득금액"]["분리과세_기준금액"]

    # 사적연금 기준금액 (연도별)
    사적연금금액 = 요약["사적연금"]
    # 이 보조 함수는 단독 호출 시 표 양 끝에서도 종전·개정 기준을 각각 사용한다.
    years = rate_years("income.pension_item_key")
    pension_year = min(max(year, years[0]), years[-1])
    사적연금한도 = rules["rules"]["사적연금"][income_value("income.pension_item_key", pension_year)]
    separate_사적연금 = 사적연금금액 > 0 and 사적연금금액 <= 사적연금한도

    # 전통주 비과세 한도 (제12조2호라목, 시행령 제9조의2)
    전통주금액 = 요약["전통주_제조소득_농어촌"]
    전통주한도 = rules["rules"]["전통주_제조소득_농어촌"]["비과세_한도금액"]
    전통주비과세 = 전통주금액 > 0 and 전통주금액 <= 전통주한도

    # 근로소득 공제 — 근로소득만 있는지에 따라 wage_only_gross 판단
    근로소득금액 = 요약["근로_총급여"]
    근로소득공제액 = 0
    근로소득공제후 = 0
    if 근로소득금액 > 0:
        근로소득공제액 = earned_deduction(근로소득금액, min(year, 2026))   # 제47조①: 2027.1.1. 시행본도 2026과 같음
        근로소득공제후 = 근로소득금액 - 근로소득공제액
        total_other = sum(요약[k] for k in VALID_KINDS if k not in ("근로_총급여", "이자", "배당", "비과세", "공적연금_과세제외"))
        total_other += (이자합계 if not separate_이자배당 else 0) + (배당합계 if not separate_이자배당 else 0)
        total_other += (사적연금금액 if not separate_사적연금 else 0)
        total_other += (기타금액 if not separate_기타 else 0)
        if total_other == 0:
            근로소득만_총급여 = 근로소득금액  # 근로소득만 있음

    소득 = _interest_dividend_income(processing, 이자합계, 배당합계, separate_이자배당)

    # 2) 근로소득
    if 근로소득금액 > 0:
        # 총급여에서 한 번 공제하고 각 줄의 급여 비율로 배분한다.
        # 누적 공제액의 차이를 쓰면 원 미만을 버려도 마지막 누계가 공제액과 일치한다.
        누적급여 = 이전공제 = 0
        for proc in processing:
            if proc["kind"] == "근로_총급여":
                누적급여 += proc["amount"]
                누적공제 = 근로소득공제액 * 누적급여 // 근로소득금액
                줄공제 = 누적공제 - 이전공제
                이전공제 = 누적공제
                proc["반영금액"] = proc["amount"] - 줄공제
                proc["처리"] = f"근로소득공제(제47조①) {줄공제:,}원 → 근로소득금액 {proc['반영금액']:,}원"
                proc["근거"] = "소득세법 제47조①"
        소득 += 근로소득공제후

    # 3) 사업소득
    if 요약["사업소득금액"] > 0:
        for proc in processing:
            if proc["kind"] == "사업소득금액":
                proc["처리"] = "사업소득금액(필요경비 차감 후) 그대로 합산"
                proc["반영금액"] = proc["amount"]
                proc["근거"] = "소득세법 제19조"
                소득 += proc["amount"]

    소득 += _pension_item_income(pension_year, processing, 요약, 사적연금금액, separate_사적연금)
    소득 += _miscellaneous_income(processing, 기타금액, separate_기타)
    소득 += _classified_income(processing, 요약)
    소득 += _traditional_liquor_income(processing, 전통주금액, 전통주한도, 전통주비과세)
    _mark_exempt_items(processing, 요약)

    return {
        "income": 소득,
        "wage_only_gross": 근로소득만_총급여,
        "processing": processing,
    }
