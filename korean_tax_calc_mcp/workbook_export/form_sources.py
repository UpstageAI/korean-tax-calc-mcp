"""세무조정·부가세·금융소득 계산 결과를 서식 표의 행과 다른 서식 칸의 참조로 바꾼다."""

from fractions import Fraction

from ..forms_workbook import tool_value
from .reserves import _세무조정


def _조정_rows(결과들, i: int | None) -> tuple[list[dict], list[dict]]:
    """income_adjustment_total 세무조정 → 별지15 가산·차감 행. 기부금 한도초과(차가감 뒤 가산, 별지3 105)는 빼다."""
    add: list[dict] = []
    sub: list[dict] = []
    for s in _세무조정(결과들, i):
        if s.get("구분") == "기부금 한도초과" and "조정구분" not in s:
            continue
        조정 = s.get("조정", "")
        금액 = s.get("금액", 0)
        if not isinstance(금액, (int, float)):
            continue
        처분 = s.get("소득처분", "")
        if 조정 in ("익금산입", "손금불산입"):
            # 별지15 작성방법: 익금산입·손금불산입(가산) — 상여 100·배당 200·기타소득 300·유보 400·기타사외유출 500·기타 600
            # △유보는 표에 없으나 가산 쪽에 오면 유보와 같은 400; 표에 없는 처분은 ""(잘못된 코드 방지)
            if 처분 == "상여":
                코드 = "100"
            elif 처분 == "배당":
                코드 = "200"
            elif 처분 == "기타소득":
                코드 = "300"
            elif 처분 in ("유보", "△유보"):
                코드 = "400"
            elif 처분 == "기타사외유출":
                코드 = "500"
            elif 처분 == "기타":
                코드 = "600"
            elif 처분 == "임시유보":      # 국조령 제22조~제25조: 임시유보 700·이전소득 배당 810·출자의 증가 820
                코드 = "700"
            elif 처분 == "이전소득 배당":
                코드 = "810"
            elif 처분 == "출자의 증가":
                코드 = "820"
            else:
                코드 = ""
            add.append({"과목": s.get("구분", ""), "금액": 금액, "처분": 처분, "코드": 코드,
                        "종류": s.get("종류", s.get("구분", ""))})
        elif 조정 in ("손금산입", "익금불산입"):
            # 별지15 작성방법: 손금산입·익금불산입(차감) — 유보·△유보 100·기타 200
            코드 = "100" if 처분 in ("유보", "△유보") else ("200" if 처분 == "기타" else ("300" if 처분 == "출자의 증가" else ""))
            sub.append({"과목": s.get("구분", ""), "금액": 금액, "처분": 처분, "코드": 코드,
                        "종류": s.get("종류", s.get("구분", ""))})
    return add, sub


# 피출자법인 소스: dividend_received_deduction 결과 → SPEC대로 {이름, 지분율(%)=출자비율×100}
def _피출자_rows(결과들, i: int | None) -> list[dict]:
    if i is None:
        return []
    return [{"이름": inv.get("이름", ""), "지분율(%)": inv.get("출자비율", 0) * 100}
            for inv in (결과들[i].get("result") or {}).get("피출자법인별", [])]


def corporate_sources(plan, 결과들):
    # ── source_data 구축 (테이블 소스 + cross fallback용) ──
    # 표 source는 그 값을 만든 call에서 만든다. _call_src[call_idx]는 그 call의 시트에만 쓰는 source,
    # source_data는 본 시트(같은 도구를 여러 번 부르면 마지막 call) 기준 기본값.
    source_data: dict[str, list[dict]] = {}
    _call_src: dict[int, dict[str, list[dict]]] = {}
    for i in plan.ok_calls.get("income_adjustment_total", []):
        a, b = _조정_rows(결과들, i)
        _call_src.setdefault(i, {}).update({"조정_가산": a, "조정_차감": b})
    source_data["조정_가산"], source_data["조정_차감"] = _조정_rows(결과들, plan.last_call("income_adjustment_total"))
    for i in plan.ok_calls.get("dividend_received_deduction", []):
        _call_src.setdefault(i, {})["피출자법인"] = _피출자_rows(결과들, i)
    source_data["피출자법인"] = _피출자_rows(결과들, plan.last_call("dividend_received_deduction"))
    return source_data, _call_src


