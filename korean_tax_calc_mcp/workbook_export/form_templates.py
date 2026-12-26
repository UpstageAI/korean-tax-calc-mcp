"""신고 서식을 호출별로 고르고, 서식 간 수식 참조를 연결한다. forms에서 순서대로 호출한다."""

import re as _re

from .reserves import _세무조정


class FormPlan:
    """내보내기 한 건에서 고른 서식과 그 서식들이 공유하는 시트·셀 주소."""

    def __init__(self) -> None:
        self.entries: list[dict] = []
        self.groups: dict[str, list[dict]] = {}
        self.merged_calls: dict[str, list[int]] = {}
        self.skipped: set[str] = set()
        self.omissions: list[tuple[str, str]] = []
        self.by_key: dict[str, dict] = {}
        self.sheet_names: dict[str, str] = {}
        self.cells: dict[str, str] = {}
        self.slots: dict[str, dict[str, tuple[str, str]]] = {}
        self.cross: dict[tuple[str, str], tuple[str, str]] = {}
        self.ok_calls: dict[str, list[int]] = {}

    def last_call(self, tool_name: str) -> int | None:
        indices = self.ok_calls.get(tool_name) or []
        return indices[-1] if indices else None

    def assign_sheet_names(self):
        # one_sheet 틀(부동산임대공급가액명세서·가산세액 명세 등): 같은 도구 call을 한 장의 행으로 모은다 — 마지막 call 시트 하나만
        for _k in {t["key"] for t in self.entries if t["one_sheet"]}:
            _idx = [t["call_idx"] for t in self.entries if t["key"] == _k]
            self.merged_calls[_k] = _idx
            self.entries = [t for t in self.entries if t["key"] != _k or t["call_idx"] == _idx[-1]]

        # 같은 틀을 여러 call이 채울 때 시트 이름 규칙:
        #  - 신고서 한 부에 한 장인 서식(틀 per_return — 별지3·별지15·별지34 등): 마지막 call이 이름 그대로인 본 시트,
        #    앞선 call은 '<시트> (호출 N)'(N = calls 안 순번)으로 따로 남긴다. 본 시트끼리 교차 참조한다.
        #  - 자산·거래마다 한 장인 서식(별지20·별지84 등): 첫 call이 본 시트, 다음은 '<시트> (2)'…
        for tinfo in self.entries:
            self.groups.setdefault(tinfo["key"], []).append(tinfo)
        for _lst in self.groups.values():
            if _lst[0]["per_return"]:
                for tinfo in _lst:
                    tinfo["main"] = tinfo is _lst[-1]
                    if not tinfo["main"]:
                        tinfo["sheet"] = f"{tinfo['sheet']} (호출 {tinfo['call_idx'] + 1})"
            else:
                for n, tinfo in enumerate(_lst, 1):
                    tinfo["main"] = n == 1
                    if n > 1:
                        tinfo["sheet"] = f"{tinfo['sheet']} ({n})"
        self.entries.sort(key=_tpl_sort_key)


# 신고 서식의 표시 순서. 같은 틀은 본 시트를 앞에 두고 호출 순서대로 쓴다.
DEPRECIATION_FORMS = ("별지20정률", "별지20정액")
_RENDER_ORDER = {
    "별지3": 1, "별지15": 2, "별지23갑": 3, "별지23을": 4,
    "별지34": 4.5,
    "별지32": 4.6, "별지33": 4.7,
    "별지20정률": 5, "별지20정액": 5.5, "별지16의2": 6, "별지26갑": 6.1, "별지26을": 6.2, "별지50을": 7,
    "부가22": 8, "부가근거63": 9, "부가근거64": 10, "종소배당": 11, "종소근로": 12,
    "별지84": 13, "별지84세액": 14, "별지84부표1": 15,
    "부가21": 7.5, "부가21간주공급": 7.6, "부가21대손": 7.65, "부가21카드": 7.7, "부가21가산세": 7.8, "부가22매입": 8,
    "부가15": 8.5, "부가15한도없음": 8.5, "부가19": 8.6, "부가25": 8.7,
    "증여10": 16, "원천23의1": 17, "원천23의1법인": 17, "원천23의1국내": 17.1,
    "원천21": 16.5, "원천23의5": 18, "원천23의5법인": 18,
    "별지4": 1.5, "별지8갑": 1.6,
    "국조30갑": 20, "국조31갑": 20.1, "국조31을": 20.2, "국조31병": 20.3, "국조32갑": 20.4, "국조32을": 20.5,
    "국조47": 21, "국조48": 21.1,
    # 2016~2020 사업연도의 구 서식 판 — 현행 서식과 같은 자리
    "국조16갑": 19, "국조20": 19.5,
    "국조신고서_2015": 19.5, "국조신고서_2020": 19.5, "국조신고서_2021": 19.5,
    "국조47_2021": 21, "법인81": 21, "국조48_2021": 21.1, "법인82": 21.1,
}
# 부가가치세 신고서 연도 판(2016~2024, 2025년 제1기 예정)은 현행 신고서 자리(부속 서식 앞)
for _y in ("2016", "2017", "2018", "2019", "2020", "2021", "2022", "2023", "2025a"):
    _RENDER_ORDER[f"부가21_{_y}"] = 7.5
