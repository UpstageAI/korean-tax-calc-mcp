"""근로소득 총급여(earned_income_gross_pay) 본문 — server.py에서 분리. 도구 등록(스키마·docstring·_guard)은 server.py의 얇은 래퍼가 맡는다."""
from typing import Any
from datetime import date
from .engine import calc_income as I
from . import vocab
from .engine import calc_capgains as CG, calc_inhgift as IG, inputs as _chk, verified2027 as _V27
from .engine.income._data import income_value
from .engine.rate_table import rate_applies, rate_bounds, rate_rows, rate_years, select_rate
from .engine.exact import exact as _exact, floor_won as _floor_won, trunc_won as _trunc_won


# ───────── 0.2 추가: 근로소득 총급여 ─────────
# 근거 조문: 소득세법 제20조(근로소득)·제12조3호(비과세)·제47조(근로소득공제), 시행령 제11조·제12조·제17조·제17조의2~제17조의4·제38조·제49조
_EGP_KIND_필요사실 = {
    "급여":             ["amount"],
    "상여":             ["amount"],
    "잉여금처분상여":   ["amount", "resolution_date"],
    "인정상여":         ["amount"],
    "식사대":           ["amount", "months", "meal_provided"],
    "자가운전보조금":   ["amount", "months", "vehicle", "business_use", "actual_travel_reimbursed"],
    "출산·보육수당":    ["amount", "purpose"],
    "직무발명보상금":   ["amount", "retired"],
    "연장근로수당":     ["amount", "eligible_occupation"],
    "사택제공이익":     ["amount", "position"],
    "주택자금대여이익": ["amount", "sme"],
    "단체보험료":       ["amount"],
    "학자금":           ["amount", "beneficiary"],
    "실비변상여비":     ["amount", "actual_cost"],
    "사회보험료_본인부담분_회사대납": ["amount"],
    "사회보험료_사용자부담분":        ["amount"],
}

_EGP_월한도_종류 = {"식사대", "자가운전보조금", "출산·보육수당"}

# 부칙이 '지급받는(받는) 분부터'인 종류 → 지급일 규칙에서 가져올 키. 경계 연도는 지급일을 안 넣었을 때 안내할 귀속연도.
_EGP_지급일_종류 = {"식사대": ("월한도",), "출산·보육수당": ("월한도", "보육_자녀1명당"),
                 "연장근로수당": ("월정액급여한도", "직전연도총급여한도", "연한도")}
_EGP_지급일_경계 = {
    kind: tuple(y for y in rate_years("income.wage_payment_note") if kind in income_value("income.wage_payment_note", y))
    for kind in _EGP_지급일_종류
}


_EGP_근무월수_종류 = ("식사대", "자가운전보조금", "출산·보육수당")


def _egp_월정액급여_산정(year: int, items: list, 판정: dict, 제외_idx: dict, 본인_idx: int) -> dict:
    """영 제17조① 후단의 월정액급여를 같은 호출의 다른 항목으로 산정한다.
    월정액급여 = 매월 직급별로 받는 봉급·급료·보수·임금·수당, 그 밖에 이와 유사한 성질의 급여
      (상여 등 부정기적인 급여, 영 제12조 실비변상적 급여, [2021~] 영 제17조의4 복리후생적 급여 제외)의 총액
      − 「근로기준법」 연장·야간·휴일근로 급여(·「선원법」 생산수당).
    판정: {원래 index: 항목별 dict(과세액·비과세액·비과세_성격)}, 제외_idx: {원래 index: 제외 사유}.
    반환: {"월정액급여", "근무월수", "포함", "제외", "산식"} 또는 {"error", ...}."""
    복리후생_제외 = income_value("income.welfare_exclusion", year)   # 영 제17조① 개정 2021.2.17 — 제17조의4 복리후생적 급여 제외 문구 추가
    포함: list[dict] = []
    포함_i: list[int] = []      # 포함 항목의 원래 index(계산식에서 항목 입력을 가리킬 때)
    제외: list[dict] = []

    def _포함(i, d):
        포함.append(d)
        포함_i.append(i)
    모호: list[str] = []
    필요: dict[str, list[str]] = {}

    def _모호(k, 문구, 키="regular_monthly"):
        모호.append(f"{k}: {문구}")
        필요.setdefault(k, [])
        if 키 not in 필요[k]:
            필요[k].append(키)

    # 근무월수 — 연장근로수당 facts.months, 없으면 월 한도 항목의 months(모두 같을 때), 둘 다 없으면 12
    본인_facts = (items[본인_idx].get("facts") or {})
    if 본인_facts.get("months") not in (None, ""):
        근무월수 = int(본인_facts["months"]); 월수_출처 = "연장근로수당 facts.months"
    else:
        월수들 = {int((it.get("facts") or {})["months"]) for it in items
                  if it.get("kind") in _EGP_근무월수_종류 and (it.get("facts") or {}).get("months") not in (None, "")}
        if len(월수들) > 1:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"연장근로수당: 월정액급여 산정용 근무월수가 항목마다 다름 {sorted(월수들)} — "
                             "연장근로수당 facts.months(근무월수)를 넣거나 monthly_regular_wage를 직접 입력"],
                    "필요 입력": {"연장근로수당": ["months", "monthly_regular_wage"]}}
        if 월수들:
            근무월수 = 월수들.pop(); 월수_출처 = "식사대·자가운전보조금 등 facts.months"
        else:
            근무월수 = 12; 월수_출처 = "근무월수 입력 없음 — 12개월로 봄"
    if 근무월수 <= 0:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["연장근로수당: 근무월수(months)가 0 이하"],
                "필요 입력": {"연장근로수당": ["months"]}}

    if not any(it.get("kind") == "급여" and i not in 제외_idx for i, it in enumerate(items)):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["연장근로수당: monthly_regular_wage가 없고, 월정액급여를 산정할 해당 연도 급여(봉급·임금) 항목도 없음"],
                "필요 입력": {"연장근로수당": ["monthly_regular_wage"], "급여": ["amount"]}}

    for i, it in enumerate(items):
        k = it.get("kind", "")
        amount = int(it.get("amount", 0) or 0)
        facts = it.get("facts") or {}
        정기 = facts.get("regular_monthly")   # 매월 정기 지급 여부(선택)
        if i in 제외_idx:
            제외.append({"kind": k, "금액": amount, "사유": f"{year}년 근로소득 아님 — {제외_idx[i]}"})
            continue
        p = 판정.get(i) or {"과세액": amount, "비과세액": 0}   # 연장근로수당(아직 판정 전)은 금액 그대로
        과세, 비과세 = p["과세액"], p["비과세액"]
        if k == "연장근로수당":
            제외.append({"kind": k, "금액": amount, "사유": "「근로기준법」 연장·야간·휴일근로로 통상임금에 더하여 받는 급여 — 총액에서 뺌(영 제17조① 후단)"})
        elif k in ("상여", "잉여금처분상여", "인정상여"):
            제외.append({"kind": k, "금액": amount, "사유": "상여 등 부정기적인 급여 — 제외(영 제17조① 후단 괄호)"})
        elif k == "사회보험료_사용자부담분":
            제외.append({"kind": k, "금액": amount, "사유": "사용자 부담분 — 근로자가 받는 급여 아님(법 제12조3호너목)"})
        elif k in ("급여", "식사대", "사회보험료_본인부담분_회사대납") or (k == "출산·보육수당" and facts.get("purpose") == "보육"):
            if 정기 is False:
                제외.append({"kind": k, "금액": amount, "사유": "매월 정기 지급 아님(regular_monthly=false) — 부정기적인 급여로 제외"})
            else:
                사유 = {"급여": "매월 받는 봉급·급료·임금 — 포함",
                        "식사대": "매월 받는 수당 — 포함(비과세 식사대도 영 제17조의2 근거로 제12조 실비변상·제17조의4 복리후생 제외 대상 아님)",
                        "사회보험료_본인부담분_회사대납": "근로자 부담분 회사 대납 — 매월 급여와 유사한 성질의 급여로 포함",
                        "출산·보육수당": "매월 받는 보육수당 — 포함(비과세 근거 법 제12조3호머목, 제외 대상 아님)"}[k]
                _포함(i, {"kind": k, "금액": amount, "사유": 사유})
        elif k == "자가운전보조금":
            if 비과세 > 0:
                제외.append({"kind": k, "금액": 비과세, "사유": "비과세 자가운전보조금 — 영 제12조 실비변상적 급여로 제외"})
            if 과세 > 0:
                if 정기 is False:
                    제외.append({"kind": k, "금액": 과세, "사유": "과세분 — 매월 정기 지급 아님(regular_monthly=false)"})
                else:
                    _포함(i, {"kind": k, "금액": 과세, "사유": "비과세 한도 초과 과세분 — 영 제12조 실비변상적 급여 아님, 매월 받는 수당으로 포함"})
        elif k == "실비변상여비":
            if 비과세 > 0:
                제외.append({"kind": k, "금액": 비과세, "사유": "실비변상 여비 — 영 제12조 실비변상적 급여로 제외"})
            if 과세 > 0:
                if 정기 is None:
                    _모호(k, "실비 정산이 아닌 여비(과세분) — 매월 정기 지급 수당인지(regular_monthly) 입력 필요")
                elif 정기:
                    _포함(i, {"kind": k, "금액": 과세, "사유": "실비 정산 아닌 정액 여비, 매월 정기 지급 — 포함"})
                else:
                    제외.append({"kind": k, "금액": 과세, "사유": "부정기 지급 — 제외"})
        elif k in ("사택제공이익", "주택자금대여이익", "단체보험료"):
            나머지 = amount
            if 비과세 > 0 and 복리후생_제외:
                제외.append({"kind": k, "금액": 비과세, "사유": "영 제17조의4 복리후생적 급여 — 제외(영 제17조① 후단, 2021.2.17 개정분)"})
                나머지 -= 비과세
            if p.get("비과세_성격") == "근로소득 아님":
                제외.append({"kind": k, "금액": 나머지, "사유": "근로소득 아님(영 제38조① 단서) — 급여 총액에 넣지 않음"})
                나머지 = 0
            if 나머지 > 0:
                if 정기 is None:
                    근거문 = "" if 복리후생_제외 else f"({year}년 영 제17조①에는 복리후생적 급여 제외 문구 없음 — 2021.2.17 개정으로 추가) "
                    _모호(k, f"{나머지:,}원 {근거문}— 매월 정기적으로 받는 급여인지(regular_monthly) 입력 필요")
                elif 정기:
                    _포함(i, {"kind": k, "금액": 나머지, "사유": "매월 정기적으로 받는 급여 — 포함"})
                else:
                    제외.append({"kind": k, "금액": 나머지, "사유": "부정기 — 제외"})
        else:
            # 직무발명보상금·학자금·출산 급여 등 — 지급 형태가 항목 이름만으로 정해지지 않음
            if 정기 is None:
                _모호(k, "매월 정기 지급(월정액급여 포함)인지 부정기 지급(제외)인지 알 수 없음 — regular_monthly(true/false) 입력 필요")
            elif 정기:
                _포함(i, {"kind": k, "금액": amount, "사유": "매월 정기 지급 — 포함"})
            else:
                제외.append({"kind": k, "금액": amount, "사유": "부정기적인 급여 — 제외(영 제17조① 후단 괄호)"})

    if 모호:
        필요.setdefault("연장근로수당", []).append("monthly_regular_wage")
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"연장근로수당: monthly_regular_wage가 없어 월정액급여를 항목으로 산정하려 했으나 판단할 수 없는 항목이 있음 — {m}"
                         for m in 모호],
                "필요 입력": 필요}

    포함합 = sum(x["금액"] for x in 포함)
    월정액 = 포함합 // 근무월수
    산식 = (f"월정액급여 = (" + " + ".join(f"{x['kind']} {x['금액']:,}" for x in 포함) +
            f") ÷ {근무월수}개월 = {포함합:,} ÷ {근무월수} = {월정액:,}원 ({월수_출처})")
    return {"월정액급여": 월정액, "포함_합계": 포함합, "근무월수": 근무월수, "포함": 포함, "제외": 제외, "산식": 산식,
            "포함_i": 포함_i, "월수_출처": 월수_출처}