def add_vat_sources(plan, calls, 결과들, source_data, _call_src):
    # 공통사용재화 소스: common_input_tax args common_asset_sales → {순번: 1..} (call마다)
    for i in plan.ok_calls.get("common_input_tax", []):
        args = (calls[i] or {}).get("args", {}) or {}
        _재화_rows = [{"순번": idx, "공급가액": int(sale.get("sale_price", 0))}
                      for idx, sale in enumerate(args.get("common_asset_sales") or [], 1)]
        _call_src.setdefault(i, {})["공통사용재화"] = _재화_rows
        source_data.setdefault("공통사용재화", _재화_rows)

    # 부가 별지22 2.(불공제 사유별): vat_input_tax_deduction 마지막 call — 세금계산서 수취분을 사유(①~⑧)별로 묶음
    _vid = plan.last_call("vat_input_tax_deduction")
    if _vid is not None:
        _사유행 = {k: {"매수": 0, "공급가액": 0, "매입세액": 0, "항목": []} for k in range(1, 9)}
        _성격행 = {"사업무관": 2, "비영업용승용차": 3, "접대": 4, "면세사업": 5, "토지관련": 6}
        _v_items = ((calls[_vid] or {}).get("args") or {}).get("items") or []
        _v_calc = ((결과들[_vid].get("data") or {}).get("계산") or {}).get("항목별") or []
        for n, row in enumerate(_v_calc):
            it = _v_items[n] if n < len(_v_items) and isinstance(_v_items[n], dict) else {}
            불공제 = (row.get("세액") or 0) - (row.get("공제세액") or 0)
            사유 = row.get("불공제사유") or ""
            if not 사유 or 불공제 <= 0 or it.get("증빙", "세금계산서") != "세금계산서":
                continue
            k = _성격행.get(it.get("성격", ""))
            if k is None:
                k = 7 if "①8호" in 사유 else (1 if "①2호" in 사유 or "①1호" in 사유 else None)
            if k is None:
                continue
            공급가액 = it.get("실제공급가액") or it.get("공급가액")
            if 공급가액 is None and it.get("공급대가") is not None:
                공급가액 = int(it["공급대가"] * 100 / 110)
            d = _사유행[k]
            d["매수"] += 1
            d["공급가액"] += int(공급가액 or 0)
            d["매입세액"] += int(불공제)
            d["항목"].append(str(row.get("항목", "")))
        _불공제_rows = [{"매수": d["매수"] or None, "공급가액": d["공급가액"] or None,
                        "매입세액": d["매입세액"] or None, "비고": ", ".join(d["항목"])}
                       for d in (_사유행[k] for k in range(1, 9))]
        _불공제_rows.append({"매수": "=SUM(D12:D19)", "공급가액": "=SUM(E12:E19)",
                            "매입세액": "=SUM(F12:F19)", "비고": ""})
        source_data["22_불공제"] = _불공제_rows

    # 부가 별지22 5.(재계산): input_tax_recalculation call마다 당기(마지막 이력) 재계산 한 행
    _재계산_rows: list[dict] = []
    _재계산_calls: list[int] = []
    for i in plan.ok_calls.get("input_tax_recalculation", []):
        dat = 결과들[i].get("data") or {}
        이력 = dat.get("이력") or []
        last = 이력[-1] if 이력 and isinstance(이력[-1], dict) else None
        if not last or not last.get("재계산"):
            continue
        args = (calls[i] or {}).get("args") or {}
        체감 = 0.05 if args.get("asset_type") == "건물·구축물" else 0.25
        _재계산_calls.append(i)
        _재계산_rows.append({
            "매입세액": (dat.get("결과") or {}).get("매입세액", args.get("input_tax")),
            "경감률": round(max(0.0, 1 - 체감 * int(last.get("경과과세기간수") or 0)), 6),
            "비율": last.get("변동"),
        })
    if _재계산_rows:
        source_data["22_재계산"] = _재계산_rows
    return _vid, _재계산_calls