# 국제거래명세서 구 서식(국외특수관계인별 한 장, 5장까지)은 장 번호 순
for _y in ("2016", "2017", "2018", "2021"):
    for _n in range(1, 6):
        _RENDER_ORDER[f"국조명세서_{_y}_{_n}"] = 19 + _n / 100


def _tpl_sort_key(t):
    return (_RENDER_ORDER.get(t["key"], 99), not t.get("main", True), t["call_idx"])


def select_templates(calls, 결과들, templates):
    plan = FormPlan()
    for i, cd in enumerate(결과들):
        if cd["error"] or not cd["result"]:
            continue
        tool = cd.get("tool", "")
        tpl_list = templates.get(tool, [])
        if not tpl_list:
            continue
        for tpl in tpl_list:
            tkey = tpl["key"]
            # when 조건이 있으면 계산식_입력/결과 값으로 평가하여 거짓이면 렌더하지 않음
            when = tpl.get("when")
            if when:
                계산식_입력 = (cd.get("data") or {}).get("계산식_입력", [])
                입력_값 = {inp["이름"]: inp["값"] for inp in 계산식_입력}
                결과_값 = cd.get("result", {}) or {}
                # [입력.이름] 구문을 입력_값["이름"]으로, [결과.키] 구문을 결과_값["키"]로 치환
                # FALSE/TRUE는 Python bool로 변환
                def _when_repl(m):
                    prefix = m.group(1)  # "입력.이름" 또는 "결과.키"
                    if prefix.startswith("입력."):
                        return f"입력_값[{prefix[3:]!r}]"
                    elif prefix.startswith("결과."):
                        return f"결과_값[{prefix[3:]!r}]"
                    return f"{prefix}"
                when_py = _re.sub(r"\[([^]]+)\]", _when_repl, when)
                when_py = when_py.replace("FALSE", "False").replace("TRUE", "True")
                if not eval(when_py, {"__builtins__": {}}, {"입력_값": 입력_값, "결과_값": 결과_값}):
                    plan.skipped.add(tkey)
                    # 목록_생략_조건 [{when, 이름, t}]: 만들지 않은 이유가 그 조건이면 목록에 한 줄(예: 2021년 전 사업연도 — 구 서식 미확인)
                    for _sk in tpl.get("목록_생략_조건", []):
                        _sk_py = _re.sub(r"\[([^]]+)\]", _when_repl, _sk["when"]).replace("FALSE", "False").replace("TRUE", "True")
                        try:
                            _hit = eval(_sk_py, {"__builtins__": {}}, {"입력_값": 입력_값, "결과_값": 결과_값})
                        except (KeyError, TypeError):
                            _hit = False
                        if _hit and (_sk["이름"], _sk["t"]) not in plan.omissions:
                            plan.omissions.append((_sk["이름"], _sk["t"]))
                    continue
            # requires_args: 그 입력이 있는 call에서만 만든다(예: 공통사용재화 공급이 없으면 부가근거63 없음)
            req = tpl.get("requires_args")
            if req and not ((calls[i] or {}).get("args") or {}).get(req):
                plan.skipped.add(tkey)
                continue
            # unless_tool: 그 도구 call이 있으면 그 도구의 서식이 같은 칸을 채우므로 만들지 않음(부가22매입 ↔ common_input_tax)
            if tpl.get("unless_tool") and any(not c2["error"] and c2["result"] and c2.get("tool") == tpl["unless_tool"]
                                              for c2 in 결과들):
                continue
            plan.entries.append({"key": tkey, "sheet": tpl["sheet"], "form": tpl["form"], "tool": tool,
                               "call_idx": i, "per_return": bool(tpl.get("per_return")),
                               "one_sheet": bool(tpl.get("one_sheet"))})
    plan.assign_sheet_names()
    return plan


