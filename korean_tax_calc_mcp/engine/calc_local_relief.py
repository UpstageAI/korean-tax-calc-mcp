"""취득세 감면 세액 — 감면 전 → 감면 → 최소납부세제(지방세특례제한법 제177조의2) → 지방교육세·농어촌특별세 → 추징 이자상당액(제178조제2항).

감면 해당 여부는 판정하지 않는다(입력). 판(제외 목록·조문별 적용 시작일·이자율)은 data/rates/local_relief.json에서 취득일·기간의 날로 고른다.
원문: 지방세특례제한법 제177조의2(2018.1.1.~현행 7개 판), 법률 제15295호 부칙 제7조(5개 판), 제178조, 시행령 제123조의2,
지방세법 제151조제1항제1호, 농어촌특별세법 제5조제1항제1호·제6호, 지방세기본법 시행령 제34조제1항.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from functools import lru_cache
from typing import Any

from .exact import trunc_won
from .rate_table import known_rate, rate_bounds, rate_rows, select_rate
from .rounding import LOCAL_ROUNDING_BASIS, ROUNDING_BASIS, pay_amount

G = "local_relief"
SUPPORT_FROM, SUPPORT_TO = rate_bounds(f"{G}.support")

# (조, 조의, 항, 호, 호의) — 없는 단계는 None(조의·호의는 0)
Ref = tuple[int, int, int | None, int | None, int]
_REF = re.compile(r"제?(\d+)조(?:의(\d+))?(?:제?(\d+)항)?(?:제?(\d+)호(?:의(\d+))?)?")
_CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
_UNTIL = re.compile(r"\((\d{4})년 (\d{1,2})월 (\d{1,2})일까지로 한정한다\)$")

CLASSES = {
    "부동산": ("general", True),
    "주택 유상거래": ("house", True),
    "부동산 외": ("general", False),
    "자동차": ("vehicle", False),
}


def parse_ref(text: str) -> Ref | None:
    """'제22조의2제1항', '22조의2①', '지방세특례제한법 제36조의3제1항제1호' → (22, 2, 1, None, 0) 꼴."""
    s = re.sub(r"\s+", "", text).replace("「", "").replace("」", "")
    s = s.removeprefix("지방세특례제한법")
    for i, c in enumerate(_CIRCLED):
        s = s.replace(c, f"제{i + 1}항")
    m = _REF.fullmatch(s)
    if not m:
        return None
    a, asub, p, it, itsub = m.groups()
    return (int(a), int(asub or 0), int(p) if p else None, int(it) if it else None, int(itsub or 0) if it else 0)


def ref_text(ref: Ref) -> str:
    a, asub, p, it, itsub = ref
    out = f"제{a}조" + (f"의{asub}" if asub else "")
    if p is not None:
        out += f"제{p}항"
    if it is not None:
        out += f"제{it}호" + (f"의{itsub}" if itsub else "")
    return out


@dataclass(frozen=True)
class Entry:
    first: Ref
    last: Ref | None   # 'A부터 B까지'의 B
    until: date | None  # '(○년 ○월 ○일까지로 한정한다)'
    text: str


def _resolve(part: str, prev: Ref | None) -> Ref:
    """'ㆍ'·'부터 … 까지' 뒤의 '제4항'·'제5호'는 앞 조문의 조(·항)를 이어받는다."""
    part = part.strip()
    if not re.match(r"제\d+조", part):
        if prev is None:
            raise ValueError(part)
        head = f"제{prev[0]}조" + (f"의{prev[1]}" if prev[1] else "")
        if re.match(r"제\d+호", part) and prev[2] is not None:
            head += f"제{prev[2]}항"
        part = head + part
    ref = parse_ref(part)
    if ref is None:
        raise ValueError(part)
    return ref


@lru_cache(maxsize=None)
def parse_list(text: str) -> tuple[Entry, ...]:
    """제177조의2제1항제2호·부칙 제7조 각 호의 조문 목록 원문 → 항목."""
    out: list[Entry] = []
    for chunk in re.split(r", | 및 ", text):
        until = None
        m = _UNTIL.search(chunk)
        if m:
            until = date(int(m[1]), int(m[2]), int(m[3]))
            chunk = chunk[:m.start()]
        span = re.fullmatch(r"(.+)부터 (.+)까지", chunk)
        if span:
            first = _resolve(span[1], None)
            out.append(Entry(first, _resolve(span[2], first), until, chunk))
            continue
        prev: Ref | None = None
        for part in chunk.split("ㆍ"):
            prev = _resolve(part, prev)
            out.append(Entry(prev, None, until, ref_text(prev)))
    return tuple(out)


def _levels(ref: Ref) -> tuple[Any, ...]:
    a, asub, p, it, itsub = ref
    return ((a, asub), p, None if it is None else (it, itsub))


def covers(entry: Entry, ref: Ref) -> str:
    """'yes'(이 항목이 입력 조문을 덮음) / 'partial'(입력이 덜 자세해 일부만 겹침) / 'no'."""
    x = _levels(ref)
    if entry.last is not None:
        lo, hi = _levels(entry.first), _levels(entry.last)
        if lo[1] is None and lo[2] is not None:   # 항이 없는 조의 호 범위
            if x[0] != lo[0]:
                return "no"
            if x[2] is None:
                return "partial"
            return "yes" if lo[2] <= x[2] <= hi[2] else "no"
        if lo[1] is None:   # 조 범위 — 사이의 가지조문(제8조의2 등)도 포함
            return "yes" if lo[0] <= x[0] <= hi[0] else "no"
        if x[0] != lo[0]:
            return "no"
        if x[1] is None:
            return "partial"
        return "yes" if lo[1] <= x[1] <= hi[1] else "no"
    e = _levels(entry.first)
    if e[1] is None and e[2] is not None:
        # 항이 없는 조의 호(예: 2018~2024년 판 '제20조제1호') — 조가 같으면 호로만 견줌
        if x[0] != e[0]:
            return "no"
        if x[2] is None:
            return "partial"
        return "yes" if x[2] == e[2] else "no"
    for i in range(3):
        if e[i] is None:
            return "yes"
        if x[i] is None:
            return "partial"
        if x[i] != e[i]:
            return "no"
    return "yes"


def lookup(text: str, ref: Ref, day: date) -> tuple[str, list[str], list[str]]:
    """목록 원문에서 입력 조문 — (결과, 덮은 항목, 기한이 지나 뺀 항목)."""
    hits: list[str] = []
    partial: list[str] = []
    expired: list[str] = []
    for e in parse_list(text):
        got = covers(e, ref)
        if got == "no":
            continue
        if e.until is not None and day > e.until:
            if got == "yes":
                expired.append(f"{e.text}({e.until.year}.{e.until.month}.{e.until.day}.까지로 한정)")
            continue
        (hits if got == "yes" else partial).append(e.text)
    if hits:
        return "yes", hits, expired
    return ("partial" if partial else "no"), partial, expired


def start_date(row_value: dict, ref: Ref) -> tuple[str, list[tuple[date, str]]]:
    """부칙 제7조 한 판에서 입력 조문의 제177조의2 적용 시작일 — ('yes', [(날, 호 원문)]) 또는 ('partial', 후보)."""
    partial: list[tuple[date, str]] = []
    for g in row_value["groups"]:
        got, items, _ = lookup(g["text"], ref, date.min)
        if got == "yes":
            return "yes", [(date.fromisoformat(g["from"]), ", ".join(items))]
        if got == "partial":
            partial.append((date.fromisoformat(g["from"]), ", ".join(items)))
    other = date.fromisoformat(row_value["other_from"])
    if partial:
        return "partial", partial + [(other, "그 밖의 면제")]
    return "yes", [(other, "그 밖의 면제")]


def _won(x: Fraction) -> int:
    return int(x)  # 0 이상만 들어옴 — 원 미만 버림


def _floor10(x: Fraction) -> int:
    return pay_amount(int(x))


def _pct(x: Fraction) -> str:
    v = x * 100
    return (f"{int(v)}%" if v.denominator == 1 else f"{float(v):.4f}".rstrip("0").rstrip(".") + "%")


@dataclass(frozen=True)
class Inputs:
    acquired_on: date
    tax_base: int
    rate: Fraction            # 표준세율(소수, 4% → 1/25)
    object_class: str
    relief_type: str
    relief_article: str
    relief_percent: Fraction | None
    relief_amount: int | None
    relief_cap: int | None
    relief_basis: str
    ordinance_minimum_tax: bool | None
    minimum_tax_applies: bool | None
    aggregated_tax: int | None
    surcharge_rate: Fraction | None
    rural_exempt_relief: bool | None
    rural_exempt_base: bool | None
    clawback_on: date | None
    payment_due: date | None
    clawback_ratio: Fraction
    relief_granted_on: date | None
    unavoidable: bool


class Report:
    def __init__(self) -> None:
        self.judgements: list[dict] = []
        self.checks: list[str] = []
        self.assumptions: list[str] = []
        self.needed: list[str] = []
        self.pending: list[str] = []


# ---- 감면 규정 한 번 적용 -------------------------------------------------------------------------------------

def _raw_relief(inp: Inputs, tax: int) -> int:
    if inp.relief_type == "면제":
        return tax
    p = inp.relief_percent or Fraction(0)
    if inp.relief_type == "감면율":
        return trunc_won(tax, p)
    if inp.relief_type == "공제":
        return min(tax, inp.relief_amount or 0)
    return min(trunc_won(tax, p), inp.relief_cap or 0)  # 한도


def _is_exempt(inp: Inputs, tax: int, relief: int) -> bool:
    """제177조의2제1항 괄호의 '면제'(세액감면율 100분의 100, 세율 전부 경감) — 공제·한도형은 결과가 전액 감면일 때."""
    if inp.relief_type == "면제" or (inp.relief_type == "감면율" and inp.relief_percent == 1):
        return True
    return inp.relief_type in ("공제", "한도") and tax > 0 and relief == tax


@dataclass(frozen=True)
class Applied:
    tax: int
    relief: int
    minimum: bool        # 제177조의2로 85%가 됨
    reason: str


def apply_relief(inp: Inputs, tax: int, covered: bool, cover_reason: str, test_tax: int) -> Applied:
    rule = known_rate(f"{G}.minimum_tax", inp.acquired_on).value
    relief = _raw_relief(inp, tax)
    if not _is_exempt(inp, tax, relief):
        return Applied(tax, relief, False, "면제 아님(감면율·공제·한도 감면은 제177조의2 대상이 아님)")
    if not covered:
        return Applied(tax, relief, False, cover_reason)
    if test_tax <= rule["threshold"]:
        return Applied(tax, relief, False, f"산출세액 {test_tax:,}원이 {rule['threshold']:,}원 이하(제177조의2제1항제1호가목) — 그대로 면제")
    return Applied(tax, trunc_won(tax, rule["percent"], div=100), True,
                   f"면제 대상이고 산출세액 {test_tax:,}원이 {rule['threshold']:,}원 초과 — 100분의 {rule['percent']} 감면율 적용")


# ---- 제177조의2 대상 여부(조문·근거 단위) ----------------------------------------------------------------------

@dataclass(frozen=True)
class Cover:
    status: str          # '대상' / '대상 아님' / '판정 필요'
    reason: str


def _row(name: str, day: date):
    return known_rate(f"{G}.{name}", day)


def _previous(name: str, day: date):
    """취득일 판의 바로 앞 판."""
    upto = [r for r in rate_rows(f"{G}.{name}") if r.start <= day]
    return upto[-2] if len(upto) >= 2 else None


def article_cover(inp: Inputs, ref: Ref | None, rep: Report) -> Cover:
    day = inp.acquired_on
    basis = inp.relief_basis
    if basis == "조세특례제한법":
        rep.judgements.append({"항목": "제177조의2 대상", "결론": "대상 아님 — 이 법(지방세특례제한법)에 따른 면제가 아님",
                               "근거": "지방세특례제한법 제177조의2제1항 본문('이 법에 따라 … 면제되는 경우')"})
        return Cover("대상 아님", "조세특례제한법에 따른 감면 — 제177조의2제1항은 지방세특례제한법에 따른 면제만")
    if basis == "감면조례(조세특례제한법 위임)":
        rep.judgements.append({"항목": "제177조의2 대상", "결론": "대상 아님 — 조세특례제한법의 위임에 따른 조례 감면",
                               "근거": "지방세특례제한법 제177조의2제2항 단서(2018.1.1. 이후 문언)"})
        return Cover("대상 아님", "조세특례제한법 위임 감면조례 — 제177조의2제2항 단서")
    if basis == "감면조례":
        if inp.ordinance_minimum_tax is False:
            rep.judgements.append({"항목": "제177조의2 대상", "결론": "대상 아님 — 감면조례가 제1항을 적용하지 않기로 정함(입력)",
                                   "근거": "지방세특례제한법 제177조의2제3항"})
            return Cover("대상 아님", "감면조례가 제177조의2제1항을 적용하지 않기로 정함(제3항)")
        if inp.ordinance_minimum_tax is None:
            rep.checks.append("감면조례가 제177조의2제1항의 적용 여부와 그 적용 시기를 따로 정했는지 확인하세요(제3항). 정하지 않았다고 보고 제2항대로 제1항을 적용했습니다 — 적용하지 않기로 정했으면 ordinance_minimum_tax=false.")
        rep.judgements.append({"항목": "제177조의2 대상", "결론": "대상 — 지방자치단체 감면조례로 면제하는 경우에도 제1항을 따름",
                               "근거": "지방세특례제한법 제177조의2제2항 본문·제3항"})
        rep.assumptions.append("감면조례 감면에는 제177조의2제1항제2호(제외 목록)와 법률 제15295호 부칙 제7조(조문별 적용 시작일)를 대조하지 않았습니다 — 두 곳 모두 이 법의 조문을 적은 목록입니다.")
        return Cover("대상", "")
    # 지방세특례제한법
    if inp.minimum_tax_applies is not None:
        rep.judgements.append({"항목": "제177조의2 대상", "결론": ("대상" if inp.minimum_tax_applies else "대상 아님") + " — 입력(minimum_tax_applies)을 따름. 제외 목록·적용 시작일 표는 쓰지 않음",
                               "근거": "지방세특례제한법 제177조의2제1항제2호, 법률 제15295호 부칙 제7조(호출자 확인)"})
        return Cover("대상" if inp.minimum_tax_applies else "대상 아님", "호출자가 확인한 제177조의2 비대상(minimum_tax_applies=false)")
    assert ref is not None
    name = ref_text(ref)
    pending: list[str] = []

    srow = _row("start_dates", day)
    got, cands = start_date(srow.value, ref)
    started: bool | None = None
    listed = "; ".join(f"{d.year}.{d.month}.{d.day}.({t})" for d, t in cands)
    if got == "yes":
        start, which = cands[0]
        started = day >= start
        rep.judgements.append({"항목": "제177조의2 적용 시작일", "결론": f"{name}: {start.year}.{start.month}.{start.day}.부터({which}) — 취득일 {day.isoformat()}"
                               + (" 적용" if started else " 적용 전"), "근거": srow.source})
    elif len({day >= d for d, _ in cands}) == 1:
        # 항·호마다 시작일이 달라도 취득일이 모두 지났거나 모두 전이면 결론이 같음
        started = day >= cands[0][0]
        rep.judgements.append({"항목": "제177조의2 적용 시작일", "결론": f"{name}: 항·호마다 다름 — {listed}. 취득일 {day.isoformat()}에는 어느 쪽이든 "
                               + ("적용" if started else "적용 전"), "근거": srow.source})
    else:
        pending.append(f"{name}의 제177조의2 적용 시작일 — 법률 제15295호 부칙 제7조가 항·호 단위로 나뉨: {listed}. "
                       "relief_article에 항·호까지 넣거나 minimum_tax_applies로 넣으세요")
    _retro_note(rep, "start_dates", day, srow)

    erow = _row("exclusions", day)
    ex, items, expired = lookup(erow.value["text"], ref, day)
    if ex == "partial":
        pending.append(f"{name}이 제177조의2제1항제2호(적용하지 않는 감면)에 드는지 — 그 목록은 항·호 단위로 적혀 있음: {', '.join(items)}. relief_article에 항·호까지 넣거나 minimum_tax_applies로 넣으세요")
    else:
        rep.judgements.append({"항목": "제177조의2제1항제2호 목록", "결론": (f"{name}: 목록에 있음({', '.join(items)}) — 85% 제한 없이 면제" if ex == "yes"
                                                                    else f"{name}: 목록에 없음")
                               + (f". 목록의 {', '.join(expired)}는 취득일이 그 뒤라 빼고 봄" if expired else ""), "근거": erow.source})
        _retro_list_note(rep, day, erow, ref, ex)
    if ex == "yes":
        return Cover("대상 아님", f"제177조의2제1항제2호 목록({', '.join(items)})")
    if started is False:
        return Cover("대상 아님", "법률 제15295호 부칙 제7조의 적용 시작일 전")
    if pending:
        rep.pending.extend(pending)
        return Cover("판정 필요", "")
    return Cover("대상", "")


_RETRO_LABEL = {"start_dates": "조문별 적용 시작일", "exclusions": "제외 목록"}


def _retro_note(rep: Report, name: str, day: date, row) -> None:
    enforced = row.value.get("enforced_on")
    if enforced and day < date.fromisoformat(enforced):
        rep.judgements.append({"항목": f"시행일 전 적용({_RETRO_LABEL[name]})",
                               "결론": f"취득일이 {enforced} 시행 법률의 시행일 전이지만 그 법률 부칙이 {row.start.isoformat()} 이후 납세의무 성립분부터 적용하도록 해 그 판을 씀",
                               "근거": row.source})


def _retro_list_note(rep: Report, day: date, row, ref: Ref, now: str) -> None:
    enforced = row.value.get("enforced_on")
    if not enforced or day >= date.fromisoformat(enforced):
        return
    _retro_note(rep, "exclusions", day, row)
    prev = _previous("exclusions", day)
    if prev is None:
        return
    before, _, _ = lookup(prev.value["text"], ref, day)
    if before != now:
        rep.checks.append(f"취득일({day.isoformat()})에 시행 중이던 판({prev.start.isoformat()} 판)의 목록으로는 결과가 다릅니다"
                          f"({'목록에 있음' if before == 'yes' else '목록에 없음' if before == 'no' else '항·호 단위'}). 부칙대로 {row.start.isoformat()} 판을 썼습니다 — 납세자에게 불리하게 소급되는지는 확인하세요.")


# ---- 한 경우의 계산 ------------------------------------------------------------------------------------------

def _education_base(inp: Inputs) -> Fraction:
    kind, _ = CLASSES[inp.object_class]
    b = Fraction(inp.tax_base)
    if kind == "vehicle":
        return Fraction(0)
    if kind == "house":
        return b * inp.rate / 2 / 5            # 제11조제1항제8호: 해당 세율 × 100분의 50, 그 100분의 20
    return b * max(inp.rate - Fraction(2, 100), Fraction(0)) / 5


def compute_case(inp: Inputs, cover: bool, cover_reason: str, rep: Report, *, notes: bool) -> dict:
    b = inp.tax_base
    tax = trunc_won(b, inp.rate)
    agg_rule = known_rate(f"{G}.aggregation", inp.acquired_on).value
    test = inp.aggregated_tax if (inp.aggregated_tax is not None and agg_rule) else tax
    main = apply_relief(inp, tax, cover, cover_reason, test)
    after = tax - main.relief
    steps = [{"이름": "감면 전 취득세(산출세액)", "식": f"{b:,} × {_pct(inp.rate)}", "값": tax}]
    steps.append({"이름": "감면액", "식": _relief_formula(inp, main, tax), "값": main.relief})
    steps.append({"이름": "감면 후 취득세", "식": f"{tax:,} − {main.relief:,}", "값": after})

    # 지방교육세(지방세법 제151조제1항제1호 본문·감면 목)
    edu_row = known_rate(f"{G}.education", inp.acquired_on)
    e0 = _education_base(inp)
    if main.minimum:
        rate = Fraction(known_rate(f"{G}.minimum_tax", inp.acquired_on).value["percent"], 100)
        rate_note = "제177조의2의 100분의 85 감면율"
    elif inp.relief_type == "감면율" or inp.relief_type == "면제":
        rate = Fraction(1) if inp.relief_type == "면제" else (inp.relief_percent or Fraction(0))
        rate_note = "정한 감면율" if inp.relief_type == "감면율" else "면제(감면율 100%)"
    else:
        rate = Fraction(main.relief, tax) if tax else Fraction(0)
        rate_note = "감면액 ÷ 산출세액(감면율을 정하지 않은 감면)"
    edu = e0 * (1 - rate)
    kind, real_estate = CLASSES[inp.object_class]
    edu_block: dict[str, Any] = {"본문_금액": _won(e0), "감면율": _pct(rate), "감면율_근거": rate_note, "금액": _floor10(edu),
                                 "근거": f"지방세법 제151조제1항제1호 본문·{edu_row.value['relief_rate']} — {edu_row.source}"}
    if kind == "vehicle":
        edu_block.update({"금액": 0, "근거": "지방세법 제150조제1호(제124조의 자동차 취득은 지방교육세 납세의무 없음)"})
    steps.append({"이름": "지방교육세", "식": _edu_formula(inp, e0, rate), "값": edu_block["금액"]})
    alt_edu: dict[str, int] = {}
    if kind != "vehicle" and not main.minimum and inp.relief_type in ("공제", "한도") and e0 and main.relief:
        if inp.relief_type == "공제":
            alt_edu["교육세를 줄이지 않는 경우"] = _floor10(e0)
        elif inp.relief_percent is not None and rate != inp.relief_percent:
            alt_edu["정한 감면율을 그대로 쓰는 경우"] = _floor10(e0 * (1 - inp.relief_percent))
        if alt_edu and notes:
            rep.checks.append("지방교육세: 감면율을 정하지 않은 감면(공제·한도형)의 '해당 취득세 감면율'(지방세법 제151조제1항제1호 "
                              f"{edu_row.value['relief_rate']})을 감면액 ÷ 산출세액으로 보아 계산했습니다(기존 주택 취득세 도구와 같은 값). "
                              + ("감면율을 정한 경우가 아니라고 보아 교육세를 줄이지 않으면" if inp.relief_type == "공제" else "한도에 걸려도 정한 감면율로 줄이면")
                              + " '다른_읽기' 금액입니다. 감면율을 정하지 않은 감면의 실무 해석은 원문으로 확인하지 못했습니다.")

    # 농어촌특별세(제5조제1항제1호·제6호)
    rr = known_rate(f"{G}.rural", inp.acquired_on)
    base_exempt = inp.rural_exempt_base if inp.rural_exempt_base is not None else (kind == "vehicle")
    relief_exempt = bool(inp.rural_exempt_relief)
    v = trunc_won(b, rr.value["base_percent"], div=100)
    v_case = apply_relief(inp, v, cover, cover_reason, v)
    r1 = Fraction(0) if relief_exempt else Fraction(main.relief * rr.value["relief_percent"], 100)
    r6 = Fraction(0) if base_exempt else Fraction((v - v_case.relief) * rr.value["base_rate_percent"], 100)
    rural_block: dict[str, Any] = {"감면분(제1호)": _won(r1), "본세분(제6호)": _won(r6), "금액": _floor10(r1 + r6),
                                   "2%_세액": v, "2%_세액의_감면액": v_case.relief,
                                   "근거": rr.source + (" · 제4조 비과세(입력)" if (inp.rural_exempt_base or relief_exempt) else "")}
    if base_exempt and inp.rural_exempt_base is None:
        rural_block["근거"] += " · 본세분은 제4조제10호의2(지방세법 제124조 자동차 취득세) 비과세"
    alts6: dict[str, Fraction] = {}
    if not base_exempt and main.relief:
        sub = Fraction(max(v - main.relief, 0) * rr.value["base_rate_percent"], 100)
        if sub != r6:
            alts6["2% 세액에서 실제 감면액을 빼는 경우"] = sub
            if notes:
                rep.checks.append("농어촌특별세 제6호: '표준세율을 100분의 2로 적용하여 지방세법·지방세특례제한법에 따라 산출한 취득세액'을 2% 세액에 감면 규정(제177조의2 포함)을 다시 적용한 금액으로 계산했습니다. "
                                  "2% 세액에서 실제 감면액을 빼는 방식(기존 주택 취득세 도구)이면 '다른_읽기' 금액입니다 — 행정해석·신고서 계산 방식은 원문으로 확인하지 못했습니다.")
        t_case = apply_relief(inp, v, cover, cover_reason, test)
        by_tax = Fraction((v - t_case.relief) * rr.value["base_rate_percent"], 100)
        if by_tax != r6:
            alts6["2% 세액에 다시 적용하되 200만원은 산출세액으로 판단하는 경우"] = by_tax
            if notes:
                rep.checks.append(f"농어촌특별세 제6호: 2% 세액에 제177조의2를 다시 적용할 때 200만원 이하 여부(제1항제1호가목)를 2% 세액 {v:,}원으로 판단했습니다. "
                                  f"실제 산출세액{'(합산 포함)' if test != tax else ''} {test:,}원으로 판단하면 '다른_읽기' 금액입니다 — 어느 세액으로 판단하는지는 원문으로 확인하지 못했습니다.")
    steps.append({"이름": "농어촌특별세", "식": ("감면분 비과세(입력) 0" if relief_exempt else f"감면액 {main.relief:,} × 20%") + " + "
                  + ("본세분 비과세 0" if base_exempt else f"(2% 세액 {v:,} − 그 감면액 {v_case.relief:,}) × 10%"), "값": rural_block["금액"]})

    pay = {"취득세": pay_amount(after), "지방교육세": edu_block["금액"], "농어촌특별세": rural_block["금액"]}
    pay["합계"] = sum(pay.values())
    if alt_edu:
        edu_block["다른_읽기"] = {k: {"금액": x, "납부_합계": pay["합계"] - pay["지방교육세"] + x} for k, x in alt_edu.items()}
    if alts6:
        rural_block["다른_읽기"] = {}
        for k, x in alts6.items():
            total6 = _floor10(r1 + x)
            rural_block["다른_읽기"][k] = {"본세분(제6호)": _won(x), "금액": total6, "납부_합계": pay["합계"] - pay["농어촌특별세"] + total6}

    out: dict[str, Any] = {
        "감면_전_취득세": tax, "감면액": main.relief, "감면_후_취득세": after,
        "감면_계산": _relief_formula(inp, main, tax),
        "최소납부세제": {"적용": main.minimum, "이유": main.reason, "판정_세액": test},
        "지방교육세": edu_block, "농어촌특별세": rural_block, "납부": pay, "단계": steps,
    }
    if inp.clawback_on is not None:
        out["추징"] = clawback(inp, main.relief, e0, edu, r1, r6, v, base_exempt, real_estate, rep, notes=notes)
    return out


def _relief_formula(inp: Inputs, a: Applied, tax: int) -> str:
    if a.minimum:
        return f"면제 → 제177조의2: {tax:,} × 85% = {a.relief:,}"
    t = inp.relief_type
    if t == "면제":
        return f"면제: {tax:,}"
    if t == "감면율":
        return f"{tax:,} × {_pct(inp.relief_percent or Fraction(0))} = {a.relief:,}"
    if t == "공제":
        return f"min(산출세액 {tax:,}, 공제액 {inp.relief_amount or 0:,}) = {a.relief:,}"
    return f"min({tax:,} × {_pct(inp.relief_percent or Fraction(0))}, 한도 {inp.relief_cap or 0:,}) = {a.relief:,}"


def _edu_formula(inp: Inputs, e0: Fraction, rate: Fraction) -> str:
    kind, _ = CLASSES[inp.object_class]
    if kind == "vehicle":
        return "자동차 — 0"
    base = (f"{inp.tax_base:,} × {_pct(inp.rate)} × 50% × 20%" if kind == "house"
            else f"{inp.tax_base:,} × ({_pct(inp.rate)} − 2%) × 20%")
    return f"본문 {base} = {_won(e0):,} → × (1 − {_pct(rate)})"


# ---- 추징 ----------------------------------------------------------------------------------------------------

def interest_periods(start: date, end: date) -> list[dict]:
    """[start, end] 날을 이자율 판으로 나눈 기간 — 각 {시작, 끝, 일수, 이율(10만분의)}."""
    if end < start:
        return []
    rows = rate_rows(f"{G}.interest_rate")
    out = []
    for i, row in enumerate(rows):
        lo = start if i == 0 else max(start, row.start)
        hi = end if i == len(rows) - 1 else min(end, rows[i + 1].start - timedelta(days=1))
        if lo <= hi:
            out.append({"시작": lo.isoformat(), "끝": hi.isoformat(), "일수": (hi - lo).days + 1,
                        "이율": f"1일 10만분의 {row.value['per_100000']}", "_rate": Fraction(row.value["per_100000"], 100_000), "_source": row.source})
    return out


def clawback(inp: Inputs, relief: int, e0: Fraction, edu: Fraction, r1: Fraction, r6: Fraction, v: int,
             base_exempt: bool, real_estate: bool, rep: Report, *, notes: bool) -> dict:
    assert inp.clawback_on is not None and inp.payment_due is not None
    amount = trunc_won(relief, inp.clawback_ratio)
    out: dict[str, Any] = {"추징세액": amount, "추징_비율": _pct(inp.clawback_ratio),
                           "추징세액_식": f"감면액 {relief:,} × {_pct(inp.clawback_ratio)}",
                           "근거": "지방세특례제한법 제178조제1항('그 해당 부분'), 제2항"}
    start = inp.payment_due + timedelta(days=1)
    periods = interest_periods(start, inp.clawback_on)
    exact = sum((amount * p["일수"] * p["_rate"] for p in periods), Fraction(0))
    interest = _won(exact)
    applies: bool | None
    if not real_estate:
        applies, why = False, "부동산 취득세 감면이 아님 — 제178조제2항은 부동산에 대한 취득세 감면만"
    elif inp.unavoidable:
        applies, why = False, "파산선고·천재지변 등 부득이한 사유(입력) — 제178조제2항 단서, 시행령 제123조의2제2항"
    else:
        granted = inp.relief_granted_on
        if granted is None and inp.acquired_on >= rate_rows(f"{G}.clawback_interest")[-1].start:
            granted = inp.acquired_on
        if granted is None:
            applies, why = None, "감면받은 날을 몰라 정하지 못함"
        else:
            rule = known_rate(f"{G}.clawback_interest", granted) if granted >= SUPPORT_FROM else None
            applies = bool(rule and rule.value)
            why = (f"{granted.isoformat()}에 감면 — " + ("이자상당액 가산" if applies else "2020.1.15. 전 감면이라 가산하지 않음")
                   + (f" ({rule.source})" if rule else ""))
    out["이자상당액_판단"] = why
    out["이자_기간"] = [{k: p[k] for k in ("시작", "끝", "일수", "이율")} for p in periods]
    out["이자상당액_식"] = " + ".join(f"{amount:,} × {p['일수']}일 × {p['이율'].removeprefix('1일 ')}" for p in periods) or "기간 없음(추징 사유 발생일이 당초 납부기한 이전)"
    if applies is None:
        out["이자상당액"] = None
        out["이자상당액_경우별"] = {"2020.1.15. 이후 감면받은 경우": interest, "2020.1.14. 이전에 감면받은 경우": 0}
        rep.needed.append("relief_granted_on")
        if notes:
            rep.checks.append("이자상당액은 2020.1.15. 이후 부동산 취득세 감면을 받은 경우부터 가산합니다(법률 제16865호 부칙 제7조). 감면받은 날(relief_granted_on)을 넣으면 한 값으로 냅니다.")
    else:
        out["이자상당액"] = interest if applies else 0
    out["납부"] = {"취득세(추징세액 + 이자상당액)": pay_amount(amount + (out["이자상당액"] or 0))}
    if notes and periods:
        rep.assumptions.append("이자상당액은 이율이 다른 기간별 금액을 더한 뒤 원 미만을 버렸습니다(근거 조문 없음). 기간은 당초 납부기한 다음 날부터 추징 사유 발생일까지 양끝을 넣어 셌습니다(시행령 제123조의2제1항제1호).")
        last = rate_rows(f"{G}.interest_rate")[-1]
        checked = last.value.get("checked_on")
        if checked and inp.clawback_on > date.fromisoformat(checked):
            rep.assumptions.append(f"{checked} 뒤 기간도 지방세기본법 시행령 제34조제1항 이율(1일 10만분의 {last.value['per_100000']})이 바뀌지 않았다고 보고 셌습니다.")
        if any(p["_rate"] != periods[0]["_rate"] for p in periods):
            rep.judgements.append({"항목": "이자율 기간 나눔", "결론": "2023.12.31.까지의 기간은 1일 10만분의 25, 2024.1.1.부터의 기간은 10만분의 22",
                                   "근거": periods[-1]["_source"]})
    # 함께 바뀌는 세액(추정)
    ratio = inp.clawback_ratio
    rr = known_rate(f"{G}.rural", inp.acquired_on).value
    edu_more = _won((e0 - edu) * ratio)
    rural_back = _won(r1 * ratio)
    rural_more = 0 if base_exempt else _won((Fraction(v * rr["base_rate_percent"], 100) - r6) * ratio)
    out["함께_바뀌는_세액(추정)"] = {
        "지방교육세_추가": edu_more,
        "농어촌특별세_감면분_환급": rural_back,
        "농어촌특별세_본세분_추가": rural_more,
        "근거": "추정 — 감면율만큼 줄었던 지방교육세(지방세법 제151조)와 농어촌특별세 제6호가 본래 금액으로 돌아가고, 제1호 감면분 농어촌특별세는 감면세액이 없어진 만큼 돌려받는다고 봄(농어촌특별세법 제12조 — 감면세액 추징에 따른 환급). 별도 추징 조문은 받지 않음",
    }
    return out


# ---- 중과가 걸린 면제 ------------------------------------------------------------------------------------------

def surcharge_cases(inp: Inputs, cover: bool, cover_reason: str) -> dict:
    assert inp.surcharge_rate is not None
    b = inp.tax_base
    general = trunc_won(b, inp.rate)
    surcharged = trunc_won(b, inp.surcharge_rate)
    a = apply_relief(inp, general, cover, cover_reason, surcharged)
    left = general - a.relief
    common = {"일반세율_세액": general, "중과세율_세액": surcharged, "최소납부세제": {"적용": a.minimum, "이유": a.reason, "판정_세액": surcharged}}
    return {
        "중과 제외 일반세율 85%만 감면": {**common, "감면_전_취득세": surcharged, "감면액": surcharged - left, "감면_후_취득세": left,
                                  "식": f"중과를 적용하지 않고 일반세율 세액 {general:,}에서 감면 {a.relief:,} → {left:,}", "납부": {"취득세": pay_amount(left)}},
        "일반세율분만 감면, 중과분 전액 납부": {**common, "감면_전_취득세": surcharged, "감면액": a.relief, "감면_후_취득세": surcharged - a.relief,
                                     "식": f"중과세율 세액 {surcharged:,} − 일반세율분 감면 {a.relief:,} = {surcharged - a.relief:,}", "납부": {"취득세": pay_amount(surcharged - a.relief)}},
    }


SCOPE_OUT = [
    "2015.1.1.~2017.12.31. 취득분(조문별 적용 시작일이 법률 제12955호 부칙 제12조·제13637호 부칙 제5조·제14477호 부칙 제9조 세 겹), 2029.1.1. 이후 취득분",
    "재산세·등록면허세 감면(제177조의2제1항제1호나목의 재산세 50만원 기준 포함)",
    "환급·충당한 뒤의 추징(시행령 제123조의2제1항제1호 단서 — 지방세기본법 시행령 제43조제1항의 기산일)",
    "추징세액의 신고·납부기한과 가산세(지방세법 제20조 — 가산세는 local_tax_penalty)",
    "중과세율(지방세법 제13조)이 걸린 감면율·공제·한도 감면과 그 지방교육세·농어촌특별세, 지방세법과 다른 세율을 정한 감면(제151조제1항제1호 다목3)), 세율의 특례(지방세법 제15조) 취득",
    "감면 해당 여부·추징 사유·농어촌특별세 비과세 해당 여부의 판정(모두 입력으로 받음)",
]

BASIS = [
    "지방세특례제한법 제177조의2(2018.1.1.·2019.1.1.·2022.1.1.·2023.3.14.·2024.1.1.·2025.1.1.·2025.12.31. 판), 법률 제15295호 부칙 제7조(2018.1.1.·2020.1.15.·2022.1.1.·2023.3.14.·2026.1.1. 판)",
    "지방세특례제한법 제178조, 같은 법 시행령 제123조의2, 지방세기본법 시행령 제34조제1항",
    "지방세법 제151조제1항제1호, 농어촌특별세법 제5조제1항제1호·제6호·제4조",
    f"끝수: 감면액·이자상당액은 원 미만 버림, 낼 때 10원 미만 버림 — {LOCAL_ROUNDING_BASIS}, {ROUNDING_BASIS}",
]


def in_support(day: date) -> bool:
    return select_rate(f"{G}.support", day) is not None
