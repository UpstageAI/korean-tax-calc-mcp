"""적용 연도를 정하고 2027년 시행본 대조 기록을 붙인다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
import functools
import inspect
import re
from datetime import date
from typing import Annotated

from pydantic import BaseModel, Field

from .. import kst
from ..engine import verified2027 as _V27, inputs as _chk


# 2027년분을 2026.12.22. 공포 개정과 대조해 넣은 도구만 쓴다(engine/verified2027.py).
YEAR_TO_2027 = Annotated[int, Field(description="연도(2016~2027)", ge=2016, le=2027)]


def _rate_year(year: int) -> int:
    """소득세 기본세율표를 고를 해 — 2027 귀속은 제55조제1항이 2026.12.22. 개정(법률 제22151호)에서 그대로라 2026 표(세율표는 늘리지 않음)."""
    return min(year, 2026)


def _wage_2027(resettle: bool = False) -> list:
    """2027 귀속 근로소득세 계산에 붙이는 대조 기록."""
    out = [_V27.same("소득세법", "제47조제1항(근로소득공제)·제55조제1항(기본세율)·제59조(근로소득세액공제)·제59조의4제9항(표준세액공제 13만원)"
                     + ("·제137조" if resettle else ""))]
    if resettle:
        out.append(_V27.same("법인세법", "제67조(소득처분)"))
        out.append(f"소득세법 시행령 제192조 — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 {_V27.VERIFIED_ON_TEXT})")
    out.append("2027 귀속부터 달라지는 소득공제·세액공제(배우자·부양가족 소득 요건 300만원 — personal_deduction, 신용카드 — credit_card_deduction, "
               "자녀 — child_tax_credit, 월세 — rent_tax_credit)는 해당 도구로 계산해 과세표준·세액공제에 반영")
    return out + [_V27.LIMIT]


def _cit_2027(articles, decree=None):
    """2027 사업연도(2027.1.1. 이후 개시) 법인세 계산에 붙이는 대조 기록 — 조문이 그대로인 것을 읽고 확인한 도구만 쓴다."""
    out = [_V27.same("법인세법", articles)]
    if decree:
        out.append(f"법인세법 시행령 {decree} — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 {_V27.VERIFIED_ON_TEXT})")
    return out + [_V27.LIMIT]
_CIT_RULE_2027 = ("법인세법 시행규칙 {0} — 2027.1.1. 시행본의 조문·별표가 대조일 현재 시행본(2026.12.24.)과 같음"
                  "(달라진 것은 가상자산 거래 서식 2종뿐. 대조일 " + _V27.VERIFIED_ON_TEXT + ")")


def _open_2027(articles=None, decree=None, rule=None, records=None, year_of=None, limit=None):
    """2027 사업연도 정상 결과에 대조 기록을 붙인다 — 쓰는 조문이 2027.1.1. 시행본에서 그대로인 것을 읽고 확인한 도구만.
    records를 주면 법인세법 문구 대신 그 목록(다른 법률의 대조 기록)을 붙인다.
    year_of: year 없이 날짜로 사업연도를 정하는 도구용 — 넘겨받은 인자 dict에서 사업연도를 구하는 함수.
    limit: records의 조회일이 공용 대조일과 다를 때 끝에 붙일 한계 문구(없으면 공용 문구)."""
    def deco(fn):
        sig = inspect.signature(fn)

        @functools.wraps(fn)
        def wrap(*args, **kwargs):
            r = fn(*args, **kwargs)
            try:
                bound = sig.bind_partial(*args, **kwargs)
                bound.apply_defaults()
                year = year_of(bound.arguments) if year_of else bound.arguments.get("year")
            except (TypeError, ValueError):
                year = kwargs.get("year")
            if year is None and isinstance(r, dict):     # 연도를 안 넣어 지급일·오늘로 정한 도구 — 결과에 적힌 적용 연도로 본다
                year = next((v for k, v in r.items() if k.startswith("적용 연도")), None)
            if year == _V27.YEAR_2027_START.year and isinstance(r, dict) and "error" not in r:
                if records is not None:
                    rec = list(records) + [limit or _V27.LIMIT]
                else:
                    rec = _cit_2027(articles, decree)
                    if rule:
                        rec.insert(len(rec) - 1, _CIT_RULE_2027.format(rule))
                r = {**r, "대조": rec}
            return r
        return wrap
    return deco


_YEARISH_KEY = re.compile(r"year|연도|period|과세기간", re.IGNORECASE)


def _uses_2027(value, key: str = "") -> bool:
    """인자 안에 2027년 날짜·과세기간·연도가 하나라도 있는지."""
    if isinstance(value, dict):
        return any(_uses_2027(v, str(k)) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(_uses_2027(v, key) for v in value)
    if isinstance(value, BaseModel):
        return _uses_2027(value.model_dump(), key)
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value == 2027 and bool(_YEARISH_KEY.search(key))
    return isinstance(value, str) and bool(re.match(r"2027(-\d{1,2}){1,2}$|2027\d{4}$", value.strip()))


def _dates_2027(records):
    """날짜·과세기간으로 규정을 고르는 도구가 2027년을 받게 한다 — 쓰는 조문이 2027.1.1. 시행본에서 그대로인 것을 읽고 확인한 도구만.
    이 호출 동안만 연도 상한을 2027로 넓히고, 2027년 값을 쓴 결과에 대조 기록을 붙인다."""
    def deco(fn):
        sig = inspect.signature(fn)

        @functools.wraps(fn)
        def wrap(*args, **kwargs):
            with _chk.years_to(2027):
                r = fn(*args, **kwargs)
            if isinstance(r, dict) and "error" not in r and _uses_2027(dict(sig.bind_partial(*args, **kwargs).arguments)):
                r = {**r, "대조": list(records) + [_V27.LIMIT]}
            return r
        return wrap
    return deco


def _same_text_2027(law, articles):
    """시행령·시행규칙: 2027.1.1. 시행본 전문을 받아 대조일 현재 시행본과 조 단위로 비교해 같은 조문."""
    return f"{law} {articles} — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 {_V27.VERIFIED_ON_TEXT})"


_OVERDRAFT_2027 = ("법인세법 시행규칙 제43조제2항(당좌대출이자율 연 1,000분의 46) — 2027.1.1. 시행본에서도 같음"
                   f"(대조일 {_V27.VERIFIED_ON_TEXT}). 시행규칙이 2027년 중에 개정되면 그 부칙의 적용 시점부터 새 이율로 나눠 계산해야 함")
_TREASURY_2027 = ("법인세법 제17조제1항제7호·제20조제3호 신설(자기주식등 처분이익 익금불산입·처분손실 손금불산입) — 2027.1.1. 이후 처분분부터"
                  "(법률 제22148호 부칙 제3조, 2026.12.31.까지 처분분의 선택 적용은 같은 조). 이 도구는 자동으로 넣지 않으므로 해당하면 adjustments에 기타 처분으로 넣음")
_UNLISTED_2027 = ("상속세 및 증여세법 제63조제1항·제3항 — 2027.1.1. 시행본이 2026 시행본과 같음(대조: 법률 제22150호 2026.12.22. 공포, 대조일 "
                  f"{_V27.VERIFIED_ON_TEXT}; 제1항·제3항~제7항 개정은 2028.1.1. 시행). 제2항제4호 신설(해외 증권시장 상장신청 법인 주식등)은 "
                  "대통령령으로 평가방법을 정하는 대상이라 이 도구의 보충적 평가를 쓰지 않음(부칙 제8조: 2027.1.1. 이후 상속·증여분부터)")
_TUNNEL_2027 = ("상속세 및 증여세법 제45조의3 — 2027.1.1. 시행본은 '주식보유비율'을 '주식등 보유비율'로 바꾼 것 등 용어 정리뿐이고 계산식의 율은 같음"
                f"(대조: 법률 제22150호 2026.12.22. 공포, 대조일 {_V27.VERIFIED_ON_TEXT})")
_TREASURY_DIVIDEND_2027 = [
    "법인세법 제16조제1항제1호 단서·제1호의2 신설(자기주식등의 취득·소각) — 법률 제22148호 부칙 제2조: 2027.1.1. 이후 취득분부터. 제4호 등 나머지는 그대로"
    f"(2026.12.22. 공포, 대조일 {_V27.VERIFIED_ON_TEXT})",
    f"소득세법 제17조제2항제1호 단서·제1호의2 신설 — 법률 제22151호(2026.12.22. 공포, 대조일 {_V27.VERIFIED_ON_TEXT})",
]
_FOREIGN_SUB_DIVIDEND_2027 = [
    "법인세법 제18조의4제1항(95%)·제4항, 제57조 — 2027.1.1. 시행본이 2026 시행본과 같음. 제5항 신설(현물배당 100%)은 in_kind_restructuring으로 반영"
    f"(법률 제22148호 2026.12.22. 공포, 부칙 제4조: 2027.1.1. 이후 받는 수입배당금액부터, 대조일 {_V27.VERIFIED_ON_TEXT})",
    "조세특례제한법 제23조의2(2026년 수령분 100%) — 2027.1.1. 시행본에서도 2026.12.31.까지 받은 경우로 한정되어 2027년 수령분에는 적용하지 않음",
    _same_text_2027("법인세법 시행령", "제18조(6개월 보유, 특정외국법인 15퍼센트 이하)")]
_VAT_JULY_2027 = ("부가가치세법 제32조제1항제4호·제34조제3항·제54조제1항제3호(세금계산서 '작성' 연월일 → '공급' 연월일)는 2027.7.1. 시행"
                  "(법률 제22149호 부칙 단서) — 가산세율은 바뀌지 않음")
_VAT_RENT_2027 = ("부가가치세법 시행규칙 제47조(정기예금이자율) — 2027년에 적용할 개정은 대조일 현재 공포 전(통상 3월 개정, 그 해 제1기부터 적용)이라 "
                  "보증금이 있으면 rate 입력이 있어야 계산")


def _year_or_today(year, name: str, what: str, hi: int = 2027, hint: date | None = None, hint_name: str = ""):
    """연도를 안 넣은 호출 — 박힌 옛 연도로 조용히 계산하지 않는다.
    hint(지급일·근로 제공일 등)가 있으면 그 해, 없으면 오늘이 속하는 해로 보고 그 사실을 알리는 문장을 함께 돌려준다. (연도, 알림 또는 None)"""
    if year is not None:
        return year, None
    if hint is not None:
        return hint.year, f"{name}을(를) 넣지 않아 {hint_name} {hint.isoformat()}이 속하는 {hint.year}년 규정으로 계산함"
    y = kst.today().year
    _chk.need(y <= hi, f"{name}이(가) 필요 — 오늘이 속하는 {y}년은 이 도구가 다루는 범위(~{hi}) 밖이라 {what}를 직접 넣어야 함")
    return y, (f"{name}을(를) 넣지 않아 오늘이 속하는 {y}년 규정으로 계산함 — {what}가 다르면 {name}에 넣어 다시 계산"
               "(연도에 따라 세율·공제·근거 조문이 달라짐)")


def _year_note(out: dict, year: int, note: str | None, key: str = "적용 연도") -> dict:
    """계산에 쓴 연도를 결과에 드러내고, 연도를 미루어 본 경우 주의에 알린다."""
    if not isinstance(out, dict) or "error" in out:
        return out
    out[key] = year
    if note:
        old = out.get("주의")
        if old is None:
            out["주의"] = note
        elif isinstance(old, list):
            old.insert(0, note)
        else:
            out["주의"] = f"{note} / {old}"
    return out