# 배당명세·이자명세 소스: financial_income_aggregate 계산.항목별 → {코드, 일련번호, 항목, 금액, 대상?, 가산?} (call마다)
def _금융_rows(cd: dict) -> tuple[list[dict], list[dict], list[str]]:
    calc_dict = (cd.get("data") or {}).get("계산", {})
    항목별 = calc_dict.get("항목별", [])
    판단목록 = (cd.get("data") or {}).get("판단", [])
    # 판단목록에서 입력 순서 복구 (계산.항목별은 dict라 순서 없음)
    순서맵 = {h["항목"]: idx for idx, h in enumerate(판단목록)}
    gu_base = calc_dict.get("Gross-up 기준액")          # Gross-up 대상금액(합계 행 ⑥)
    gu_rate = calc_dict.get("가산율")                    # 가산율
    gu_target_sum = sum(it.get("금액", 0) for it in 항목별 if it.get("구분") == "GU대상")
    _배당_rows: list[dict] = []
    _이자_rows: list[dict] = []
    배당_메모: list[str] = []
    # 코드 매핑: 배당 GU대상=21, GU비대상=22, 출자공동=28, 이자=13, 제외는 제외
    코드맵 = {"GU대상": "21", "GU비대상": "22", "출자공동": "28", "이자": "13", "제외": None}
    for item in 항목별:
        구분 = item.get("구분", "")
        코드 = 코드맵.get(구분)
        if 코드 is None:
            continue  # 제외는 넣지 않음
        항목명 = item.get("항목", "").replace("_", " ")
        금액 = item.get("금액", 0)
        row: dict = {"코드": 코드, "일련번호": 0, "항목": 항목명, "금액": 금액,
                     "_순서": 순서맵.get(item.get("항목", ""), 999)}
        # Gross-up 대상금액이 합계 행에만 있는지 행별 배분 가능한지 판정
        if 구분 == "GU대상" and gu_base is not None and gu_rate is not None \
                and gu_base == gu_target_sum:
            # 전액이 가산 대상 → 행별로 대상·가산 채움
            row["대상"] = 금액
            row["가산"] = int(Fraction(금액) * Fraction(str(gu_rate)))  # 원 미만 절사(정수 연산)
        if 구분 in ("GU대상", "GU비대상", "출자공동"):
            _배당_rows.append(row)
        elif 구분 == "이자":
            _이자_rows.append(row)
    # 코드 오름차순, 같은 코드 안에서는 입력 순서(_순서)로 정렬, 일련번호는 코드별 1부터
    for rows in (_배당_rows, _이자_rows):
        rows.sort(key=lambda r: (r["코드"], r["_순서"]))
        last_code, seq = None, 0
        for r in rows:
            seq = 1 if r["코드"] != last_code else seq + 1
            last_code = r["코드"]
            r["일련번호"] = seq
            del r["_순서"]
    # Gross-up 대상금액이 합계 행에만 있을 때 배당 시트 메모 안내
    if gu_base is not None and gu_target_sum and gu_base != gu_target_sum \
            and any(r["코드"] == "21" for r in _배당_rows):
        배당_메모.append("Gross-up 대상금액은 합계 행에만(행별 배분 기준 없음)")
    return _배당_rows, _이자_rows, 배당_메모


def add_financial_sources(plan, 결과들, source_data, _call_src):
    for i in plan.ok_calls.get("financial_income_aggregate", []):
        b_rows, i_rows, b_memo = _금융_rows(결과들[i])
        _call_src.setdefault(i, {}).update({"배당명세": b_rows, "이자명세": i_rows})
        if b_memo:
            _call_src[i]["배당명세_메모"] = b_memo

    _fid = plan.last_call("financial_income_aggregate")
    if _fid is not None:
        source_data["배당명세"] = _call_src[_fid]["배당명세"]
        source_data["이자명세"] = _call_src[_fid]["이자명세"]


def link_adjustment_sources(결과들, source_data, _call_src, adj_slots):
    # connection: adjustment 소스 행의 금액을 렌더된 서식 slot 참조로 치환(도구 값이 같은 시트만)
    # 1) 종류가 slot adjustment 이름과 같으면 그 칸, 2) 아니면 같은 계정 묶음(기업업무추진비·업무용승용차·기부금 등)
    #    adjustment 칸 중 도구 값이 금액과 같은 칸이 하나뿐일 때 그 칸 — 과목 이름을 자유롭게 적어도 서식 칸을 가리킴
    _가족어 = ("기업업무추진비", "접대비", "업무용승용차", "기부금", "감가상각", "대손", "퇴직", "수입배당금")

    def _adj_tv(call_idx: int, check_path: str):
        res = 결과들[call_idx].get("data") or {}   # cd["data"]에는 nested "결과"가 있음
        paths = check_path.split("+") if check_path else []
        vals = [tool_value(res, p) for p in paths]
        if not vals or any(not isinstance(v, (int, float)) for v in vals):
            return None
        return sum(vals)

    _조정_소스들 = [source_data] + [v for v in _call_src.values() if "조정_가산" in v]
    for src in _조정_소스들:
        _쓴_칸: set = set()   # 한 별지15(소스) 안에서 한 칸을 두 행이 가리키지 않게
        for src_name in ("조정_가산", "조정_차감"):
            for row in src.get(src_name, []):
                kind = row.get("종류", row.get("과목", ""))
                amount = row.get("금액", 0)
                if not isinstance(amount, (int, float)) or not amount:
                    continue
                hit = None
                for 시트명, 셀, check_path, call_idx in adj_slots.get(kind, []):
                    if _adj_tv(call_idx, check_path) == amount:
                        hit = (시트명, 셀)
                        break
                if hit is None:
                    글 = f"{row.get('과목', '')} {row.get('종류', '')}"
                    fam = {w for w in _가족어 if w in 글}
                    cand = [(시트명, 셀) for label, lst in adj_slots.items() if fam & {w for w in _가족어 if w in label}
                            for 시트명, 셀, check_path, call_idx in lst
                            if (시트명, 셀) not in _쓴_칸 and _adj_tv(call_idx, check_path) == amount]
                    if len(set(cand)) == 1:
                        hit = cand[0]
                if hit is not None:
                    row["금액"] = f"='{hit[0]}'!{hit[1]}"
                    _쓴_칸.add(hit)
