"""별지50(을) 유보 과목의 기초·증감을 모아 서식 행과 입력·가정의 합계 근거를 쓴다."""

from ..engine.inputs import is_number, numeric_bool_issue
from .cells import _set_money, write_header


# 별지50(을) 과목 묶음: 같은 과목의 유보·△유보를 한 줄로(종류 이름 우선, 없으면 구분 문구·도구로 판단)
_유보_과목명 = {"퇴직연금충당금": "퇴직연금충당금", "퇴직급여충당금": "퇴직급여충당금 한도초과",
               "대손충당금": "대손충당금 한도초과", "대손금": "대손금 부인", "미지급기부금": "미지급기부금",
               "포인트 충당부채": "포인트 충당부채", "판매보증 충당부채": "판매보증 충당부채"}


def _유보_가족(text: str) -> str | None:
    """과목 이름에서 묶음 키 찾기 — 띄어쓰기가 달라도 같은 과목('포인트충당부채 설정' = '포인트 충당부채 사용')."""
    t = str(text).replace(" ", "")
    for fam in ("퇴직연금충당금", "퇴직급여충당금", "대손충당금", "대손금", "미지급기부금", "포인트 충당부채", "판매보증 충당부채"):
        if fam.replace(" ", "") in t:
            return fam
    return None


def _유보_과목(s: dict, tool: str) -> str | None:
    """세무조정 한 줄의 별지50(을) 과목 묶음 키(없으면 None — 그 줄 이름 그대로)."""
    for text in (str(s.get("종류") or ""), str(s.get("구분") or "")):
        fam = _유보_가족(text)
        if fam:
            return fam
    구분 = str(s.get("구분") or "")
    if tool == "bad_debt_adjustment":
        return "대손충당금" if "한도초과" in 구분 else "대손금"
    if tool == "retirement_allowance_adjustment":
        return "퇴직연금충당금" if "연금" in 구분 else "퇴직급여충당금"
    return None


def check_reserve_inputs(tool, args, i):
    """기초잔액이 참거짓이면 하위 도구 호출과 서식 작성을 멈춘다."""
    if not isinstance(args, dict):
        return
    path = f"calls[{i}].args"
    issue = None
    if tool == "bad_debt_adjustment":
        issue = numeric_bool_issue(args, ("prior_excess",), path)
    elif tool == "retirement_allowance_adjustment":
        issue = (numeric_bool_issue(args, ("prior_disallowed",), path) or
                 numeric_bool_issue(args.get("pension"), ("prior_deducted",), f"{path}.pension"))
    elif tool == "tax_adjustment_schedule" and isinstance(args.get("opening_reserves"), list):
        for j, row in enumerate(args["opening_reserves"]):
            issue = numeric_bool_issue(row, ("amount",), f"{path}.opening_reserves[{j}]")
            if issue:
                break
    if issue:
        raise ValueError(issue)


def _유보_기초(last_call, calls: list, 결과들: list) -> dict[str, int]:
    """별지50(을) ②기초잔액 — 전기 유보를 입력으로 받은 call에서(유보 +, △유보 −). 입력이 없는 과목은 넣지 않는다."""
    out: dict[str, int] = {}
    i = last_call("bad_debt_adjustment")
    if i is not None:
        a = (calls[i] or {}).get("args") or {}
        check_reserve_inputs("bad_debt_adjustment", a, i)
        if "prior_excess" in a:
            out["대손충당금"] = int(a.get("prior_excess") or 0)       # 전기 대손충당금 한도초과(유보)
        v = ((결과들[i].get("data") or {}).get("계산") or {}).get("전기부인 유보 채권(전기말 가산)")
        if isinstance(v, (int, float)):
            out["대손금"] = int(v)                                      # 전기 부인 대손금(유보)
    i = last_call("retirement_allowance_adjustment")
    if i is not None:
        a = (calls[i] or {}).get("args") or {}
        check_reserve_inputs("retirement_allowance_adjustment", a, i)
        if "prior_disallowed" in a:
            out["퇴직급여충당금"] = int(a.get("prior_disallowed") or 0)   # 퇴직급여충당금 부인누계(유보)
        pen = a.get("pension")
        if isinstance(pen, dict) and "prior_deducted" in pen and not (pen.get("book_provision") or 0):
            out["퇴직연금충당금"] = -int(pen.get("prior_deducted") or 0)  # 신고조정 손금산입 누계(△유보)
    # 연도별 세무조정 묶음에 넣은 기초 유보(전기 자본금과 적립금조정명세서(을) 기말잔액) — 이름이 같은 과목의 ②기초잔액으로
    i = last_call("tax_adjustment_schedule")
    if i is not None:
        a = (calls[i] or {}).get("args") or {}
        check_reserve_inputs("tax_adjustment_schedule", a, i)
        for o in a.get("opening_reserves") or []:
            if isinstance(o, dict) and o.get("name") and is_number(o.get("amount")):
                key = _유보_가족(o["name"]) or str(o["name"])
                out.setdefault(key, 0)
                out[key] += int(o["amount"])
    return out


