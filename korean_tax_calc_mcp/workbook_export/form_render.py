"""선정한 틀과 계산 결과로 신고 서식 시트를 채우고, 개정일·대조 메모를 모은다."""

import datetime as _dt
import re as _re
from typing import Any

from openpyxl.styles import Font

from ..engine import errors
from ..forms_workbook import (
    merged_form_sources, nonbusiness_form_data, nonbusiness_form_sources, render_form_sheet,
    vat_period_text,
)
from .depreciation import form_formulas
from .form_templates import DEPRECIATION_FORMS
from .minimum_tax import link_minimum_tax
from .step_links import link_form_steps
from .state import WorkbookState
from .tax_rates import link_form_rates


def _period_end(calls, period, i: int) -> "_dt.date | None":
    _gd = str(((calls[i] or {}).get("args") or {}).get("gift_date") or "")
    if _re.fullmatch(r"\d{4}-\d{2}-\d{2}", _gd):   # 증여세: 증여일(신고기한은 _deadline에서)
        return _dt.date.fromisoformat(_gd)
    m = _re.search(r"~\s*(\d{4})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})", period or "")
    if m:
        try:
            return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    a = (calls[i] or {}).get("args") or {}
    vp = str(a.get("period", ""))
    m = _re.match(r"^(\d{4})-([12])$", vp)
    if m:
        return _dt.date(int(m.group(1)), 6, 30) if m.group(2) == "1" else _dt.date(int(m.group(1)), 12, 31)
    y = a.get("year")
    if isinstance(y, int) and 1900 < y < 2100:
        if vp == "1기":
            return _dt.date(y, 6, 30)
        return _dt.date(y, 12, 31)
    return None


def _deadline(form: str, end: "_dt.date | None", months: "int | None" = None) -> "_dt.date | None":
    if end is None:
        return None
    if months:   # 틀 deadline_months — 종료일이 속하는 달의 말일부터 N개월(국조법 제16조② 국제거래명세서 등 6개월)
        y, mth = end.year + (end.month + months - 1) // 12, (end.month + months - 1) % 12 + 1
        return _dt.date(y + (mth == 12), 1 if mth == 12 else mth + 1, 1) - _dt.timedelta(days=1)
    if form.startswith("부가가치세법"):
        return end + _dt.timedelta(days=25)
    if form.startswith("법인세법"):
        y, mth = end.year, end.month + 3
        if mth > 12:
            y, mth = y + 1, mth - 12
        nxt = _dt.date(y + (mth == 12), 1 if mth == 12 else mth + 1, 1)
        return nxt - _dt.timedelta(days=1)
    if form.startswith("소득세법"):
        return _dt.date(end.year + 1, 5, 31)
    if form.startswith("상속세 및 증여세법"):   # 증여일이 속하는 달의 말일부터 3개월(상증법 제68조①)
        y, mth = end.year + (end.month + 4 > 12), (end.month + 3) % 12 + 1
        return _dt.date(y, mth, 1) - _dt.timedelta(days=1)
    return None


def other_form_calls(plan, 결과들):
    # 본 별지3에 채울 다른 도구 call: 마지막 corporate_tax call(112 과세표준·115 산출세액),
    # 마지막 minimum_tax_adjustment call(110 비과세소득·111 소득공제 — 없으면 빈칸)
    _other_calls: dict[str, tuple[int, dict]] = {}
    for _t in ("corporate_tax", "minimum_tax_adjustment"):
        _ci = plan.last_call(_t)
        if _ci is not None:
            _other_calls[_t] = (_ci, 결과들[_ci].get("data") or {})
    return _other_calls


def _matching_advance(book, calc, args):
    """직접 입력한 합계는 같은 기간 인정이자 명세 한 건이 전액을 설명할 때만 가지급금으로 옮긴다."""
    amount = args.get("nonbusiness_jeoksu")
    if not amount or args.get("advances") or args.get("deposits"):
        return None
    matches = []
    for i, cd in enumerate(book.results):
        if cd["tool"] != "deemed_interest" or cd["error"]:
            continue
        src = book.calls[i]["args"]
        period = f"{src.get('fiscal_start')}~{src.get('year_end')}"
        res = cd["result"]
        if (period == calc.get("사업연도") and res.get("가지급금적수") == amount
                and res.get("가수금적수") == 0):
            matches.append(i + 1)
    return matches[0] if len(matches) == 1 else None