def earned_income_gross_pay_impl(year, items) -> dict:
    """server.earned_income_gross_pay의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok, _validate_items, _specs_from_vocab   # 순환 import 회피 — 호출 시점에 가져옴

    # ── 1. vocab 기반 허용값 검증 ──
    _v = _validate_items(items, "kind", _specs_from_vocab("earned_income_gross_pay", "kind"))
    if _v: return _v

    # ── 2. 전적 월한도 항목 중복 체크 ──
    월한도_건수: dict[str, int] = {}
    for it in items:
        k = it.get("kind", "")
        if k in _EGP_월한도_종류:
            월한도_건수[k] = 월한도_건수.get(k, 0) + 1
    for k, cnt in 월한도_건수.items():
        if cnt > 1:
            # 지급일이 다른 해에 걸쳐 한도가 달라지면(부칙 '지급받는 분부터') 지급일별로 나눠 넣을 수 있음 — 모든 항목에 facts.paid_date, (지급일, 자녀) 서로 다름
            _같은 = [it for it in items if it.get("kind") == k]
            _키 = [((it.get("facts") or {}).get("paid_date"), (it.get("facts") or {}).get("child")) for it in _같은]
            if all(pd not in (None, "") for pd, _c in _키) and len(set(_키)) == len(_키):
                continue
        if cnt > 1 and k == "출산·보육수당" and vocab.rule(k, year).get("보육_자녀1명당"):
            # 2026~ 보육수당은 자녀 1명당 월 20만원(제12조3호머목2) — 자녀별 항목(facts.child 서로 다름)이면 허용
            _보육 = [it for it in items if it.get("kind") == k]
            _자녀 = [(it.get("facts") or {}).get("child") for it in _보육]
            if all((it.get("facts") or {}).get("purpose") == "보육" for it in _보육) \
                    and all(c not in (None, "") for c in _자녀) and len(set(_자녀)) == len(_자녀):
                continue
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"같은 kind '{k}'가 {cnt}번 입력됨 — {year}년 보육수당은 자녀 1명당 월 한도이므로 "
                             "자녀별로 나눌 때는 모든 항목을 purpose='보육'으로 하고 facts.child(자녀 이름)를 서로 다르게 넣거나, "
                             "한 항목에 child_ages(과세기간 개시일 기준 자녀 나이 목록)를 넣으세요"],
                    "필요 입력": {k: ["amount", "months", "purpose", "child", "child_age"]}}
        if cnt > 1:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"같은 kind '{k}'가 {cnt}번 입력됨 — 월 한도는 한 항목으로 합쳐 입력하세요"],
                    "필요 입력": {k: ["amount", "months", "meal_provided" if k == "식사대" else
                                       "vehicle" if k == "자가운전보조금" else "purpose"]}}

    # ── 3. 필요 사실 누락 체크 ──
    # facts 자체가 없는 항목({kind, amount}만 있는 경우)은 허용:
    #   · 급여·상여·인정상여: service_year가 없어도 귀속연도=year로 계산
    #   · 단체보험료·사회보험료_본인부담분_회사대납·사회보험료_사용자부담분: facts 불필요
    #   · 그 외 kinds는 필요한 facts가 빠지면 필요 입력 error
    누락: dict[str, list[str]] = {}
    for it in items:
        k = it.get("kind", "")
        사실과있음 = bool(it.get("facts"))   # facts 키 자체가 없거나 빈 dict면 False
        facts = it.get("facts", {}) or {}
        for field, label in (("paid_date", "지급일"), ("resolution_date", "결의일"),
                             ("child_born_on", "출생일"), ("settlement_date", "정산일")):
            value = facts.get(field) if isinstance(facts, dict) else None
            if _chk.is_impossible_ymd(value, allow_time=False):
                return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"{k}: facts.{field}={value!r} — {label} YYYY-MM-DD"],
                        "필요 입력": {k: [field]}}
        필요 = _EGP_KIND_필요사실.get(k, ["amount"])
        빠진 = []
        for f in 필요:
            if f == "amount":
                if it.get("amount") in (None, ""):
                    빠진.append("amount")
            elif 사실과있음 and (f not in facts or facts.get(f) in (None, "", [])):
                빠진.append(f)
        if 빠진:
            누락[k] = 빠진
    if 누락:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"항목 kind='{k}': 필요 사실 {빠진} 누락" for k, 빠진 in 누락.items()],
                "필요 입력": 누락}

    # ── 4. 항목별 판정 ──
    항목별: list[dict] = []
    월정액_식: dict | None = None   # 연장근로수당 비과세 판정에 월정액급여를 산정했으면 계산식용 정보
    제외_항목: list[dict] = []
    총급여액 = 0
    비과세_합계 = 0
    근로소득_아님_합계 = 0
    직무발명보상금_비과세_사용액 = 0
    산식_목록: list[str] = []
    근거_목록: list[list[str]] = []
    판단_목록: list[dict] = []
    지급일_주의: list[str] = []
    # 연장근로수당은 월정액급여를 다른 항목 판정 결과로 산정할 수 있게 맨 뒤에 판정(출력 순서는 입력 순서 유지)
    처리순서 = [i for i, it in enumerate(items) if it.get("kind") != "연장근로수당"] + \
              [i for i, it in enumerate(items) if it.get("kind") == "연장근로수당"]
    판정_idx: dict[int, dict] = {}     # 원래 index → 항목별 dict
    제외_idx: dict[int, str] = {}      # 원래 index → 제외 사유

    for _idx in 처리순서:
        it = items[_idx]
        k = it["kind"]
        amount = int(it.get("amount", 0))
        facts = it.get("facts", {}) or {}
        r = vocab.rule(k, year)
        b = vocab.basis(k, year)
        # 지급일 기준 부칙(식사대: 법률 제18975호, 출산·보육: 법률 제19933호·제21221호, 연장근로: 영 제36129호 부칙 제3조) — facts.paid_date
        if k in _EGP_지급일_종류:
            _pd = facts.get("paid_date")
            if _pd not in (None, ""):
                try:
                    _pdd = date.fromisoformat(str(_pd)[:10])
                except ValueError:
                    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"{k}: facts.paid_date={_pd!r} — 지급일 YYYY-MM-DD"],
                            "필요 입력": {k: ["paid_date"]}}
                rp, used = vocab.rule_paid(k, year, _pdd)
                if used and not (k == "출산·보육수당" and facts.get("purpose") != "보육"):
                    r = {**r, **{kk: rp.get(kk) for kk in _EGP_지급일_종류[k]}}
                    b = vocab.basis(k, _pdd.year)
                    지급일_주의.append(f"{k} {amount:,}원: 귀속연도 {year}년이지만 지급일 {_pdd} — 부칙이 지급받는 분 기준이라 {_pdd.year}년 한도 적용"
                                    "(원천징수시기 특례 소득세법 제135조의 지급 의제일이 아니라 실제 지급일로 보는지는 근거 없음(국세법령정보시스템 검색 '비과세 지급받는 분부터 적용 원천징수시기 특례 지급시기 의제' 등 2026-11-15, 해당 문서 없음), 서면질의 필요. 귀속연도 한도로 보면 year를 그대로 두고 paid_date를 빼고 계산해 비교)")
                elif _pdd.year != year and k == "출산·보육수당" and facts.get("purpose") != "보육" and vocab.rule_paid(k, year, _pdd)[1]:
                    지급일_주의.append(f"{k}(출산) {amount:,}원: 지급일 {_pdd} — 출산 급여 비과세는 지급일·신고 시기별 부칙이 달라 귀속연도 {year}년 규정으로만 계산함, 확인 필요")
            elif year in _EGP_지급일_경계.get(k, ()) and not (k == "출산·보육수당" and facts.get("purpose") != "보육") \
                    and not (k == "연장근로수당" and not facts.get("eligible_occupation")):
                지급일_주의.append(f"{k}: {year}년분 중 {year + 1}년에 지급한 금액(예: 12월분을 다음 해 1월 지급)이 있으면 facts.paid_date(지급일)로 항목을 나눠 넣으세요 — "
                                f"부칙이 지급받는 분 기준이라 그 금액은 {year + 1}년 한도 적용. 원천징수시기 특례(소득세법 제135조)의 지급 의제일이 아니라 실제 지급일로 보는지는 근거 없음(국세법령정보시스템 검색 '비과세 지급받는 분부터 적용 원천징수시기 특례 지급시기 의제' 등 2026-11-15, 해당 문서 없음), 서면질의 필요. 귀속연도 한도로 보면 year를 그대로 두고 paid_date를 빼고 계산해 비교")
        과세액 = amount
        비과세액 = 0
        비과세_성격 = ""
        사유 = ""

        # ── 귀속시기 확인 (제외 판정) ──
        if k in ("급여", "상여"):
            sy = facts.get("service_year")
            if sy is not None and int(sy) != year:
                제외_항목.append({"kind": k, "금액": amount, "사유": f"{int(sy)}년 귀속(근로 제공 연도) — {year}년 총급여에서 제외",
                                  "근거": b})
                제외_idx[_idx] = 제외_항목[-1]["사유"]; continue
        elif k == "잉여금처분상여":
            rd = facts.get("resolution_date")
            if rd:
                if _chk.is_impossible_ymd(str(rd)):
                    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"{k}: facts.resolution_date={rd!r} — 결의일 YYYY-MM-DD"],
                            "필요 입력": {k: ["resolution_date"]}}
                결의연도 = int(str(rd)[:4])
                if 결의연도 != year:
                    제외_항목.append({"kind": k, "금액": amount, "사유": f"{결의연도}년 귀속(잉여금처분결의일) — {year}년 총급여에서 제외",
                                      "근거": b})
                    제외_idx[_idx] = 제외_항목[-1]["사유"]; continue
        elif k == "인정상여":
            sy = facts.get("service_year")
            if sy is not None and int(sy) != year:
                제외_항목.append({"kind": k, "금액": amount, "사유": f"{int(sy)}년 귀속(근로 제공 사업연도) — {year}년 총급여에서 제외",
                                  "근거": b})
                제외_idx[_idx] = 제외_항목[-1]["사유"]; continue

        # ── 항목별 과세·비과세 판정 ──
        if k == "식사대":
            months = int(facts.get("months", 0))
            meal_provided = facts.get("meal_provided", False)
            월한도 = r["월한도"]
            if meal_provided:
                비과세액 = 0
                과세액 = amount
                사유 = "현물 식사 별도 제공 — 식사대 전액 과세(영 제17조의2 2호 단서)"
                비과세_성격 = "과세(현물 식사 제공)"
            else:
                비과세액 = min(amount, 월한도 * months)
                과세액 = amount - 비과세액
                사유 = f"월 {월한도:,}원 × {months}개월 = {월한도 * months:,}원 이내 비과세"
                비과세_성격 = "월한도비과세"
            if 비과세액 > 0:
                산식_목록.append(f"{k}: min({amount:,}, {월한도:,}×{months}) = {비과세액:,}원 비과세, 과세 {과세액:,}원")

        elif k == "자가운전보조금":
            months = int(facts.get("months", 0))
            vehicle = facts.get("vehicle", "기타")
            business_use = facts.get("business_use", False)
            actual_travel = facts.get("actual_travel_reimbursed", False)
            월한도 = r["월한도"]
            차량요건 = r.get("차량요건", [])
            비과세_대상 = (vehicle in 차량요건) and bool(business_use) and not actual_travel
            if 비과세_대상:
                비과세액 = min(amount, 월한도 * months)
                과세액 = amount - 비과세액
                사유 = f"본인 소유·임차 차량 업무 사용, 실제 여비 별도 수령 없음 — 월 {월한도:,}원 × {months}개월 이내 비과세(영 제12조 3호)"
                비과세_성격 = "월한도비과세"
            else:
                과세액 = amount
                비과세액 = 0
                if vehicle not in 차량요건:
                    사유 = f"차량 요건 미충족(차량: {vehicle}, 허용: {차량요건}) — 전액 과세"
                elif not business_use:
                    사유 = "업무 사용 아님 — 전액 과세"
                else:
                    사유 = "실제 여비 별도 수령 — 전액 과세"
                비과세_성격 = "과세(요건 미충족)"
            if 비과세액 > 0:
                산식_목록.append(f"{k}: min({amount:,}, {월한도:,}×{months}) = {비과세액:,}원 비과세, 과세 {과세액:,}원")

        elif k == "출산·보육수당":
            purpose = facts.get("purpose", "")
            months = int(facts.get("months", 0))
            child_age = facts.get("child_age")
            within_2y = facts.get("within_2y_of_birth", False)
            payment_count = facts.get("payment_count", 0)
            related_party = facts.get("related_party", False)
            월한도 = r["월한도"]
            출산전액 = r.get("출산전액비과세", False)

            if purpose == "보육":
                # 자녀 나이는 과세기간 개시일(1/1) 현재 만 나이 — "6세 이하"(제12조3호머목2)
                자녀1명당 = bool(r.get("보육_자녀1명당"))   # 2026~ 자녀 1명당 월 20만원, 2025년까지 근로자 1인당
                child_ages = facts.get("child_ages")
                if child_ages:
                    대상자녀수 = sum(1 for a in child_ages if int(a) <= 6)
                elif facts.get("child_count") is not None:
                    대상자녀수 = int(facts["child_count"])
                else:
                    대상자녀수 = 0 if (child_age is not None and int(child_age) > 6) else 1
                if 대상자녀수 == 0:
                    과세액 = amount; 비과세액 = 0
                    _나이 = child_ages if child_ages else f"{int(child_age)}세"
                    사유 = f"자녀 나이 {_나이}(과세기간 개시일 기준) — 6세 이하 아님, 전액 과세"
                    비과세_성격 = "과세(연령 초과)"
                else:
                    배수 = 대상자녀수 if 자녀1명당 else 1
                    월한도 = 월한도 * 배수
                    비과세액 = min(amount, 월한도 * months)
                    과세액 = amount - 비과세액
                    if 자녀1명당:
                        사유 = (f"6세 이하 자녀 {대상자녀수}명 보육 — 자녀 1명당 월 {r['월한도']:,}원 × {대상자녀수}명 × "
                                f"{months}개월 이내 비과세({year}년~ 제12조3호머목2)"
                                + (" — 2027.1.1. 이후 지급분부터 위탁아동(제50조제1항제3호마목) 포함" if income_value("income.foster_care", year) else ""))
                    else:
                        사유 = f"6세 이하 자녀 보육 — 월 {월한도:,}원 × {months}개월 이내 비과세"
                        if 대상자녀수 > 1:
                            사유 += f"({year}년은 자녀 수와 관계없이 근로자 1인당 월 한도 — 자녀 1명당 한도는 2026년부터)"
                    비과세_성격 = "월한도비과세"
            elif purpose == "출산":
                # 2024년 지급분은 2021.1.1. 이후 출생 자녀면 '출생일 이후 2년 이내'가 아니어도 대상(제12조3호머목1) 괄호)
                _born = str(facts.get("child_born_on") or "")[:10]
                if _chk.is_impossible_ymd(_born):
                    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"{k}: facts.child_born_on={_born!r} — 출생일 YYYY-MM-DD"],
                            "필요 입력": {k: ["child_born_on"]}}
                출생기준일 = income_value("income.birth_cutoff", year)
                특례_2024 = 출생기준일 is not None and _born >= 출생기준일
                출산규정 = income_value("income.birth_exemption", year)
                # 2027.1.1. 이후 지급받는 분: '출산 전 임신기간과 해당 자녀의 출생일부터 2년까지의 기간 중'(법률 제22151호, 부칙 제2조제2항)
                _지급연도 = year
                if facts.get("paid_date") not in (None, ""):
                    try:
                        _지급연도 = date.fromisoformat(str(facts["paid_date"])[:10]).year
                    except ValueError:
                        pass
                임신기간 = bool(facts.get("during_pregnancy")) and income_value("income.pregnancy", _지급연도)      # 부칙: 귀속연도가 아니라 지급받는 날 기준
                if facts.get("during_pregnancy") and not 임신기간:
                    지급일_주의.append("출산·보육수당(출산): 출산 전 임신기간에 받은 급여의 전액 비과세는 2027.1.1. 이후 지급받는 분부터(법률 제22151호 부칙 제2조제2항) — "
                                    "그 전 지급분은 출생일 이후 2년 이내 요건으로만 판정")
                기간요건 = bool(within_2y) or 특례_2024 or 임신기간
                if 출산규정 and 출산전액 and 기간요건 and payment_count <= r.get("출산지급횟수한도", 2) and not related_party:
                    비과세액 = amount; 과세액 = 0
                    _기간 = ("출생 후 2년 이내" if within_2y else "출산 전 임신기간 중" if 임신기간 else f"2021.1.1. 이후 출생 자녀({_born})에 대해 2024년에 지급받은")
                    if 임신기간 and not within_2y:
                        지급일_주의.append("출산·보육수당(출산): 임신기간 지급분 — 법 제12조제3호머목1)은 2027.1.1. 이후 지급분부터 임신기간을 포함하나, "
                                        "시행령 제17조의2제2항(두 차례 계산 방법)은 대조일(2026-12-24) 현재 '출생일 이후 2년 이내에 첫 번째와 두 번째'로 남아 있음 — "
                                        "임신기간 지급분을 횟수에 어떻게 세는지는 시행령 개정 뒤 확인(입력한 payment_count 기준으로 계산함)")
                    사유 = (f"{_기간} {int(payment_count)}번째 출산 급여 — 전액 비과세"
                            "(특수관계자 제외, 법 제12조3호머목1)·영 제17조의2)")
                    비과세_성격 = "출산전액비과세"
                    if 출산규정 == "전액·월한도":
                        지급일_주의.append("출산·보육수당(출산): 출산 급여 전액 비과세(제12조제3호머목1))는 법률 제20615호 부칙상 2025.1.1. 이후 확정신고·연말정산하는 분부터 — "
                                        "2024년 중 중도퇴사 연말정산에서 반영하지 못했으면 종합소득세 확정신고로 반영")
                elif 출산규정 == "전액":
                    # 2025.1.1. 이후 지급분: 머목은 1) 출산 급여 전액, 2) 6세 이하 자녀 보육 급여 월 한도뿐 — 요건을 못 갖춘 출산 급여에는 월 한도 없음
                    비과세액 = 0; 과세액 = amount
                    _미충족 = ("사용자와 특수관계" if related_party else
                              ("출산 전 임신기간·출생일부터 2년까지의 기간이 아님" if income_value("income.pregnancy", _지급연도) else "출생일 이후 2년 이내가 아님") if not 기간요건 else
                              f"사용자별 {int(payment_count)}번째 지급(두 번째까지만)")
                    사유 = (f"출산 급여 전액 비과세 요건 미충족({_미충족}) — 전액 과세. {year}년 제12조3호머목은 1) 출산 급여 전액과 "
                            "2) 6세 이하 자녀 보육 급여 월 한도만 두므로, 보육과 관련해 받은 급여면 purpose='보육'으로 입력")
                    비과세_성격 = "과세(요건 미충족)"
                else:
                    비과세액 = min(amount, 월한도 * months)
                    과세액 = amount - 비과세액
                    사유 = (f"출산 급여 — 월 {월한도:,}원 × {months}개월 이내 비과세"
                            + ("(2024년 지급분 전액 비과세 요건 미충족 — 종전 머목 월 한도 적용. 2021.1.1. 이후 출생 자녀면 child_born_on 입력)"
                               if 출산규정 == "전액·월한도" else "(2023년까지 출산·보육 월 한도)"))
                    비과세_성격 = "월한도비과세"
            else:
                비과세액 = min(amount, 월한도 * months)
                과세액 = amount - 비과세액
                사유 = f"출산·보육수당 — 월 {월한도:,}원 × {months}개월 이내 비과세"
                비과세_성격 = "월한도비과세"
            if 비과세액 > 0:
                산식_목록.append(f"{k}: min({amount:,}, {월한도:,}×{months}) = {비과세액:,}원 비과세, 과세 {과세액:,}원")

        elif k == "직무발명보상금":
            retired = facts.get("retired", False)
            related_party = facts.get("related_party", False)
            연한도 = r.get("연한도", 0)
            특수관계제외 = r.get("특수관계제외", False)

            if income_value("income.invention_other", year):
                제외_항목.append({"kind": k, "금액": amount, "사유": "기타소득(2016년까지는 근로소득 범위 밖 — 소득세법 제20조 2016 시행본에 직무발명보상금 없음)",
                                  "근거": b})
                제외_idx[_idx] = 제외_항목[-1]["사유"]; continue
            if retired:
                제외_항목.append({"kind": k, "금액": amount, "사유": "기타소득(퇴직 후 수령 — 발명진흥법 직무발명보상금, 소득세법 제21조 22호의2)",
                                  "근거": b})
                제외_idx[_idx] = 제외_항목[-1]["사유"]; continue
            if income_value("income.invention_related", year) and 특수관계제외 and related_party:
                과세액 = amount; 비과세액 = 0
                사유 = "2024년부터 사용자등과 특수관계자는 비과세 제외(영 제17조의3 ②)"
                비과세_성격 = "과세(특수관계)"
            else:
                비과세액 = min(amount, 연한도)
                과세액 = amount - 비과세액
                직무발명보상금_비과세_사용액 += 비과세액
                사유 = f"재직 중 직무발명보상금 — 연 {연한도:,}원 이내 비과세(영 제17조의3)"
                비과세_성격 = "연한도비과세"

        elif k == "연장근로수당":
            eligible = facts.get("eligible_occupation", False)
            mine_or_daily = facts.get("mine_or_daily", False)
            if eligible:
                mrw = facts.get("monthly_regular_wage")
                pYG = facts.get("prior_year_gross")
                if pYG is None:
                    # 직전 과세기간 총급여액은 이번 호출 항목으로 알 수 없음 — 항상 입력 필요
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": ["연장근로수당: eligible_occupation=True이나 직전연도 총급여(prior_year_gross) 누락"
                                     + ("" if mrw is not None else " — 월정액급여는 monthly_regular_wage가 없으면 같은 호출의 항목으로 산정")],
                            "필요 입력": {"연장근로수당": ["prior_year_gross"] + (
                                ["monthly_regular_wage"] if mrw is None and not any(x.get("kind") == "급여" for x in items) else [])}}
                월정액한도 = r["월정액급여한도"]
                총급여한도 = r["직전연도총급여한도"]
                월정액_초과 = None
                월정액_산정됨 = mrw is None
                if mrw is None:
                    # 영 제17조① 후단 정의대로 같은 호출의 다른 항목으로 월정액급여 산정
                    산정 = _egp_월정액급여_산정(year, items, 판정_idx, 제외_idx, _idx)
                    if "error" in 산정:
                        return 산정
                    mrw = 산정["월정액급여"]
                    월정액_초과 = 산정["포함_합계"] > 월정액한도 * 산정["근무월수"]   # 원 단위 절사 전 비교
                    월정액_식 = {"idx": _idx, "산정": 산정, "월정액한도": 월정액한도, "총급여한도": 총급여한도,
                               "직전": int(pYG), "광산일용": bool(mine_or_daily), "연한도": r.get("연한도", 0), "지급액": amount}
                    산식_목록.append(산정["산식"])
                    판단_목록.append({"항목": "월정액급여 산정(영 제17조① 후단)",
                                     "결론": f"월정액급여 {mrw:,}원 — {'한도 ' + format(월정액한도, ',') + '원 초과' if 월정액_초과 else '한도 ' + format(월정액한도, ',') + '원 이하'}",
                                     "포함": 산정["포함"], "제외": 산정["제외"], "산식": 산정["산식"],
                                     "근거": "소득세법 시행령 제17조① 후단(상여 등 부정기 급여·영 제12조 실비변상적 급여"
                                             + ("·영 제17조의4 복리후생적 급여" if income_value("income.welfare_exclusion", year) else "")
                                             + " 제외, 연장·야간·휴일근로 급여 차감)",
                                     "주의": "연간 금액을 근무월수로 나눈 평균 — 달마다 월정액급여가 달라 한도를 넘는 달이 있으면 monthly_regular_wage로 그 달 금액을 직접 입력"})
                if 월정액_초과 is None:
                    월정액_초과 = int(mrw) > 월정액한도
                if 월정액_초과 or int(pYG) > 총급여한도:
                    과세액 = amount; 비과세액 = 0
                    사유 = f"월정액급여 {int(mrw):,}원 > {월정액한도:,}원 또는 직전연도 총급여 {int(pYG):,}원 > {총급여한도:,}원 — 비과세 요건 미충족(영 제17조①)"
                    비과세_성격 = "과세(요건 미충족)"
                elif mine_or_daily:
                    비과세액 = amount; 과세액 = 0
                    사유 = "광산·일용근로자 — 연장근로수당 전액 비과세(영 제17조② 1호)"
                    비과세_성격 = "연한도비과세(전액)"
                else:
                    연한도 = r["연한도"]
                    비과세액 = min(amount, 연한도)
                    과세액 = amount - 비과세액
                    사유 = f"생산직 등 요건 충족 — 연 {연한도:,}원 이내 비과세(영 제17조② 1호)"
                    비과세_성격 = "연한도비과세"
                if 월정액_산정됨:
                    사유 += f" [월정액급여 {int(mrw):,}원은 같은 입력 항목으로 산정 — 판단 참고]"
            else:
                과세액 = amount; 비과세액 = 0
                사유 = "생산직 등 요건 미해당 — 전액 과세"
                비과세_성격 = "과세(비대상)"

        elif k == "사택제공이익":
            position = facts.get("position", "")
            비과세대상 = r.get("비과세대상", [])
            비과세성격_v = r.get("비과세성격", "비과세")
            if position in 비과세대상:
                if 비과세성격_v == "근로소득 아님":
                    # 2016~2020년: 사택제공이익은 비과세 금액이나 비과세_합계가 아닌 근로소득_아님_합계에 산입
                    과세액 = 0; 비과세액 = 0
                    사유 = f"비과세 대상({position}) — 사택 제공 이익 근로소득에서 제외(비과세 성격: 근로소득 아님, 영 제38조①6호 단서)"
                    비과세_성격 = 비과세성격_v
                else:
                    비과세액 = amount; 과세액 = 0
                    사유 = f"비과세 대상({position}) — 사택 제공 이익 비과세(영 제38조①6호, 영 제17조의4 1호)"
                    비과세_성격 = 비과세성격_v
            else:
                과세액 = amount; 비과세액 = 0
                사유 = f"비과세 대상 아님({position}) — 전액 과세"
                비과세_성격 = "과세(비대상)"

        elif k == "주택자금대여이익":
            sme = facts.get("sme", False)
            related_party = facts.get("related_party", False)
            중소기업제외 = r.get("중소기업제외", False)
            특수관계제외 = r.get("특수관계제외", False)
            비과세성격_v = r.get("비과세성격", "근로소득 아님")
            if not sme or not 중소기업제외:
                # sme=False: 중소기업 종업원 아님 → 전액 과세
                # 중소기업제외=False(2016~2019): 중소기업 종업원이라도 예외 없음 → 전액 과세
                과세액 = amount; 비과세액 = 0
                사유 = "중소기업 종업원 아님 또는 해당 연도 중소기업 예외 없음 — 주택자금 대여이익 전액 과세(영 제38조①7호)"
                비과세_성격 = "과세(비대상)"
            elif income_value("income.loan_related", year) and 특수관계제외 and related_party:
                # 영 제34265호 부칙 제4조①: 제17조의4제2호 단서는 이 영 시행(2024.2.29.) 이후 발생하는 소득부터 — 그 전 발생분은 종전대로 비과세
                기준일 = str(r.get("특수관계제외_발생기준일") or "")
                전_발생 = facts.get("accrued_before_20240229")
                if 기준일[:4] == str(year) and 전_발생 not in (None, ""):
                    전_발생 = min(int(전_발생), amount)
                    비과세액 = 전_발생; 과세액 = amount - 전_발생
                    사유 = (f"특수관계자(지배주주등·친족) — 2024.2.28.까지 발생분 {전_발생:,}원은 종전대로 비과세, 2024.2.29. 이후 발생분 {과세액:,}원은 과세"
                            "(영 제17조의4 2호 단서, 영 제34265호 부칙 제4조①: 시행 이후 발생 소득부터)")
                    비과세_성격 = "일부 비과세(특수관계 — 발생일 경계)"
                else:
                    과세액 = amount; 비과세액 = 0
                    사유 = "2024년부터 중소기업 종업원이라도 특수관계자(지배주주등·친족)는 비과세 제외 — 전액 과세(영 제17조의4 2호 단서, 부칙 2024.2.29)"
                    비과세_성격 = "과세(특수관계)"
                    if 기준일[:4] == str(year):
                        지급일_주의.append("주택자금대여이익: 특수관계자 비과세 제외는 2024.2.29. 이후 발생 소득부터(영 제34265호 부칙 제4조①) — "
                                        "2024.2.28.까지 발생한 대여이익이 있으면 facts.accrued_before_20240229(그 금액)를 넣어 비과세로 나눠 계산")
            else:
                if 비과세성격_v == "근로소득 아님":
                    # 2020년: 중소기업 종업원 주택자금 대여이익은 근로소득에서 제외(비과세 금액 아님)
                    과세액 = 0; 비과세액 = 0
                    사유 = "중소기업 종업원 주택자금 대여이익 — 근로소득에서 제외(비과세 성격: 근로소득 아님, 영 제38조①7호 단서)"
                    비과세_성격 = 비과세성격_v
                else:
                    비과세액 = amount; 과세액 = 0
                    사유 = "중소기업 종업원 주택자금 대여이익 — 비과세(영 제38조①7호 단서, 영 제17조의4 2호)"
                    비과세_성격 = 비과세성격_v

        elif k == "단체보험료":
            연한도 = r["연한도"]
            비과세액 = min(amount, 연한도)
            과세액 = amount - 비과세액
            사유 = f"단체순수보장성·환급부보장성 보험료 — 연 {연한도:,}원 이내 비과세(영 제38조①12호, 영 제17조의4 3호가목)"
            비과세_성격 = "연한도비과세"

        elif k == "학자금":
            beneficiary = facts.get("beneficiary", "")
            if beneficiary == "본인":
                req = facts.get("requirements_met", False)
                if req:
                    비과세액 = amount; 과세액 = 0
                    사유 = "근로자 본인 학자금 — 업무관련·지급기준·반납조건 3요건 충족, 비과세(영 제11조, 법 제12조3호아목)"
                    비과세_성격 = "요건비과세"
                else:
                    과세액 = amount; 비과세액 = 0
                    사유 = "근로자 본인 학자금이나 3요건(업무관련·지급기준·반납조건) 미충족 — 전액 과세"
                    비과세_성격 = "과세(요건 미충족)"
            else:
                과세액 = amount; 비과세액 = 0
                사유 = "가족(자녀 등) 학자금 — 전액 과세(영 제11조, 법 제12조3호아목)"
                비과세_성격 = "과세(가족 학자금)"

        elif k == "실비변상여비":
            actual_cost = facts.get("actual_cost")
            if actual_cost is None:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": ["실비변상여비: actual_cost(실비 정산 여부, true/false) 누락"],
                        "필요 입력": {"실비변상여비": ["actual_cost"]}}
            if not isinstance(actual_cost, bool):
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": ["실비변상여비: actual_cost는 실비 정산 여부(true/false)여야 함 — 숫자가 입력됨"],
                        "필요 입력": {"실비변상여비": ["actual_cost"]}}
            if actual_cost:
                비과세액 = amount; 과세액 = 0
                사유 = "실비변상 실제 비용 정산 지급 — 전액 비과세(영 제12조 3호, 법 제12조3호자목)"
                비과세_성격 = "요건비과세"
            else:
                과세액 = amount; 비과세액 = 0
                사유 = "실비변상 실제 비용 정산 미지급 — 전액 과세(영 제12조 3호, 법 제12조3호자목)"
                비과세_성격 = "과세"

        elif k == "사회보험료_본인부담분_회사대납":
            과세액 = amount; 비과세액 = 0
            사유 = "근로자 본인 부담 사회보험료 회사 대납 — 근로소득 과세(법 제20조①1호, 법 제12조3호너목 단서)"
            비과세_성격 = "과세"

        elif k == "사회보험료_사용자부담분":
            비과세액 = amount; 과세액 = 0
            사유 = "사용자 부담 사회보험료 — 근로소득 아님(법 제12조3호너목)"
            비과세_성격 = "비과세"

        else:
            # 기타 과세 항목 (급여, 상여, 잉여금처분상여, 인정상여)
            과세액 = amount; 비과세액 = 0
            사유 = "과세 근로소득"
            비과세_성격 = "과세"

        # 항목별 kind는 vocab 정식 이름(별칭이 입력됐어도 정식 이름으로 출력)
        정식_kind = vocab.resolve(k)["이름"]

        항목별.append({
            "kind": 정식_kind,
            "금액": amount,
            "과세액": 과세액,
            "비과세액": 비과세액,
            "비과세_성격": 비과세_성격,
            "근거": b,
            "사유": 사유,
        })
        판정_idx[_idx] = 항목별[-1]
        총급여액 += 과세액
        비과세_합계 += 비과세액

        # 근로소득 아님 항목 집계: vocab 판단.비과세성격이 "근로소득 아님"인 항목만
        # 사택제공이익(2016~2020)·주택자금대여이익(2020) 등. 사회보험료_사용자부담분은
        #   vocab 판단.비과세성격 필드가 없고 판단.구분="비과세" → 비과세_합계에만 포함.
        if r.get("비과세성격") == "근로소득 아님":
            근로소득_아님_합계 += amount

    # 출력 순서는 입력 순서대로(연장근로수당을 뒤에서 판정했어도)
    _순번 = {id(v): i for i, v in 판정_idx.items()}
    항목별.sort(key=lambda x: _순번.get(id(x), 0))

    # ── 5. 근로소득공제·근로소득금액 ──
    근로소득공제 = I.earned_deduction(총급여액, min(year, 2026))      # 제47조는 2027.1.1. 시행본에서 그대로 — 2026 표(연도표는 늘리지 않음)
    근로소득금액 = 총급여액 - 근로소득공제

    if 직무발명보상금_비과세_사용액 > 0:
        산식_목록.append(f"직무발명보상금 비과세 사용액: {직무발명보상금_비과세_사용액:,}원 (기타소득 비과세 한도 공유용, 영 제18조②)")
    산식_목록.append(f"총급여액 = Σ 과세액 = {총급여액:,}원")
    산식_목록.append(f"근로소득공제 = earned_deduction({총급여액:,}원, {year}) = {근로소득공제:,}원 (소득세법 제47조①)")
    산식_목록.append(f"근로소득금액 = 총급여액 {총급여액:,}원 − 근로소득공제 {근로소득공제:,}원 = {근로소득금액:,}원")

    근거_목록.extend(b for _, _, b in [(it["kind"], it["금액"], it["근거"]) for it in 항목별])

    # ── 계산식 단계 (SPEC_export_workbook_f) ──────────────────────────────
    # 항목별 과세액을 계산식_입력으로 추가
    계산식_입력 = []
    항목식_parts = []
    월정액_단계: list[dict] = []
    연장_entry = 판정_idx.get(월정액_식["idx"]) if 월정액_식 else None
    위치 = {id(item): idx for idx, item in enumerate(항목별, 1)}
    for idx, item in enumerate(항목별, 1):
        과세액 = item["과세액"]
        항목식_parts.append(f"항목{idx}")
        if item is not 연장_entry:
            계산식_입력.append({"이름": f"항목{idx}", "값": 과세액, "설명": f"{item['kind']} 과세액 = {과세액:,}원"})
            continue
        # 연장근로수당: 월정액급여(영 제17조① 후단)를 같은 입력 항목으로 산정 → 비과세 요건 → 과세액까지 식으로
        산정 = 월정액_식["산정"]
        refs = []
        for m, (j, x) in enumerate(zip(산정["포함_i"], 산정["포함"]), 1):
            e = 판정_idx.get(j)
            if e is not None and e is not 연장_entry and e["과세액"] == x["금액"]:
                refs.append(f"항목{위치[id(e)]}")
            else:
                계산식_입력.append({"이름": f"월정액_포함{m}", "값": x["금액"], "설명": f"월정액급여 포함 — {x['kind']}: {x['사유']}"})
                refs.append(f"월정액_포함{m}")
        계산식_입력 += [
            {"이름": "월정액_근무월수", "값": 산정["근무월수"], "설명": f"근무월수 ({산정['월수_출처']})"},
            {"이름": "월정액급여한도", "값": 월정액_식["월정액한도"], "설명": "생산직 등 연장근로수당 비과세 월정액급여 한도(영 제17조①)"},
            {"이름": "직전연도총급여", "값": 월정액_식["직전"], "설명": "직전 과세기간 총급여액(입력)"},
            {"이름": "직전연도총급여한도", "값": 월정액_식["총급여한도"], "설명": "직전 과세기간 총급여액 한도(영 제17조①)"},
            {"이름": "연장근로수당_지급액", "값": 월정액_식["지급액"], "설명": "연장·야간·휴일근로수당 지급액"},
            {"이름": "광산일용여부", "값": 월정액_식["광산일용"], "설명": "광산근로자·일용근로자면 TRUE — 전액 비과세(영 제17조②1호)"},
            {"이름": "연장근로_연한도", "값": 월정액_식["연한도"] or 0, "설명": "연 비과세 한도(영 제17조②1호)"},
        ]
        월정액_단계 += [
            {"이름": "월정액_포함합계", "식": "+".join(refs) if refs else "0*월정액_근무월수", "값": 산정["포함_합계"],
             "설명": "매월 받는 봉급·수당 합계(상여 등 부정기 급여·실비변상적 급여" + ("·복리후생적 급여" if income_value("income.welfare_exclusion", year) else "") + " 제외, 연장근로 급여 차감)"},
            {"이름": "월정액급여", "식": "ROUNDDOWN(월정액_포함합계/월정액_근무월수,0)", "값": 산정["월정액급여"], "설명": "포함 합계 ÷ 근무월수(영 제17조① 후단)"},
            {"이름": "연장근로_비과세", "식": "IF(월정액_포함합계>월정액급여한도*월정액_근무월수,0,IF(직전연도총급여>직전연도총급여한도,0,"
                                           "IF(광산일용여부,연장근로수당_지급액,MIN(연장근로수당_지급액,연장근로_연한도))))",
             "값": item["비과세액"], "설명": "월정액급여·직전연도 총급여 요건 충족 시 연 한도 안에서 비과세(영 제17조①②)"},
            {"이름": f"항목{idx}", "식": "연장근로수당_지급액-연장근로_비과세", "값": 과세액, "설명": f"{item['kind']} 과세액"},
        ]

    # 근로소득공제 구간표 (2016~2026 동일)
    # 500만 이하 70%, 1500만 이하 40%, 4500만 이하 15%, 1억 이하 5%, 초과 2%
    # 2020년부터 한도 2,000만
    공제한도 = income_value("income.earned_cap", year)

    if len(항목식_parts) > 0:
        총급여_식 = "+".join(항목식_parts)
    else:
        총급여_식 = "0"

    # 근로소득공제 식 (중첩 IF)
    공제_식 = (
        f"IF(총급여액<=5000000,총급여액*0.7,"
        f"IF(총급여액<=15000000,5000000*0.7+(총급여액-5000000)*0.4,"
        f"IF(총급여액<=45000000,5000000*0.7+10000000*0.4+(총급여액-15000000)*0.15,"
        f"IF(총급여액<=100000000,5000000*0.7+10000000*0.4+30000000*0.15+(총급여액-45000000)*0.05,"
        f"5000000*0.7+10000000*0.4+30000000*0.15+55000000*0.05+(총급여액-100000000)*0.02))))"
    )
    if 공제한도 is not None:
        공제_식 = f"MIN({공제_식},{공제한도})"

    계산식 = 월정액_단계 + [
        {"이름": "총급여액", "식": 총급여_식, "값": 총급여액,
         "설명": f"총급여액 = Σ 항목별 과세액 = {총급여액:,}원 (비과세 판정 후 금액 합계)"},
        {"이름": "근로소득공제", "식": 공제_식, "값": 근로소득공제,
         "설명": f"근로소득공제 = 구간별 공제율 적용 (500만↓70%, 1500만↓40%, 4500만↓15%, 1억↓5%, 초과2%) {'+ 한도 2,000만(2020~)' if 공제한도 is not None else '(한도 없음)'} = {근로소득공제:,}원 (소득세법 제47조①)"},
        {"이름": "근로소득금액", "식": "총급여액-근로소득공제", "값": 근로소득금액,
         "설명": f"근로소득금액 = 총급여액 − 근로소득공제 = {총급여액:,} − {근로소득공제:,} = {근로소득금액:,}원"},
    ]

    return _ok({
        "총급여액": 총급여액,
        "비과세_합계": 비과세_합계,
        "근로소득_아님_합계": 근로소득_아님_합계,
        "근로소득공제": 근로소득공제,
        "근로소득금액": 근로소득금액,
        "직무발명보상금_비과세_사용액": 직무발명보상금_비과세_사용액,
    }, 근거_목록,
       항목별=항목별,
       제외_항목=제외_항목,
       산식=산식_목록,
       계산식_입력=계산식_입력,
       계산식=계산식,
       **({"판단": 판단_목록} if 판단_목록 else {}),
       **({"주의": 지급일_주의} if 지급일_주의 else {}))


def retirement_income_tax_impl(income, years_of_service, retire_year, years_before_2013) -> dict:
    """server.retirement_income_tax의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok   # 순환 import 회피 — 호출 시점에 가져옴
    _chk.int_range("years_of_service", years_of_service, 1, 60, "근속연수(1년 미만의 기간은 1년으로 보아 올려 넣음, 소득세법 제48조① 괄호) ")
    if income < 0:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"income={income:,} — 퇴직소득금액은 음수가 될 수 없음(비과세를 뺀 퇴직급여 합계, 0원 이상). 퇴직급여가 없으면 0을 넣으세요"]}
    if years_before_2013 > years_of_service:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"years_before_2013={years_before_2013} — 근속연수 {years_of_service}년 이내"]}
    if retire_year < rate_years("income_retirement.transition").stop:
        tr = I.retirement_tax_transition(income, years_of_service, retire_year, years_before_2013)
        new, old, share = tr["개정규정"], tr["종전규정"], tr["개정규정_비율"]
        p_new, p_old = int(share * 100), 100 - int(share * 100)
        n, n_pre, n_post = years_of_service, years_before_2013, years_of_service - years_before_2013
        산식 = [
            f"[종전 규정] 퇴직소득공제 = 정률공제 {old['정률공제']:,}(퇴직소득금액의 40%) + 근속연수공제 {old['근속연수공제']:,} (2015.7.1. 시행본 제48조①②)",
            f"[종전 규정] 과세표준 = {income:,} − {old['정률공제'] + old['근속연수공제']:,} = {old['과세표준']:,}원, 연평균과세표준 = ÷ {n} = {old['연평균과세표준']:,}원",
            f"[종전 규정] 2012.12.31. 이전분({n_pre}년) = 연평균과세표준 × 기본세율({retire_year}년 표) × {n_pre} = {old['산출세액_2012이전분']:,}원 (법률 제11611호 부칙 제22조②)",
            f"[종전 규정] 2013.1.1. 이후분({n_post}년) = (연평균과세표준 × 5) × 기본세율 ÷ 5 × {n_post} = {old['산출세액_2013이후분']:,}원 (2015.7.1. 시행본 제55조②)",
            f"[종전 규정] 산출세액 = {old['산출세액']:,}원",
            f"[개정규정] 근속연수공제 {new['근속연수공제']:,} → 환산급여 {new['환산급여']:,} − 환산급여공제 {new['환산급여공제']:,} = 과세표준 {new['과세표준']:,} → 산출세액 {new['산출세액']:,}원 (제48조①·제55조②)",
            f"퇴직소득 산출세액 = 종전 {old['산출세액']:,} × {p_old}% + 개정 {new['산출세액']:,} × {p_new}% = {tr['산출세액']:,}원 ({retire_year}년 퇴직, 법률 제12852호 부칙 제25조)",
        ]
        주의 = ["세액은 원 미만을 한 번만 버림(종전·개정 세액을 분수로 계산해 비율을 곱한 뒤) — 서식 칸마다 원 미만을 버리면 1~2원 차이가 날 수 있음"]
        if not years_before_2013:
            주의.append("2012.12.31. 이전에 입사했으면 years_before_2013(그날까지의 근속연수)을 넣어야 함 — 그 부분은 5배 환산 없이 계산(법률 제11611호 부칙 제22조제2항)")
        return _ok({"퇴직소득세": tr["산출세액"], "종전규정_산출세액": old["산출세액"], "개정규정_산출세액": new["산출세액"],
                    "종전규정_비율": f"{p_old}%", "개정규정_비율": f"{p_new}%", "종전규정": old,
                    "개정규정": {"근속연수공제": new["근속연수공제"], "환산급여": new["환산급여"], "환산급여공제": new["환산급여공제"],
                              "퇴직소득과세표준": new["과세표준"], "환산산출세액": new["환산산출세액"]}},
                   "소득세법 제48조·제55조②, 법률 제12852호(2014.12.23.) 부칙 제25조, 법률 제11611호(2013.1.1.) 부칙 제22조제2항, 시행규칙 별지 제24호서식(2) <개정 2016.3.16.> 작성방법",
                   산식=산식, 주의=주의)
    # 2027년 퇴직: 제48조(근속연수공제·환산급여공제)·제55조(기본세율)가 2027.1.1. 시행본에서 그대로 — 2026년 표로 계산(소득세 연도표는 늘리지 않음)
    st = I.retirement_tax_steps(income, years_of_service, min(retire_year, 2026))
    n = years_of_service
    산식 = [
        f"근속연수공제 = {st['근속연수공제']:,}원 (근속연수 {n}년, 퇴직소득금액 한도 — 소득세법 제48조①1호)",
        f"환산급여 = (퇴직소득금액 {income:,} − 근속연수공제 {st['근속연수공제']:,}) ÷ {n} × 12 = {st['환산급여']:,}원 (제48조①2호)",
        f"환산급여공제 = {st['환산급여공제']:,}원 (제48조①2호 구간표)",
        f"퇴직소득과세표준 = 환산급여 {st['환산급여']:,} − 환산급여공제 {st['환산급여공제']:,} = {st['과세표준']:,}원",
        f"환산산출세액 = 과세표준 {st['과세표준']:,}원 × 기본세율({retire_year}년 표, 제55조①) = {st['환산산출세액']:,}원",
        f"퇴직소득 산출세액 = 환산산출세액 {st['환산산출세액']:,} ÷ 12 × {n} = {st['산출세액']:,}원 (제55조②)",
    ]
    return _ok({"퇴직소득세": st["산출세액"],
                "근속연수공제": st["근속연수공제"],
                "환산급여": st["환산급여"],
                "환산급여공제": st["환산급여공제"],
                "퇴직소득과세표준": st["과세표준"],
                "환산산출세액": st["환산산출세액"]},
               "소득세법 제48조·제55조②" + (" (2022년 이전 퇴직 — 근속연수공제 구표)" if retire_year < rate_rows("income_retirement.service")[1].start else ""),
               산식=산식, **({"대조": [_V27.same("소득세법", "제22조·제48조·제55조(퇴직소득·퇴직소득공제·세율)"), _V27.LIMIT]}
                           if retire_year == _V27.YEAR_2027_START.year else {}))