def _세무조정(결과들, i: int | None) -> list[dict]:
    if i is None:
        return []
    return [s for s in ((결과들[i].get("result") or {}).get("세무조정") or []) if isinstance(s, dict)]


def write_reserve_source(plan, calls, 결과들, _유보_call, ws_inp, bold, header_fill):
    # 유보 소스(별지50을): 감가상각 서식 시트마다 한 행(그 시트 칸을 가리킴) + income_adjustment_total 유보·△유보
    # (income_adjustment_total이 없으면 각 도구 call의 세무조정 유보)
    _유보_rows: list[dict] = []
    _dep_cols = {"별지20정률": ("⑪", "㉗", "㉖"), "별지20정액": ("㉕", "㉔", "㉓")}
    _dep_vals: set = set()
    for tinfo in plan.entries:
        if tinfo["key"] not in _dep_cols:
            continue
        ids = _dep_cols[tinfo["key"]]
        cells = {s["id"]: s["cell"] for s in plan.by_key[tinfo["key"]].get("slots", [])}
        sh = tinfo["sheet"]
        _유보_rows.append({
            "과목": f"감가상각비 한도초과({결과들[tinfo['call_idx']].get('label') or '감가상각자산'})",
            "기초": f"='{sh}'!{cells[ids[0]]}",
            "감소": f"='{sh}'!{cells[ids[1]]}",
            "증가": f"='{sh}'!{cells[ids[2]]}",
            "기말": "=B{r}-C{r}+D{r}",
            "비고": "",
        })
        dres = 결과들[tinfo["call_idx"]].get("result") or {}
        for k in ("상각부인액", "전기부인액_추인"):
            if isinstance(dres.get(k), (int, float)) and dres.get(k):
                _dep_vals.add(dres[k])
    _유보_src = [_유보_call] if _유보_call is not None else [
        i for i, cd in enumerate(결과들) if cd.get("tool") != "depreciation_adjustment"]
    # 같은 과목(대손충당금·퇴직급여충당금 등)은 한 줄로 모으고, ②기초잔액은 그 과목의 전기 유보를 입력으로 받은 call에서 가져온다.
    # 기초를 준 call이 없으면 0이 아니라 빈칸 + 비고 안내, 감소가 있으면 ⑤기말도 빈칸(기초 없이 감소만 빼 음수가 되지 않게).
    _기초 = _유보_기초(plan.last_call, calls, 결과들)
    _묶음: dict[str, dict] = {}
    _유보_내역: list[tuple[str, str, int, str]] = []   # (과목, 감소|증가, 금액, 출처) — '입력·가정' 아래 표, ③·④는 이 표의 SUMIFS
    for i in _유보_src:
        _tool_i = 결과들[i].get("tool", "")
        for s in _세무조정(결과들, i):
            처분 = s.get("소득처분", "")
            if 처분 not in ("유보", "△유보"):
                continue
            금액 = s.get("금액", 0)
            if not isinstance(금액, (int, float)):
                continue
            adj_key = s.get("종류", s.get("구분", ""))
            이름 = s.get("구분", "") or adj_key
            if any(t["key"] in _dep_cols for t in plan.entries):
                # 감가상각 서식 시트 행과 같은 금액(상각부인액·전기부인액 추인)이면 그 행에서 처리됨
                if adj_key == "감가상각비 한도초과" or ("상각" in f"{이름}{adj_key}" and 금액 in _dep_vals):
                    continue
            감소 = 처분 == "△유보" or s.get("조정") in ("손금산입", "익금불산입")
            fam = _유보_과목(s, _tool_i)
            key = fam or (이름 if i == _유보_call else adj_key)
            g = _묶음.setdefault(key, {"과목": _유보_과목명.get(fam, key), "가족": fam, "감소": 0, "증가": 0})
            g["감소" if 감소 else "증가"] += int(금액)
            _유보_내역.append((g["과목"], "감소" if 감소 else "증가", int(금액),
                             f"{결과들[i].get('label') or _tool_i} — {이름} ({s.get('조정', '')}, {처분})"))
    for fam, v in _기초.items():   # 기초만 있고 당기 증감이 없는 과목도 줄로(기말 = 기초)
        if v and fam not in _묶음:
            _묶음[fam] = {"과목": _유보_과목명.get(fam, fam), "가족": fam, "감소": 0, "증가": 0}
    for key, g in _묶음.items():
        기초 = _기초.get(g["가족"] or key)
        if 기초 is not None:
            _유보_rows.append({"과목": g["과목"], "기초": 기초, "감소": g["감소"], "증가": g["증가"],
                              "기말": "=B{r}-C{r}+D{r}", "비고": ""})
        elif g["감소"]:
            _유보_rows.append({"과목": g["과목"], "기초": None, "감소": g["감소"], "증가": g["증가"], "기말": None,
                              "비고": "②기초잔액 자료 없음 — 전기 유보를 넣고 ⑤ = ② − ③ + ④"})
        else:
            _유보_rows.append({"과목": g["과목"], "기초": None, "감소": 0, "증가": g["증가"],
                              "기말": "=B{r}-C{r}+D{r}", "비고": "②기초잔액 자료 없음(전기 유보가 있으면 ②에 넣음)"})
    # ③감소·④증가: 세무조정 유보·△유보 한 줄씩 '입력·가정' 아래 표에 두고 과목·구분별 SUMIFS(숫자를 박지 않음)
    if any(not str(r.get("감소", "")).startswith("=") for r in _유보_rows):
        r0 = ws_inp.max_row + 2
        write_header(ws_inp, r0, ["별지50(을) 과목", "구분", "출처(세무조정)", "금액"], bold, header_fill)
        for k, (과목, 구분, 금액, 출처) in enumerate(_유보_내역, 1):
            ws_inp.cell(r0 + k, 1, 과목); ws_inp.cell(r0 + k, 2, 구분); ws_inp.cell(r0 + k, 3, 출처)
            _set_money(ws_inp.cell(r0 + k, 4), 금액)
        r1, r2 = r0 + 1, r0 + max(1, len(_유보_내역))
        def _sumifs(구분: str) -> str:
            return (f"=SUMIFS('입력·가정'!$D${r1}:$D${r2},'입력·가정'!$A${r1}:$A${r2},A{{r}},"
                    f"'입력·가정'!$B${r1}:$B${r2},\"{구분}\")")
        for r in _유보_rows:
            if str(r.get("감소", "")).startswith("="):
                continue   # 감가상각 서식 시트 칸을 가리키는 행
            if sum(x[2] for x in _유보_내역 if x[0] == r["과목"] and x[1] == "감소") == (r.get("감소") or 0):
                r["감소"] = _sumifs("감소")
            if sum(x[2] for x in _유보_내역 if x[0] == r["과목"] and x[1] == "증가") == (r.get("증가") or 0):
                r["증가"] = _sumifs("증가")
    return _유보_rows