def render_form_sheets(book: WorkbookState, plan, company, period, biz_no, source_data, _call_src,
                       _other_calls):
    _개정일_생략: list[tuple[str, str]] = []
    _시트별_메모: dict[str, list[str]] = {}
    for tinfo in plan.entries:
        cd = book.results[tinfo["call_idx"]]
        tkey = tinfo["key"]
        tpl = plan.by_key.get(tkey)
        if tpl is None:
            continue

        ws = book.wb.create_sheet(tinfo["sheet"])
        input_map: dict[str, Any] = {}
        for inp in (cd.get("data") or {}).get("계산식_입력", []) or []:
            input_map[inp["이름"]] = inp["값"]
        for s in (cd.get("data") or {}).get("계산식", []) or []:
            input_map[s["이름"]] = s["값"]

        # {{과세기간}} 구성 (부가 틀): 이 시트를 만든 common_input_tax call의 year·period로 "{year}년 제N기 ( ... )"
        과세기간 = ""
        _args = (book.calls[tinfo["call_idx"]] or {}).get("args") or {}
        if tinfo["tool"] == "common_input_tax":
            _y, _p = _args.get("year", ""), _args.get("period", "")
            if _p == "1기":
                과세기간 = f"{_y}년 제1기 ( 1월 1일 ~ 6월 30일 )"
            elif _p == "2기":
                과세기간 = f"{_y}년 제2기 ( 7월 1일 ~ 12월 31일 )"
        elif tinfo.get("form", "").startswith("부가가치세법"):
            과세기간 = vat_period_text(_args)
        _귀속연도 = _args.get("year") if isinstance(_args.get("year"), int) else None

        # 표 source: 본 시트 기준 기본값 + 이 call의 source(별지15·별지16의2·종소배당·부가 등은 그 call 값)
        call_sources = {**source_data, **_call_src.get(tinfo["call_idx"], {})}
        # 배당명세 행별 메모(행별 배분 기준 없음 안내)를 시트별 메모에 추가
        for _m in _call_src.get(tinfo["call_idx"], {}).get("배당명세_메모", []):
            _시트별_메모.setdefault(tinfo["sheet"], []).append(_m)
        form_res = cd.get("data", cd.get("result", {}))
        # 별지26 (갑)·(을): 표 source는 그 call 결과로(같은 도구 call이 여럿이면 call마다 따로)
        if tinfo["tool"] == "nonbusiness_interest_disallowance":
            form_res = nonbusiness_form_data(form_res, (book.calls[tinfo["call_idx"]] or {}).get("args", {}))
            call_sources = {**call_sources, **nonbusiness_form_sources(form_res)}
        # 서식_표를 table source로 사용 (도구에 관계없이 결과의 서식_표가 있으면 합침)
        서식_표 = form_res.get("서식_표", {}) if isinstance(form_res, dict) else {}
        if 서식_표:
            call_sources = {**call_sources, **서식_표}
        # one_sheet 틀: 같은 도구 call 전부를 표 행으로, 도구 값 합계는 확인 칸용 `계산`에(내보내기 전용)
        if tinfo.get("one_sheet") and tkey in plan.merged_calls:
            _ents = [(j, (book.calls[j] or {}).get("args") or {}, book.results[j].get("data") or {}) for j in plan.merged_calls[tkey]]
            _src, _tot, _memo = merged_form_sources(tinfo["tool"], _ents, book.calls)
            call_sources = {**call_sources, **_src}
            if _tot:
                form_res = {**form_res, "계산": {**(form_res.get("계산") or {}), **_tot}}
            for _n in _memo:
                _시트별_메모.setdefault(tinfo["sheet"], []).append("확인 필요 — " + _n)
        # 교차 참조는 같은 call에서 만든 시트를 가리킨다(같은 도구 call이 둘 이상이면 같은 call 시트끼리)
        cross_this = dict(plan.cross)
        for (ref_key, ref_id) in plan.cross:
            same = next((t for t in plan.entries if t["key"] == ref_key and t["call_idx"] == tinfo["call_idx"]), None)
            if same is not None:
                cross_this[(ref_key, ref_id)] = (same["sheet"], plan.slots[ref_key][ref_id][1])
        formulas = {}
        if tkey in DEPRECIATION_FORMS and "상각범위액" in input_map:
            formulas = form_formulas(tkey, form_res, _args["year"])
            limit_slot = "⑲" if tkey == "별지20정액" else "㉒"
            if book.retain_forms:
                cd["상각범위액_참조"] = f"'{ws.title}'!{plan.slots[tkey][limit_slot][1]}"
        advance = None
        if tkey in ("별지26갑", "별지26을"):
            advance = _matching_advance(book, form_res.get("계산") or {}, _args)
            if advance:
                amount = _args["nonbusiness_jeoksu"]
                call_sources["26_업무무관자산"] = []
                form_res = {**form_res,
                            "계산": {**form_res["계산"], "업무무관자산적수": 0, "가지급금적수_합계": amount},
                            "결과": {**form_res["결과"], "가지급금적수(상계후)": amount}}
        if tkey == "별지23갑" and tinfo["tool"] == "entertainment_limit":
            # market은 세 종류의 합계이다. 구분별 금액을 추정하지 않는다.
            formulas.update(dict.fromkeys(("⑪", "⑫", "⑬"), '=""'))
            formulas["⑭"] = "=MIN([입력.전통시장등금액],{⑧}*[입력.전통시장등비율])"
            if book.retain_forms:
                for slot, tier in (("⑤-1", 1), ("⑤-2", 2), ("⑤-3", 3), ("⑥-1", 1), ("⑥-2", 2), ("⑥-3", 3)):
                    original = next(s["f"] for s in tpl["slots"] if s["id"] == slot)
                    formulas[slot] = original.rsplit("*", 1)[0] + f"*[입력.수입구간{tier}_비율]"
        if book.retain_forms and tkey == "별지29":
            # 원 단위 반올림은 업무 외 사용액과 상각 한도초과액 각각의 마지막에서 한다.
            formulas.update({"㉜": "=ROUND({⑯}*(1-{⑨}*{⑫}),0)",
                             "㉝": "=ROUND(({㉔}-{⑯})*(1-{⑨}*{⑫}),0)",
                             "㉟": "=ROUND(MAX(0,{⑯}*{⑨}*{⑫}-[입력.상각한도]*{⑭}/12),0)"})
        if formulas:
            tpl = {**tpl, "slots": [
                {**slot, "f": formulas[slot["id"]]} if slot["id"] in formulas else slot
                for slot in tpl["slots"]
            ]}
        try:
            _info = render_form_sheet(ws, tpl, form_res, input_map,
                                      plan.sheet_names, plan.cells, cross_this, tkey,
                                      call_idx=tinfo["call_idx"], company=company, period=period, biz_no=biz_no,
                                      source_data=call_sources, all_slots=plan.slots,
                                      label=cd.get("label", ""), 과세기간=과세기간,
                                      other_calls=_other_calls if tinfo.get("main", True) else {},
                                      form_deadline=_deadline(tinfo.get("form", ""), _period_end(book.calls, period, tinfo["call_idx"]), tpl.get("deadline_months")),
                                      귀속연도=_귀속연도)
        except ValueError as e:
            if "max_rows" not in str(e):
                raise
            return errors.error(f"입력 확인 필요 — {tpl.get('form', tkey)}의 칸보다 행이 많아 엑셀을 만들지 않음: {e}. 서식 칸에 맞게 묶거나 나눠서 호출하세요", kind=errors.exception_kind(e))
        if tkey == "별지23갑" and tinfo["tool"] == "entertainment_limit":
            ws["E25"] = "⑪~⑬ 합계 입력"
            ws.column_dimensions["E"].width = 20
        if book.retain_forms and tkey == "별지4":
            link_minimum_tax(book.wb, ws, tinfo["call_idx"] + 1, _args, cd["result"])
        if book.retain_forms:
            link_form_steps(ws, tkey, cd, tinfo["call_idx"] + 1, book.wb)
        if book.retain_forms and tkey in ("별지84", "별지84세액", "증여10"):
            link_form_rates(book, ws, tkey, tinfo["call_idx"], form_res)
        if advance and tkey == "별지26을":
            ws["D12"] = "가지급금 적수(같은 사업연도 인정이자 명세 합계)"
            ws["I12"] = f"=호출{advance}_결과_가지급금적수"
        if (_info or {}).get("개정일_생략"):
            _개정일_생략.append((tinfo["sheet"], _info["개정일_생략"]))
        book.sheet_names.append(tinfo["sheet"])
        book.form_info[tinfo["sheet"]] = tinfo.get("form", "")
    return _개정일_생략, _시트별_메모


