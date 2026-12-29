"""부가가치세 과세기간과 신고·납부 기한 — 어느 날의 거래가 어느 신고에 들어가고 그 신고의 기한과 납세의무 성립일이 언제인지.

근거: 부가가치세법 제5조(과세기간 — 신규 ②, 폐업 ③), 제48조(예정신고·예정고지), 제49조(확정신고), 제66조(간이과세자 예정부과),
제67조(간이과세자 신고), 국세기본법 제5조제1항(기한 특례), 제21조(성립). 과세유형 전환·간이과세 포기 해의 과세기간은 제5조④⑤.
"""
from typing import TYPE_CHECKING
import calendar
from datetime import date, timedelta

from . import errors
from . import calc_deadline as DL
from . import tax_accrual as ACC
from .verified2027 import YEAR_2027_START
from .rate_table import select_rate
from .inputs import need

BUSINESS = ("일반", "간이")
CHANGES = ("", "일반→간이", "간이→일반", "간이포기")


def _span(a: date, b: date) -> str:
    return f"{a.isoformat()}~{b.isoformat()}"


def _due(raw: date, 이름: str, 판단: list, 확인: list) -> dict:
    day, note, outside = DL.due_with_notes(raw, 이름)
    if note:
        판단.append({"항목": 이름, "결론": note, "근거": "국세기본법 제5조제1항"})
    if outside and outside not in 확인:
        확인.append(outside)
    return {"기한": day.isoformat(), "기한(이월 전)": raw.isoformat()}


def _next_month_25(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 25)


