"""지방세 부과 제척기간(지방세기본법 제38조)과 경정청구 기한(제50조).

대조한 원문: 지방세기본법 제23조·제24조·제38조·제50조, 시행령 제19조(2021-01-01 시행본과 2026-10-02 시행본).
두 시행본 사이에 제38조제1항의 기간(10년·7년·5년), 제50조제1항·제2항의 기간(5년·90일), 시행령 제19조제1항·제2항제1호·제2호는
바뀌지 않았다. 그 전 기간과 대조하지 않은 뒤 시행본은 계산하지 않는다.
"""
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any, cast

from . import errors
from . import calc_deadline as DL
from .calc_deadline import rolled_skip_reasons as _skips
from .inputs import need
from .rate_table import rate_applies, rate_rows, select_rate
from .periods import ONE_DAY as _DAY

FIRST = rate_rows("proc_local.limitation")[0].start          # 이 날 이후 기준일만 계산(그 전 시행본은 대조하지 않음)
VERIFIED_ON = date(2026, 12, 24)  # 원문 대조일

LIMITATION_YEARS = rate_rows("proc_local.limitation")[0].value
START_KINDS = ("신고납부", "납세의무성립일", "특별징수", "추징사유발생일")


def assessment_limitation(base_date: date, start: str = "신고납부", case: str = "일반",
                          inherited_gift_or_nominee: bool = False) -> dict:
    need(start in START_KINDS, f"start는 {', '.join(START_KINDS)} 중 하나여야 합니다.")
    need(case in LIMITATION_YEARS, "case는 일반·무신고·부정행위 중 하나여야 합니다.")
    rule = select_rate("proc_local.limitation", base_date)
    errors.require_range(rule is not None, f"base_date={base_date.isoformat()} — 2021-01-01 이후만 계산합니다(그 전 시행본은 대조하지 않음).")
    need(not (case == "무신고" and start != "신고납부"),
         "무신고는 신고납부하도록 규정된 지방세(start='신고납부')에만 해당합니다. 그 밖에는 case='일반' 또는 '부정행위'로 넣으세요.")
    need(not inherited_gift_or_nominee or case == "무신고",
         "상속·증여·명의신탁·과점주주 간주취득 10년은 무신고(제38조제1항제2호 단서)일 때만 해당합니다.")

    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert rule is not None  # 위 require_range에서 None이면 이미 예외
    years = 10 if inherited_gift_or_nominee else rule.value[case]
    판단: list[dict[str, str]] = []
    근거 = ["지방세기본법 제38조제1항제" + {"일반": "3", "무신고": "2", "부정행위": "1"}[case] + "호"
                    + (" 단서" if inherited_gift_or_nominee else "")]
    outside: list[int] = []
    if start in ("신고납부", "특별징수"):
        due = DL.roll(base_date)                     # 제24조제1항 — 신고·납부 기한의 특례
        applied = due["날짜"]
        outside += due["표_밖_연도"]
        if due["건너뜀"]:
            판단.append({"항목": "기한", "결론": f"{DL.fmt(base_date)}은 {_skips(due)} — 기한은 {DL.fmt(applied)}",
                         "근거": "지방세기본법 제24조제1항"})
            근거.append("제24조제1항")
        first_day = applied + _DAY
        근거.append("시행령 제19조제" + ("1항제1호" if start == "신고납부" else "2항제1호"))
    else:
        first_day = base_date                        # 성립일·추징사유 발생일이 곧 부과할 수 있는 날
        근거.append("시행령 제19조제" + ("1항제2호" if start == "납세의무성립일" else "2항제3호나목"))
    raw_end = DL.period_last_day(first_day, 12 * years)     # 부과할 수 있는 날부터 n년이 끝나는 날(민법 제160조)
    end = DL.roll(raw_end, labor_day=False)                  # 제23조(민법 제161조)
    outside += end["표_밖_연도"]
    if end["건너뜀"]:
        판단.append({"항목": "만료일", "결론": f"역법상 만료일 {DL.fmt(raw_end)}이 {_skips(end)} — {DL.fmt(end['날짜'])} 만료",
                     "근거": "지방세기본법 제23조(민법 제161조)"})
        근거.append("제23조(민법 제161조)")
    주의 = [
        "결정·판결 확정일이나 상호합의 종결일부터 1년, 경정청구일·지방소득세 자료 통보일부터 2개월이 지나기 전까지는 제척기간이 지나도 그 결정·판결, 상호합의, 경정청구, 자료 통보에 따른 처분을 할 수 있음(제38조제2항) — 이 도구는 계산하지 않음",
        "결정·판결로 명의대여나 사실상 취득자가 따로 있음이 확인되면 당초 부과처분을 취소하고 확정일부터 1년 이내에 실제 사업자·사실상 취득자에게 처분할 수 있음(제38조제3항) — 이 도구는 계산하지 않음",
        "조세조약에 따른 상호합의절차가 진행 중이면 국제조세조정에 관한 법률 제51조에서 정하는 바에 따름(제38조제1항 단서) — 이 도구는 그 경우를 계산하지 않음",
        "신고납부기한·납부기한이 연장됐으면 연장된 기한을 base_date로 넣음(시행령 제19조제2항제2호)",
        "부정행위·무신고 해당 여부와 납세의무성립일은 입력한 대로 계산하며 판정하지 않음 — 요건은 조문 원문으로 확인",
    ]
    if start == "신고납부":
        주의.append("예정신고기한·중간예납기한·수정신고기한은 신고기한에 포함되지 않음(시행령 제19조제1항제1호 후단) — base_date에는 그 밖의 신고기한을 넣음")
        주의.append("시행령 제19조제2항제3호의 비과세·감면세액등에 대한 추징사유가 발생해 추징하는 경우로서 그 세액을 신고납부하도록 규정된 경우에도 그 신고기한을 base_date로 넣음(같은 호 가목 — 이때 근거 칸에는 제1항제1호가 찍힘). "
                  "비과세·감면세액등의 범위는 그때 시행되던 시행령으로 확인(중과세 예외를 적용받은 세액은 2026.2.5. 개정 뒤 글자에 있음)")
    if start == "추징사유발생일":
        주의.append("추징사유 발생일부터 세는 것은 추징세액을 신고납부하도록 규정되지 않은 경우(시행령 제19조제2항제3호나목) — 신고납부하도록 규정된 경우는 그 신고기한의 다음 날부터라(가목) "
                  "start='신고납부'에 그 신고기한을 넣어 계산")
    if inherited_gift_or_nominee and not rate_applies("proc_local.gift_debt", base_date):
        주의.append("부담부 증여를 포함한다는 문구는 2023.3.14. 개정으로 들어감 — 그 전 부담부 증여 취득분은 부칙을 확인")
    if start == "추징사유발생일" and not rate_applies("proc_local.recapture", base_date):
        주의.append("중과세 예외 적용분 추징은 2026.2.5. 개정으로 명시됨 — 그 전 사유 발생분은 비과세·감면 추징만 이 기산일에 해당")
    if outside:
        주의.append(DL.outside_note(sorted(set(outside))))
    out: dict[str, Any] = {"결과": {"제척기간(년)": years, "부과할 수 있는 날": DL.fmt(first_day), "만료일": end["날짜"].isoformat(),
                    "만료일(역법)": DL.fmt(raw_end)},
           "근거": ", ".join(근거), "주의": 주의, "원문 대조일": VERIFIED_ON.isoformat()}
    if 판단:
        out["판단"] = 판단
    return out


