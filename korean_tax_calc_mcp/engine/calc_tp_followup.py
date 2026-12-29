"""국제거래 정상가격 조정 뒤 처리 — 임시유보, 반환 확인서 기한, 반환이자, 미반환 금액의 처분, 대응조정 신청기한.

근거: 국제조세조정에 관한 법률 제6조·제12조·제13조, 시행령 제21조~제25조, 국세기본법 제5조(기한의 특례).
국외특수관계인 해당 여부·정상가격은 조문 MCP(korean-tax-mcp)와 이전가격 도구에서 확인한 값을 받는다.
"""
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any
from fractions import Fraction

from . import errors
from .verified2027 import YEAR_2027_START
from .rate_table import rate_bounds, rate_rows, select_rate
from . import calc_deadline as DL
from .inputs import need

BASIS = ("신고", "결정·경정")
PARTY = ("출자한 법인", "주주", "그 밖")
EXCLUSIONS = ("", "처분 요청서 제출", "폐업", "부과제척기간 4개월 내 만료", "신고 때 바로 처분 선택")
_FIRST, _LAST = rate_bounds("intl_tp.adjustment")
DECREE_2021 = rate_rows("intl_tp.adjustment")[1].start   # 시행령 전부개정(대통령령 제31448호)
DECREE_2023 = rate_rows("intl_tp.adjustment")[2].start   # 제25조제1항제4호·제4항 개정(대통령령 제33272호, 공포일 시행)
_NOTE_2027 = "국제조세조정에 관한 법률 제6조·제12조·제13조는 2027.1.1. 시행본(2026.12.22. 개정)에서 바뀌지 않음, 시행령 제21조~제25조는 2026.12.26. 현재 시행예정 개정이 없음(조문 이력 대조) — 2027년에 시행령 개정이 공포되면 그 적용례를 조문 MCP에서 확인"


def _due(raw: date, 이름: str, 주의: list) -> dict:
    day, note, outside = DL.due_with_notes(raw, 이름)
    out = {"기한": day.isoformat(), "기한(이월 전)": raw.isoformat()}
    if note:
        out["기한 이월"] = note
    if outside:
        주의.append(outside)
    return out


_NOTE_25_2 = ("exclusion은 처음부터 임시유보를 하지 않는 경우(시행령 제25조제1항)만 다룸 — 임시유보 처분을 한 뒤에 처분 요청서를 내거나 폐업해 "
              "다시 처분·조정하는 경우(제25조제2항)는 이 도구가 계산하지 않음(그때는 반환 확인서로 확인된 금액을 뺀 나머지를 제23조제1항에 따라 다시 처분)")