def executive_retirement_limit_impl(retire_date, retirement_pay, public_pension_lump_sum, nontaxable_retirement, hire_date, months_before_2012, months_2012_2019, months_2020_on, avg_pay_2019, pay_3y_to_2019, avg_pay_final, pay_3y_to_retire, bylaw_amount_2011, method_2011, include_tax, service_years_for_tax) -> dict:
    """server.executive_retirement_limit의 본문(서명·설명은 그쪽 참조)."""
    from .server import _executive_retirement_error, _neg_err, _ok   # 순환 import 회피 — 호출 시점에 가져옴
    neg = _neg_err(
        ("retirement_pay", retirement_pay, "과세대상 법인 퇴직급여"),
        ("public_pension_lump_sum", public_pension_lump_sum, "공적연금 일시금"),
        ("nontaxable_retirement", nontaxable_retirement, "비과세 퇴직소득"),
        ("avg_pay_2019", avg_pay_2019, "연평균환산급여"),
        ("pay_3y_to_2019", pay_3y_to_2019, "소급 총급여"),
        ("avg_pay_final", avg_pay_final, "연평균환산급여"),
        ("pay_3y_to_retire", pay_3y_to_retire, "소급 총급여"),
        ("bylaw_amount_2011", bylaw_amount_2011, "정관·위임 규정에 따른 퇴직 가정액"),
    )
    if neg:
        return {**_executive_retirement_error(neg["문제"][0]), **neg}
    try:
        detail = I.exec_retirement_limit_detail(
            retire_date, retirement_pay, public_pension_lump_sum=public_pension_lump_sum,
            nontaxable_retirement=nontaxable_retirement, hire_date=hire_date,
            months_before_2012=months_before_2012, months_2012_2019=months_2012_2019,
            months_2020_on=months_2020_on, avg_pay_2019=avg_pay_2019,
            pay_3y_to_2019=pay_3y_to_2019, avg_pay_final=avg_pay_final,
            pay_3y_to_retire=pay_3y_to_retire, bylaw_amount_2011=bylaw_amount_2011,
            method_2011=method_2011, include_tax=include_tax, service_years_for_tax=service_years_for_tax,
        )
    except ValueError as exc:
        return _executive_retirement_error(exc)
    basis = "소득세법 제20조제1항제4호·제22조제3항·제4항, 시행령 제42조의2제5항·제6항, 법률 제16834호 부칙 제3조·제14조"
    if income_value("income_retirement.multiplier", min(int(retire_date[:4]), 2026))[1]:
        basis += ", 시행령 제42조의2제7항"
    return _ok(
        detail.pop("결과"), basis,
        **detail,
        한계=[
            "시행령 제42조의2제5항의 임원인 단일 법인 근속을 전제로 합니다. 중간정산·합병·복수 법인 근속·비임원 전환 기간은 별도 검토가 필요합니다.",
            "법인세법 시행령 제44조제4항의 임원 퇴직급여 손금한도는 별도로 검토하세요.",
            "근로소득 전환분을 당해 연도 총급여에 합산해 wage_income_tax 등으로 근로소득세를 계산할 수 있습니다.",
        ],
    )


def foreign_worker_flat_tax_impl(year, first_work_date, taxable_pay, nontaxable_pay, housing_benefit_nontaxable, tax_base, other_credits, regional_hq, related_party_employer, fie_excepted, daily_worker, korean_national, reentry_date, monthly_pay) -> dict:
    """server.foreign_worker_flat_tax의 본문(서명·설명은 그쪽 참조)."""
    from .server import _FW_LIMITS, _FW_VERIFIED, _ok, _ymd   # 순환 import 회피 — 호출 시점에 가져옴
    D = _ymd("first_work_date", first_work_date)
    if D is None:
        raise ValueError("first_work_date 필요")
    R = _ymd("reentry_date", reentry_date)
    from .engine import calc_foreign_worker as FW
    el = FW.flat_eligibility(year, D, regional_hq=regional_hq, related_party_employer=related_party_employer,
                             fie_excepted=fie_excepted, daily_worker=daily_worker, korean_national=korean_national, reentry_date=R)
    flat = FW.flat_tax(year, taxable_pay, nontaxable_pay, housing_benefit_nontaxable)
    prog = FW.progressive_tax(year, taxable_pay, tax_base, other_credits)
    결과 = {"단일세율_적용가능": el["가능"], "적용불가_사유": el["사유"], "기산일": el["기산일"], "적용_마지막_귀속연도": el["마지막연도"],
          "단일세율": flat, "누진세율": prog}
    if el["가능"]:
        diff = prog["합계"] - flat["합계"]
        결과["차이(누진−단일, 지방소득세 포함)"] = diff
        결과["더_적은_쪽"] = "단일세율" if diff > 0 else ("누진세율" if diff < 0 else "같음")
    else:
        결과["더_적은_쪽"] = "누진세율(단일세율 적용 불가)"
    if monthly_pay is not None:
        결과["월_원천징수_단일세율"] = monthly_pay * flat["세율"] // 100
    근거 = el["근거"] + ["조세특례제한법 제18조의2제3항(비과세·공제·감면·세액공제 배제, 종합소득과세표준 불합산)",
                        "조세특례제한법 제18조의2제4항(매월분 원천징수 단일세율)·시행령 제16조의2제4항~제7항(신청·포기)",
                        "지방세특례제한법 제106조의2(개인지방소득세 세율 = 제18조의2제2항 세율의 100분의 10, 지방세 감면·세액공제 배제)",
                        "누진세율: 소득세법 제47조①·제55조·제59조·제59조의4⑨(wage_income_tax와 같은 엔진), 지방소득세 결정세액의 10%"]
    if flat["사택이익제외액"]:
        근거.append("조세특례제한법 제18조의2제3항 괄호·시행령 제16조의2제5항·소득세법 시행령 제17조의4제1호, 법률 제19936호 부칙 제6조")
    주의 = el["주의"] + ["외국인기술자 감면(제18조) 대상이면 누진세율 쪽에 그 감면을 반영해 foreign_expert_income_reduction으로 따로 비교"]
    if prog["과세표준추정"]:
        주의.append("누진세율 과세표준은 본인 기본공제만 뺀 추정 — 부양가족 등 공제가 있으면 tax_base를 주세요")
    # 한계 중 입력과 관련 없는 줄은 뺀다 — 사택 줄은 사택 제공 이익을 넣었을 때만, 월 원천징수 줄은 monthly_pay를 넣었을 때만
    한계 = [x for x in _FW_LIMITS
            if not ((x.startswith("사택") and not housing_benefit_nontaxable) or (x.startswith("원천징수(") and monthly_pay is None))]
    return _ok(결과, " · ".join(근거), 주의=주의, 한계=한계, 대조=_FW_VERIFIED + (FW.NOTE_2027 if year == _V27.YEAR_2027_START.year else []), 시행본=el["시행본"])