def refund_claim_deadline(kind: str = "통상", due_date: date | None = None, known_on: date | None = None,
                          special_collection: bool = False) -> dict:
    need(kind in ("통상", "결정경정", "후발적"), "kind는 통상·결정경정·후발적 중 하나여야 합니다.")
    need(kind == "후발적" or due_date is not None, "due_date(법정신고기한, 특별징수분은 납부기한)가 필요합니다.")
    need(kind == "통상" or known_on is not None, "known_on(결정·경정을 안 날 또는 사유 발생을 안 날)이 필요합니다.")
    due_rule = select_rate("proc_local.claim_due", due_date) if due_date is not None else None
    known_rule = select_rate("proc_local.claim_known", known_on) if known_on is not None else None
    for name, value, rule in (("due_date", due_date, due_rule), ("known_on", known_on, known_rule)):
        errors.require_range(value is None or rule is not None, f"{name}={value} — 2021-01-01 이후만 계산합니다(그 전 시행본은 대조하지 않음).")

    기한명 = "특별징수세액 납부기한" if special_collection else "법정신고기한"
    판단: list[dict[str, str]] = []
    결과: dict[str, Any] = {}
    outside: list[Any] = []
    근거 = ["지방세기본법 제50조제" + ("2항" if kind == "후발적" else "1항") + ("·제6항" if special_collection else "")]

    def limit(start: date, label: str, months: int = 0, days: int = 0) -> date:
        # 5년: 기한 다음 날 0시부터 기산(민법 제160조) / 90일: 안 날의 다음 날부터 90일째(제157조)
        raw = DL.period_last_day(start + _DAY, months) if months else start + timedelta(days=days)
        rolled = DL.roll(raw)
        outside.extend(rolled["표_밖_연도"])
        if rolled["건너뜀"]:
            판단.append({"항목": label, "결론": f"{DL.fmt(raw)}은 {_skips(rolled)} — {DL.fmt(rolled['날짜'])}까지",
                         "근거": "지방세기본법 제24조제1항"})
            if "제24조제1항" not in 근거:
                근거.append("제24조제1항")
        return rolled["날짜"]

    five_year = None
    if due_date is not None:
        due = DL.roll(due_date)
        outside.extend(due["표_밖_연도"])
        if due["건너뜀"]:
            판단.append({"항목": 기한명, "결론": f"{DL.fmt(due_date)}은 {_skips(due)} — 기한은 {DL.fmt(due['날짜'])}",
                         "근거": "지방세기본법 제24조제1항"})
            if "제24조제1항" not in 근거:
                근거.append("제24조제1항")
        결과[f"{기한명}(적용)"] = DL.fmt(due["날짜"])
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert due_rule is not None  # due_date가 있으면 위 require_range로 due_rule 보장
        five_year = limit(due["날짜"], "5년 기한", months=due_rule.value)
        결과["5년 기한"] = five_year.isoformat()

    if kind == "통상":
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert five_year is not None  # 통상은 due_date 필수(위 need)
        결과["경정청구_기한"] = five_year.isoformat()
    else:
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert known_on is not None and known_rule is not None  # 통상이 아니면 known_on 필수(위 need), known_rule은 require_range로 보장
        five_nn = cast(date, five_year)  # 결정경정은 due_date 필수(위 need) — 후발적은 five_year를 아래에서 쓰지 않음
        ninety = limit(known_on, "90일 기한", days=known_rule.value)       # 안 날의 다음 날부터 90일(제23조, 민법 제157조)
        결과["안 날"] = DL.fmt(known_on)
        결과["90일 기한"] = ninety.isoformat()
        if kind == "후발적":
            결과["경정청구_기한"] = ninety.isoformat()
        elif known_on > five_nn:
            결과["경정청구_기한"] = None
            판단.append({"항목": "결정·경정분", "결론": f"안 날이 5년 기한({DL.fmt(five_nn)}) 뒤 — 제1항의 90일 청구는 5년 이내로 한정되어 청구할 수 없음",
                         "근거": "지방세기본법 제50조제1항 괄호"})
        else:
            end = min(ninety, five_nn)
            결과["경정청구_기한"] = end.isoformat()
            if end == five_nn and ninety > five_nn:
                판단.append({"항목": "결정·경정분", "결론": f"90일 기한 {DL.fmt(ninety)}이 5년 기한을 넘어 {DL.fmt(five_nn)}까지",
                             "근거": "지방세기본법 제50조제1항 괄호"})
    if 결과.get("경정청구_기한"):
        결과["요일"] = "월화수목금토일"[date.fromisoformat(결과["경정청구_기한"]).weekday()]
    주의 = [
        ("특별징수분은 특별징수를 통해 지방소득세를 납부한 특별징수의무자나 그 특별징수 대상 소득이 있는 자가 청구(제50조제6항) — 요건은 판정하지 않음" if special_collection else
         "제1항의 청구(통상·결정경정)는 법정신고기한까지 신고서를 낸 자와 납기 후 신고서를 낸 자, 제2항의 후발적 청구는 법정신고기한까지 신고서를 낸 자 또는 결정을 받은 자가 할 수 있음(제50조제1항·제2항) — 요건은 판정하지 않음"),
        "후발적 사유(판결·결정으로 거래가 달리 확정, 상호합의, 시행령으로 정한 사유) 해당 여부는 판정하지 않음",
        "청구를 받은 지방자치단체의 장은 청구받은 날부터 2개월 이내에 결정·경정하거나 이유 없음을 통지함(제50조제3항) — 그 기간 내에 통지를 받지 못하면 2개월이 되는 날의 다음 날부터 이의신청, 심판청구나 감사원법에 따른 심사청구를 할 수 있음(제4항)",
    ]
    if kind == "통상":
        주의.append("지방세법에 따른 결정 또는 경정이 있었으면 기한은 그 결정·경정이 있음을 안 날(통지를 받았으면 통지받은 날)부터 90일(5년 이내로 한정) — kind='결정경정'으로 계산(제50조제1항 괄호)")
    if kind == "결정경정":
        주의.append("known_on은 결정·경정이 있음을 안 날 — 결정·경정의 통지를 받았으면 통지받은 날(제50조제1항 괄호)")
    if kind == "후발적" and five_year is not None and five_year > ninety:
        주의.append(f"후발적 청구의 90일은 '제1항에서 규정하는 기간에도 불구하고' 두는 기간(제50조제2항) — 제1항의 청구에 해당하면 그 기한({DL.fmt(five_year)}, 결정·경정이 있었으면 kind='결정경정'의 기한)까지 제1항에 따라 청구할 수 있음. 해당 여부는 판정하지 않음")
    if outside:
        주의.append(DL.outside_note(sorted(set(outside))))
    out: dict[str, Any] = {"결과": 결과, "근거": ", ".join(근거), "주의": 주의, "원문 대조일": VERIFIED_ON.isoformat()}
    if 판단:
        out["판단"] = 판단
    return out
