"""국외자산 양도소득세(소득세법 제118조의2~제118조의8)의 계산 본체.

- 원화 환산: 받거나 지출한 날의 기준환율·재정환율(시행령 제178조의5①)은 입력으로 받고, 원 미만은 항목마다 한 번 버린다(추정).
- 양도소득금액: 양도가액 − 필요경비(취득가액·자본적지출액·양도비) − 외화차입금 환차익, 장기보유특별공제 없음(제118조의8 단서).
- 기본공제: 판에 따라 묶음마다(옛 판) 또는 한 번(현행 판) 연 250만원, 먼저 양도한 자산부터(제118조의7②).
- 세율: 제1·2·5호 자산은 제55조① 구간표(양도일이 속한 해), 옛 판 제3호 주식등은 중소기업 10%·그 밖 20%.
- 외국납부세액: 세액공제(자산마다 한도 A×B/C — 분모는 두 판 모두 국외자산 양도소득금액) 또는 필요경비 산입.
판(환율·세율·기본공제·한도식)은 양도일로 data/rates/intl_foreign_cg.json에서 고른다.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from . import errors
from .calc_deadline import due_with_notes
from .income.rates import income_tax
from .periods import month_end_months_later, period_end_counting_first_day
from .rate_table import RateRow, known_rate, select_rate

GENERAL, STOCK, ALL = "제1·2·5호 자산", "제3호 주식등", "국외자산"
NUMBER = {"부동산": 1, "부동산권리": 2, "기타자산": 5, "주식": 3, "파생상품": 4}
LABEL = {1: "토지·건물", 2: "부동산에 관한 권리", 5: "기타자산", 3: "주식등", 4: "파생상품등"}
_ALIASES = {
    "부동산": ("부동산", "토지", "건물", "토지·건물", "토지건물", "주택", "아파트", "땅"),
    "부동산권리": ("부동산권리", "부동산에관한권리", "부동산을취득할수있는권리", "분양권", "지상권", "전세권", "부동산임차권", "임차권"),
    "기타자산": ("기타자산", "그밖의자산"),
    "주식": ("주식", "주식등", "국외주식", "해외주식", "출자지분"),
    "파생상품": ("파생상품", "파생상품등"),
}
RESIDENCE_MONTHS = 60          # 제118조의2 본문 '계속 5년 이상' — 월 수로 센 기간(민법 제160조)


def normalize_type(raw: str) -> tuple[str | None, str | None]:
    """평소 말을 표준 종류로. (표준값, 해석문 — 바뀌었을 때만)."""
    key = "".join((raw or "").split()).replace("ㆍ", "·")
    for std, words in _ALIASES.items():
        if key in words or key.replace("·", "") in words:
            return std, (None if key == std else f"asset_type '{raw}' → '{std}'(제118조의2제{NUMBER[std]}호 {LABEL[NUMBER[std]]})")
    return None, None


def rule(name: str, day: date) -> RateRow | None:
    return select_rate("intl_foreign_cg." + name, day)


def known(name: str, day: date) -> RateRow:
    return known_rate("intl_foreign_cg." + name, day)


def _dec(x: Any) -> Decimal:
    return x if isinstance(x, Decimal) else Decimal(str(x))


def _num(x: Decimal) -> str:
    text = format(x.normalize(), "f")
    whole, _, frac = text.partition(".")
    return f"{int(whole):,}" + (f".{frac}" if frac else "")


def to_won(value: Any) -> dict:
    """원화 정수 또는 {amount, rate, date}(여러 번 받거나 냈으면 그 목록) → 원화. 외화 부분은 합계에서 원 미만 한 번 버림."""
    if isinstance(value, int):
        return {"원화": value, "식": f"{value:,}원(원화 입력)", "외화": None}
    parts = value if isinstance(value, list) else [value]
    total = sum((_dec(p["amount"]) * _dec(p["rate"]) for p in parts), Decimal(0))
    won = int(total)        # 양수라 버림과 같음
    terms = " + ".join(f"{_num(_dec(p['amount']))} × {_num(_dec(p['rate']))}({p['date'].isoformat()})" for p in parts)
    rows = [{"외화 금액": float(_dec(p["amount"])), "환율": float(_dec(p["rate"])), "날짜": p["date"].isoformat(),
             "원화(버리기 전)": format(_dec(p["amount"]) * _dec(p["rate"]), "f")} for p in parts]
    return {"원화": won, "식": f"{terms} = {_num(total)} → {won:,}원(원 미만 버림)", "외화": rows}


def residence_end(first_day: date) -> date:
    """주소·거소를 둔 첫날부터 센 5년의 마지막 날(시행령 제2조의2·제4조①, 민법 제160조) — 그날 이후 양도면 5년 이상."""
    return period_end_counting_first_day(first_day, RESIDENCE_MONTHS)


@dataclass(frozen=True)
class Item:
    index: int
    name: str
    kind: str
    number: int
    transfer: date
    acquisition: date
    price: int
    acquisition_price: int
    capex: int
    expenses: int
    foreign_tax: int
    fx_gain: int
    rate: Decimal | None        # 옛 판 주식등만(중소 10%·그 밖 20%)

    @property
    def group(self) -> str:
        return STOCK if self.number == 3 else GENERAL


class Loss(errors.OutOfRange):
    """양도차손 자산 — 국외자산 사이 통산은 원문 대조 전이라 멈춘다."""


def _gain_rows(items: list[Item], expense_tax: bool) -> list[dict]:
    rows = []
    for it in items:
        added = it.foreign_tax if expense_tax else 0
        cost = it.acquisition_price + it.capex + it.expenses + added
        gain = it.price - cost - it.fx_gain
        if gain < 0:
            raise Loss(f"{it.name}: 양도차익 {gain:,}원(양도차손) — 국외자산 사이 양도차손 통산은 원문 대조 전이라 계산하지 않음")
        rows.append({"item": it, "필요경비": cost, "외국납부세액 필요경비 산입": added, "양도차익": gain})
    return rows


def compute(items: list[Item], year: int, day: date, method: str | None) -> dict:
    """한 경우(외국납부세액 방법)의 과세표준·산출세액·공제·결정세액. method: None(외국납부세액 없음)·'세액공제'·'필요경비'."""
    deduction = known("basic_deduction", day).value
    limit_rule = known("credit_limit", day)
    rows = _gain_rows(items, method == "필요경비")
    steps: list[dict] = []
    for r in rows:
        it = r["item"]
        extra = f" + 외국납부세액 {r['외국납부세액 필요경비 산입']:,}" if r["외국납부세액 필요경비 산입"] else ""
        steps.append({"이름": f"{it.name} 필요경비", "식": f"취득가액 {it.acquisition_price:,} + 자본적지출액 {it.capex:,} + 양도비 {it.expenses:,}{extra}",
                      "값": r["필요경비"], "설명": "제118조의4제1항" + ("·제118조의6제1항제2호(필요경비 산입)" if extra else "")})
        fx = f" − 외화차입금 환차익 {it.fx_gain:,}" if it.fx_gain else ""
        steps.append({"이름": f"{it.name} 양도차익", "식": f"양도가액 {it.price:,} − 필요경비 {r['필요경비']:,}{fx}", "값": r["양도차익"],
                      "설명": "제118조의3·제118조의4" + ("·제118조의2 단서(환차익 제외)" if fx else "")})
        r["양도소득금액"] = r["양도차익"]
        steps.append({"이름": f"{it.name} 양도소득금액", "식": f"양도차익 {r['양도차익']:,} − 장기보유특별공제 0", "값": r["양도소득금액"],
                      "설명": "장기보유특별공제는 공제하지 않음(제118조의8 단서)"})

    groups = [GENERAL, STOCK] if deduction["by_group"] else [ALL]
    by_group: dict[str, list[dict]] = {g: [] for g in groups}
    for r in sorted(rows, key=lambda r: (r["item"].transfer, r["item"].index)):
        by_group[r["item"].group if deduction["by_group"] else ALL].append(r)
    deduction_rows = []
    for g, members in by_group.items():
        if not members:
            continue
        left = deduction["amount"]
        order = []
        for r in members:
            r["기본공제"] = min(left, r["양도소득금액"])
            left -= r["기본공제"]
            r["과세표준"] = r["양도소득금액"] - r["기본공제"]
            order.append({"이름": r["item"].name, "양도일": r["item"].transfer.isoformat(), "양도소득금액": r["양도소득금액"], "기본공제": r["기본공제"]})
        used = deduction["amount"] - left
        deduction_rows.append({"묶음": g, "한도": deduction["amount"], "공제": used, "순서(먼저 양도한 자산부터)": order})
        steps.append({"이름": f"기본공제({g})", "식": " → ".join(f"{o['이름']} {o['기본공제']:,}" for o in order), "값": used,
                      "설명": f"연 {deduction['amount']:,}원을 먼저 양도한 자산의 양도소득금액부터(제118조의7제2항)"})

    bases: dict[str, int] = {}
    taxes: dict[str, int] = {}
    for g, members in by_group.items():
        if not members:
            continue
        base = sum(r["과세표준"] for r in members)
        bases[g] = base
        if g == STOCK:
            exact = sum((Decimal(r["과세표준"]) * (r["item"].rate or Decimal(0)) for r in members), Decimal(0))
            taxes[g] = int(exact)
            terms = " + ".join(f"{r['과세표준']:,} × {_num((r['item'].rate or Decimal(0)) * 100)}%" for r in members)
            steps.append({"이름": f"산출세액({g})", "식": f"{terms} = {_num(exact)}", "값": taxes[g],
                          "설명": "구 제118조의5제1항제2호(중소기업 주식등 10%, 그 밖의 주식등 20%), 원 미만 버림"})
        else:
            taxes[g] = income_tax(base, year)
            steps.append({"이름": f"산출세액({g})", "식": f"제55조제1항({year}년 구간표)({base:,})", "값": taxes[g],
                          "설명": "제118조의5제1항(제1호) — 제55조제1항 세율, 보유기간에 따른 세율 구분 없음"})
    computed = sum(taxes.values())
    out: dict[str, Any] = {
        "자산별": [{"이름": r["item"].name, "필요경비": r["필요경비"], "외국납부세액 필요경비 산입": r["외국납부세액 필요경비 산입"],
                  "양도차익": r["양도차익"], "장기보유특별공제": 0, "양도소득금액": r["양도소득금액"], "기본공제": r["기본공제"],
                  "과세표준(자산분)": r["과세표준"]} for r in rows],
        "기본공제": {"합계": sum(d["공제"] for d in deduction_rows), "묶음별": deduction_rows},
        "과세표준": sum(bases.values()),
        "산출세액": computed,
    }
    if len(bases) > 1:
        out["과세표준(묶음별)"] = bases
        out["산출세액(묶음별)"] = taxes
        steps.append({"이름": "산출세액", "식": " + ".join(f"{taxes[g]:,}" for g in taxes), "값": computed, "설명": "묶음별 산출세액의 합"})
    credit = 0
    if method == "세액공제":
        total_income = sum(r["양도소득금액"] for r in rows)
        limits = []
        for r in rows:
            it = r["item"]
            cap = computed * r["양도소득금액"] // total_income if total_income else 0
            take = min(it.foreign_tax, cap)
            limits.append({"이름": it.name, "A": computed, "B": r["양도소득금액"], "C": total_income, "한도": cap,
                           "낸 세액": it.foreign_tax, "공제액": take, "공제받지 못한 금액": it.foreign_tax - take})
            steps.append({"이름": f"{it.name} 외국납부세액공제 한도", "식": f"{computed:,} × {r['양도소득금액']:,} / {total_income:,}", "값": cap,
                          "설명": "A × B / C(원 미만 버림) — A 국외자산 양도소득 산출세액, B 해당 국외자산 양도소득금액, C 국외자산 양도소득금액 합계"})
            steps.append({"이름": f"{it.name} 외국납부세액공제", "식": f"min(낸 세액 {it.foreign_tax:,}, 한도 {cap:,})", "값": take, "설명": "제118조의6제1항제1호"})
        credit = sum(x["공제액"] for x in limits)
        basis = [limit_rule.value["text"]] + ([limit_rule.value["note"]] if limit_rule.value["note"] else [])
        out["외국납부세액공제"] = {"판": limit_rule.value["edition"], "자산별": limits, "합계": credit, "근거 문언": basis, "근거": limit_rule.source}
    out["결정세액"] = computed - credit
    out["지방소득세"] = computed // 10
    steps.append({"이름": "결정세액", "식": f"산출세액 {computed:,} − 외국납부세액공제 {credit:,}", "값": out["결정세액"], "설명": "제118조의6제1항"})
    steps.append({"이름": "지방소득세", "식": f"ROUNDDOWN({computed}*0.1,0)", "값": out["지방소득세"], "설명": "산출세액의 10%(기존 양도세 도구와 같은 방식)"})
    out["단계"] = steps
    return out


def deadlines(items: list[Item], year: int, day: date) -> dict:
    """예정신고(제118조의8 → 제105조①1호)와 확정신고(제110조) 기한. 휴일이면 다음 날(국세기본법 제5조①)."""
    prelim = known("prelim_filing", day)
    rows: list[dict[str, Any]] = []
    for it in items:
        if it.number == 3:
            rows.append({"이름": it.name, "기한": None,
                         "설명": "확인할 것 — 2016.1.1. 시행본 제118조의8은 괄호로 제118조의2제3호 주식등을 제105조~제107조 준용에서 제외. "
                                 "2017.12.19. 개정 뒤 2019.12.31.까지 양도분의 준용 문언(그 개정의 시행일 포함)은 받아 둔 원문에 없음", "근거": prelim.source})
            continue
        raw = month_end_months_later(it.transfer, prelim.value["months_after_month_end"])
        due, note, outside = due_with_notes(raw, "예정신고기한")
        row = {"이름": it.name, "기한": due.isoformat(), "기한(이월 전)": raw.isoformat(),
               "설명": f"양도일이 속하는 달의 말일부터 {prelim.value['months_after_month_end']}개월", "근거": prelim.source}
        if note:
            row["기한 특례"] = note
        if outside:
            row["확인"] = outside
        rows.append(row)
    final_raw = date(year + 1, 5, 31)
    due, note, outside = due_with_notes(final_raw, "확정신고기한")
    final = {"기간": f"{year + 1}-05-01 ~ {due.isoformat()}", "기한": due.isoformat(), "기한(이월 전)": final_raw.isoformat(),
             "근거": "소득세법 제118조의8 → 제110조제1항(양도일이 속하는 해의 다음 해 5.1.~5.31.)"}
    if note:
        final["기한 특례"] = note
    if outside:
        final["확인"] = outside
    return {"예정신고": rows, "확정신고": final}