def foreign_expert_income_reduction_impl(year, first_work_date, gross_pay, category, category_requirements_met, sobujang, korean_national, related_party_employer, flat_rate_elected, computed_tax, tax_base, other_income_amount, eligible_wage_70, eligible_wage_50, other_credits) -> dict:
    """server.foreign_expert_income_reduction의 본문(서명·설명은 그쪽 참조)."""
    from .server import _FE_LIMITS, _FE_VERIFIED, _ok, _ymd   # 순환 import 회피 — 호출 시점에 가져옴
    D = _ymd("first_work_date", first_work_date)
    if D is None:
        raise ValueError("first_work_date 필요")
    if D > date(year, 12, 31):
        raise ValueError(f"first_work_date {D} — 귀속연도 {year}년보다 뒤")
    from .engine import calc_foreign_worker as FW
    사유 = []
    if korean_national:
        사유.append("대한민국 국적자는 외국인기술자 아님(시행령 제16조제1항)")
    if not category_requirements_met:
        사유.append(f"시행령 제16조제1항 {category} 요건 미충족(입력)")
    if category == "우수해외인재" and not income_value("income.foreign_talent", year):
        사유.append("우수 해외인재(시행령 제16조제1항제3호)는 2025 시행본부터 — 그 전 귀속연도에는 없음")
    if category == "연구원" and related_party_employer and income_value("income.researcher_related", year):
        사유.append("연구원은 근로를 제공하는 기업과 친족관계·경영지배관계가 아니어야 함(시행령 제16조제1항제2호다목, 2021.2.17. 개정)")
    if flat_rate_elected:
        사유.append("단일세율 과세특례(제18조의2)를 적용하면 감면 규정을 적용하지 않음(제18조의2제3항)")
    win = FW.expert_windows(D, sobujang)
    mon = FW.expert_months(year, win["구간"], D)
    def ym(i):
        return f"{i // 12}-{i % 12 + 1:02d}"
    구간 = [{"시작": ym(a), "끝": ym(b), "감면율": r, "근거": g} for a, b, r, g in win["구간"]]
    worked = mon["근무달수"]
    if eligible_wage_70 is None and eligible_wage_50 is None:
        w70 = gross_pay * mon["70%달수"] // worked if worked else 0
        w50 = gross_pay * mon["50%달수"] // worked if worked else 0
        배분 = f"총급여를 그해 근무 {worked}개월에 고르게 나눔(70% {mon['70%달수']}개월, 50% {mon['50%달수']}개월) — 실제 월별 급여가 다르면 eligible_wage_70·eligible_wage_50을 주세요"
    else:
        w70, w50 = eligible_wage_70 or 0, eligible_wage_50 or 0
        배분 = "감면율별 총급여는 입력값"
    if 사유:
        w70 = w50 = 0
    prog = FW.progressive_tax(year, gross_pay, tax_base, None)
    t = computed_tax if computed_tax is not None else prog["산출세액"]
    red = FW.expert_reduction(year, gross_pay, w70, w50, t, other_income_amount)
    reduce_amt = min(red["감면세액"], t)
    credit = I.earned_tax_credit(t, gross_pay, reduced_tax=reduce_amt, year=FW.income_year(year))
    assumed = computed_tax is None and tax_base is None
    if other_credits is None:
        others = min(130_000, max(0, t - reduce_amt - credit)) if assumed else 0
    else:
        others = min(other_credits, max(0, t - reduce_amt - credit))
    decided = max(0, t - reduce_amt - credit - others)
    결과 = {"감면_적용가능": not 사유, "적용불가_사유": 사유, "감면구간": 구간, "그해_달수": mon,
          "감면대상_총급여_70%": w70, "감면대상_총급여_50%": w50,
          "산출세액": t, "근로소득금액": red["근로소득금액"], "종합소득금액": red["종합소득금액"], "감면세액": reduce_amt,
          "근로소득세액공제(감면 반영)": credit, "그밖의세액공제": others, "결정세액": decided,
          "지방소득세(참고: 결정세액의 10%)": decided // 10}
    근거 = ["조세특례제한법 제18조제1항(연말 시행본 문언)", "조세특례제한법 시행령 제16조(외국인기술자 범위·감면신청)"] + win["근거"] + [
        "소득세법 제59조의5②·①(감면세액 = 산출세액 × 감면대상 소득금액 / 종합소득금액)", "소득세법 제59조(근로소득세액공제, 감면 비율만큼 축소)",
        "조세특례제한법 제18조제3항(원천징수: 2016~2019 시행본 50%, 2020 시행본부터 감면세액 제외)", "조세특례제한법 제18조의2제3항(단일세율과 함께 적용 불가)"]
    주의 = win["주의"] + [배분, "단일세율과 비교하려면 foreign_worker_flat_tax로 같은 해를 계산해 결정세액을 견줌"]
    if assumed:
        주의.append("산출세액은 본인 기본공제만 뺀 과세표준으로 추정 — 실제 과세표준이나 산출세액을 주세요")
    대조 = list(_FE_VERIFIED)
    if year == _V27.YEAR_2027_START.year:
        대조 += ["2027 귀속: 조세특례제한법 제18조제1항은 최초 근로 시작 기한만 2026.12.31. → 2029.12.31.로 바뀜(법률 제22152호, 2026.12.22. 공포) — 감면율 50%·10년은 같음"] + FW.NOTE_2027[1:]
    return _ok(결과, " · ".join(근거), 주의=주의, 한계=_FE_LIMITS, 대조=대조)


def dividend_tax_credit_impl(year, items, other_base, taxable_base, grossup, financial_14, financial_25, partner_dividend) -> dict:
    """server.dividend_tax_credit의 본문(서명·설명은 그쪽 참조)."""
    from .server import _DTC_비영업대금, _fin_2027, _ok, _rate_year, financial_income_aggregate   # 순환 import 회피 — 호출 시점에 가져옴
    M = 20_000_000
    숫자입력 = {"grossup": grossup, "financial_14": financial_14, "financial_25": financial_25, "partner_dividend": partner_dividend}
    문제 = []
    if items is not None and any(v is not None for v in 숫자입력.values()):
        문제.append("items와 숫자 입력(grossup·financial_14·financial_25·partner_dividend)을 함께 줌 — 한쪽만")
    if items is None and all(v is None for v in 숫자입력.values()):
        문제.append("금융소득 입력 없음 — items 또는 grossup·financial_14·financial_25·partner_dividend 필요")
    if (other_base is None) == (taxable_base is None):
        문제.append("other_base(금융소득 뺀 과세표준)와 taxable_base(과세표준 전체) 중 하나만 입력")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제,
                "예시": {"year": 2024, "items": [{"kind": "예금이자", "amount": 10_000_000}, {"kind": "상장법인현금배당", "amount": 40_000_000}], "other_base": 50_000_000}}

    rate_14 = I.withholding_rate("이자", year)          # 제129조①1호라목·2호나목
    rate_25 = I.withholding_rate("비영업대금", year)     # 제129조①1호나목
    판단 = []
    if items is not None:
        import copy
        its = copy.deepcopy(items)
        p2p_flags = []
        for i, it in enumerate(its):
            if not isinstance(it, dict):
                return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"항목 {i+1}: {{kind, amount, ...}} 형식이어야 함"]}
            p = it.pop("p2p", None)
            if p is not None and it.get("kind") not in _DTC_비영업대금:
                return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"항목 {i+1}({it.get('kind')}): p2p는 비영업대금이익·소비대차전환이자에만"]}
            p2p_flags.append(bool(p))
        agg = financial_income_aggregate.__wrapped__(year, copy.deepcopy(its))
        if "error" in agg:
            return agg
        종합과세 = not agg["결과"]["분리과세"]
        gu = agg["결과"]["Gross-up"]
        partner = agg["계산"]["출자공동사업자배당(always 포함)"]
        f14 = f25 = 0
        for i, it in enumerate(its):
            k = it.get("kind")
            if k == "출자공동사업자배당":
                continue
            withheld = it.get("withheld", True) is not False
            if not 종합과세 and withheld:
                continue          # 2천만원 이하 분리과세 — 원천징수된 것은 과세표준에 없음
            one = financial_income_aggregate.__wrapped__(year, [copy.deepcopy(it)])["계산"]
            amt = one["이자"] + one["배당(Gross-up 비대상)"] + one["배당(Gross-up 대상)"]
            if not amt:
                continue
            if k in _DTC_비영업대금:
                if p2p_flags[i]:
                    r, why = I.withholding_rate("온투업이자", year), "온라인투자연계금융업자 경유 이자 — 제129조①1호나목 단서"
                elif not withheld and income_value("income.unwithheld_interest", year):
                    r, why = rate_14, "원천징수되지 않은 소득 — 2016년 제62조2호 가목 단서: 제129조①1호라목 14%"
                else:
                    r, why = rate_25, "비영업대금의 이익 — 제129조①1호나목" + (" (원천징수되지 않음: 제62조2호 가목 2), 2017년부터)" if not withheld else "")
            else:
                r, why = rate_14, "제129조①1호라목·2호나목" + (" (원천징수되지 않음: 제62조2호 가목 단서)" if not withheld else "")
            if r == rate_25:
                f25 += amt
            else:
                f14 += amt
            판단.append({"항목": k, "금액": amt, "세율": r, "이유": why})
        F = agg["결과"]["이자소득금액"] + agg["결과"]["배당소득금액"] - partner   # 과세표준에 들어간 이자소득등(Gross-up 포함)
        출처 = "items → financial_income_aggregate"
        가산율별 = agg["계산"].get("가산율별 Gross-up 대상") or {}
    else:
        gu, f14, f25, partner = grossup or 0, financial_14 or 0, financial_25 or 0, partner_dividend or 0
        종합과세 = f14 + f25 > M
        if gu and not 종합과세:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"이자소득등(Gross-up 제외) {f14 + f25:,}원이 2천만원 이하인데 Gross-up {gu:,}원 — Gross-up은 2천만원 초과 배당에만 생김(제56조④, 제17조③)"]}
        F = f14 + f25 + gu
        출처 = "숫자 입력"
        가산율별 = {}

    if other_base is None:
        other_base = taxable_base - F
        if other_base < 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"과세표준 {taxable_base:,}원 < 이자소득등(Gross-up 포함) {F:,}원 — 종합소득공제가 금융소득 외 소득보다 큰 경우는 지원하지 않음(다른 과세표준을 음수로 둘지 판단 필요)"]}
    if partner > other_base:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"출자공동사업자배당 {partner:,}원이 다른 과세표준 {other_base:,}원보다 큼 — 종합소득공제를 어디서 뺐는지 판단이 필요해 지원하지 않음(제62조2호 나목 단서)"]}

    # 제62조2호: 가목(이자소득등 × 원천징수세율) + 나목(다른 종합소득 산출세액, 출자공동사업자배당 비교세액 하한)
    가목 = _trunc_won(f14, rate_14) + _trunc_won(f25, rate_25)
    나목_본문 = I.income_tax(other_base, _rate_year(year))
    나목_비교 = _trunc_won(partner, rate_14) + I.income_tax(other_base - partner, _rate_year(year)) if partner else 0   # 제129조①1호라목 14%
    나목 = max(나목_본문, 나목_비교)
    비교산출 = 가목 + 나목
    if 종합과세:
        # 제62조1호: (이자소득등 − 2천만 + 다른 종합소득) × 기본세율 + 2천만 × 14%
        일반산출 = I.income_tax(F - M + other_base, _rate_year(year)) + int(M * rate_14)
        산출 = max(일반산출, 비교산출)
        방식 = "1호(종합과세)" if 일반산출 >= 비교산출 else "2호(비교과세)"
    else:
        일반산출 = None
        산출 = 비교산출
        방식 = "2호(2천만원 이하 — 제62조 본문 후단)"
    한도 = max(0, 산출 - 비교산출)
    공제 = min(gu, 한도)
    # 표시용 가산율: items면 실제 적용된 가산율(지급일별), 숫자 입력이면 귀속연도 값(지급일이 다르면 다를 수 있음)
    rate_gu = (", ".join(f"{r} — 대상 {a:,}원" for r, a in 가산율별.items()) if 가산율별
               else f"{vocab.rule('상장법인현금배당', year).get('Gross-up가산율', 0.1):.0%}(귀속연도 기준 — 지급일이 다른 해면 다를 수 있음)")

    # ── 계산식 단계 (SPEC_export_workbook_c 틀) — 기본세율은 그 연도 구간표 전부를 식에 ──
    계산식_입력 = [
        {"이름": "이자소득등_14", "값": f14, "설명": f"종합과세 이자소득등 중 원천징수세율 {rate_14:.0%} 적용분(Gross-up·출자공동사업자배당 제외) — {출처}"},
        {"이름": "이자소득등_25", "값": f25, "설명": f"비영업대금의 이익 {rate_25:.0%} 적용분(제129조①1호나목)"},
        {"이름": "GrossUp", "값": gu, "설명": "Gross-up 금액(제17조③ 단서, financial_income_aggregate 판정)"},
        {"이름": "출자공동사업자배당", "값": partner, "설명": "출자공동사업자 배당소득금액 — 다른 과세표준 안에 포함(제62조2호 나목 단서)"},
        {"이름": "원천징수세율_14", "값": rate_14, "설명": "제129조①1호라목·2호나목"},
        {"이름": "원천징수세율_25", "값": rate_25, "설명": "제129조①1호나목"},
        {"이름": "종합과세기준금액", "값": M, "설명": "이자소득등 2천만원(제14조③6호, 제62조)"},
    ]
    계산식 = []
    if F == f14 + f25 + gu:
        계산식.append({"이름": "이자소득등", "식": "이자소득등_14+이자소득등_25+GrossUp", "값": F,
                     "설명": "과세표준에 들어간 이자소득등(Gross-up 포함, 출자공동사업자배당 제외)"})
    else:
        계산식_입력.append({"이름": "이자소득등", "값": F, "설명": "과세표준에 들어간 이자소득등(Gross-up 포함) — financial_income_aggregate 판정 결과"})
    if taxable_base is not None:
        계산식_입력.append({"이름": "과세표준전체", "값": taxable_base, "설명": "종합소득 과세표준 전체(금융소득·Gross-up 포함)"})
        계산식.append({"이름": "다른과세표준", "식": "과세표준전체-이자소득등", "값": other_base, "설명": "금융소득을 뺀 다른 종합소득 과세표준"})
    else:
        계산식_입력.append({"이름": "다른과세표준", "값": other_base, "설명": "금융소득을 뺀 다른 종합소득 과세표준(입력)"})
    if 종합과세:
        계산식 += [
            {"이름": "일반_과세표준", "식": "이자소득등-종합과세기준금액+다른과세표준", "값": F - M + other_base,
             "설명": "제62조1호: 이자소득등 − 2천만원 + 다른 과세표준"},
            {"이름": "일반_기본세율세액", "식": I.income_tax_expr("일반_과세표준", _rate_year(year)), "값": I.income_tax(F - M + other_base, _rate_year(year)),
             "설명": f"기본세율(제55조①, {year} 귀속 구간표)"},
            {"이름": "일반산출세액", "식": "일반_기본세율세액+ROUNDDOWN(종합과세기준금액*원천징수세율_14,0)", "값": 일반산출,
             "설명": "제62조1호: 기본세율 세액 + 2천만원 × 14%"},
        ]
    계산식 += [
        {"이름": "비교_가목", "식": "ROUNDDOWN(이자소득등_14*원천징수세율_14,0)+ROUNDDOWN(이자소득등_25*원천징수세율_25,0)", "값": 가목,
         "설명": "제62조2호 가목: 이자소득등(Gross-up 제외) × 원천징수세율"},
        {"이름": "비교_나목_본문", "식": I.income_tax_expr("다른과세표준", _rate_year(year)), "값": 나목_본문,
         "설명": "제62조2호 나목: 다른 과세표준 × 기본세율"},
    ]
    if partner:
        계산식 += [
            {"이름": "다른과세표준_출자공동제외", "식": "다른과세표준-출자공동사업자배당", "값": other_base - partner, "설명": "다른 과세표준 − 출자공동사업자배당"},
            {"이름": "출자공동_기본세율세액", "식": I.income_tax_expr("다른과세표준_출자공동제외", _rate_year(year)),
             "값": I.income_tax(other_base - partner, _rate_year(year)), "설명": "기본세율(제55조①)"},
            {"이름": "비교_나목_출자공동", "식": "ROUNDDOWN(출자공동사업자배당*원천징수세율_14,0)+출자공동_기본세율세액", "값": 나목_비교,
             "설명": "제62조2호 나목 단서: 출자공동사업자배당 × 14% + 나머지 × 기본세율"},
            {"이름": "비교_나목", "식": "MAX(비교_나목_본문,비교_나목_출자공동)", "값": 나목, "설명": "제62조2호 나목(큰 금액)"},
        ]
    else:
        계산식.append({"이름": "비교_나목", "식": "비교_나목_본문", "값": 나목, "설명": "출자공동사업자배당 없음 — 본문 그대로"})
    계산식 += [
        {"이름": "비교산출세액", "식": "비교_가목+비교_나목", "값": 비교산출, "설명": "제62조2호"},
        {"이름": "종합소득산출세액", "식": "MAX(일반산출세액,비교산출세액)" if 종합과세 else "비교산출세액", "값": 산출,
         "설명": "제62조 각 호 중 큰 금액" if 종합과세 else "이자소득등 2천만원 이하 — 비교산출세액(제62조 본문 후단)"},
        {"이름": "배당세액공제한도", "식": "MAX(0,종합소득산출세액-비교산출세액)", "값": 한도, "설명": "제56조④·제15조2호: 산출세액 − 비교산출세액"},
        {"이름": "배당세액공제액", "식": "MIN(GrossUp,배당세액공제한도)", "값": 공제, "설명": "제56조①: Gross-up과 한도 중 적은 금액"},
        {"이름": "공제후세액", "식": "종합소득산출세액-배당세액공제액", "값": 산출 - 공제, "설명": "산출세액 − 배당세액공제"},
    ]
    return _ok({"일반산출세액": 일반산출, "비교산출세액": 비교산출, "종합소득산출세액": 산출, "적용": 방식,
                "Gross-up": gu, "배당세액공제한도": 한도, "배당세액공제액": 공제, "공제후세액": 산출 - 공제},
               "소득세법 제56조①④·제62조·제15조2호, 시행령 제116조의2",
               계산={"입력": 출처, "종합과세": 종합과세, "이자소득등(Gross-up 포함)": F, "다른 종합소득 과세표준": other_base,
                     "종합소득 과세표준": F + other_base, "Gross-up 가산율": rate_gu,
                     "2호가목_14%대상": f14, "2호가목_25%대상": f25, "2호가목": 가목,
                     "2호나목_본문": 나목_본문, "2호나목_출자공동비교세액": 나목_비교, "2호나목": 나목,
                     "출자공동사업자배당": partner},
               판단=판단, 계산식_입력=계산식_입력, 계산식=계산식,
               산식="일반산출세액 = 기본세율(이자소득등 − 2천만 + 다른 과세표준) + 2천만 × 14%(제62조1호). "
                    "비교산출세액 = 이자소득등(Gross-up 제외) × 원천징수세율 + MAX(기본세율(다른 과세표준), 출자공동배당 × 14% + 기본세율(다른 과세표준 − 출자공동배당))(제62조2호). "
                    "산출세액 = MAX(일반, 비교)(2천만원 이하면 비교). 배당세액공제 = MIN(Gross-up, 산출세액 − 비교산출세액)(제56조, 제15조2호 후단).",
               주의="외국납부세액공제 등 다른 세액공제·감면은 공제후세액에서 이어서 적용(제15조2호). 2025.1.1. 이후 Gross-up 제외 사유(감자·재평가적립금·자본준비금 감액 배당)는 items의 kind(의제배당_감자·재평가적립금감액배당·자본준비금감액배당)와 paid_date로 판정.",
               **({"대조": _fin_2027(credit=True)} if year == _V27.YEAR_2027_START.year else {}))