def tp_adjustment_followup(adjustment: int, basis: str, start_date: date, counterparty: str, returned: int = 0,
                           fiscal_year_end: date | None = None, return_date: date | None = None, interest_rate: float | None = None,
                           exclusion: str = "", map_notice_date: date | None = None, map_start_date: date | None = None,
                           assessment_period_end: date | None = None, transfer_notice_date: date | None = None) -> dict:
    need(type(adjustment) is int and adjustment > 0, "adjustment(익금산입액, 원)는 0보다 큰 정수")
    need(basis in BASIS, f"basis는 {' | '.join(BASIS)}")
    need(counterparty in PARTY, f"counterparty는 {' | '.join(PARTY)}")
    need(exclusion in EXCLUSIONS, f"exclusion은 {' | '.join(e or '(없음)' for e in EXCLUSIONS)}")
    rule = select_rate("intl_tp.adjustment", start_date)
    errors.require_range(rule is not None, f"start_date={start_date.isoformat()} — {_FIRST.isoformat()}~{_LAST.isoformat()}만 지원")
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert rule is not None  # 바로 위 require_range에서 None이면 이미 예외
    need(type(returned) is int and 0 <= returned <= adjustment, "returned(반환받는 금액, 원)는 0 이상 익금산입액 이하의 정수")
    need(exclusion != "신고 때 바로 처분 선택" or basis == "신고", "exclusion='신고 때 바로 처분 선택'은 basis='신고'일 때만(시행령 제25조제1항제4호)")
    errors.require_range(exclusion != "신고 때 바로 처분 선택" or rule.value["immediate"],
         f"start_date={start_date.isoformat()} — 시행령 제25조제1항제4호(신고 때 바로 처분 선택)는 2023.2.28. 신설(대통령령 제33272호, 공포일 시행, 이 호의 적용례 없음) — 그 전 신고에는 이 사유가 없음")
    need(exclusion != "부과제척기간 4개월 내 만료" or basis == "결정·경정", "exclusion='부과제척기간 4개월 내 만료'는 basis='결정·경정'일 때만(시행령 제25조제1항제3호)")
    need(map_notice_date is None or map_notice_date >= start_date, "map_notice_date(상호합의 결과 통보일)가 start_date보다 앞섬")
    need(map_notice_date is None or basis == "결정·경정", "map_notice_date는 basis='결정·경정'일 때만 — 상호합의 결과 통보일부터 세는 것은 과세당국이 결정·경정한 경우(시행령 제22조제1항제2호 괄호)")
    need(map_notice_date is None or map_start_date is not None, "map_notice_date를 넣으면 map_start_date(상호합의절차 개시일)도 필요 — 임시유보 처분 통지서를 받은 날부터 90일 이내에 개시된 경우에만 결과 통보일부터 셈(시행령 제22조제1항제2호 괄호)")
    need(map_start_date is None or (basis == "결정·경정" and not exclusion), "map_start_date는 basis='결정·경정'이고 임시유보를 하는 경우에만")
    if map_start_date is not None and not start_date <= map_start_date <= (map_notice_date or _LAST):
        message = "map_start_date(상호합의절차 개시일)는 start_date 이후, 결과 통보일 이전만 받음 — 통지서를 받기 전에 개시된 상호합의절차는 이 도구가 다루지 않는 경우(조문 MCP에서 확인)"
        if map_notice_date is not None and map_start_date > map_notice_date:
            raise ValueError(message)
        raise errors.OutOfRange(message)
    need((exclusion == "부과제척기간 4개월 내 만료") == (assessment_period_end is not None), "exclusion='부과제척기간 4개월 내 만료'는 assessment_period_end(부과제척기간 만료일)와 함께 넣음 — 다른 경우에는 넣지 않음")
    need(transfer_notice_date is None or (exclusion and basis == "결정·경정" and transfer_notice_date >= start_date),
         "transfer_notice_date(이전소득금액통지서를 받은 날)는 과세당국이 결정·경정하면서 임시유보를 하지 않는 경우(exclusion)에만, start_date 이후 — 통지서는 과세당국이 처분할 때 보냄(시행령 제25조제3항·제5항)")
    if assessment_period_end is not None:
        한계 = DL.after_months(start_date, 4)
        need(start_date <= assessment_period_end <= 한계, f"부과제척기간 만료일 {assessment_period_end.isoformat()}이 결정·경정한 날 {start_date.isoformat()}부터 4개월({한계.isoformat()}) 이내가 아님 — "
             "임시유보 처분 적용 배제 사유(시행령 제25조제1항제3호)가 아니므로 exclusion을 빼고 계산")
    판단: list[Any] = []
    주의: list[str] = []
    out: dict[str, Any] = {}
    처분 = {"출자한 법인": ("출자의 증가", "시행령 제23조제1항제1호"), "주주": ("배당", "시행령 제23조제1항제2호"), "그 밖": ("배당", "시행령 제23조제1항제3호")}[counterparty]
    미반환 = adjustment - returned

    if not exclusion:
        주의.append("임시유보 처분을 한 뒤에 처분 요청서를 내거나 폐업(사실상 폐업 포함)하면 반환이 확인되지 않은 금액을 다시 처분·조정함(시행령 제25조제2항) — 그 경우의 통지·지급시기는 이 도구가 계산하지 않음")
    if exclusion:
        out["처분"] = {"임시유보": "하지 않음", "금액": 미반환, "소득처분": 처분[0]}
        판단.append({"항목": "임시유보 처분 적용 배제", "결론": f"{exclusion} — 반환이 확인되지 않은 금액 {미반환:,}원을 임시유보로 처분하지 않고 바로 '{처분[0]}'(으)로 처분·조정",
                     "근거": "국제조세조정에 관한 법률 시행령 제25조제1항, " + 처분[1]})
        주의.append(_NOTE_25_2)
        if 처분[0] == "배당":
            if rule.value["immediate"]:
                판단.append({"항목": "배당 지급시기", "결론": "내국법인이 처분한 경우 과세표준 및 세액을 신고한 날, 과세당국이 처분한 경우 이전소득금액통지서를 받은 날에 지급한 것으로 봄", "근거": "시행령 제25조제4항"})
            else:
                판단.append({"항목": "배당 지급시기", "결론": "이전소득금액통지서를 받은 날에 지급한 것으로 봄(2023.2.28. 개정 전 문언 — 처분한 쪽에 따라 나누지 않음)", "근거": "시행령 제25조제4항(2023.2.28. 개정 전)"})
        if basis == "결정·경정":
            out["과세당국의 처분·조정 통지"] = _due(start_date + timedelta(days=15), "처분·조정 통지 기한", 주의) | {
                "계산": "결정하거나 경정한 날부터 15일 이내(이전소득금액통지서) — start_date를 결정·경정한 날로 봄", "근거": "시행령 제25조제3항, 국세기본법 제5조제1항"}
        if basis != "결정·경정":
            pass
        elif transfer_notice_date is not None:
            out["반환 확인서 제출(처분·조정이 없었던 것으로 보는 기한)"] = _due(transfer_notice_date + timedelta(days=90), "이전소득금액 반환 확인서 제출기한", 주의) | {
                "계산": "이전소득금액통지서를 받은 날부터 90일", "근거": "시행령 제25조제5항"}
        else:
            주의.append("이전소득금액통지서를 받은 날부터 90일 안에 이전소득금액 반환 확인서를 내면 이 처분·조정이 없었던 것으로 봄(시행령 제25조제5항) — 통지서를 받은 날을 transfer_notice_date로 넣으면 기한을 계산")
        확인서 = None
    else:
        개시_안 = map_start_date is not None and map_start_date <= start_date + timedelta(days=90)
        if map_start_date is not None and not 개시_안:
            판단.append({"항목": "상호합의절차", "결론": f"개시일 {map_start_date.isoformat()}이 임시유보 처분 통지서를 받은 날부터 90일({(start_date + timedelta(days=90)).isoformat()})을 넘음 — 결과 통보일이 아니라 통지서를 받은 날부터 90일로 셈",
                         "근거": "시행령 제22조제1항제2호 괄호"})
        need(not 개시_안 or map_notice_date is not None, "상호합의절차가 임시유보 처분 통지서를 받은 날부터 90일 이내에 개시되어 반환 확인서 기한은 결과를 통보받은 날부터 90일(시행령 제22조제1항제2호 괄호) — "
             "결과 통보 전에는 기한이 정해지지 않으므로 통보받은 뒤 map_notice_date를 넣어 계산")
        if not 개시_안:
            map_notice_date = None
        기준일 = map_notice_date or start_date
        확인서 = _due(기준일 + timedelta(days=90), "이전소득금액 반환 확인서 제출기한", 주의)
        확인서["계산"] = (("과세표준 및 세액을 신고한 날" if basis == "신고" else "임시유보 처분 통지서를 받은 날") if map_notice_date is None
                        else "상호합의절차 결과를 통보받은 날(임시유보 처분 통지서를 받은 날부터 90일 안에 상호합의절차가 개시된 경우)") + "부터 90일"
        out["임시유보"] = {"금액": adjustment, "근거": "시행령 제24조제1항 — 반환 여부를 확인하기 전까지 임시유보"}
        out["반환 확인서 제출"] = 확인서
        out["기한까지 반환 확인서를 내지 않은 금액"] = {"금액": 미반환, "소득처분": 처분[0], "근거": "법 제13조제1항, " + 처분[1]}
        통지 = _due(date.fromisoformat(확인서["기한"]) + timedelta(days=15), "처분·조정 통지 기한", 주의)
        out["과세당국의 처분·조정 통지"] = 통지 | {"계산": "반환 확인서 제출기한 만료일부터 15일 이내(이전소득금액통지서)", "근거": "시행령 제23조제2항, 국세기본법 제5조제1항"}
        if 처분[0] == "배당" and 미반환:
            판단.append({"항목": "배당 지급시기", "결론": "이전소득금액통지서를 받은 날에 지급한 것으로 봄 — 그 날 기준으로 원천징수", "근거": "시행령 제23조제3항"})
        판단.append({"항목": "임시유보", "결론": f"익금산입액 {adjustment:,}원을 반환 여부 확인 전까지 임시유보로 처분. {확인서['기한']}까지 반환 확인서를 내면 반환된 금액은 처분하지 않고, 내지 않은 {미반환:,}원은 '{처분[0]}'",
                     "근거": "법 제13조제1항, 시행령 제22조제1항·제24조제1항"})
        if basis == "결정·경정" and map_start_date is None:
            주의.append("임시유보 처분 통지서를 받은 날부터 90일 안에 상호합의절차가 개시되면 90일은 그 결과를 통보받은 날부터 셈(시행령 제22조제1항제2호 괄호) — 개시일을 map_start_date, 결과 통보일을 map_notice_date로 넣음")

    if exclusion and returned and return_date is not None:
        need(return_date <= start_date, f"return_date(반환일) {return_date.isoformat()}이 {'신고한 날' if basis == '신고' else '결정·경정한 날'} {start_date.isoformat()}보다 늦음 — 임시유보를 하지 않는 경우 "
             "그때까지 반환이 확인되지 않은 금액을 바로 처분하므로(시행령 제25조제1항) 그 뒤의 반환은 returned에 넣지 않음. 임시유보 처분을 한 뒤에 처분 요청서를 내거나 폐업한 경우(제25조제2항)는 이 도구가 다루지 않음. 이전소득금액통지서를 받은 날부터 90일 안에 반환 확인서를 내면 처분이 없었던 것으로 봄(제25조제5항)")
    if returned and return_date is not None and 확인서 is not None:
        need(return_date <= date.fromisoformat(확인서["기한"]), f"return_date(반환일) {return_date.isoformat()}이 반환 확인서 제출기한 {확인서['기한']}보다 늦음 — 기한 안에 반환이자를 더해 반환하고 확인서를 내야 반환으로 확인됨(시행령 제22조제1항). "
             "기한 뒤의 반환은 returned에 넣지 않음")
    if returned:
        주의.append("임시유보를 하지 않는 경우 처분하는 것은 신고하거나 결정·경정할 당시 반환이 확인되지 않은 금액(시행령 제25조제1항) — returned에는 그때까지 반환이 확인된 금액만 넣음" if exclusion else
                  "반환은 반환하려는 금액에 반환이자를 더해 반환하고, 그 확인서를 기한 안에 내야 확인됨(시행령 제22조제1항) — returned에는 그렇게 확인되는 금액만 넣음")
        if fiscal_year_end and return_date and interest_rate is not None:
            need(return_date > fiscal_year_end, "return_date(반환일)는 거래일이 속하는 사업연도 종료일 뒤여야 함")
            need(0 <= interest_rate < 1, "interest_rate는 연 이자율 소수(예: 0.046)")
            days = (return_date - fiscal_year_end).days          # 종료일 다음 날부터 반환일까지
            import calendar
            base = 366 if calendar.isleap(return_date.year) else 365
            이자 = int(Fraction(returned) * days * Fraction(str(interest_rate)) / base)
            out["반환"] = {"반환하려는 금액": returned, "반환이자": 이자, "합계": returned + 이자,
                         "계산": f"{returned:,} × {days}일({(fiscal_year_end + timedelta(days=1)).isoformat()}~{return_date.isoformat()}) × {interest_rate:g} ÷ {base}"}
            주의.append(f"반환이자의 이자율은 재정경제부령으로 정하는 이자율을 넣은 값({interest_rate:g}) — 조문 MCP에서 시행규칙을 확인. 윤년 여부는 반환일이 속하는 해({return_date.year}년, {base}일)로 봄(계산식의 '윤년의 경우 366'을 어느 해로 보는지 직접 다룬 규정은 확인하지 못함)")
            판단.append({"항목": "반환이자", "결론": "반환하려는 금액 × 거래일이 속하는 사업연도 종료일 다음 날부터 반환일까지의 기간 × 이자율 ÷ 365(윤년 366)", "근거": "시행령 제22조제2항"})
        else:
            out["반환"] = {"반환하려는 금액": returned, "반환이자": "fiscal_year_end·return_date·interest_rate를 넣으면 계산"}
        주의.append("일부만 반환받으면 익금산입액의 발생 순서에 따라 먼저 발생한 금액(반환이자 포함)부터 반환된 것으로 봄(시행령 제22조제3항)")
    주의 += ["감액 조정된 소득금액 중 국외특수관계인에게 반환하지 않은 금액은 익금에 산입하지 않음(법 제13조제2항) — 이 도구는 익금산입(증액) 쪽만 계산",
             "체약상대국의 과세조정에 대한 대응조정은 상호합의 종결 통보를 받은 날부터 3개월 안에 수정신고·경정청구(법 제12조, 시행령 제21조제1항). 정상가격에 의한 경정청구 기한은 국세기본법 제45조의2제1항의 기한(법 제6조제1항제3호) — refund_claim_deadline으로 계산"]
    # 시행령 제21조~제25조 대조(2026-12-26): 제22조~제25조는 2021.2.17. 시행본(2021.2.18. 기준 조회) = 2022.12.27. 시행본(2023.2.27. 기준 조회)(제21조는 2021.2.17. 시행본을 보지 않음).
    # 구 시행령 제15조·제15조의2·제16조(2020.8.12. 시행본, 2020.12.31. 기준 조회)와 제22조~제25조(2021.2.17. 시행본)는 기한·계산식·처분 구분·배제 사유가 같음(2026-12-26 대조).
    # 대통령령 제31448호 부칙: 이 조문들만의 경과조치는 없음(제19조 반환 순서 2013.2.15. 전분만), 일반적 적용례 제3조(2021.1.1. 이후 개시 과세연도분부터)·일반적 경과조치 제15조. 법률 제17651호 부칙 제2조도 같음.
    # start_date는 2021.1.1.부터만 받으므로 2020.2.11. 전 구 시행본은 쓰이지 않음.
    # 2023.2.28.~2026.2.26.은 2025.12.29.본과 양끝 시행본 비교로 같다고 봄(그 사이 시행본은 보지 않음). 2023.2.28.(대통령령 제33272호, 공포일 시행, 이 조문들 적용례 없음) 제23조제3항 문구,
    # 제25조제1항제4호 신설, 제25조제4항 배당 지급시기 구분. 2025.12.30. 개정은 부령 이름(기획재정부령→재정경제부령)만 바뀜.
    if not rule.value["current_articles"]:
        주의.append("start_date가 2021.2.17.(시행령 전부개정, 대통령령 제31448호) 전 — 그때는 구 시행령 제15조(임시유보·배제 사유 3개·재처분)·제15조의2(반환 확인 90일·반환이자·반환 순서)·제16조(처분 구분·15일 통지·배당 지급시기·통지서 받은 날부터 90일)가 적용됨. "
                  "2020.8.12. 시행본과 대조해 기한·계산식·처분 구분이 같아 값은 같고 조문 번호만 다름(구 제15조 → 제24조·제25조제1항·제2항, 구 제15조의2 → 제22조, 구 제16조 → 제23조·제25조제3항~제5항). 2020.8.12. 시행본은 2021.2.16.까지 그대로임(2021.2.16. 기준 조회)")
    elif not rule.value["immediate"]:
        주의.append("start_date가 2023.2.28. 전 — 그때 시행본(제22조~제25조는 2021.2.17. 시행본과 2023.2.27.까지의 시행본 문언 같음)으로 계산: 제25조제1항제4호(신고 때 바로 처분 선택) 없음, 배당 지급시기는 이전소득금액통지서를 받은 날. "
                  "2023.2.28. 개정 부칙(대통령령 제33272호)에 이 조문들 적용례가 없어 신고·결정·경정한 날(start_date)로 시행본을 고름")
    if fiscal_year_end is None or select_rate("intl_tp.adjustment_full_year", fiscal_year_end) is None:
        주의.append("조정 대상 과세연도가 2021.1.1. 전에 개시했으면 법 제6조·제12조·제13조 대신 구 국제조세조정에 관한 법률(2020.12.22. 전부개정 전), 시행령 제22조~제25조 대신 구 시행령이 적용됨"
                  "(법률 제17651호 부칙 제2조·대통령령 제31448호 부칙 제3조: 2021.1.1. 이후 개시 과세연도분부터, 같은 영 부칙 제15조 일반적 경과조치) — "
                  "시행령 쪽 기한·계산식·처분 구분은 구 시행령 제15조~제16조와 같아 값은 같음. 근거 조문 번호는 그때 것으로 바꿔 읽음"
                  + (" 다만 구 시행령에는 제25조제1항제4호(신고 때 바로 처분 선택)와 제25조제4항의 처분한 쪽별 배당 지급시기 구분(2023.2.28. 신설)이 없음 — "
                     "구 시행령이면 4호는 고를 수 없고 배당은 이전소득금액통지서를 받은 날에 지급한 것으로 봄(구 제16조제2항)" if rule.value["immediate"] else ""))
    쓴날 = [start_date, map_notice_date, map_start_date, return_date, transfer_notice_date, assessment_period_end] + [date.fromisoformat(v["기한"]) for v in out.values() if isinstance(v, dict) and v.get("기한")]
    if max(d for d in 쓴날 if d is not None) >= YEAR_2027_START:
        주의.append(_NOTE_2027)
    return {"결과": out, "판단": 판단, "주의": 주의,
            "근거": "국제조세조정에 관한 법률 제6조·제12조·제13조, 시행령 제21조~제25조, 국세기본법 제5조"}


def correlative_adjustment_due(notice_date: date) -> dict:
    first, last = rate_bounds("intl_tp.notice")
    months = select_rate("intl_tp.notice", notice_date)
    need(months is not None, f"notice_date는 {first.isoformat()}~{last.isoformat()}")
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert months is not None  # 바로 위 need에서 확인
    주의: list[str] = []
    r = _due(DL.after_months(notice_date, months.value), "대응조정 수정신고·경정청구 기한", 주의)
    r["계산"] = "상호합의 종결 통보를 받은 날부터 3개월"
    if max(notice_date.year, int(r["기한"][:4])) > 2026:
        주의.append(_NOTE_2027)
    return r | ({"주의": 주의} if 주의 else {})