def write_form_notes(wb, plan, 결과들, _시트별_메모):
    # 같은 금액을 두 도구가 따로 계산했는데 값이 다르면(입력이 서로 다름) 서식 시트와 목록에 알린다
    # (서식 도구, 그 결과 키, 같은 금액을 내는 다른 도구, 그 결과 키, 서식 틀, 이름)
    _대조 = [("bad_debt_adjustment", "한도초과", "bad_debt_allowance", "한도초과(유보)", "별지34", "대손충당금 한도초과")]
    for t_form, f_key, t_other, o_key, form_key, 이름 in _대조:
        fi = next((t["call_idx"] for t in plan.entries if t["key"] == form_key and t.get("main")), None)
        if fi is None:
            continue
        fv = (결과들[fi].get("result") or {}).get(f_key)
        for j in plan.ok_calls.get(t_other, []):
            ov = (결과들[j].get("result") or {}).get(o_key)
            if isinstance(fv, (int, float)) and isinstance(ov, (int, float)) and fv != ov:
                sh = plan.sheet_names.get(form_key, "")
                _시트별_메모.setdefault(sh, []).append(
                    f"확인 필요 — 이 서식은 호출 {fi + 1} '{결과들[fi].get('label', '')}' 결과로 채움: "
                    f"{이름} {fv:,}원. 같은 파일의 호출 {j + 1} '{결과들[j].get('label', '')}'는 "
                    f"{ov:,}원 — 두 호출의 입력(채권잔액·설정률 등)이 서로 다름")
    # 부가 별지22 4.절은 영 제81조④ 정산만 적는다(작성방법 3) — 예정→확정 정산은 그 절에 넣지 않고 서식 아래 메모로
    _안내_메모: dict[str, list[str]] = {}
    for tinfo in plan.entries:
        if tinfo["key"] != "부가22":
            continue
        dat = 결과들[tinfo["call_idx"]].get("data") or {}
        k = dat.get("계산") or {}
        if (dat.get("서식_표") or {}).get("22_정산") or not k.get("불공제_확정"):
            continue
        _안내_메모.setdefault(tinfo["sheet"], []).append(
            f"참고 — 예정신고분 확정 정산(영 제81조①·제82조): 과세기간 공통매입세액 {k.get('공통매입세액_과세기간합계', 0):,}원 × "
            f"면세비율 {k.get('면세비율_과세기간', 0):.2%} = {k.get('불공제_과세기간합계', 0):,}원 − 예정신고 불공제 "
            f"{k.get('불공제_예정반영', 0):,}원 = 확정 불공제 {k.get('불공제_확정', 0):,}원. "
            f"4.절(⑮~⑲)은 영 제81조④로 안분한 매입세액의 정산만 적으므로 빈칸")
    for memo, color in ((_시트별_메모, "C00000"), (_안내_메모, "595959")):
        for sh, notes in memo.items():
            if sh not in wb.sheetnames:
                continue
            _ws = wb[sh]
            _r = (_ws.max_row or 0) + 2
            for n in notes:
                _ws.cell(_r, 1, n).font = Font(color=color, size=9)
                _r += 1