def religious_income_impl(year, amount, scholarship, meals_in_kind, meal_allowance, meal_months, meal_provided, vehicle_allowance, vehicle_months, vehicle, expense_reimbursement, religious_activity_fund, childcare_allowance, childcare_months, childcare_children, housing_benefit, actual_expense, withheld, route) -> dict:
    """server.religious_income의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok, _연도값, _종교인_보육_월한도, _종교인_식사대_월한도, _종교인_자가운전_임차포함, _종교인_필요경비_표   # 순환 import 회피 — 호출 시점에 가져옴
    # 금액 칸은 strict int — bool(True=1원)·문자열은 검증 단계에서 거부
    문제: list[str] = []
    if not income_value("income.religious_tax", year):
        문제.append(f"{year}년은 종교인소득 과세 전 — 소득세법 제21조①26호는 2018.1.1. 시행(부칙 <제13558호,2015.12.15> 제1조 단서)")
    근로_안내 = ("종교인소득을 근로소득으로 원천징수하거나 확정신고하면 근로소득으로 본다(소득세법 제21조"
               + income_value("income.religious_wage_clause", year) + " — 2018~2020 ③, 2021~ ④). 그 경우 비과세는 제12조3호(근로소득 비과세)로 보고 "
               "earned_income_gross_pay(총급여) → wage_income_tax(근로소득공제·산출세액)로 계산한다.")
    if route == "근로소득":
        문제.append("route='근로소득' — 이 도구는 기타소득 경로만 계산. " + 근로_안내)
    if meal_allowance > 0 and (meal_months is None or meal_provided is None):
        문제.append("식사대가 있으면 meal_months(개월 수)와 meal_provided(현물 식사 제공 여부)가 필요")
    if vehicle_allowance > 0 and (vehicle_months is None or vehicle is None):
        문제.append("자가운전보조금이 있으면 vehicle_months(개월 수)와 vehicle(본인소유|본인명의임차|기타)이 필요")
    if childcare_allowance > 0 and (childcare_months is None or childcare_children is None):
        문제.append("출산·보육 지급액이 있으면 childcare_months(개월 수)와 childcare_children(출산 자녀 또는 개시일 기준 6세 이하 자녀 수)이 필요")
    비과세_입력합 = (scholarship + meals_in_kind + meal_allowance + vehicle_allowance + expense_reimbursement
                + religious_activity_fund + childcare_allowance + housing_benefit)
    if not 문제 and 비과세_입력합 > amount:
        문제.append(f"비과세 항목 입력 합계 {비과세_입력합:,}원이 받은 금액 총액 {amount:,}원보다 큼 — amount는 비과세 지급액을 포함한 총액")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}

    식사월한도, 식사근거 = _연도값(_종교인_식사대_월한도, year)
    보육월한도, 보육자녀별, 보육근거 = _연도값(_종교인_보육_월한도, year)
    임차포함, 차량근거 = _연도값(_종교인_자가운전_임차포함, year)

    비과세: list[dict] = []
    산식: list[str] = []

    def _add(항목, 받은, 비과세액, 근거, 사유=""):
        if 받은 > 0:
            비과세.append({"항목": 항목, "받은금액": 받은, "비과세": 비과세액, "과세": 받은 - 비과세액, "근거": 근거, **({"사유": 사유} if 사유 else {})})

    _add("학자금", scholarship, scholarship, "소득세법 제12조5호아목1), 시행령 제19조①")
    _add("현물 식사", meals_in_kind, meals_in_kind, "소득세법 제12조5호아목2), 시행령 제19조②1호")
    if meal_allowance:
        if meal_provided:
            _add("식사대", meal_allowance, 0, 식사근거, "현물 식사를 제공받아 식사대는 과세(시행령 제19조②2호)")
        else:
            nt = min(meal_allowance, 식사월한도 * meal_months)
            _add("식사대", meal_allowance, nt, 식사근거, f"min({meal_allowance:,}, 월 {식사월한도:,} × {meal_months}개월)")
    if vehicle_allowance:
        if vehicle == "본인소유" or (vehicle == "본인명의임차" and 임차포함):
            nt = min(vehicle_allowance, 200_000 * vehicle_months)
            _add("자가운전보조금", vehicle_allowance, nt, 차량근거, f"min({vehicle_allowance:,}, 월 200,000 × {vehicle_months}개월)")
        else:
            사유 = ("본인 명의 임차 차량은 2025 과세기간부터 비과세(시행령 제19조③2호 개정 2025.2.28, 부칙 제4조) — 전액 과세"
                  if vehicle == "본인명의임차" else "본인 소유(2025~ 본인 명의 임차 포함) 차량이 아님 — 전액 과세")
            _add("자가운전보조금", vehicle_allowance, 0, 차량근거, 사유)
    _add("일직·숙직료·실비 여비·재해 지급액", expense_reimbursement, expense_reimbursement, "소득세법 제12조5호아목3), 시행령 제19조③1·2·4호")
    _add("종교활동비", religious_activity_fund, religious_activity_fund, "소득세법 제12조5호아목3), 시행령 제19조③3호·제12조18호")
    if childcare_allowance:
        if childcare_children == 0:
            _add("출산·보육", childcare_allowance, 0, 보육근거, "출산 자녀·개시일 기준 6세 이하 자녀 없음 — 전액 과세")
        else:
            배수 = childcare_children if 보육자녀별 else 1
            nt = min(childcare_allowance, 보육월한도 * 배수 * childcare_months)
            사유 = (f"min({childcare_allowance:,}, 월 {보육월한도:,} × 자녀 {배수}명 × {childcare_months}개월)" if 보육자녀별
                  else f"min({childcare_allowance:,}, 월 {보육월한도:,} × {childcare_months}개월) — {year}년은 자녀 수와 관계없이 1인당 월 한도")
            _add("출산·보육", childcare_allowance, nt, 보육근거, 사유)
    _add("사택 제공 이익", housing_benefit, housing_benefit, "소득세법 제12조5호아목5)")

    비과세_합계 = sum(b["비과세"] for b in 비과세)
    과세대상 = amount - 비과세_합계
    표금액, 표산식 = _종교인_필요경비_표(과세대상)
    필요경비 = max(표금액, actual_expense)
    소득금액 = 과세대상 - 필요경비 if 과세대상 > 필요경비 else 0
    산식.append(f"과세대상 받은 금액 = {amount:,} − 비과세 {비과세_합계:,} = {과세대상:,}원")
    산식.append(f"필요경비 표(시행령 제87조3호): {표산식}원")
    산식.append(f"필요경비 = max(표 {표금액:,}, 실제 {actual_expense:,}) = {필요경비:,}원")
    산식.append(f"기타소득금액 = {과세대상:,} − {필요경비:,} = {소득금액:,}원")

    # ── 계산식 단계 — 비과세 한도 판정(현물 식사 제공·차량 요건·자녀 수)은 판단 결과(월 한도·배수)를 입력으로 ──
    계산식_입력 = [{"이름": "받은금액총액", "값": amount, "설명": "종교단체로부터 받은 금액 총액(비과세 지급액 포함)"}]
    비과세식: list[str] = []
    for 이름, 값, 설명 in (("학자금", scholarship, "시행령 제19조① — 전액 비과세"),
                         ("현물식사", meals_in_kind, "시행령 제19조②1호 — 전액 비과세"),
                         ("실비변상", expense_reimbursement, "일직·숙직료·실비 여비·재해 지급액, 시행령 제19조③1·2·4호 — 전액 비과세"),
                         ("종교활동비", religious_activity_fund, "시행령 제19조③3호 — 전액 비과세"),
                         ("사택제공이익", housing_benefit, "제12조5호아목5) — 전액 비과세")):
        if 값:
            계산식_입력.append({"이름": 이름, "값": 값, "설명": 설명}); 비과세식.append(이름)
    계산식 = []

    def _한도식(이름, 받은, 월한도, 월수, 설명, 배수=None):
        계산식_입력.append({"이름": 이름, "값": 받은, "설명": "받은 금액"})
        계산식_입력.append({"이름": f"{이름}_월한도", "값": 월한도, "설명": 설명})
        계산식_입력.append({"이름": f"{이름}_개월수", "값": 월수, "설명": "받은 개월 수"})
        식 = f"MIN({이름},{이름}_월한도*{이름}_개월수" + (f"*{이름}_자녀수)" if 배수 is not None else ")")
        if 배수 is not None:
            계산식_입력.append({"이름": f"{이름}_자녀수", "값": 배수, "설명": "자녀 1명당 한도면 자녀 수, 아니면 1(자녀 없으면 0)"})
        nt = next(b["비과세"] for b in 비과세 if b["항목"] == {"식사대": "식사대", "자가운전보조금": "자가운전보조금", "출산보육": "출산·보육"}[이름])
        계산식.append({"이름": f"{이름}_비과세", "식": 식, "값": nt, "설명": f"MIN(받은 금액, 월 한도 × 개월 수) — {설명}"})
        비과세식.append(f"{이름}_비과세")

    if meal_allowance:
        _한도식("식사대", meal_allowance, 0 if meal_provided else 식사월한도, meal_months,
               "현물 식사를 제공받아 식사대 과세 — 한도 0(시행령 제19조②2호)" if meal_provided else 식사근거)
    if vehicle_allowance:
        ok = vehicle == "본인소유" or (vehicle == "본인명의임차" and 임차포함)
        _한도식("자가운전보조금", vehicle_allowance, 200_000 if ok else 0, vehicle_months,
               차량근거 if ok else f"차량 요건 미충족({vehicle}) — 한도 0, 전액 과세")
    if childcare_allowance:
        배수 = 0 if childcare_children == 0 else (childcare_children if 보육자녀별 else 1)
        _한도식("출산보육", childcare_allowance, 보육월한도, childcare_months, 보육근거, 배수=배수)
    if not 비과세식:
        계산식_입력.append({"이름": "비과세없음", "값": 0, "설명": "비과세 지급액 없음"}); 비과세식.append("비과세없음")
    계산식_입력.append({"이름": "실제필요경비", "값": actual_expense, "설명": "실제 소요된 필요경비(시행령 제87조3호 단서)"})
    계산식 += [
        {"이름": "비과세_합계", "식": "+".join(비과세식), "값": 비과세_합계, "설명": "제12조5호아목·시행령 제19조"},
        {"이름": "과세대상_받은금액", "식": "받은금액총액-비과세_합계", "값": 과세대상, "설명": "받은 금액 − 비과세"},
        {"이름": "필요경비_표금액",
         "식": "ROUNDDOWN(IF(과세대상_받은금액<=20000000,과세대상_받은금액*0.8,IF(과세대상_받은금액<=40000000,16000000+(과세대상_받은금액-20000000)*0.5,"
               "IF(과세대상_받은금액<=60000000,26000000+(과세대상_받은금액-40000000)*0.3,32000000+(과세대상_받은금액-60000000)*0.2))),0)",
         "값": 표금액, "설명": "시행령 제87조3호 표(2천만 이하 80%, 4천만 이하 1,600만+50%, 6천만 이하 2,600만+30%, 초과 3,200만+20%)"},
        {"이름": "필요경비", "식": "MAX(필요경비_표금액,실제필요경비)", "값": 필요경비, "설명": "표 금액과 실제 필요경비 중 큰 금액"},
        {"이름": "기타소득금액", "식": "MAX(과세대상_받은금액-필요경비,0)", "값": 소득금액, "설명": "과세대상 받은 금액 − 필요경비"},
    ]

    if 소득금액 == 0:
        선택 = False; 선택판단 = "기타소득금액 0 — 분리과세 판단 불필요"
    elif 소득금액 > 3_000_000:
        선택 = False; 선택판단 = f"기타소득금액 {소득금액:,}원 > 300만원 — 종합과세(제14조③8호가목)"
    elif withheld is False:
        선택 = False; 선택판단 = "원천징수되지 않은 종교인소득 — 선택적 분리과세 대상 아님, 종합소득 확정신고 필요(제14조③8호가목·제155조의6 후단)"
    elif withheld is None:
        선택 = None; 선택판단 = "기타소득금액 300만원 이하 — 원천징수됐다면 선택적 분리과세 가능(withheld로 확정). 다른 기타소득이 있으면 합계로 판단"
    else:
        선택 = True; 선택판단 = "기타소득금액 300만원 이하·원천징수된 소득 — 종합과세와 분리과세(원천징수로 종결) 중 선택 가능. 다른 기타소득이 있으면 합계로 판단"

    return _ok({
        "비과세_합계": 비과세_합계,
        "과세대상_받은금액": 과세대상,
        "필요경비_표금액": 표금액,
        "필요경비": 필요경비,
        "기타소득금액": 소득금액,
        "선택적_분리과세_가능": 선택,
    }, ["소득세법 제21조①26호(종교인소득)", "소득세법 제12조5호아목·시행령 제19조(비과세)",
        "소득세법 제37조②2호·시행령 제87조3호(필요경비)", "소득세법 제14조③8호가목(26호 열거 — 300만원 이하 선택적 분리과세)",
        "부칙 <제13558호,2015.12.15> 제1조(2018.1.1. 시행)"],
        비과세=비과세, 산식=산식, 계산식_입력=계산식_입력, 계산식=계산식,
        판단={"과세구분": "기타소득(종합과세, 조건부 선택적 분리과세)", "선택적_분리과세": 선택판단,
              "근로소득_선택": 근로_안내},
        원천징수_신고={
            "원천징수": "종교단체는 매월 종교인소득 간이세액표(시행령 제202조④·별표 3의4)로 원천징수하고, 다음 연도 2월분 지급 시(또는 소속관계 종료 시) 연말정산한다(소득세법 제145조의3, 시행령 제202조의4).",
            "원천징수_예외": "종교단체는 원천징수를 하지 않을 수 있고, 그 경우 받은 사람이 종합소득 확정신고를 해야 한다(소득세법 제155조의6).",
            "확정신고_예외": "원천징수(연말정산)된 종교인소득만 있으면 확정신고를 하지 않을 수 있다(소득세법 제73조①4호의2).",
            "이 도구": "간이세액표 월 세액·연말정산 세액은 계산하지 않음 — 종합소득 합산은 income_tax에 기타소득금액을 더해 계산",
        },
        연도표={"식사대_월한도": 식사월한도, "출산·보육_월한도": 보육월한도, "출산·보육_자녀1명당": 보육자녀별,
               "자가운전보조금_본인명의임차_포함": 임차포함, "근거": [식사근거, 보육근거, 차량근거,
               "시행령 제87조3호 필요경비 표 2018~2026 동일(2천만 이하 80%, 4천만 이하 1,600만+50%, 6천만 이하 2,600만+30%, 초과 3,200만+20%)"]})


def capital_gains_income_impl(asset_type, acquisition_date, transfer_date, transfer_price, acquisition_price, acquisition_tax, acquisition_brokerage, holding_tax_paid, capital_expenditure, transfer_expenses, registered, non_business_land, acquisition_standard_price, transfer_standard_price, one_house, exempt_met, residence_years, residence_start, residence_end, residence_periods, heavy_multi_home, houses_count, adjusted_area, exclusion_reason, exclusion_basis, designated_area, apply_basic_deduction, burdened_gift, presale_flat_rate_excluded) -> dict:
    """server.capital_gains_income의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok, _residence_note, _자본이득_기간키_설명   # 순환 import 회피 — 호출 시점에 가져옴
    양도일_dt = _chk.parse_named_date("transfer_date", transfer_date)
    양도일_int = 양도일_dt.year * 10_000 + 양도일_dt.month * 100 + 양도일_dt.day

    def _vocab_on(name: str, yyyymmdd: int) -> dict:
        return vocab.rule_on(name, yyyymmdd)

    if asset_type == "분양권" and (
        burdened_gift is not None or acquisition_standard_price is not None or transfer_standard_price is not None
    ):
        return {"error": "지원 안 함 — 분양권은 실지거래가액 입력만 지원"}

    # 부담부증여 처리 (소득세법 시행령 제159조) — 환산취득가액 처리보다 먼저 실행하여
    # acquisition_price가 0인 상태에서의 환산취득가액 오류 체크를 우회
    if burdened_gift is not None:
        if transfer_price > 0 or acquisition_price > 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["burdened_gift와 transfer_price·acquisition_price를 함께 입력할 수 없음 — 둘 중 하나만 사용"]}
        증여가액 = int(burdened_gift["증여가액"])
        채무액 = int(burdened_gift["채무액"])
        평가 = burdened_gift["평가"]
        비율 = 채무액 / 증여가액
        양도_가액 = _trunc_won(증여가액, 비율)  # = 채무액
        if 평가 == "기준시가":
            취득_기준시가 = int(burdened_gift["취득_기준시가"])
            취득_기준시가_비율 = _trunc_won(취득_기준시가, 비율)
            필요경비개산공제 = _trunc_won(취득_기준시가_비율, 0.003 if not registered else 0.03)  # 토지·건물 3%, 미등기 0.3% (영 제159조①·제163조⑥)
            취득_가액 = 취득_기준시가_비율 + 필요경비개산공제
            부담부판단 = (f"비율 = 채무액 {채무액:,}원 ÷ 증여가액 {증여가액:,}원 = {비율:.4f}; "
                          f"양도가액 = 증여가액 {증여가액:,}원 × 비율 = {양도_가액:,}원(= 채무액); "
                          f"취득가액 = 취득기준시가 {취득_기준시가:,}원 × 비율 = {취득_기준시가_비율:,}원 + 개산공제 {필요경비개산공제:,}원(취득기준시가×비율 × {'0.3%' if not registered else '3%'}) = {취득_가액:,}원 (영 제159조①·제163조⑥)")
        elif 평가 == "시가":
            취득_실지 = int(burdened_gift["취득가액_실지"])
            취득_가액 = _trunc_won(취득_실지, 비율)
            부담부판단 = (f"비율 = 채무액 {채무액:,}원 ÷ 증여가액 {증여가액:,}원 = {비율:.4f}; "
                          f"양도가액 = 증여가액 {증여가액:,}원 × 비율 = {양도_가액:,}원(= 채무액); "
                          f"취득가액 = 실지취득가액 {취득_실지:,}원 × 비율 = {취득_가액:,}원 (영 제159조①)")
        else:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"burdened_gift 평가='{평가}' 은(는) '시가'|'기준시가' 중 하나여야 함"]}
        # burden_gift 계산값을 이후 calc_cg 호출에 사용
        _bp = 양도_가액
        _ba = 취득_가액
        _bt = 0
        _bb = 0
        _bce = 0
        _be = 0
        _burdensome = True
    else:
        _bp = transfer_price
        _ba = acquisition_price
        _bt = acquisition_tax
        _bb = acquisition_brokerage
        _bce = capital_expenditure
        _be = transfer_expenses
        _burdensome = False

    # 환산취득가액 처리 (acquisition_price=0, 기준시가 둘 다 있으면 환산)
    사용환산취득가액 = False
    개산공제 = 0  # 실지거래가액 경로에서도 calc_cg에 전달하기 위한 기본값
    if not _burdensome and _ba == 0:
        if acquisition_standard_price is not None and transfer_standard_price is not None:
            사용환산취득가액 = True
            환산취득가액 = int(_bp * acquisition_standard_price / transfer_standard_price)  # 원 미만 버림 (시행령 제176조의2②2호)
            개산공제 = _trunc_won(acquisition_standard_price, 0.003 if not registered else 0.03)   # 미등기 0.3%, 등기 3% (시행령 제163조⑥)
            필요경비_환산 = 환산취득가액 + 개산공제
            실제필요경비 = _bce + _be
            if 필요경비_환산 >= 실제필요경비:
                최종필요경비 = 필요경비_환산
            else:
                최종필요경비 = 실제필요경비
        else:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"acquisition_price=0: 환산취득가액 계산 필요 — acquisition_standard_price와 transfer_standard_price 둘 다 입력 필요 (소득세법 시행령 제176조의2②2호)"]}

    # 토지·건물에 one_house/exempt_met=False는 무시 (주택 요건 무관)
    is_주택 = asset_type == "주택"
    if not is_주택 and one_house is False:
        one_house = None
    if not is_주택 and exempt_met is False:
        exempt_met = None

    # residence_start/end로 residence_years 계산 (residence_years가 이미 있으면 검증만)
    if residence_periods is not None:
        if residence_start is not None or residence_end is not None:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["residence_periods와 residence_start·residence_end를 함께 입력할 수 없음 — 하나만 사용"]}
        effective_residence_years = CG.residence_years_from_periods(residence_periods, date.fromisoformat(acquisition_date), 양도일_dt)
        if residence_years is not None and residence_years != effective_residence_years:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"residence_years({residence_years})와 residence_periods로 계산한 거주기간({effective_residence_years}년)이 다름"]}
    elif residence_start is not None:
        start_dt = date.fromisoformat(residence_start)
        end_dt = date.fromisoformat(residence_end) if residence_end else 양도일_dt
        calc_residence_years = CG.held_years(start_dt, end_dt)
        if residence_years is not None and residence_years != calc_residence_years:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"residence_years({residence_years})와 residence_start/end로 계산한 거주기간({calc_residence_years}년)이 다름"]}
        effective_residence_years = calc_residence_years
    else:
        effective_residence_years = residence_years

    if _burdensome:
        r = CG.calc_cg({
            "asset_type": asset_type,
            "acquisition_date": acquisition_date,
            "transfer_date": transfer_date,
            "transfer_price": _bp,
            "acquisition_price": _ba,
            "acquisition_tax": _bt,
            "acquisition_brokerage": _bb,
            "holding_tax_paid": holding_tax_paid,
            "capital_expenditure": _bce,
            "transfer_expenses": _be,
            "registered": registered,
            "one_house": one_house,
            "exempt_met": exempt_met,
            "residence_years": effective_residence_years,
            "heavy_multi_home": heavy_multi_home,
            "houses_count": houses_count, "adjusted_area": adjusted_area,
            "exclusion_reason": exclusion_reason, "exclusion_basis": exclusion_basis,
            "apply_basic_deduction": apply_basic_deduction,
            "presale_flat_rate_excluded": presale_flat_rate_excluded,
            "환산취득가액_사용": False,
            "개산공제": 0,
        }, _vocab_on)
    else:
        r = CG.calc_cg({
            "asset_type": asset_type,
            "acquisition_date": acquisition_date,
            "transfer_date": transfer_date,
            "transfer_price": _bp,
            "acquisition_price": _ba if _ba != 0 else 환산취득가액,
            "acquisition_tax": _bt,
            "acquisition_brokerage": _bb,
            "holding_tax_paid": holding_tax_paid,
            "capital_expenditure": _bce if _ba != 0 else 0,
            "transfer_expenses": _be if _ba != 0 else 0,
            "registered": registered,
            "one_house": one_house,
            "exempt_met": exempt_met,
            "residence_years": effective_residence_years,
            "heavy_multi_home": heavy_multi_home,
            "houses_count": houses_count, "adjusted_area": adjusted_area,
            "exclusion_reason": exclusion_reason, "exclusion_basis": exclusion_basis,
            "apply_basic_deduction": apply_basic_deduction,
            "presale_flat_rate_excluded": presale_flat_rate_excluded,
            "환산취득가액_사용": 사용환산취득가액,
            "개산공제": 개산공제,
        }, _vocab_on)

    if "error" in r:
        return r

    if (경계 := _residence_note(residence_start, residence_end, residence_periods, acquisition_date, 양도일_dt, CG)):
        r["판단"] = r.get("판단", []) + [경계]

    # 부담부증여 판단 추가
    if burdened_gift is not None:
        r["판단"] = r.get("판단", []) + [{"항목": "부담부증여(양도가액·취득가액)", "결론": 부담부판단, "근거": "소득세법 시행령 제159조"}]

    # 환산취득가액 사용 시 필요경비 재계산 및 결과 덮어쓰기
    if 사용환산취득가액:
        필요경비_환산 = 환산취득가액 + 개산공제
        실제필요경비 = capital_expenditure + transfer_expenses
        if 필요경비_환산 >= 실제필요경비:
            최종필요경비 = 필요경비_환산
            최종사용 = "환산취득가액 + 개산공제"
        else:
            최종필요경비 = 실제필요경비
            최종사용 = "실제 필요경비(자본적지출 + 양도비)"
        새양도차익 = max(transfer_price - 최종필요경비, 0)
        # 덮어쓰기 전 원본 값 저장 (고가주택 안분비율 계산용)
        old_양도차익 = r["결과"]["양도차익"]
        old_과세대상 = r["결과"].get("과세대상_양도차익", old_양도차익)
        안분비율 = old_과세대상 / old_양도차익 if old_양도차익 > 0 else 1.0
        r["결과"]["양도차익"] = 새양도차익
        공제율 = r["결과"].get("공제율", 0)
        새장기공제 = _trunc_won(새양도차익, round(공제율, 6), 안분비율)
        r["결과"]["장기보유특별공제액"] = 새장기공제
        r["결과"]["과세대상_양도차익"] = _trunc_won(새양도차익, 안분비율)
        r["결과"]["양도소득금액"] = max(r["결과"]["과세대상_양도차익"] - 새장기공제, 0)
        r["판단"] = r.get("판단", []) + [{"항목": "필요경비(환산취득가액)", "결론": f"필요경비 {최종필요경비:,}원 = {최종사용} (소득세법 제97조②2호 단서)", "근거": "소득세법 제97조②2호 단서, 시행령 제176조의2②2호·제163조⑥"}]
        if acquisition_tax > 0 or acquisition_brokerage > 0:
            r["판단"] = r.get("판단", []) + [{"항목": "취득가액 구성(환산취득가액)", "결론": "환산취득가액 사용 시 취득세·중개수수료는 합산하지 않음(개산공제로 대체, 소득세법 시행령 제163조)", "근거": "소득세법 시행령 제163조"}]
        r["산식"] = r.get("산식", []) + [f"환산취득가액 {환산취득가액:,}원(취득당시 기준시가 {acquisition_standard_price:,}원 ÷ 양도당시 기준시가 {transfer_standard_price:,}원 × 양도가액 {transfer_price:,}원, 원 미만 버림) + 개산공제 {개산공제:,}원(취득기준시가 × {'0.3%' if not registered else '3%'}) = {필요경비_환산:,}원"]

    # vocab 근거 추가 (양도일 기준 적용 블록 근거 — vocab.rule_on으로 날짜 단위 조회)
    장기보유_적용근거 = vocab.rule_on("양도소득_장기보유특별공제", 양도일_int)
    고가주택_적용근거 = vocab.rule_on("1세대1주택_고가주택", 양도일_int)
    기본공제_적용근거 = vocab.rule_on("양도소득_기본공제", 양도일_int)

    def _근거문자열(rule_dict):
        items = rule_dict.get("근거", [])
        return ", ".join(str(x) for x in items) if items else ""

    def _근거_추가(law, art, cl, gist, extra):
        """근거 목록에 한 줄 더한다. 같은 조·항이 이미 있으면 새 줄을 만들지 않고(연도 근거가 있으면 요지에 덧붙임),
        연도 근거가 비어 있으면 요지 끝에 '— '를 남기지 않는다."""
        lst = r.setdefault("근거", [])
        for b in lst:
            if list(b[:3]) == [law, art, cl]:
                if extra and extra not in str(b[3]):
                    b[3] = f"{b[3]} — {extra}"
                return
        lst.append([law, art, cl, f"{gist} — {extra}" if extra else gist])

    _근거_추가("소득세법", "제95조", "②", "장기보유특별공제 표1·표2", _근거문자열(장기보유_적용근거))
    if "고가주택 안분" in str(r.get("판단", [])):
        _근거_추가("소득세법", "제89조", "①", "1세대 1주택 비과세·고가주택", _근거문자열(고가주택_적용근거))
        r["판단"] = r.get("판단", []) + [{
            "항목": "고가주택 양도차익",
            "결론": f"이 주택의 양도차익은 과세대상 양도차익 {r['결과']['과세대상_양도차익']:,}원(안분 전 전체 양도차익 {r['결과']['양도차익']:,}원)",
            "근거": "소득세법 제95조③, 시행령 제160조①1호",
        }]
    if r["결과"].get("양도소득_기본공제", 0) > 0:
        _근거_추가("소득세법", "제103조", "①", "양도소득 기본공제 연 250만원", _근거문자열(기본공제_적용근거))

    # 토지는 주택 요건 무관 안내 (one_house=False, exempt_met=False가 무시된 경우)
    if not is_주택 and asset_type != "분양권":
        r["판단"] = r.get("판단", []) + [{"항목": "자산 종류", "결론": "토지는 주택 요건(1세대1주택·비과세 요건)과 무관", "근거": "소득세법 제89조①·제95조"}]

    if apply_basic_deduction:
        # 환산취득가액 경로는 양도소득금액을 덮어쓰므로 과세표준도 다시 맞춘다
        r["결과"]["양도소득_과세표준"] = max(0, r["결과"]["양도소득금액"] - r["결과"].get("양도소득_기본공제", 0))
        _중과 = r["결과"].get("다주택_중과") or {}
        세 = CG.capital_gains_tax_amount(r["결과"]["양도소득_과세표준"], asset_type, acquisition_date, transfer_date,
                                      registered, non_business_land, I.income_tax, designated_area=designated_area,
                                      heavy_surcharge=_중과["가산세율"] if _중과.get("적용") else 0.0,
                                      heavy_label=_중과.get("구분"), adjusted_area=adjusted_area,
                                      presale_flat_rate_excluded=presale_flat_rate_excluded)
        if "error" in 세:
            return 세
        식입력, 식단계 = 세.pop("_계산식")
        # 과세표준 입력 대신 양도소득금액 − 기본공제 단계로(제92조②)
        식입력 = [{"이름": "양도소득금액", "값": r["결과"]["양도소득금액"],
                  "설명": "양도차익 − 장기보유특별공제(비과세·고가주택 안분·환산취득가액 판단 반영 결과)"},
                 {"이름": "양도소득_기본공제", "값": r["결과"].get("양도소득_기본공제", 0), "설명": "연 250만원(제103조①, 미등기 제외)"}]
        식단계 = [{"이름": "과세표준", "식": "MAX(0,양도소득금액-양도소득_기본공제)", "값": r["결과"]["양도소득_과세표준"],
                  "설명": "양도소득 과세표준(제92조②)"}] + 식단계
        r["결과"]["산출세액"] = 세["산출세액"]
        r["결과"]["지방소득세"] = 세["지방소득세"]
        r["결과"]["적용_세율"] = 세["적용_세율"]
        서식_세율 = 세["_서식"]
        후보문 = ", ".join("{} {:,}".format(c["세율"], c["세액"]) for c in 세["세율_후보"])
        결론문 = "{} → 산출세액 {:,}원, 지방소득세 {:,}원".format(세["적용_세율"], 세["산출세액"], 세["지방소득세"])
        if len(세["세율_후보"]) > 1:
            결론문 += " (후보: " + 후보문 + ")"
        r["판단"] = r.get("판단", []) + [{"항목": "양도소득 세율", "결론": 결론문, "근거": 세["근거"]}]
        for 주의문 in 세.get("주의", []):
            r["판단"].append({"항목": "지정지역 비사업용 토지", "결론": 주의문, "근거": "소득세법 제104조④3호"})
        r["근거"] = r["근거"] + [["소득세법", "제104조", "⑦" if "⑦" in 세["근거"] else ("④" if "④" in 세["근거"] else "①"), 세["적용_세율"]]]
    elif non_business_land or designated_area:
        r["판단"] = r.get("판단", []) + [{"항목": "양도소득 세율", "결론": "non_business_land·designated_area는 apply_basic_deduction=True일 때 산출세액에 반영", "근거": "소득세법 제104조①8호·④3호"}]

    # ── 서식(별지 제84호 부표1·신고서) 칸 값: 계산·계산식_입력(결과 키는 그대로) ──
    if 사용환산취득가액:
        if 환산취득가액 + 개산공제 >= capital_expenditure + transfer_expenses:
            서식_취득가액, 서식_기타필요경비, 취득가액_종류 = 환산취득가액, 개산공제, "환산취득가액"
        else:
            서식_취득가액, 서식_기타필요경비 = 0, capital_expenditure + transfer_expenses
            취득가액_종류 = "환산취득가액(자본적지출액+양도비 선택, 제97조②2호 단서)"
        서식_양도가액 = transfer_price
    else:
        서식_양도가액 = _bp
        서식_취득가액 = _ba + _bt + _bb
        서식_기타필요경비 = _bce + _be
        취득가액_종류 = "부담부증여 안분" if _burdensome else "실지거래가액"
    결 = r["결과"]
    _고가판단 = next((j for j in r.get("판단", []) if j.get("항목") == "고가주택 안분"), None)
    고가주택_기준 = int(vocab.rule_on("1세대1주택_고가주택", 양도일_int).get("기준금액", 900_000_000)) if _고가판단 else 0
    _중과적용 = bool((결.get("다주택_중과") or {}).get("적용"))
    _표 = 결.get("장기보유특별공제_적용표")
    장기_코드 = "01" if _표 == "표2" else ("02" if _표 == "표1" else ("" if 결.get("비과세") else "03"))
    if asset_type == "토지":
        자산_코드 = "1"
    elif asset_type == "주택":
        자산_코드 = "2" if _고가판단 else "3"
    elif asset_type == "분양권":
        자산_코드 = "25"
    else:
        자산_코드 = "4"
    계산: dict[str, Any] = {
        "양도가액": 서식_양도가액, "취득가액": 서식_취득가액, "기타필요경비": 서식_기타필요경비,
        "취득가액_종류": 취득가액_종류, "고가주택_기준": 고가주택_기준,
        "비과세_양도차익": 결["양도차익"] - 결["과세대상_양도차익"],
        "자산종류_코드": 자산_코드, "장기보유특별공제_코드": 장기_코드,
        "양도일": transfer_date.replace("-", "."), "취득일": acquisition_date.replace("-", "."),
        "귀속연도": 양도일_dt.year,
    }
    if is_주택 and one_house:
        보유 = 결["보유기간_년"]
        계산["비과세_보유기간_이상"], 계산["비과세_보유기간_미만"] = 보유, 보유 + 1
        if 결.get("거주기간_년") is not None:
            계산["비과세_거주기간_이상"], 계산["비과세_거주기간_미만"] = 결["거주기간_년"], 결["거주기간_년"] + 1
    if _표 == "표2" and 결.get("거주기간_년") is not None:
        계산["장기공제_거주기간_이상"], 계산["장기공제_거주기간_미만"] = 결["거주기간_년"], 결["거주기간_년"] + 1
    if _중과적용:
        계산["장기보유특별공제_배제"] = "다주택 중과(제104조⑦) — 제95조② 괄호로 배제"
    계산식_입력 = [
        {"이름": "양도가액", "값": 서식_양도가액, "설명": "⑪ 양도가액(실지거래가액)"},
        {"이름": "취득가액", "값": 서식_취득가액, "설명": f"⑫ 취득가액({취득가액_종류})"},
        {"이름": "기타필요경비", "값": 서식_기타필요경비, "설명": "⑭ 기타 필요경비(자본적지출액+양도비, 환산취득가액이면 개산공제)"},
        {"이름": "비과세_전액", "값": bool(결.get("비과세")), "설명": "1세대 1주택 비과세(양도가액이 고가주택 기준 이하)"},
        {"이름": "고가주택_기준", "값": 고가주택_기준, "설명": "고가주택 기준금액(고가주택 안분 아니면 0, 시행령 제160조①)"},
        {"이름": "공제율", "값": 결["공제율"], "설명": "장기보유특별공제율(표1·표2, 배제면 0)"},
    ]
    if apply_basic_deduction:
        계산["세율구분_코드"] = 서식_세율["세율구분_코드"]
        계산["세율"], 계산["누진공제"], 계산["가산세율"] = 서식_세율["세율"], 서식_세율["누진공제"], 서식_세율["가산세율"]
        계산식_입력 += [
            {"이름": "기본공제", "값": 결["양도소득_기본공제"], "설명": "⑦ 양도소득기본공제(미등기 0)"},
            {"이름": "세율", "값": 서식_세율["세율"], "설명": "적용 세율(기본세율이면 제55조① 구간 세율)"},
            {"이름": "누진공제", "값": 서식_세율["누진공제"], "설명": "제55조① 기본세율 누진공제액(단일세율이면 0)"},
            {"이름": "가산세율", "값": 서식_세율["가산세율"], "설명": "기본세율에 더하는 세율(비사업용 토지·다주택 중과, 없으면 0)"},
        ]

    if apply_basic_deduction:
        # 서식 칸 입력 + 세액 계산식 단계(엑셀 살아 있는 수식) — 같은 이름은 앞의 것을 쓴다
        _이름 = {x["이름"] for x in 계산식_입력}
        계산식_입력 += [x for x in 식입력 if x["이름"] not in _이름]
        return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), 산식=r.get("산식", []), 계산=계산, 계산식_입력=계산식_입력, 계산식=식단계,
                   키_설명=_자본이득_기간키_설명(계산))
    return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), 산식=r.get("산식", []), 계산=계산, 계산식_입력=계산식_입력,
               키_설명=_자본이득_기간키_설명(계산))