def vat_period(on: date, business: str = "일반", opened_on: date | None = None, closed_on: date | None = None,
               change: str = "", waiver_filed_on: date | None = None) -> dict:
    """on(공급일 등)이 속하는 과세기간, 예정·확정 신고 기간과 기한, 납세의무 성립일."""
    need(business in BUSINESS, f"business는 {' | '.join(BUSINESS)}")
    errors.require_range(select_rate("vat_timing.filing_period", on) is not None, f"on={on.isoformat()} — 2016-01-01~2027-12-31만 지원")
    need(opened_on is None or opened_on <= on, f"opened_on={opened_on} — 사업 개시일이 on({on.isoformat()})보다 늦음")
    need(closed_on is None or on <= closed_on, f"closed_on={closed_on} — 폐업일이 on({on.isoformat()})보다 앞섬")
    need(change in CHANGES, f"change는 {' | '.join(c or '(없음)' for c in CHANGES)}")
    need((change == "간이포기") == (waiver_filed_on is not None), "waiver_filed_on(간이과세 포기 신고일)은 change='간이포기'일 때만, 그때는 꼭 넣음")
    y = on.year
    판단: list[dict[str, str]] = []
    주의: list[str] = []
    확인: list[str] = []
    seg = None                                   # 유형 전환·간이과세 포기로 달라진 과세기간(개시일, 종료일)
    if change in ("일반→간이", "간이→일반"):
        # 제5조④: 변경되는 해에 간이과세자 규정이 적용되는 기간 — 일반→간이는 7.1.~12.31., 간이→일반은 1.1.~6.30.
        business = change.split("→")[0 if on.month <= 6 else 1]
        if business == "간이":
            seg = (date(y, 1, 1), date(y, 6, 30)) if on.month <= 6 else (date(y, 7, 1), date(y, 12, 31))
        판단.append({"항목": "과세유형 전환", "결론": (f"{change} — 이 해에 간이과세자 규정이 적용되는 기간의 과세기간은 "
                     + ("7.1.~12.31." if change == "일반→간이" else "1.1.~6.30.") + f". {DL.fmt(on)}은 {business}과세자 기간"),
                     "근거": "부가가치세법 제5조제4항" + ("제1호" if change == "일반→간이" else "제2호")})
    elif change == "간이포기":
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert waiver_filed_on is not None  # 위 need: change='간이포기'면 waiver_filed_on 필수
        need(waiver_filed_on.year == y, f"waiver_filed_on={waiver_filed_on} — 간이과세 포기 신고일이 on({on.isoformat()})과 같은 해여야 함")
        last = date(y, waiver_filed_on.month, calendar.monthrange(y, waiver_filed_on.month)[1])     # 신고일이 속하는 달의 마지막 날
        nxt = last + timedelta(days=1)
        if on <= last:
            business, seg = "간이", (date(y, 1, 1), last)
        else:
            business = "일반"
            if nxt.year == y and (nxt.month <= 6) == (on.month <= 6):      # 포기 뒤 첫 일반 과세기간 — 그 뒤 과세기간은 평소와 같음
                seg = (nxt, date(y, 6, 30) if nxt.month <= 6 else date(y, 12, 31))
        판단.append({"항목": "간이과세 포기", "결론": f"포기 신고일 {DL.fmt(waiver_filed_on)} — 과세기간 개시일부터 신고일이 속하는 달의 마지막 날({last.isoformat()})까지는 간이과세자 과세기간, "
                     f"그 다음 달 1일({nxt.isoformat()})부터 그 날이 속하는 과세기간의 종료일까지는 일반과세자 과세기간. {DL.fmt(on)}은 {business}과세자 기간",
                     "근거": "부가가치세법 제5조제5항"})
        need(closed_on is None or closed_on >= waiver_filed_on, f"closed_on={closed_on} — 폐업일이 간이과세 포기 신고일({waiver_filed_on.isoformat()})보다 앞섬")
    if business == "일반":
        기 = 1 if on.month <= 6 else 2
        ps, pe = (date(y, 1, 1), date(y, 6, 30)) if 기 == 1 else (date(y, 7, 1), date(y, 12, 31))
        mid = date(y, 3, 31) if 기 == 1 else date(y, 9, 30)          # 예정신고기간의 끝(제48조①)
        이름, 예정이름, 예정근거 = f"{y}년 제{기}기", "예정신고기간", "부가가치세법 제48조제1항"
    else:
        ps, pe, mid = date(y, 1, 1), date(y, 12, 31), date(y, 6, 30)   # 예정부과기간(제66조①)
        이름, 예정이름, 예정근거 = f"{y}년(간이과세자)", "예정부과기간", "부가가치세법 제66조제1항"
    hs = ps                                      # 예정신고기간·예정부과기간의 첫날
    if seg:
        ps, pe = seg
        이름 += f" — {ps.month}.{ps.day}.~{pe.month}.{pe.day}.({change})"
    need(opened_on is None or opened_on <= pe, f"opened_on={opened_on} — 사업 개시일이 이 과세기간({_span(ps, pe)}) 뒤")
    start: date
    end: date
    start, end = ps, pe
    if opened_on is not None and opened_on > ps:
        start = opened_on
        판단.append({"항목": "최초 과세기간", "결론": f"신규 사업자 — 사업 개시일 {DL.fmt(opened_on)}부터 그 날이 속하는 과세기간의 종료일 {DL.fmt(pe)}까지"
                     "(사업 개시일 전에 사업자등록을 신청했으면 그 신청일을 opened_on으로)", "근거": "부가가치세법 제5조제2항"})
    closing = closed_on is not None and closed_on <= pe
    if closing:
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert closed_on is not None  # closing은 closed_on이 있을 때만 참
        end = closed_on
        판단.append({"항목": "폐업 과세기간", "결론": f"폐업일이 속하는 과세기간의 개시일부터 폐업일 {DL.fmt(closed_on)}까지", "근거": "부가가치세법 제5조제3항"})
    out = {"사업자": business, "과세기간": {"이름": 이름, "기간": _span(start, end)}}

    # 예정신고기간(일반)·예정부과기간(간이) — 과세기간이 그 기간이 끝난 뒤까지 이어질 때만 따로 있다
    예정 = None
    if start > mid:
        판단.append({"항목": 예정이름, "결론": (f"사업 개시일이 {예정이름}({_span(hs, mid)}) 뒤" if start > ps else f"이 과세기간은 {예정이름}({_span(hs, mid)})이 끝난 뒤에 시작")
                     + f" — 이 과세기간에는 {예정이름}이 없음", "근거": 예정근거})
    elif end <= mid and closing:
        판단.append({"항목": 예정이름, "결론": f"폐업일이 {예정이름}({_span(hs, mid)}) 안 — 과세기간이 폐업일에 끝나므로 그 기간분을 모두 폐업 확정신고에 넣음",
                     "근거": "부가가치세법 제5조제3항·" + ("제49조제1항(폐업하는 경우 폐업일이 속한 달의 다음 달 25일)" if business == "일반" else "제67조제1항")})
    elif end <= mid:                             # 간이→일반 전환(1.1.~6.30.)·상반기 중 간이과세 포기 — 과세기간이 예정부과기간 안에서 끝난다
        판단.append({"항목": 예정이름, "결론": f"과세기간이 {예정이름}({_span(hs, mid)}) 안에서 끝남 — 그 기간분을 모두 확정신고에 넣음"
                     + ("(예정부과로 징수하지 않음)" if change == "간이→일반" else "(이 경우의 예정부과를 따로 정한 규정은 확인하지 못함)"),
                     "근거": "부가가치세법 제66조제1항제2호" if change == "간이→일반" else "부가가치세법 제5조제5항·제67조제1항"})
    else:
        예정 = {"기간": _span(start, mid)} | _due(mid + timedelta(days=25), "예정신고기한" if business == "일반" else "예정부과기한", 판단, 확인)
        예정["납세의무 성립일"] = ACC.accrual("부가가치세 예정신고", mid)["성립일"]
        예정["근거"] = 예정근거 + ", 국세기본법 제21조제3항제3호"
        out[예정이름] = 예정
        if start > ps and business == "일반":
            판단.append({"항목": 예정이름, "결론": f"신규 사업자의 최초 예정신고기간은 사업 개시일부터 — {_span(start, mid)}. 개인사업자는 직전 과세기간이 없어 예정고지가 없음", "근거": "부가가치세법 제48조제1항 단서·제3항"})
        elif seg and business == "일반" and start > hs:
            판단.append({"항목": 예정이름, "결론": f"간이과세 포기 뒤 첫 일반 과세기간 — 과세기간 개시일부터 예정신고기간 끝까지({_span(start, mid)})로 표시. "
                         "이 경우의 예정신고기간·예정고지를 직접 다룬 규정·회신은 확인하지 못함", "근거": "부가가치세법 제5조제5항제2호·제48조제1항"})
        elif start > ps or (business != "일반" and opened_on is not None and opened_on >= ps):      # 1.1. 개업도 직전 과세기간이 없음
            판단.append({"항목": 예정이름, "결론": "신규 사업자는 직전 과세기간이 없어 예정부과 고지가 없음 — 예정부과기간에 세금계산서를 발급했으면 "
                         f"사업 개시일부터 6.30.까지({_span(start, mid)})의 분을 예정부과기한까지 신고", "근거": "부가가치세법 제66조제1항·제3항"})

    확정raw = _next_month_25(end) if closing else pe + timedelta(days=25)
    if 예정 and business == "일반":      # 예정신고를 한 사업자만 이미 신고한 부분을 뺀다(제49조제1항 단서) — 예정고지 대상은 과세기간 전체
        확정 = {"대상 기간(예정신고를 한 경우)": _span(mid + timedelta(days=1), end), "대상 기간(예정고지 대상 — 예정신고를 하지 않은 경우)": _span(start, end)}
    else:
        확정 = {"대상 기간": _span(start, end)}
    확정 |= _due(확정raw, "확정신고기한", 판단, 확인)
    확정["납세의무 성립일"] = ACC.accrual("부가가치세", end)["성립일"]
    확정["근거"] = (("부가가치세법 제49조제1항" + ("(폐업하는 경우 폐업일이 속한 달의 다음 달 25일)" if closing else "(과세기간이 끝난 후 25일)")) if business == "일반"
                  else ("부가가치세법 제67조제1항" + ("(폐업일이 속한 달의 다음 달 25일)" if closing else "(과세기간이 끝난 후 25일)"))) + ", 국세기본법 제21조제2항제4호"
    out["확정신고"] = 확정

    # on이 어느 신고에 들어가는지
    if business == "일반":
        변경 = (change == "간이→일반" and on.month > 6) or (change == "간이포기" and bool(seg))     # 간이과세자에서 이 과세기간 개시일 현재 일반과세자로 변경된 경우
        if 예정 and 변경:
            판단.append({"항목": "예정신고와 예정고지", "결론": "간이과세자에서 해당 과세기간 개시일 현재 일반과세자로 변경된 경우 — 개인사업자에게 예정고지로 징수하지 않음. "
                         "법인사업자는 예정신고를 하고, 개인사업자는 확정신고 때 과세기간 전체를 신고(휴업·사업 부진 등 사유가 있으면 예정신고를 할 수 있음)"
                         + ("" if change == "간이→일반" else ". 간이과세 포기로 일반과세자가 된 경우를 이 호로 다룬 회신은 확인하지 못함 — 조문 MCP에서 확인"),
                         "근거": "부가가치세법 제48조제3항제2호·제4항, 제49조제1항 단서"})
        elif 예정 and opened_on is not None and opened_on >= ps:      # 과세기간 첫날 개업도 직전 과세기간이 없음
            판단.append({"항목": "예정신고와 예정고지", "결론": "신규 사업자 — 법인사업자는 예정신고를 하고, 개인사업자는 직전 과세기간이 없어 예정고지 없이 확정신고 때 과세기간 전체를 신고"
                         "(휴업·사업 부진 등 사유가 있으면 예정신고를 할 수 있음)", "근거": "부가가치세법 제48조제1항·제3항·제4항, 제49조제1항 단서"})
        elif 예정:
            판단.append({"항목": "예정신고와 예정고지", "결론": "법인사업자는 예정신고를 하고 확정신고 때는 예정신고한 부분을 뺀 나머지를 신고. 개인사업자와 대통령령으로 정하는 법인사업자는 "
                         "세무서장이 직전 과세기간 납부세액의 50%를 예정신고기간이 끝난 후 25일까지 징수(예정고지)하고 확정신고 때 과세기간 전체를 신고 — 징수할 금액이 50만원 미만이면 고지하지 않음. "
                         "휴업·사업 부진 등 사유가 있으면 예정신고를 할 수 있음", "근거": "부가가치세법 제48조제1항·제3항·제4항, 제49조제1항 단서"})
        if 예정 and on <= mid:
            out["이 날의 거래"] = f"{DL.fmt(on)} — 예정신고기간분(예정신고 대상이면 {예정['기한']}까지 신고, 예정고지 대상이면 확정신고 때 과세기간 전체를 {확정['기한']}까지 신고)"
        else:
            out["이 날의 거래"] = f"{DL.fmt(on)} — 확정신고 때 신고({확정['기한']}까지)"
    else:
        out["이 날의 거래"] = f"{DL.fmt(on)} — {이름} 과세기간분({확정['기한']}까지 신고)"
        if 예정 and not (opened_on is not None and opened_on >= ps):
            판단.append({"항목": "예정부과", "결론": f"세무서장이 직전 과세기간 납부세액의 50%를 예정부과기간({예정['기간']})분으로 결정해 {예정['기한']}까지 징수 — 징수할 금액이 50만원 미만이면 하지 않음. "
                         "예정부과기간에 세금계산서를 발급한 간이과세자는 그 기한까지 신고해야 함", "근거": "부가가치세법 제66조제1항·제3항"})
    if change:
        주의.append("유형이 바뀌는 시기와 간이과세 적용 여부(부가가치세법 제61조·제62조), 간이과세 포기 신고(제70조)의 요건은 조문 MCP(korean-tax-mcp)에서 확인 — 이 도구는 넣은 대로 과세기간만 나눔")
        if change == "일반→간이" and business == "간이" and not closing:
            주의.append("이 과세기간(7.1.~12.31.) 다음 해의 예정부과는 직전 과세기간 납부세액의 50%가 아니라 전액(부가가치세법 제66조제1항 괄호)")
    else:
        주의.append("일반과세자와 간이과세자 사이의 유형 전환, 간이과세 포기가 있는 해는 과세기간이 달라짐(부가가치세법 제5조제4항·제5항) — change(포기는 waiver_filed_on도)를 넣으면 그 과세기간으로 계산")
    if closing:
        주의.append("폐업일의 기준은 부가가치세법 시행령 제7조(사업장별로 사업을 실질적으로 폐업하는 날 등) — 판정은 조문 MCP(korean-tax-mcp)에서 확인하고 그 날을 closed_on으로 넣음")
    주의.append("조기환급 신고(제59조제2항)와 대리납부·수입재화의 기한은 따로임")
    if on >= YEAR_2027_START:
        주의.append("2027년 날짜 — 신고·납부기한 조문(부가가치세법 제48조·제49조·제66조·제67조)은 2027.1.1. 시행본이 2026 시행본과 같음(법률 제22149호 대조). "
                  "과세기간 조문(제5조)도 2027.1.1.·2027.7.1. 시행예정본에서 바뀌지 않음(2026.12.26. 조문 이력 대조)")
    return {"결과": out, "판단": 판단, "주의": 주의 + 확인,
            "근거": "부가가치세법 제5조·제48조·제49조" + ("" if business == "일반" else "·제66조·제67조") + ", 국세기본법 제5조제1항(기한이 토·일·공휴일·대체공휴일·노동절이면 그 다음 날)·제21조"}