def prepare_form_references(plan, templates, 결과들):
    for tinfo in plan.entries:
        if tinfo.get("main", True):
            plan.sheet_names[tinfo["key"]] = tinfo["sheet"]
        if tinfo["key"] not in plan.by_key:
            for _tpl in templates.get(tinfo["tool"], []):
                if _tpl["key"] == tinfo["key"]:
                    plan.by_key[tinfo["key"]] = _tpl
                    break
        tpl = plan.by_key.get(tinfo["key"])
        if tpl is None:
            continue
        for s in tpl.get("slots", []):
            sid = s["id"]
            cell = s["cell"]
            plan.cells[sid] = cell

    # plan.cross: {(ref_key, ref_id): (sheet, cell)} — cross 참조 lookup용
    # 1단계: 모든 템플릿의 slots 수집 (tkey → {sid: (sheet, cell)})
    # (같은 틀이 여러 시트면 본 시트 — 다른 틀에서 {틀key!id}로 가리키는 시트)
    for tinfo in plan.entries:
        if not tinfo.get("main", True):
            continue
        tpl = plan.by_key[tinfo["key"]]
        plan.slots[tinfo["key"]] = {}
        for s in tpl.get("slots", []):
            plan.slots[tinfo["key"]][s["id"]] = (tinfo["sheet"], s["cell"])

    # 도구별 성공 call 순번(calls 순서). 서식 칸에 들어갈 값은 그 값을 만든 call에서만 가져온다
    # (예전처럼 calls의 몇 번째 자리로 가정하지 않음).
    for i, cd in enumerate(결과들):
        if not cd.get("error") and cd.get("result"):
            plan.ok_calls.setdefault(cd.get("tool", ""), []).append(i)
    # 별지50(을)은 income_adjustment_total 중 유보·△유보가 있는 마지막 call(없으면 마지막 call)로 만든다
    _adj_calls = plan.ok_calls.get("income_adjustment_total", [])
    _유보_call = next((i for i in reversed(_adj_calls)
                      if any(str(s.get("소득처분", "")).lstrip("△") == "유보" for s in _세무조정(결과들, i))),
                     _adj_calls[-1] if _adj_calls else None)

    # tool: "*" (별지50을)는 유보 행이 1개 이상일 때 추가
    # (income_adjustment_total의 세무조정에서 유보 + depreciation 유보 행 포함)
    _has_유보 = any(s.get("소득처분") == "유보" for i in range(len(결과들)) for s in _세무조정(결과들, i)) \
        or any(k in plan.slots for k in DEPRECIATION_FORMS)
    if templates.get("*", []) and _has_유보 and "별지50을" not in plan.groups:
        별지50_tpl = templates["*"][0]
        sheet_name = 별지50_tpl["sheet"]
        adj_call_idx = _유보_call if _유보_call is not None else 0
        tinfo_50 = {"key": "별지50을", "sheet": sheet_name, "form": 별지50_tpl["form"],
                   "tool": "*", "call_idx": adj_call_idx, "main": True, "per_return": True}
        plan.entries.append(tinfo_50)
        plan.sheet_names["별지50을"] = sheet_name
        plan.by_key["별지50을"] = 별지50_tpl
        plan.slots["별지50을"] = {}
        for s in 별지50_tpl.get("slots", []):
            plan.slots["별지50을"][s["id"]] = (sheet_name, s["cell"])
        # 별지50을 추가 후 다시 정렬하여 올바른 순서 유지
        plan.entries.sort(key=_tpl_sort_key)
    # adj_slots 구축: adjustment → [(시트명, 셀, check_path, call_idx)] — 시트마다(같은 틀 여러 장이면 각각)
    adj_slots: dict[str, list[tuple[str, str, str, int]]] = {}
    for tinfo in plan.entries:
        tpl = plan.by_key[tinfo["key"]]
        for s in tpl.get("slots", []):
            adj = s.get("adjustment")
            if adj:
                adj_slots.setdefault(adj, []).append((tinfo["sheet"], s["cell"], s.get("adjustment_check", s.get("check", "")),
                                                      tinfo["call_idx"]))
    _connect_slot_references(plan)
    return _유보_call, adj_slots


def _cross_references(formula, cross_refs):
    for m in _re.finditer(r"\{([^}]+)\}", formula):
        rest = m.group(1)
        if "!" in rest:
            ref_key, ref_id = rest.split("!", 1)
            cross_refs.add((ref_key, ref_id))


def _connect_slot_references(plan):
    # 2단계: {틀key!id} cross 참조 파싱 (slot 수식 + table 열 수식)
    cross_refs: set[tuple[str, str]] = set()
    for tinfo in plan.entries:
        tpl = plan.by_key[tinfo["key"]]
        for s in tpl.get("slots", []):
            f = s.get("f", "") or ""
            _cross_references(f, cross_refs)
        for tbl in tpl.get("tables", []):
            for col_spec in tbl.get("cols", {}).values():
                if isinstance(col_spec, str):
                    _cross_references(col_spec, cross_refs)

    # 3단계: plan.cross 구성 (대상이 없는 cross 참조는 제외 — 렌더러에서 fallback 처리)
    for ref_key, ref_id in cross_refs:
        if ref_key in plan.slots and ref_id in plan.slots[ref_key]:
            plan.cross[(ref_key, ref_id)] = plan.slots[ref_key][ref_id]
        # 대상이 없으면 제외 (render_form_sheet에서 fallback 값 사용)