def gift_tax_impl(gift_date, gift_value, relation, recipient_minor, prior_gifts_same_donor, nontaxable, excluded, assumed_debt, prior_deduction_used, marriage_birth, marriage_birth_used, appraisal_fee, share_appraisal_fee, share_appraisal_count, generation_skip, prior_gift_tax_paid, other_credits, filed, prior_deduction_same_donor, prior_tax_base_same_donor, kin_type, kin_degree, prior_gifts_before_2016, prior_surcharge_before_2016, foreign_tax_imposed=0, foreign_tax_base=None) -> dict:
    """server.gift_tax의 본문(서명·설명은 그쪽 참조)."""
    from .server import _GIFT_KIN_DEGREE, _GIFT_RELATION_ALIAS   # 순환 import 회피 — 호출 시점에 가져옴
    rel_in = relation
    relation = _GIFT_RELATION_ALIAS.get(relation.replace(" ", ""), relation)
    if relation not in ("배우자", "직계존속", "직계비속", "기타친족", "기타"):
        try:
            _new_kin = rate_applies("adj_inhgift.revised_kinship", date.fromisoformat(gift_date))
        except (TypeError, ValueError):
            _new_kin = None
        _kin = {True: "4촌 이내 혈족·3촌 이내 인척(2025.3.14. 이후 증여 — 법률 제20777호)",
                False: "6촌 이내 혈족·4촌 이내 인척(2025.3.14. 전 증여 — 법률 제20777호 부칙 제4조로 종전)",
                None: "2025.3.14. 이후 증여는 4촌 이내 혈족·3촌 이내 인척, 그 전 증여는 6촌 이내 혈족·4촌 이내 인척"}[_new_kin]
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"relation='{rel_in}'은(는) 알 수 없는 관계"],
                "허용값": {"배우자": "남편·아내", "직계존속": "부모·조부모(계부모 포함)", "직계비속": "자녀·손자녀", "기타친족": f"{_kin} — 형제자매·삼촌·조카·사촌·장인장모·시부모·사위·며느리 등", "기타": "친족 아닌 사람"},
                "근거": "상속세 및 증여세법 제53조"}
    촌수_자동 = None
    if relation == "기타친족" and kin_type is None and kin_degree is None:
        촌수_자동 = _GIFT_KIN_DEGREE.get(rel_in.replace(" ", ""))
        if 촌수_자동:
            kin_type, kin_degree = 촌수_자동
    r = IG.gift_tax(
        gift_date=gift_date, gift_value=gift_value, relation=relation,
        recipient_minor=recipient_minor, prior_gifts_same_donor=prior_gifts_same_donor,
        nontaxable=nontaxable, excluded=excluded, assumed_debt=assumed_debt,
        prior_deduction_used=prior_deduction_used, marriage_birth=marriage_birth,
        marriage_birth_used=marriage_birth_used, appraisal_fee=appraisal_fee,
        share_appraisal_fee=share_appraisal_fee, share_appraisal_count=share_appraisal_count,
        generation_skip=generation_skip, prior_gift_tax_paid=prior_gift_tax_paid,
        other_credits=other_credits, filed=filed, prior_deduction_same_donor=prior_deduction_same_donor,
        prior_tax_base_same_donor=prior_tax_base_same_donor, kin_type=kin_type, kin_degree=kin_degree,
        prior_gifts_before_2016=prior_gifts_before_2016, prior_surcharge_before_2016=prior_surcharge_before_2016,
        foreign_tax_imposed=foreign_tax_imposed, foreign_tax_base=foreign_tax_base,
    )
    if isinstance(r, dict) and relation != rel_in:
        r["입력 해석"] = f"relation '{rel_in}' → '{relation}'(상증법 제53조 증여재산공제 구분)" + (f", {촌수_자동[0]} {촌수_자동[1]}촌" if 촌수_자동 else "")
    return r


def capital_gains_tax_impl(base, asset_type, acquisition_date, transfer_date, registered, non_business_land, designated_area, heavy_multi_home, houses_count, adjusted_area, exclusion_reason, exclusion_basis, presale_flat_rate_excluded) -> dict:
    """server.capital_gains_tax의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok   # 순환 import 회피 — 호출 시점에 가져옴
    transfer_year = int(transfer_date[:4])
    if asset_type != "분양권" and transfer_year not in rate_years("wht_capgains.asset_tax_years"):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"transfer_date={transfer_date} — 2016~2027 양도분만 지원(2028.1.1. 이후 양도분은 법률 제22151호의 2028.1.1. 시행 개정규정 반영 전)"]}
    판단: list[dict] = []
    if transfer_year == _V27.YEAR_2027_START.year:
        판단.append(_V27.judgement([
            _V27.same("소득세법", "제55조·제104조제1항·제4항(기본세율·자산별 세율)"),
            "과세표준은 입력값 — 2027.1.1. 이후 양도하는 장기거주주택(1세대 1주택·거주 10년 이상·양도가액 30억원 이하)의 기본공제는 연 2,500만원(제103조제1항 단서 신설, 세부는 대통령령 미공포)"], "2027년 양도분 적용 규정"))
    중과사실 = houses_count is not None or exclusion_reason is not None or (adjusted_area is not None and asset_type != "분양권")
    중과 = None
    if heavy_multi_home or 중과사실:
        if asset_type != "주택":
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"heavy_multi_home·houses_count·adjusted_area·exclusion_reason은 주택에만 입력(asset_type={asset_type})"],
                    "필요 입력": {"heavy_multi_home": "false 또는 비워 둠(주택이 아닌 자산)"}}
        if (heavy_multi_home and not 중과사실 and designated_area
                and _chk.parse_named_date("transfer_date", transfer_date) < rate_bounds("wht_capgains.multi_house")[0]):
            return {"error": "지원하지 않음 — 지정지역 다주택 가산(제104조④1호·2호, 2018.4.1. 전 양도)",
                    "문제": ["heavy_multi_home=True·designated_area=True, 2018.4.1. 전 양도: 지정지역 1세대 3주택 이상 등 +10%p(제104조④1호·2호) — 지원하지 않음"],
                    "지원하지 않음": "지정지역 다주택 가산(제104조④1호·2호)"}
        중과 = CG.다주택_중과_판정(acquisition_date, transfer_date, houses_count=houses_count, adjusted_area=adjusted_area,
                            exclusion_reason=exclusion_reason, exclusion_basis=exclusion_basis,
                            heavy_multi_home=heavy_multi_home, flag_only_ok=True)
        if "error" in 중과:
            return 중과
        판단.extend(중과["판단"])
    적용 = bool(중과 and 중과["적용"])
    r = CG.capital_gains_tax_amount(base, asset_type, acquisition_date, transfer_date, registered, non_business_land,
                                    I.income_tax, designated_area=designated_area,
                                    heavy_surcharge=중과["가산세율"] if 적용 else 0.0, heavy_label=중과["구분"] if 적용 else None,
                                    adjusted_area=adjusted_area, presale_flat_rate_excluded=presale_flat_rate_excluded)
    if "error" in r:
        return r
    근거 = r.pop("근거")
    서식 = r.pop("_서식")
    계산 = {"세율구분_코드": 서식["세율구분_코드"], "세율": 서식["세율"], "누진공제": 서식["누진공제"], "가산세율": 서식["가산세율"],
            "귀속연도": int(transfer_date[:4])}
    계산식_입력 = [
        {"이름": "과세표준", "값": base, "설명": "양도소득 과세표준(입력)"},
        {"이름": "세율", "값": 서식["세율"], "설명": "적용 세율(기본세율이면 제55조① 구간 세율)"},
        {"이름": "누진공제", "값": 서식["누진공제"], "설명": "제55조① 기본세율 누진공제액(단일세율이면 0)"},
        {"이름": "가산세율", "값": 서식["가산세율"], "설명": "기본세율에 더하는 세율(비사업용 토지·다주택 중과, 없으면 0)"},
    ]
    식입력, 식단계 = r.pop("_계산식")
    _이름 = {x["이름"] for x in 계산식_입력}
    계산식_입력 += [x for x in 식입력 if x["이름"] not in _이름]
    if 적용:
        근거 = f"{근거}; {중과['근거']}"
        r["다주택_중과"] = {"적용": True, "가산세율": 중과["가산세율"], "구분": 중과["구분"]}
    elif 중과 is not None and 중과["사실입력"]:
        r["다주택_중과"] = {"적용": False, "가산세율": 0.0, "구분": 중과["구분"]}
    for 주의문 in r.pop("주의", []):
        판단.append({"항목": "지정지역 비사업용 토지", "결론": 주의문, "근거": "소득세법 제104조④3호"})
    if 판단:
        return _ok(r, 근거, 판단=판단, 계산=계산, 계산식_입력=계산식_입력, 계산식=식단계)
    return _ok(r, 근거, 계산=계산, 계산식_입력=계산식_입력, 계산식=식단계)


def housing_rental_income_impl(year, houses, other_income_amount, other_taxable_base, comprehensive_rental_income, financial_income, estimated, rate) -> dict:
    """server.housing_rental_income의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok, _rate_year, _등록임대_판정, _주택간주임대료, _주택임대_고가기준   # 순환 import 회피 — 호출 시점에 가져옴
    if not houses or not all(isinstance(h, dict) for h in houses):
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["houses는 [{기준시가, 월세?, 보증금?, ...}] 목록"]}
    문제: list[str] = []
    판단: list[dict] = []
    정리 = []
    for i, h in enumerate(houses):
        nm = h.get("이름") or f"주택{i + 1}"
        소유자 = h.get("소유자", "본인")
        소재 = h.get("소재", "국내")
        if 소유자 not in ("본인", "배우자"):
            문제.append(f"{nm}: 소유자는 '본인' 또는 '배우자'")
        if 소재 not in ("국내", "국외"):
            문제.append(f"{nm}: 소재는 '국내' 또는 '국외'")
        if h.get("겸용"):
            문제.append(f"{nm}: 겸용주택 — 주택 부분 판정(시행령 제8조의2④: 주택 면적 > 사업용 면적이면 전부 주택)을 지원하지 않음. "
                      "판정한 주택 부분만 넣고 겸용=False로 다시 호출")
        if h.get("공동소유") and h.get("주택수_산입") is False and int(h.get("보증금", 0) or 0):
            문제.append(f"{nm}: 주택 수에 넣지 않는 공동소유 주택의 보증금 간주임대료는 지원하지 않음")
        if h.get("공동소유") and not isinstance(h.get("주택수_산입"), bool):
            문제.append(f"{nm}: 공동소유 주택 — 주택 수 판정(시행령 제8조의2③2호: 최대 지분자, 2020~ 수입 600만원 이상·고가주택 30% 초과 지분자 등)을 "
                      "지원하지 않음. 본인 주택 수에 넣는지 주택수_산입(true/false)과 본인 귀속 월세를 넣을 것")
        보증금 = int(h.get("보증금", 0) or 0)
        if 소재 == "국외" and 보증금 and 소유자 == "본인":
            문제.append(f"{nm}: 국외주택 보증금 간주임대료는 지원하지 않음")
        if 소재 == "국내" and h.get("기준시가") is None:
            문제.append(f"{nm}: 국내 주택은 기준시가(원) 입력 — 1주택 비과세 고가주택·소형주택 판정에 필요")
        if 소재 == "국내" and 보증금 and 소유자 == "본인" and not h.get("면적"):
            문제.append(f"{nm}: 보증금이 있으면 면적(㎡) 입력 — 간주임대료 소형주택 제외 판정(제25조①)에 필요")
        월수 = int(h.get("등록_월수", 12) or 12)
        if not (1 <= 월수 <= 12):
            문제.append(f"{nm}: 등록_월수는 1~12")
        정리.append({"이름": nm, "소유자": 소유자, "소재": 소재, "기준시가": int(h.get("기준시가", 0) or 0),
                   "면적": float(h.get("면적", 0) or 0), "월세": int(h.get("월세", 0) or 0), "보증금": 보증금,
                   "일수": h.get("일수"), "산입": (h.get("주택수_산입") if h.get("공동소유") else True),
                   "등록임대": bool(h.get("등록임대")), "등록_월수": 월수, "원본": h})
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    본인 = [h for h in 정리 if h["소유자"] == "본인"]
    if not 본인:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["본인 소유 주택이 없음 — 소유자='본인'인 임대 주택을 넣을 것"]}

    # 1) 주택 수(부부 합산, 국외 포함 — 제12조2호나목·시행령 제8조의2③; 소형주택 제외는 간주임대료에만)
    산입주택 = [h for h in 정리 if h["산입"]]
    주택수 = len(산입주택)
    고가기준 = _주택임대_고가기준[year]
    판단.append({"항목": "주택 수", "결론": f"{주택수}채(본인·배우자 합산, 국외주택 포함" +
                (", 공동소유 중 주택수_산입=False 제외" if len(산입주택) < len(정리) else "") + ")",
                "근거": "소득세법 제12조2호나목, 시행령 제8조의2③"})
    if 주택수 == 1 and 산입주택[0]["소유자"] == "본인":
        h = 산입주택[0]
        if h["소재"] == "국내" and h["기준시가"] <= 고가기준:
            판단.append({"항목": "1주택 비과세", "결론": f"1주택·국내·기준시가 {h['기준시가']:,}원 ≤ {고가기준:,}원 — 주택임대소득 전액 비과세",
                         "근거": "소득세법 제12조2호나목, 시행령 제8조의2⑤" + (" (2022.12.31. 개정 부칙 제11조: 2023 귀속부터 12억)" if year >= rate_rows("income_business.home_price")[1].start else "")})
            if income_value("income.resident_rent", year):
                판단.append({"항목": "거주자 요건", "결론": "2027.1.1. 이후 발생하는 주택임대소득부터 1주택 비과세는 '1개의 주택을 소유하는 거주자'만 — 이 도구는 거주자로 보고 판정함(비거주자면 과세)",
                             "근거": "소득세법 제12조2호나목(2026.12.22. 개정), 법률 제22151호 부칙 제2조①"})
            return _ok({"과세": False, "구분": "비과세(1주택)", "주택_수": 1, "총수입금액": 0, "비과세_수입금액": h["월세"]},
                       "소득세법 제12조2호나목", 판단=판단)
        사유 = "국외주택" if h["소재"] == "국외" else f"기준시가 {h['기준시가']:,}원 > {고가기준:,}원(고가주택)"
        판단.append({"항목": "1주택 비과세", "결론": f"1주택이지만 {사유} — 비과세 제외", "근거": "소득세법 제12조2호나목 괄호"})

    # 2) 총수입금액 = 월세 + 간주임대료(배우자 주택은 주택 수에만 — 보증금 0으로 넘김)
    간주입력 = [{"이름": h["이름"], "기준시가": h["기준시가"], "면적": h["면적"],
                "보증금": h["보증금"] if (h["소유자"] == "본인" and h["소재"] == "국내") else 0,
                **({"일수": int(h["일수"])} if h["일수"] else {})} for h in 산입주택]
    간주 = _주택간주임대료(year, 간주입력, financial_income, estimated, rate)
    if "error" in 간주:
        return 간주
    간주액 = 간주["결과"]["총수입금액_산입액"]
    간주별: dict[str, int] = {}
    if 간주액:
        적수합 = 간주["계산"]["적수_합계"]
        for row in 간주["계산"]["주택별"]:
            간주별[row["주택"]] = int(간주액 * row["적수"] / 적수합) if 적수합 else 0
        # 원 단위 절사 차이는 적수가 가장 큰 주택에 붙인다
        if 간주별:
            k = max(간주별, key=lambda n: next(r["적수"] for r in 간주["계산"]["주택별"] if r["주택"] == n))
            간주별[k] += 간주액 - sum(간주별.values())
    판단 += [{**d, "항목": "간주임대료 — " + d["항목"]} for d in 간주.get("판단", [])]
    주택별 = []
    for h in 본인:
        수입 = h["월세"] + 간주별.get(h["이름"], 0)
        주택별.append({"주택": h["이름"], "월세": h["월세"], "간주임대료": 간주별.get(h["이름"], 0), "수입금액": 수입, "_h": h})
    월세합 = sum(r["월세"] for r in 주택별)
    총수입 = 월세합 + 간주액
    결과: dict[str, Any] = {"주택_수": 주택수, "총수입금액": 총수입, "월세_합계": 월세합, "간주임대료": 간주액}
    계산 = {"주택별": [{k: v for k, v in r.items() if k != "_h"} for r in 주택별]}

    # ── 계산식 단계: 월세(주택별) + 간주임대료(적수 단계) → 총수입금액 → (분리과세) ──
    식입력: list[dict] = []
    식단계: list[dict] = []
    월세이름 = {}
    for k, r in enumerate(주택별, 1):
        식입력.append({"이름": f"월세{k}", "값": r["월세"], "설명": f"{r['주택']} 그 해 본인 귀속 월세·사용료"})
        월세이름[r["주택"]] = f"월세{k}"
    식단계.append({"이름": "월세_합계", "식": "+".join(월세이름.values()), "값": 월세합, "설명": "주택별 월세 합계"})
    if 간주.get("계산식"):
        식입력 += 간주["계산식_입력"]
        식단계 += 간주["계산식"]
    else:
        식입력.append({"이름": "간주임대료", "값": 간주액, "설명": "간주임대료 과세 요건 미충족(제25조①) — 0"})
    식단계.append({"이름": "총수입금액", "식": "월세_합계+간주임대료", "값": 총수입, "설명": "월세 + 간주임대료(시행령 제8조의2⑥)"})

    def 종합참고식() -> None:
        if "종합과세_주택임대분_세액_참고" not in 결과:
            return
        식입력.extend([{"이름": "다른과세표준", "값": other_taxable_base, "설명": "주택임대소득을 뺀 종합소득 과세표준(입력)"},
                     {"이름": "종합_주택임대소득금액", "값": comprehensive_rental_income, "설명": "종합과세 때 주택임대 사업소득금액(입력)"}])
        식단계.extend([
            {"이름": "종합_합산과세표준", "식": "다른과세표준+종합_주택임대소득금액", "값": other_taxable_base + comprehensive_rental_income, "설명": "합산 과세표준"},
            {"이름": "종합_합산세액", "식": I.income_tax_expr("종합_합산과세표준", _rate_year(year)),
             "값": I.income_tax(other_taxable_base + comprehensive_rental_income, _rate_year(year)), "설명": "기본세율(제55조①)"},
            {"이름": "종합_기존세액", "식": I.income_tax_expr("다른과세표준", _rate_year(year)), "값": I.income_tax(other_taxable_base, _rate_year(year)), "설명": "기본세율(제55조①)"},
            {"이름": "종합과세_주택임대분_세액_참고", "식": "종합_합산세액-종합_기존세액", "값": 결과["종합과세_주택임대분_세액_참고"],
             "설명": "종합과세 증가 세액(참고 — 소득공제·세액공제 차이 제외)"}])

    def 종합참고(결과: dict) -> None:
        if other_taxable_base is not None and comprehensive_rental_income is not None:
            종합 = I.income_tax(other_taxable_base + comprehensive_rental_income, _rate_year(year)) - I.income_tax(other_taxable_base, _rate_year(year))
            결과["종합과세_주택임대분_세액_참고"] = 종합
            계산["종합과세_참고"] = (f"기본세율(과세표준 {other_taxable_base:,} + 주택임대 소득금액 {comprehensive_rental_income:,}) − "
                                 f"기본세율({other_taxable_base:,}) = {종합:,}원 — 소득공제·세액공제 차이는 반영하지 않은 참고값")

    # 3) 2천만원 기준 판정
    if 총수입 > 20_000_000:
        판단.append({"항목": "과세 방법", "결론": f"총수입금액 {총수입:,}원 > 2천만원 — 종합과세", "근거": "소득세법 제12조2호나목·제14조③7호"})
        결과.update({"과세": True, "구분": "종합과세"})
        종합참고(결과)
        종합참고식()
        return _ok(결과, "소득세법 제12조2호나목, 제14조③7호, 제25조①", 계산=계산, 판단=판단, 계산식_입력=식입력, 계산식=식단계)
    if income_value("income.small_rent_exempt", year):
        판단.append({"항목": "소액 비과세", "결론": f"총수입금액 {총수입:,}원 ≤ 2천만원 — 2018 귀속까지 비과세",
                     "근거": "소득세법 제12조2호나목 후단(2016.12.20. 개정: 2018.12.31. 이전에 끝나는 과세기간까지), 시행령 제8조의2⑥"})
        결과.update({"과세": False, "구분": "비과세(총수입금액 2천만원 이하)", "비과세_수입금액": 총수입})
        return _ok(결과, "소득세법 제12조2호나목", 계산=계산, 판단=판단, 계산식_입력=식입력, 계산식=식단계)

    # 4) 2019~ 분리과세 선택 가능(제14조③7호, 제64조의2; 법률 제12852호 부칙 제4조: 2019.1.1. 이후 발생 소득분부터)
    if other_income_amount is None:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"총수입금액 {총수입:,}원 ≤ 2천만원 — 분리과세 세액 계산에 other_income_amount(분리과세 주택임대소득을 뺀 종합소득금액) 필요"],
                "필요 입력": {"other_income_amount": "원"}}
    등록수입 = 0
    의무 = []
    for r in 주택별:
        h = r["_h"]
        if not h["등록임대"]:
            continue
        ok, why = _등록임대_판정(year, h["원본"], h["이름"])
        if ok is None:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [why]}
        판단.append({"항목": f"등록임대 — {h['이름']}", "결론": why + ("" if ok else " → 필요경비율 50%"),
                     "근거": "소득세법 시행령 제122조의2①②"})
        if not ok:
            continue
        r["등록기간_수입금액"] = r["수입금액"] * h["등록_월수"] // 12
        등록수입 += r["등록기간_수입금액"]
        신청일 = h["원본"].get("등록신청일")
        if 신청일:
            기간 = income_value("income_business.rental_term", date.fromisoformat(신청일)) or rate_rows("income_business.rental_term")[0].value
            의무.append({"주택": h["이름"], "등록신청일": 신청일, "의무임대기간_년": 기간})
        else:
            의무.append({"주택": h["이름"], "등록신청일": None, "의무임대기간_년": "2020.8.18. 전 신청 4년 / 이후 신청 10년 — 등록신청일 입력 시 확정"})
    일반수입 = 총수입 - 등록수입
    경비 = _floor_won(등록수입, 0.6) + _floor_won(일반수입, 0.5)
    공제 = 0
    if other_income_amount <= 20_000_000 and 총수입:
        공제 = int(4_000_000 * 등록수입 / 총수입) + int(2_000_000 * 일반수입 / 총수입)
    소득금액 = max(0, 총수입 - 경비 - 공제)
    세액 = _floor_won(소득금액, 0.14)
    등록이름 = []
    for k, r in enumerate(주택별, 1):
        if "등록기간_수입금액" not in r:
            continue
        식입력 += [{"이름": f"간주배분{k}", "값": 간주별.get(r["주택"], 0),
                   "설명": f"{r['주택']} 간주임대료 배분액(적수 비율 안분, 원 미만 끝수는 적수 큰 주택)"},
                  {"이름": f"등록월수{k}", "값": r["_h"]["등록_월수"], "설명": f"{r['주택']} 그 해 등록임대로 임대한 월수"}]
        식단계.append({"이름": f"등록수입{k}", "식": f"ROUNDDOWN((월세{k}+간주배분{k})*등록월수{k}/12,0)", "값": r["등록기간_수입금액"],
                     "설명": f"{r['주택']} 등록임대 기간 수입금액(시행령 제122조의2 안분)"})
        등록이름.append(f"등록수입{k}")
    if not 등록이름:
        식입력.append({"이름": "등록임대없음", "값": 0, "설명": "등록임대주택(시행령 제122조의2①) 수입금액 없음"})
        등록이름.append("등록임대없음")
    식입력.append({"이름": "다른종합소득금액", "값": other_income_amount, "설명": "분리과세 주택임대소득을 뺀 종합소득금액(제64조의2② 추가 차감 요건)"})
    식단계 += [
        {"이름": "등록임대_수입금액", "식": "+".join(등록이름), "값": 등록수입, "설명": "등록임대주택 수입금액"},
        {"이름": "일반_수입금액", "식": "총수입금액-등록임대_수입금액", "값": 일반수입, "설명": "그 밖의 주택 수입금액"},
        {"이름": "필요경비", "식": "ROUNDDOWN(등록임대_수입금액*0.6,0)+ROUNDDOWN(일반_수입금액*0.5,0)", "값": 경비,
         "설명": "필요경비율 등록임대 60%·그 밖 50%(제64조의2②)"},
        {"이름": "추가차감", "식": "IF(다른종합소득금액<=20000000,ROUNDDOWN(4000000*등록임대_수입금액/MAX(총수입금액,1),0)"
                              "+ROUNDDOWN(2000000*일반_수입금액/MAX(총수입금액,1),0),0)", "값": 공제,
         "설명": "다른 종합소득금액 2천만원 이하면 400만(등록)·200만(일반)을 수입금액 비율로 안분"},
        {"이름": "분리과세_사업소득금액", "식": "MAX(0,총수입금액-필요경비-추가차감)", "값": 소득금액, "설명": "총수입금액 − 필요경비 − 추가 차감"},
        {"이름": "분리과세_세액", "식": "ROUNDDOWN(분리과세_사업소득금액*0.14,0)", "값": 세액, "설명": "14%(제64조의2①)"},
        {"이름": "분리과세_지방소득세", "식": "ROUNDDOWN(분리과세_세액/10,0)", "값": 세액 // 10, "설명": "소득세의 10%"},
    ]
    판단.append({"항목": "과세 방법", "결론": f"총수입금액 {총수입:,}원 ≤ 2천만원 — 분리과세(14%)와 종합과세 중 선택",
                 "근거": "소득세법 제14조③7호, 제64조의2①, 법률 제12852호 부칙 제4조(2019.1.1. 이후 발생 소득분부터)"})
    판단.append({"항목": "추가 차감", "결론": (f"다른 종합소득금액 {other_income_amount:,}원 ≤ 2천만원 — {공제:,}원 차감(등록·일반 수입금액 비율 안분)"
                                          if other_income_amount <= 20_000_000 else f"다른 종합소득금액 {other_income_amount:,}원 > 2천만원 — 추가 차감 없음"),
                 "근거": "소득세법 제64조의2②, 시행령 제122조의2(등록임대주택과 그 밖의 주택 수입금액 안분 계산식)"})
    if 의무:
        판단.append({"항목": "의무임대기간", "결론": "등록임대 60%·400만원을 적용받으면 의무임대기간(2020.8.18. 이후 등록 신청분 10년, 그 전 4년) 안에 임대하지 않을 때 차액 추징",
                     "근거": "소득세법 제64조의2③2호, 법률 제17757호 부칙 제13조②·제36조"})
    결과.update({"과세": True, "구분": "분리과세 선택 가능", "분리과세_사업소득금액": 소득금액, "분리과세_세액": 세액,
               "분리과세_지방소득세": 세액 // 10, "등록임대_수입금액": 등록수입})
    if 의무:
        결과["의무임대기간"] = 의무
    계산["주택별"] = [{k: v for k, v in r.items() if k != "_h"} for r in 주택별]
    계산["분리과세"] = (f"총수입금액 {총수입:,} − 필요경비(등록 {등록수입:,} × 60% + 일반 {일반수입:,} × 50% = {경비:,}) − 추가 차감 {공제:,} "
                     f"= {소득금액:,}원 × 14% = {세액:,}원")
    종합참고(결과)
    if "종합과세_주택임대분_세액_참고" in 결과:
        종합 = 결과["종합과세_주택임대분_세액_참고"]
        판단.append({"항목": "분리과세 vs 종합과세(참고)", "결론": f"분리과세 {세액:,}원 vs 종합과세 증가분 {종합:,}원 — " +
                     ("분리과세가 적음" if 세액 < 종합 else "종합과세가 적음" if 종합 < 세액 else "같음") + " (공제·감면 차이 제외)",
                     "근거": "소득세법 제64조의2①"})
    종합참고식()
    return _ok(결과, "소득세법 제14조③7호, 제64조의2①②, 시행령 제122조의2", 계산=계산, 판단=판단,
               산식=계산["분리과세"], 계산식_입력=식입력, 계산식=식단계)


def estimated_business_income_impl(year, industry_group, prior_year_revenue, revenues, expenses, base_rate, simple_rate, new_business, multiplier, personal_service) -> dict:
    """server.estimated_business_income의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok, _rate_norm   # 순환 import 회피 — 호출 시점에 가져옴
    if isinstance(year, int) and not isinstance(year, bool) and year > rate_years("income_business.estimate_multiplier")[-1]:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"year={year} — 2016~2027 귀속연도"]}
    base_rate = _rate_norm(base_rate)
    simple_rate = _rate_norm(simple_rate)
    if isinstance(multiplier, str) and multiplier.strip().endswith("%"):
        multiplier = float(multiplier.strip()[:-1]) / 100
    elif multiplier is not None:
        multiplier = float(multiplier)

    # revenues·expenses 구분 검증
    _rev_kinds = {"매출", "보조금", "유형자산처분", "기타"}
    _exp_kinds = {"매입", "임차료", "인건비", "기타", "자산취득"}
    for i, r in enumerate(revenues or []):
        if r.get("구분") not in _rev_kinds:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"revenues 항목 {i+1}: 구분='{r.get('구분')}' 허용값 아님 — {sorted(_rev_kinds)}"]}
    for i, e in enumerate(expenses or []):
        if e.get("구분") not in _exp_kinds:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"expenses 항목 {i+1}: 구분='{e.get('구분')}' 허용값 아님 — {sorted(_exp_kinds)}"]}

    # 기준금액표
    기준표 = {"가": {"간편장부": 300_000_000, "단순경비율": 60_000_000},
              "나": {"간편장부": 150_000_000, "단순경비율": 36_000_000},
              "다": {"간편장부": 75_000_000,  "단순경비율": 24_000_000}}
    if industry_group not in 기준표:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"industry_group='{industry_group}'은(는) 허용값 아님 — '가'|'나'|'다'"]}
    기준 = 기준표[industry_group]
    if personal_service and industry_group != "다":
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"personal_service=true는 다군(수리 및 기타 개인서비스업 중 부가령 제42조제1호 인적용역)에서만 — industry_group='{industry_group}'"]}
    # 영 제143조④2호(2023.2.28. 개정, 부칙 제7조① 2023 과세기간 발생 소득부터): 수리 및 기타 개인서비스업 중 인적용역은 나목(3,600만원)
    인적용역_나목 = personal_service and income_value("income_business.service_group_b", year)
    단순기준 = 기준표["나"]["단순경비율"] if 인적용역_나목 else 기준["단순경비율"]

    # 장부구분
    if new_business:
        장부구분 = "간편장부대상자"
    elif prior_year_revenue < 기준["간편장부"]:
        장부구분 = "간편장부대상자"
    else:
        장부구분 = "복식부기의무자"

    # 배율(소득세법 시행규칙 제67조): 2019 과세기간까지 3.2(간편 2.6), 2020 과세기간부터 3.4(간편 2.8).
    # 기획재정부령 제781호(2020.3.13.) 부칙 제2조(시행일이 속하는 과세기간 발생 소득분부터)·제9조(그 전 과세기간 발생 소득분은 종전 규정).
    배율_근거 = "소득세법 시행규칙 제67조(입력값)"
    if multiplier is None:
        row = select_rate("income_business.estimate_multiplier", year)
        multiplier = row.value[장부구분]
        배율_근거 = row.source

    # 수입금액
    매출 = sum(int(r.get("금액", 0) or 0) for r in revenues if r.get("구분") == "매출")
    보조금 = sum(int(r.get("금액", 0) or 0) for r in revenues if r.get("구분") == "보조금")
    기타 = sum(int(r.get("금액", 0) or 0) for r in revenues if r.get("구분") == "기타")
    유형자산처분 = sum(int(r.get("금액", 0) or 0) for r in revenues if r.get("구분") == "유형자산처분")

    수입금액 = 매출 + 보조금 + 기타
    수입금액_판단 = []
    if 장부구분 == "복식부기의무자" and income_value("income_business.fixed_asset", year):
        수입금액 += 유형자산처분
        수입금액_판단.append(f"복식부기의무자 — 유형자산처분 {유형자산처분:,}원 포함(법 제19조①20호)")
    elif 장부구분 == "복식부기의무자":
        수입금액_판단.append(f"{year}년 귀속 — 유형자산처분 {유형자산처분:,}원 제외(법 제19조①20호는 2018년 귀속부터)")
    else:
        수입금액_판단.append(f"간편장부대상자 — 유형자산처분 {유형자산처분:,}원 제외(법 제19조①20호는 복식부기의무자만)")

    # 적용방법(영 제143조④). 2019년 귀속부터: (신규 또는 직전 수입 기준 미달) 그리고 해당 과세기간 수입 < 제208조⑤2호 금액.
    # 2018년 귀속까지: 신규사업자만 해당 과세기간 수입 요건, 계속사업자는 직전 수입 기준만.
    직전_미달 = prior_year_revenue < 단순기준
    당해_미달 = 수입금액 < 기준["간편장부"]
    if income_value("income_business.current_revenue", year):
        단순대상 = (new_business or 직전_미달) and 당해_미달
    else:
        단순대상 = (new_business and 당해_미달) or (not new_business and 직전_미달)
    적용방법 = "단순경비율" if 단순대상 else "기준경비율"

    판단 = []
    판단.append({"항목": "직전연도 수입금액", "결론": f"{prior_year_revenue:,}원 — {'단순경비율 기준 미만' if (new_business or prior_year_revenue < 단순기준) else '단순경비율 기준 이상'} (기준 {단순기준:,}원"
                 + (", 수리 및 기타 개인서비스업 중 인적용역 — 2023 과세기간부터 나목" if 인적용역_나목 else
                    ", 인적용역은 2022 과세기간까지 다목(2023 과세기간부터 나목 3,600만원)" if personal_service else "") + ")",
                 "근거": "소득령 제143조④" + ("2호나목(2023.2.28. 개정, 부칙 제7조①)" if 인적용역_나목 else "")})
    if (industry_group == "다" and not personal_service and income_value("income_business.service_group_b", year) and not new_business
            and 기준["단순경비율"] <= prior_year_revenue < 기준표["나"]["단순경비율"]):
        판단.append({"항목": "확인", "결론": f"수리 및 기타 개인서비스업 중 부가령 제42조제1호 인적용역이면 2023 과세기간부터 단순경비율 직전 수입 기준 {기준표['나']['단순경비율']:,}원 — personal_service=true로 다시 계산",
                     "근거": "소득령 제143조④2호나목·다목(2023.2.28. 개정)"})
    if income_value("income_business.prior_asset", year) and not new_business:
        판단.append({"항목": "직전연도 수입금액(장부 구분)", "결론": "간편장부대상자 판정의 직전 과세기간 수입금액에서 사업용 유형자산 양도 수입(법 제19조①20호)은 뺀 금액으로 입력",
                     "근거": "소득령 제208조⑤2호(2020.2.11. 개정, 시행일이 속하는 과세기간 소득분부터)"})
    판단.append({"항목": "당해 수입금액", "결론": f"{수입금액:,}원 — {'간편장부 기준 미만' if 수입금액 < 기준['간편장부'] else '간편장부 기준 이상'} (기준 {기준['간편장부']:,}원)"
                 + ("" if (income_value("income_business.current_revenue", year) or new_business) else " — 2018년 귀속까지 계속사업자는 이 요건 없음"),
                 "근거": "소득령 제143조④" + (" (2018.2.13. 개정, 2019년 귀속부터)" if income_value("income_business.current_revenue", year) else " (2018.2.13. 개정 전)")})
    판단.append({"항목": "적용방법", "결론": 적용방법, "근거": "소득령 제143조③④"})

    if 적용방법 == "단순경비율":
        사업소득금액 = _trunc_won(수입금액, 1 - _exact(simple_rate))
        return _ok({"사업소득금액": 사업소득금액},
                   "소득세법 시행령 제143조③",
                   계산={"수입금액": 수입금액, "장부구분": 장부구분, "적용방법": 적용방법, "주요경비": 0,
                         "기준경비율_소득": 0, "한도": None},
                   판단=판단 + [{"항목": "단순경비율 소득", "결론": f"{수입금액:,} × (1 − {simple_rate}) = {사업소득금액:,}원",
                                  "근거": "소득령 제143조③"}])

    # 기준경비율
    매입 = sum(int(r.get("금액", 0) or 0) for r in expenses if r.get("구분") == "매입")
    임차료 = sum(int(r.get("금액", 0) or 0) for r in expenses if r.get("구분") == "임차료")
    인건비 = sum(int(r.get("금액", 0) or 0) for r in expenses if r.get("구분") == "인건비")
    주요경비 = 매입 + 임차료 + 인건비

    주요경비_판단 = []
    기타_지출 = sum(int(r.get("금액", 0) or 0) for r in expenses if r.get("구분") == "기타")
    자산취득_지출 = sum(int(r.get("금액", 0) or 0) for r in expenses if r.get("구분") == "자산취득")
    if 기타_지출 > 0:
        주요경비_판단.append(f"기타 지출 {기타_지출:,}원 — 주요경비에서 제외")
    if 자산취득_지출 > 0:
        주요경비_판단.append(f"자산취득 지출 {자산취득_지출:,}원 — 주요경비에서 제외")

    적용기준경비율 = base_rate / 2 if 장부구분 == "복식부기의무자" else base_rate
    기준경비율_소득 = 수입금액 - 주요경비 - 수입금액 * 적용기준경비율
    기준경비율_소득 = max(0, int(round(기준경비율_소득, 6)))
    단순경비율_소득 = _trunc_won(수입금액, 1 - _exact(simple_rate))
    한도 = _trunc_won(단순경비율_소득, multiplier)
    사업소득금액 = min(기준경비율_소득, 한도)

    판단.append({"항목": "주요경비", "결론": f"매입 {매입:,} + 임차료 {임차료:,} + 인건비 {인건비:,} = {주요경비:,}원 (기타·자산취득 제외)",
                 "근거": "소득령 제143조③"})
    if 주요경비_판단:
        for j in 주요경비_판단:
            판단.append({"항목": "주요경비 제외", "결론": j, "근거": "소득령 제143조③"})
    판단.append({"항목": "기준경비율 소득", "결론": f"{수입금액:,} − {주요경비:,} − {수입금액:,}×{적용기준경비율} = {기준경비율_소득:,}원",
                 "근거": "소득령 제143조③"})
    판단.append({"항목": "단순경비율 소득 × 배율", "결론": f"{단순경비율_소득:,} × {multiplier} = {한도:,}원 (한도)",
                 "근거": f"소득령 제143조③ 단서, {배율_근거}"})
    판단.append({"항목": "사업소득금액", "결론": f"min({기준경비율_소득:,}, {한도:,}) = {사업소득금액:,}원",
                 "근거": "소득령 제143조③"})

    return _ok({"사업소득금액": 사업소득금액},
               "소득세법 시행령 제143조③④, 제208조⑤",
               계산={"수입금액": 수입금액, "장부구분": 장부구분, "적용방법": 적용방법, "주요경비": 주요경비,
                     "기준경비율_소득": 기준경비율_소득, "한도": 한도},
               판단=판단,
               산식=f"수입금액 {수입금액:,} − 주요경비 {주요경비:,} − {수입금액:,}×{적용기준경비율}={기준경비율_소득:,}, 단순경비율 소득×{multiplier}={한도:,} → min = {사업소득금액:,}원")


def other_income_aggregate_impl(year, items) -> dict:
    """server.other_income_aggregate의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok, _specs_from_vocab, _validate_items, _기타소득_분리_원천징수   # 순환 import 회피 — 호출 시점에 가져옴

    _v = _validate_items(items, "kind", _specs_from_vocab("other_income_aggregate", "kind"))
    if _v: return _v

    종합소득_합산_기타소득금액 = 0
    기납부_원천징수세액 = 0
    분리과세_기타소득금액 = 0
    분리과세_원천징수세액 = 0
    비과세_합계 = 0
    항목별 = []
    산식_목록 = []
    근거_목록 = []
    # 제14조③8호가목 열거에서 빠져 선택적 분리과세를 못 하는 종합과세분(2019년 이전: 22호의2·계약금 대체 위약금)
    선택불가_소득 = 0
    선택불가_설명 = []
    기타_주의: list[str] = []

    # 금액 칸에 bool이 오면 오류 (True가 1원으로 계산되던 문제 방지)
    _금액필드 = ["amount", "deposit_substituted", "forfeited", "actual_cost", "actual_expense",
               "unit_bet", "ticket_total", "per_bet_refund", "stake", "employment_exempt_used"]
    for it in items:
        for f in _금액필드:
            v = it.get(f)
            if isinstance(v, bool):
                return {"error": f"입력 확인 필요 — 계산하지 않음",
                        "문제": [f"항목 '{it.get('kind', '')}': {f}에 bool이 입력됨 — 숫자여야 함"]}

    for it in items:
        k = it.get("kind", "")
        amount = int(it.get("amount", 0))
        if k in ("슬롯머신당첨금", "승마투표권환급금") and _chk.is_impossible_ymd(it.get("occurred_on")):
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"{k}: occurred_on — YYYY-MM-DD 형식의 실제 날짜가 필요"]}
        rule = vocab.rule(k, year)
        basis = vocab.basis(k, year)

        if k in ("뇌물", "배임수재", "알선수재"):
            forfeited = int(it.get("forfeited", 0)) if k == "뇌물" else 0
            if k == "뇌물" and forfeited > amount:
                return {"error": f"뇌물 몰수·추징 확정액 {forfeited:,}원이 받은 금액 {amount:,}원을 초과 — 입력 확인 필요"}
            소득 = amount - forfeited
            원천징수세액 = 0
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": 0,
                           "소득금액": 소득, "과세구분": "종합", "원천징수세액": 원천징수세액, "근거": basis})
            종합소득_합산_기타소득금액 += 소득
            if k == "뇌물":
                산식_목록.append(f"{k}: {amount:,}원 − 몰수·추징 {forfeited:,}원 = 소득 {소득:,}원 (제127조①6호다목 원천징수 제외)")
            else:
                산식_목록.append(f"{k}: {amount:,}원 = 소득 {소득:,}원 (제127조①6호다목 원천징수 제외, 무조건 종합과세)")
            근거_목록.extend(basis)

        elif k == "위약금·배상금":
            deposit_substituted = int(it.get("deposit_substituted", 0))
            if deposit_substituted > amount:
                return {"error": f"계약금 대체 위약금 {deposit_substituted:,}원이 위약금 총액 {amount:,}원을 초과 — 입력 확인 필요"}
            소득 = amount
            원천징수세액 = int((amount - deposit_substituted) * rule["원천징수세율"])
            # 과세최저한(소득세법 제84조3호): 건별 기타소득금액이 5만원 이하이면 과세하지 않음
            과세최저한 = rule.get("과세최저한", 50000)
            if 소득 <= 과세최저한:
                소득 = 0
                원천징수세액 = 0
                과세구분표시 = "과세최저한"
            else:
                과세구분표시 = "종합"
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": 0,
                           "소득금액": 소득, "과세구분": 과세구분표시, "원천징수세액": 원천징수세액, "근거": basis})
            종합소득_합산_기타소득금액 += 소득
            기납부_원천징수세액 += 원천징수세액
            if not income_value("income.penalty_separate", year) and 소득 > 0 and deposit_substituted > 0:
                # 2019 시행본까지 제14조③8호가목은 "제127조에 따라 원천징수된 소득"만 — 계약금 대체분(제127조①6호나목 원천징수 제외)은 빠짐
                선택불가_소득 += min(deposit_substituted, 소득)
                선택불가_설명.append(f"계약금 대체 위약금 {min(deposit_substituted, 소득):,}원(원천징수되지 않은 소득, 2020.1.1. 개정 전 제14조③8호가목)")
            산식_목록.append(f"{k}: 총액 {amount:,}원(계약금 대체 {deposit_substituted:,}원 포함), 원천징수 ({amount:,} − {deposit_substituted:,}) × 20% = {원천징수세액:,}원")
            근거_목록.extend(basis)

        elif k == "연금외수령":
            소득 = amount
            원천징수세액 = _trunc_won(amount, rule["원천징수세율"])
            분리과세_기타소득금액 += 소득
            분리과세_원천징수세액 += 원천징수세액
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": 0,
                           "소득금액": 소득, "과세구분": "분리과세", "원천징수세액": 원천징수세액, "근거": basis})
            산식_목록.append(f"{k}: {amount:,}원 × 15% = {원천징수세액:,}원 (제14조③8호나목 무조건 분리과세, 종합소득 합산액·기납부세액에서 제외)")
            근거_목록.extend(basis)

        elif k == "직무발명보상금_퇴직후":
            if rule.get("미지원"):
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"직무발명보상금_퇴직후({year}년): {rule['미지원']} — 이 종류로 계산하지 않음"]}
            employment_exempt_used = int(it["employment_exempt_used"])
            비과세한도 = rule["비과세한도"]
            비과세 = max(0, min(amount, 비과세한도 - employment_exempt_used))
            # 제12조5호라목 단서(2023.12.31. 개정): 사용자등과 특수관계에 있는 자가 받는 보상금은 비과세 제외 —
            # 법률 제19933호 부칙 제2조②: 2024.1.1. 이후 소득을 지급받는 경우부터(지급일 기준, paid_date 없으면 귀속연도 = 지급연도로 봄)
            _특수제외 = rule.get("특수관계자비과세제외", False)
            if it.get("paid_date"):
                try:
                    _pdd = date.fromisoformat(str(it["paid_date"])[:10])
                except ValueError:
                    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"{k}: paid_date={it['paid_date']!r} — 지급일 YYYY-MM-DD"]}
                _특수제외 = vocab.rule_on(k, int(_pdd.strftime("%Y%m%d"))).get("특수관계자비과세제외", False)
                if _pdd.year != year:
                    기타_주의.append(f"{k}: 지급일 {_pdd}이 귀속연도 {year}년과 다름 — 기타소득 수입시기는 지급받은 날(시행령 제50조①)이라 귀속연도를 다시 확인")
            if _특수제외 and it.get("related_party") is True:
                비과세 = 0
                기타_주의.append(f"{k} {amount:,}원: 지급한 사용자등과 특수관계자 — 비과세 없이 전액 과세(소득세법 제12조5호라목 단서, 2024.1.1. 이후 지급분)")
            elif _특수제외 and it.get("related_party") is None and 비과세 > 0:
                기타_주의.append(f"{k}: 2024.1.1. 이후 지급분은 사용자등과 특수관계(시행령 제18조제3항)이면 비과세 없음 — "
                              "related_party를 넣지 않아 특수관계 아님으로 보고 계산(특수관계자면 related_party=true)")
            소득 = amount - 비과세
            원천징수세율 = rule.get("원천징수세율", 0.2)
            원천징수세액 = _trunc_won(소득, 원천징수세율) if 소득 > 0 else 0
            비과세_합계 += 비과세
            if not income_value("income.retired_invention_separate", year) and 소득 > 0:
                선택불가_소득 += 소득
                선택불가_설명.append(f"직무발명보상금_퇴직후 {소득:,}원(제21조①22호의2는 2020.1.1. 개정 전 제14조③8호가목 열거에 없음)")
            종합소득_합산_기타소득금액 += 소득
            기납부_원천징수세액 += 원천징수세액
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 비과세, "필요경비": 0,
                           "소득금액": 소득, "과세구분": "종합", "원천징수세액": 원천징수세액, "근거": basis})
            산식_목록.append(f"{k}: {amount:,}원 − 비과세 {비과세:,}원(한도 {비과세한도:,}원 − 재직 중 비과세 사용 {employment_exempt_used:,}원) = 소득 {소득:,}원, 원천징수 {소득:,} × {원천징수세율 * 100:.0f}% = {원천징수세액:,}원")
            근거_목록.extend(basis)

        elif k == "복권당첨금":
            actual_cost = int(it.get("actual_cost", 0))
            if actual_cost > amount:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"복권당첨금: 구입비 {actual_cost:,}원이 당첨금 {amount:,}원을 초과"]}
            소득 = amount - actual_cost
            필요경비 = actual_cost
            과세최저한 = rule.get("과세최저한", 50000)
            # 제84조: 2023.1.1. 이후 지급분은 당첨금(분할 지급이면 합계) 건별 200만원 이하(2호), 그 전은 기타소득금액 건별 5만원 이하(3호)
            당첨금기준 = rule.get("과세최저한기준") == "당첨금"
            if (amount if 당첨금기준 else 소득) <= 과세최저한:
                최저한설명 = (f"당첨금 {amount:,}원 ≤ {과세최저한:,}원(제84조2호, 2023.1.1. 이후 지급분)" if 당첨금기준
                          else f"소득금액 {소득:,}원 ≤ {과세최저한:,}원(제84조3호)")
                소득, 원천징수세액, 과세구분표시 = 0, 0, "과세최저한"
            else:
                원천징수세액, 세율설명 = _기타소득_분리_원천징수(소득, rule)
                과세구분표시 = "분리과세"
            분리과세_기타소득금액 += 소득
            분리과세_원천징수세액 += 원천징수세액
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": 필요경비,
                           "소득금액": 소득, "과세구분": 과세구분표시, "원천징수세액": 원천징수세액, "근거": basis})
            if 과세구분표시 == "과세최저한":
                산식_목록.append(f"{k}: {amount:,}원 − 구입비 {actual_cost:,}원 → {최저한설명} 과세최저한으로 과세 제외, 원천징수 0")
            else:
                산식_목록.append(f"{k}: {amount:,}원 − 구입비 {actual_cost:,}원 = 소득금액 {소득:,}원, 원천징수 {세율설명} = {원천징수세액:,}원 (제14조③8호라목 무조건 분리과세, 제129조①6호)")
            근거_목록.extend(basis)

        elif k == "승마투표권환급금":
            unit_bet = int(it.get("unit_bet", 0))
            # 적중한 개별투표당 환급금(기본: 이 항목의 환급금), 건별 권면 표시 금액 합계(제84조1호)
            개별환급금 = int(it.get("per_bet_refund", amount))
            if unit_bet > amount or 개별환급금 > amount:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"승마투표권환급금: 단위투표금액 {unit_bet:,}원·개별투표당 환급금 {개별환급금:,}원은 환급금 {amount:,}원을 넘을 수 없음"]}
            소득 = amount - unit_bet
            # 2016.6.30.까지 원인 발생분(법률 제13558호 부칙): 제84조1호 = 권면 합계 10만원 이하이고 단위투표금액당 환급금이 단위투표금액의 100배 이하
            종전, 개정 = rate_rows("income.racing_floor")
            종전84 = False
            if income_value("income.gaming_midyear", year):
                if not it.get("occurred_on"):
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": ["승마투표권환급금: 2016년은 과세최저한(제84조1호)이 2016.7.1.에 바뀜 — occurred_on(환급금 지급 원인 발생일 YYYY-MM-DD) 필요"]}
                종전84 = str(it["occurred_on"]) < 개정.start.isoformat()
            # 제84조1호 가·나목: 권면 합계 요건을 빼고 먼저 본다
            기준 = 종전.value if 종전84 else 개정.value
            가목 = 기준["정액기준"] is not None and 개별환급금 <= 기준["정액기준"]
            나목 = (unit_bet > 0 and 개별환급금 <= unit_bet * 100
                  and (기준["배수기준상한"] is None or 개별환급금 <= 기준["배수기준상한"]))
            과세최저한_조건 = False
            if 가목 or 나목:
                if it.get("ticket_total") in (None, ""):
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"승마투표권환급금 {amount:,}원: 과세최저한(소득세법 제84조1호)은 건별 권면 표시 금액 합계가 10만원 이하여야 함 — ticket_total(권면 금액 합계) 입력 필요"]}
                ticket_total = int(it["ticket_total"])
                과세최저한_조건 = ticket_total <= 100000
            if 과세최저한_조건:
                소득, 원천징수세액, 과세구분표시 = 0, 0, "과세최저한"
            else:
                원천징수세액, 세율설명 = _기타소득_분리_원천징수(소득, rule)
                과세구분표시 = "분리과세"
            분리과세_기타소득금액 += 소득
            분리과세_원천징수세액 += 원천징수세액
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": unit_bet,
                           "소득금액": 소득, "과세구분": 과세구분표시, "원천징수세액": 원천징수세액, "근거": basis})
            if 과세최저한_조건:
                사유 = ("단위투표금액의 100배 이하(2016.6.30.까지 발생분)" if 종전84 else
                      "개별투표당 환급금 10만원 이하(가목)" if 가목 else "단위투표금액의 100배 이하이면서 200만원 이하(나목)")
                산식_목록.append(f"{k}: 권면 합계 {ticket_total:,}원 ≤ 100,000원이고 {사유} → 과세최저한(소득세법 제84조1호)으로 과세 제외, 원천징수 0")
            else:
                산식_목록.append(f"{k}: 환급금 {amount:,}원 − 단위투표금액 {unit_bet:,}원 = 소득금액 {소득:,}원, 원천징수 {세율설명} = {원천징수세액:,}원 (소득세법 제21조①4호·제37조①1호, 제14조③8호마목 무조건 분리과세)")
            근거_목록.extend(basis)

        elif k == "슬롯머신당첨금":
            stake = int(it.get("stake", 0))
            if stake > amount:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"슬롯머신당첨금: 투입금액 {stake:,}원이 당첨금 {amount:,}원을 초과"]}
            # 제84조2호: 2016.6.30.까지 발생분 건별 500만원 미만, 2016.7.1.부터 건별 200만원 이하(법률 제13558호 부칙)
            종전, 개정 = rate_rows("income.slot_floor")
            종전84 = False
            if income_value("income.gaming_midyear", year):
                if not it.get("occurred_on"):
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": ["슬롯머신당첨금: 2016년은 과세최저한(제84조2호)이 2016.7.1.에 바뀜(500만원 미만 → 200만원 이하) — occurred_on(당첨일 YYYY-MM-DD) 필요"]}
                종전84 = str(it["occurred_on"]) < 개정.start.isoformat()
            과세최저한 = 종전.value if 종전84 else 개정.value
            if (amount < 과세최저한) if 종전84 else (amount <= 과세최저한):
                소득, 원천징수세액, 과세구분표시 = 0, 0, "과세최저한"
            else:
                소득 = amount - stake      # 제37조①2호: 당첨 당시 슬롯머신등에 투입한 금액이 필요경비
                원천징수세액, 세율설명 = _기타소득_분리_원천징수(소득, rule)
                과세구분표시 = "분리과세"
            분리과세_기타소득금액 += 소득
            분리과세_원천징수세액 += 원천징수세액
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": stake,
                           "소득금액": 소득, "과세구분": 과세구분표시, "원천징수세액": 원천징수세액, "근거": basis})
            if 과세구분표시 == "과세최저한":
                산식_목록.append(f"{k}: 당첨금 {amount:,}원 " + ("< 5,000,000원(2016.6.30.까지 발생분)" if 종전84 else "≤ 2,000,000원") + " → 과세최저한(소득세법 제84조2호)으로 과세 제외, 원천징수 0")
            else:
                산식_목록.append(f"{k}: 당첨금 {amount:,}원 − 투입금액 {stake:,}원 = 소득금액 {소득:,}원, 원천징수 {세율설명} = {원천징수세액:,}원 (소득세법 제21조①14호·제37조①2호, 제14조③8호마목 무조건 분리과세)")
            근거_목록.extend(basis)

        elif k == "서화골동품양도":
            held = int(it.get("held_years", 0) or 0)
            actual = int(it.get("actual_cost", 0) or 0)
            # 2020.2.11. 개정 시행령 부칙 제36조: 시행일이 속하는 과세기간 전 발생분만 종전 규정 → 2020 과세기간 전체가 구간제
            구간제 = income_value("income.art_expense_bands", year)
            if it.get("business_setup") and income_value("income.art_business", year):
                과세구분표시, 소득, 원천징수세액, 필요경비, 비과세 = "제외", 0, 0, 0, 0
                산식_목록.append(f"{k}: 사업장을 갖추는 등 사업 형태 거래 → 기타소득이 아니라 사업소득(소득세법 제21조②, 2021.1.1. 이후)")
            elif it.get("museum"):
                과세구분표시, 소득, 원천징수세액, 필요경비, 비과세 = "비과세", 0, 0, 0, amount
                산식_목록.append(f"{k}: 박물관·미술관 양도 {amount:,}원 → 비과세(소득세법 제12조5호)")
            elif it.get("living_domestic_artist") or amount < rule.get("과세기준가액", 60000000):
                과세구분표시, 소득, 원천징수세액, 필요경비, 비과세 = "제외", 0, 0, 0, 0
                사유 = "양도일 현재 생존한 국내 원작자 작품" if it.get("living_domestic_artist") else "개당·점당 6천만원 미만"
                산식_목록.append(f"{k}: {amount:,}원 — {사유} → 과세 대상 아님(소득세법 시행령 제41조⑭)")
            else:
                if 구간제:   # 2020 과세기간부터: 1억 이하 90%, 초과분 80%(보유 10년 이상 90%)
                    기준금액 = 구간제["구간한도"]
                    율경비 = (_floor_won(amount, 구간제["기본율"]) if (held >= 10 or amount <= 기준금액)
                           else 구간제["기본경비"] + _floor_won(amount - 기준금액, 구간제["초과율"]))
                    율설명 = '보유 10년 이상 90%' if held >= 10 else ('1억 이하 90%' if amount <= 기준금액 else '1억까지 90%·초과분 80%')
                else:        # 2019 과세기간까지: 받은 금액의 80%(보유 10년 이상 90%)
                    율경비 = _trunc_won(amount, 0.9 if held >= 10 else 0.8)
                    율설명 = '2019년까지 — ' + ('보유 10년 이상 90%' if held >= 10 else '80%')
                필요경비 = max(율경비, actual)
                소득 = amount - 필요경비
                원천징수세액 = _trunc_won(소득, rule.get("원천징수세율", 0.2))
                과세구분표시, 비과세 = "분리과세", 0
                분리과세_기타소득금액 += 소득
                분리과세_원천징수세액 += 원천징수세액
                산식_목록.append(f"{k}: {amount:,}원 − 필요경비 max(율 {율경비:,}, 실제 {actual:,}) = 소득금액 {소득:,}원"
                                 f"({율설명}), 원천징수 20% = {원천징수세액:,}원 (무조건 분리과세, 시행령 제87조2호)")
            비과세_합계 += 비과세
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 비과세, "필요경비": 필요경비,
                           "소득금액": 소득, "과세구분": 과세구분표시, "원천징수세액": 원천징수세액, "근거": basis})
            근거_목록.extend(basis)

        elif k in ("산업재산권대여", "공익사업지상권대여", "일시적인적용역", "주택입주지체상금"):
            수입일 = str(it.get("receipt_date") or "")
            if 수입일:
                if not _chk.is_ymd(수입일) or int(수입일[:4]) != year:
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"{k}: receipt_date '{수입일}'는 {year}년 안의 YYYY-MM-DD여야 함"]}
                rule = vocab.rule_on(k, int(수입일.replace("-", "")))
                basis = vocab.basis_on(k, int(수입일.replace("-", "")))
            elif "필요경비율" not in rule:
                # 시행령 제87조: 2018.3.31.까지 발생분 1호나목 100분의 80, 2018.4.1.부터 1호의2 100분의 70(2018.2.13. 개정)
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"{k}({year}년): 필요경비율이 해당 연도 중에 바뀜(2018.3.31.까지 발생분 80%, 2018.4.1.부터 70% — 소득세법 시행령 제87조1호나목·1호의2) — receipt_date(YYYY-MM-DD, 받은 날) 입력 필요"]}
            필요경비율 = rule.get("필요경비율", 0)
            actual_expense = int(it.get("actual_cost", it.get("actual_expense", 0)))
            과세대상금액 = amount
            필요경비 = min(과세대상금액, max(과세대상금액 * 필요경비율, actual_expense))
            소득 = amount - 필요경비
            원천징수세율 = rule.get("원천징수세율", 0.2)
            원천징수세액 = _trunc_won(소득, 원천징수세율) if 소득 > 0 else 0
            # 과세최저한(소득세법 제84조3호): 건별 기타소득금액이 5만원 이하이면 과세하지 않음
            과세최저한 = rule.get("과세최저한", 50000)
            if 소득 <= 과세최저한:
                소득 = 0
                원천징수세액 = 0
                과세구분표시 = "과세최저한"
            else:
                과세구분표시 = "종합"
            종합소득_합산_기타소득금액 += 소득
            기납부_원천징수세액 += 원천징수세액
            항목별.append({"kind": k, "총수입금액": amount, "비과세": 0, "필요경비": int(필요경비),
                           "소득금액": int(소득), "과세구분": 과세구분표시, "원천징수세액": 원천징수세액, "근거": basis})
            if rule.get("주의"): 산식_목록.append(f"{k} 주의: {rule['주의']}")
            if 수입일 and income_value("income.misc_expense_note", year):
                산식_목록.append(f"{k}: 받은 날 {수입일} → 2018.3.31.까지 발생분 80%, 2018.4.1.부터 70%(시행령 제87조1호나목·1호의2) 중 {필요경비율 * 100:.0f}% 적용")
            if 소득 == 0:
                산식_목록.append(f"{k}: {amount:,}원 − 필요경비 {int(필요경비):,}원 = 소득금액 {int(amount - 필요경비):,}원 → 건별 5만원 이하 과세최저한(제84조3호)으로 과세 제외, 원천징수 0")
            else:
                산식_목록.append(f"{k}: {amount:,}원 × 필요경비율 {필요경비율 * 100:.0f}% = {int(amount * 필요경비율):,}원, 실제경비 {actual_expense:,}원 → 필요경비 max({int(amount * 필요경비율):,}, {actual_expense:,}) = {int(필요경비):,}원, 소득 {int(소득):,}원, 원천징수 {int(소득):,} × {원천징수세율 * 100:.0f}% = {원천징수세액:,}원")
            근거_목록.extend(basis)

    # 선택적 분리과세 판정(제14조③8호가목): 열거된 호의 원천징수된 기타소득금액 합계가 300만원 이하
    # 뇌물·배임수재·알선수재(23·24호)는 열거 밖. 2019년 이전은 22호의2와 원천징수되지 않은 계약금 대체 위약금도 열거 밖(2019.12.31. 개정, 2020.1.1. 시행)
    _뇌물등_소득 = sum(h["소득금액"] for h in 항목별 if h["kind"] in ("뇌물", "배임수재", "알선수재"))
    _종합대상_소득 = sum(h["소득금액"] for h in 항목별 if h["과세구분"] == "종합" and h["kind"] not in ("뇌물", "배임수재", "알선수재")) - 선택불가_소득

    선택적_분리과세_가능 = _종합대상_소득 > 0 and _종합대상_소득 <= 3_000_000
    선택적_분리과세_적용시_종합합산_기타소득금액 = (_뇌물등_소득 + 선택불가_소득) if 선택적_분리과세_가능 else 종합소득_합산_기타소득금액
    if 선택불가_설명:
        산식_목록.append("선택적 분리과세 대상 아님(반드시 종합과세): " + ", ".join(선택불가_설명))

    return _ok({
        "종합소득_합산_기타소득금액": int(종합소득_합산_기타소득금액),
        "기납부_원천징수세액": int(기납부_원천징수세액),
        "분리과세_기타소득금액": int(분리과세_기타소득금액),
        "분리과세_원천징수세액": int(분리과세_원천징수세액),
        "비과세_합계": int(비과세_합계),
        "선택적_분리과세_가능": 선택적_분리과세_가능,
        "선택적_분리과세_적용시_종합합산_기타소득금액": int(선택적_분리과세_적용시_종합합산_기타소득금액),
    }, 근거_목록, 항목별=항목별, 산식=산식_목록, **({"주의": 기타_주의} if 기타_주의 else {}))
