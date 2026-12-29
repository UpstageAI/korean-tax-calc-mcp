"""업무무관 가지급금·가수금 적수와 지급이자 손금불산입, 인정이자를 계산한다."""

import re
from datetime import date, timedelta

from ..rate_table import known_rate, rate_bounds, rate_years
from ..errors import NoYearTable
from ..exact import trunc_won


def jeoksu(movements, year_end):
    """movements=[(날짜, 증감액)] → 잔액×일수 합(일별 잔액, 기말 포함)."""
    mv = sorted(movements); total, bal = 0, 0
    for i, (d, amt) in enumerate(mv):
        bal += amt
        nxt = date.fromisoformat(mv[i + 1][0]) if i + 1 < len(mv) else date.fromordinal(date.fromisoformat(year_end).toordinal() + 1)
        total += bal * (nxt - date.fromisoformat(d)).days
    return total


def nonbusiness_interest(loans, unknown_creditor=None):
    """업무무관자산 등 관련 지급이자(법인세법 제28조①4호). loans=[(이자, 차입금적수)], unknown_creditor=(이자, 적수, 원천세)는 먼저 부인.
    → 지급이자 × min(1, 업무무관 적수 합 ÷ 차입금 적수)"""
    out = {}
    if unknown_creditor:
        i, _, wh = unknown_creditor
        out["채권자불분명 사채이자(상여)"] = i - wh; out["원천세(기타사외유출)"] = wh
    def f(unrelated_jeoksu):
        interest = sum(i for i, _ in loans); borrow = sum(j for _, j in loans)
        return {**out, "지급이자": interest, "차입금적수": borrow, "업무무관적수": unrelated_jeoksu,
                "손금불산입(기타사외유출)": interest * min(unrelated_jeoksu, borrow) // borrow}  # 원 미만 절사(책자 233쪽)
    return f


# ── 업무무관 가지급금 등 지급이자 판정(Claude 2026-10-28) ─────────────────────────
# 연도표 — 법제처 efYd=각 연도 1231 원문 대조(법인세법 제28조, 시행령 제51조·제53조·제55조·제106조, 시행규칙 제28조·제44조).
#  · 규칙 제44조 각 호(영 제53조① 단서 → 규칙 제28조① → 제44조): 2016~2026 1·2·3·4·5·6·7·8호 내용 같음
#    (2019.3.20. '사용인'→'직원' 용어 정비, 2021 '소득할 주민세'→'개인지방소득세', 2026 '제132조'→'제131조' 인용 정비).
#  · 7의2호(중소기업 직원 주택구입·전세자금 대여액) 신설 — 규칙 제774호(2020.3.13.) 부칙 제2조
#    "이 규칙은 2020년 1월 1일 이후 개시하는 사업연도분부터 적용한다." → 개시일 2020-01-01 이후 사업연도만.
#  · 동시 적용 순위(영 제55조 1·2·4·6호, 2016~2026 같음). 법률 조항은 2018 사업연도까지 법 제28조⑤,
#    2019.1.1. 이후 개시 사업연도부터 법 제28조③(법률 제16008호 2018.12.24. 부칙 제2조 일반적 적용례).
#  · 영 제53조②산식(지급이자 × 자산가액 합계(총차입금 한도) ÷ 총차입금), ③적수·동일인 가수금 상계, ④차입금 제외
#    (1호 금융회사 등 차입금, 2호 기업구매자금대출) — 2016~2026 문언 같음. 규칙 제28조②(약정 있어 상계 불가) 같음.
#  · 적수의 초일·말일: 영 제53조③은 "적수로 계산"만 정함 — 대여일 산입·회수일 불산입·사업연도 말일 산입(실무 관행)으로 계산하고 판단에 표시.
_NB_RULE_7_2_FROM = rate_bounds("cit_expense.employee_housing")[0]

_NB_LOAN_KIND = {  # 입력 표기 → (구분, 영 제55조 순위)
    None: ("일반", 6), "일반": ("일반", 6), "차입금": ("일반", 6),
    "채권자불분명": ("채권자불분명", 1), "채권자불분명사채": ("채권자불분명", 1),
    "비실명": ("비실명", 2), "비실명채권": ("비실명", 2), "지급받은자불분명": ("비실명", 2),
    "건설자금": ("건설자금", 4), "건설자금이자": ("건설자금", 4),
    "기업구매자금": ("기업구매자금", 0), "기업구매자금대출": ("기업구매자금", 0),
    "금융회사제외차입금": ("금융회사제외차입금", 0),
}

_NB_TARGETS = {"대표이사": "임원", "대표자": "임원", "임원": "임원", "직원": "직원", "주주": "주주",
               "특수관계법인": "법인", "기타특수관계인": "기타", "비특수관계인": "비특수관계인"}

_NB_REASONS = {  # 사유 → 규칙 제44조 호(None이면 가지급금 등에 포함)
    "업무무관대여": None, "가지급금": None, "기타": None,
    "미지급소득세대납": "1호", "국외투자법인비용대납": "2호", "우리사주취득자금": "3호", "퇴직금전환금": "4호",
    "대표자상여소득세대납": "5호", "급료가불": "6호", "경조사비대여": "7호", "학자금대여": "7호",
    "주택자금대여": "7의2호", "자산관리공사출자법인대여": "8호",
}


def _nb_d(s, what):
    try:
        return date.fromisoformat(str(s))
    except ValueError:
        raise ValueError(f"{what} 날짜 형식 확인 필요(YYYY-MM-DD): {s}")


def _nb_jeoksu(moves, fs, fe):
    """[(date, 증감)] → 사업연도(fs~fe) 잔액 적수. 대여일 산입·회수일 불산입·말일 산입. 개시 전 증감은 개시일 잔액."""
    mv = sorted(moves)
    bal = sum(a for d, a in mv if d < fs)
    pts = [(d, a) for d, a in mv if fs <= d <= fe]
    total, cur = 0, fs
    for d, a in pts:
        if bal < 0:
            raise ValueError("잔액이 음수 — 증감 입력 확인 필요")
        total += bal * (d - cur).days
        bal += a; cur = d
    if bal < 0:
        raise ValueError("잔액이 음수 — 증감 입력 확인 필요")
    return total + bal * ((fe - cur).days + 1)


def _nb_ledger(who, moves, fs, fe, deposit=False):
    """별지 제26호서식(을) ①연월일~⑦적수 행 — 같은 날 증감은 한 행, 개시 전 증감은 개시일 전기이월 행.
    가지급금은 증가=③차변·감소=④대변, 가수금은 증가=④대변·감소=③차변. Σ⑦ = _nb_jeoksu(moves)."""
    days = {}
    for d, a in moves:
        if d > fe:
            continue
        days.setdefault(max(d, fs), []).append((d < fs, a))
    rows, bal = [], 0
    keys = sorted(days)
    for k, d in enumerate(keys):
        up = sum(a for _, a in days[d] if a > 0)
        down = -sum(a for _, a in days[d] if a < 0)
        bal += up - down
        nxt = keys[k + 1] if k + 1 < len(keys) else fe + timedelta(days=1)
        n = (nxt - d).days
        carry = all(pre for pre, _ in days[d])
        what = "전기이월" if carry else ("증가" if up and not down else "감소" if down and not up else "증감")
        dr, cr = (down, up) if deposit else (up, down)
        rows.append({"이름": who, "일자": d.isoformat(), "적요": f"{who} {('가수금 ' if deposit else '')}{what}",
                     "차변": dr, "대변": cr, "잔액": bal, "일수": n, "적수": bal * n})
    return rows


def _nb_moves(item, amount, fs, fe, label):
    """금액·지급일·회수일 또는 movements → [(date, 증감)]."""
    mvs = item.get("movements")
    if mvs:
        out = []
        for m in mvs:
            d = m.get("일자", m.get("date")); a = m.get("증감", m.get("amount"))
            if d is None or a is None:
                raise ValueError(f"{label}: movements 항목은 {{일자, 증감}}")
            out.append((_nb_d(d, label), int(a)))
        return out
    if amount is None or not item.get("지급일", item.get("일자")):
        raise ValueError(f"{label}: 금액과 지급일(또는 movements [{{일자, 증감}}]) 필요")
    out = [(_nb_d(item.get("지급일", item.get("일자")), label), int(amount))]
    back = item.get("회수일", item.get("반환일"))
    if back:
        bd = _nb_d(back, label)
        if bd < out[0][0]:
            raise ValueError(f"{label}: 회수일이 지급일보다 앞섬")
        out.append((bd, -int(amount)))
    return out


_NB_EMPLOYEE_ONLY = ("6호", "7호", "7의2호")      # 규칙 제44조 중 직원 여부가 결론을 바꾸는 호


def _nb_advance(i, a, fs):
    """규칙 제44조 각 호 판정 → (포함액 또는 None(=movements 그대로), 제외액, 판단, 근거)."""
    label = f"가지급금[{i}]"
    t = a.get("대상"); why = a.get("사유", "업무무관대여")
    if t not in _NB_TARGETS:
        raise ValueError(f"{label}: 대상은 {', '.join(_NB_TARGETS)} 중 하나")
    if why not in _NB_REASONS:
        raise ValueError(f"{label}: 사유는 {', '.join(_NB_REASONS)} 중 하나")
    amt = a.get("금액")
    amt = None if amt is None else int(amt)
    ho = _NB_REASONS[why]
    whole_out = lambda msg, basis: (0, amt, msg, basis)
    whole_in = lambda msg, basis: (amt, 0, msg, basis)
    if _NB_TARGETS[t] == "비특수관계인":
        return whole_out("특수관계인이 아닌 자에 대한 대여 — 법 제28조①4호나목 가지급금 등 아님", "법인세법 제28조①4호나목")
    if ho is None:
        return whole_in("특수관계인에게 업무와 관련 없이 지급한 가지급금 등 — 적수 포함", "법인세법 제28조①4호나목, 시행령 제53조①")
    rule = f"시행규칙 제44조 {ho}(영 제53조① 단서, 규칙 제28조①)"
    need_amt = ho in ("1호", "6호")
    if need_amt and (amt is None or a.get("movements")):
        raise ValueError(f"{label}: {why}는 한도 비교가 필요해 금액·지급일·회수일로 입력(movements 불가)")
    if ho in _NB_EMPLOYEE_ONLY and _NB_TARGETS[t] != "직원":
        return whole_in(f"{why}: {ho}는 직원(2019.3.20. 전 문언 '사용인') 대상 — {t}이면 제외 안 됨", rule)
    if ho == "1호":
        try:
            tax, unpaid, inc = int(a["총결정세액"]), int(a["미지급소득"]), int(a["종합소득금액"])
        except KeyError:
            raise ValueError(f"{label}: 미지급소득세대납은 총결정세액·미지급소득·종합소득금액 필요(규칙 제44조1호 산식)")
        if inc <= 0:
            raise ValueError(f"{label}: 종합소득금액은 0보다 커야 함")
        lim = tax * unpaid // inc
        out = min(amt, lim)
        return (amt - out, out, f"미지급소득 소득세 대납 — 한도 {tax:,} × {unpaid:,} ÷ {inc:,} = {lim:,}원까지 제외, "
                f"초과 {amt - out:,}원은 가지급금 등(해당 소득을 실제 지급할 때까지의 기간에 한정 — 회수일에 실제 지급일 입력)", rule)
    if ho == "3호":
        if "해당법인주식" not in a:
            raise ValueError(f"{label}: 우리사주취득자금은 해당법인주식(우리사주조합이 설립된 회사 주식 여부, true/false) 필요")
        if a["해당법인주식"]:
            return whole_out("우리사주조합(원)에게 해당 회사 주식 취득자금 대여 — 제외(상환할 때까지)", rule)
        return whole_in("우리사주조합이 설립된 회사가 아닌 회사(자회사 등) 주식 취득자금 — 3호 아님, 가지급금 등 포함", rule)
    if ho == "6호":
        if "월정급여" not in a:
            raise ValueError(f"{label}: 급료가불은 월정급여 필요(규칙 제44조6호 '월정급여액의 범위')")
        m = int(a["월정급여"]); out = min(amt, m)
        return (amt - out, out, f"직원 급료 가불 — 월정급여 {m:,}원 범위 제외, 초과 {amt - out:,}원은 가지급금 등", rule)
    if ho == "7의2호":
        if fs < _NB_RULE_7_2_FROM:
            return whole_in("중소기업 직원 주택자금 대여 제외(7의2호)는 2020.1.1. 이후 개시 사업연도부터(규칙 제774호 부칙 제2조) — 이 사업연도는 포함",
                            "시행규칙 제44조(2020.3.13. 개정 전)")
        if "중소기업" not in a or "지배주주등" not in a:
            raise ValueError(f"{label}: 주택자금대여는 중소기업(조특령 제2조)·지배주주등 여부(true/false) 필요")
        if a["중소기업"] and not a["지배주주등"]:
            return whole_out("중소기업 직원(지배주주등 아님) 주택구입·전세자금 대여 — 제외", rule)
        return whole_in("중소기업이 아니거나 지배주주등인 직원 — 7의2호 아님, 가지급금 등 포함", rule)
    return whole_out(f"{why} — 규칙 제44조 {ho} 해당, 제외(각 호의 기간 한정 — 회수일로 기간 입력)", rule)



def _nb_related(i, a, company, case, fe):
    """가지급금 상대방 ↔ 법인(company)의 법인세법 특수관계인 판정(법 제2조12호, 영 제2조⑧ — 2019.2.12. 전 영 제87조①,
    2019.2.12.~2023.12.31. 영 제2조⑤; 법 제2조12호는 2019.1.1. 시행, 그 전 법 제52조①) → (대상, 판정 정보). 판정은 related.judge_pair(law="법인")를 그대로 쓴다.
    기준일: advance.기준일, 없으면 사업연도 종료일. 대상과 판정이 어긋나면 ValueError(입력 확인 필요) — 덮어쓰지 않는다."""
    from ...audit.agents import related as _rel
    from ...audit.agents.related_intake import norm_name
    label = f"가지급금[{i}]"
    other = norm_name(a["상대방"])
    if other not in case["people"]:
        raise ValueError(f"{label}: 상대방 {other}이(가) relations.people에 없음 — 관계 자료에 넣거나 대상을 직접 입력")
    if other == company:
        raise ValueError(f"{label}: 상대방이 법인 자신({company})")
    on = str(a.get("기준일") or fe.isoformat())[:10]
    _nb_d(on, f"{label}.기준일")
    case["_notes"], case["_livelihood"] = [], []
    hits = _rel.judge_pair(case, company, other, "법인", on)
    name, jo, _ = _rel._cite_fixed("법인", on)
    for h in hits:  # 기준일 시행 조문 위치로 표기(호 번호 유지)
        h["근거"] = re.sub(r"법인세법 시행령 제2조⑧|법인세 특수관계인", f"{name} {jo}", h["근거"])
    shared = [{k: v for k, v in r.items() if k != "세법"} for r in case.get("_livelihood", [])]
    for r in shared:
        if r.get("근거"): r["근거"] = re.sub(r"법인세법 시행령 제2조⑧", f"{name} {jo}", r["근거"])
    if not hits:  # 생계를 함께하는 친족(⑧3호) 사실관계가 모자라면 비특수관계인으로 넘기지 않는다
        todo = [r for r in shared if r["결론"] == "입력 확인 필요"]
        if todo:
            r = todo[0]
            raise ValueError(f"{label}: {other}↔{r['상대방']} 생계를 함께하는 친족({name} {jo}3호) 판정 입력 확인 필요 — "
                             f"{'; '.join(r['사유'])} / 확인할 항목: {', '.join(r.get('확인할_항목', []))} / "
                             f"필요 자료: {' · '.join(r.get('필요_자료', []))}")
    notes = list(case.get("_notes", []))
    corp_other = case["people"][other].get("구분") == "법인"
    roles = []
    if hits:
        if corp_other:
            roles = ["특수관계법인"]
        else:
            if other in (case.get("officers") or {}).get(company, []): roles.append("임원")
            if other in (case.get("employees") or {}).get(company, []): roles.append("직원")
            if _rel.direct(case["stakes"], other, company) > 0: roles.append("주주")
    if not hits:
        derived = "비특수관계인"
    elif corp_other:
        derived = "특수관계법인"
    elif not roles:
        derived = "기타특수관계인"
    else:
        derived = roles[0]
    info = {"상대방": other, "법인": company, "기준일": on, "특수관계": bool(hits),
            "판정_대상": derived, "역할": roles, "호": [h["근거"] for h in hits], "내용": [h["내용"] for h in hits],
            **({"참고": notes} if notes else {}), **({"생계를_함께하는_친족": shared} if shared else {})}
    ho = _NB_REASONS.get(a.get("사유", "업무무관대여"))
    given = a.get("대상")
    if given is None:
        if "직원" in roles and len(roles) > 1 and ho in _NB_EMPLOYEE_ONLY:
            raise ValueError(f"{label}: 상대방 {other}의 역할이 {'·'.join(roles)}로 여럿이고 사유({a.get('사유')})는 직원 여부로 결론이 갈림 — 대상 직접 입력")
        target = derived
    else:
        if given not in _NB_TARGETS:
            raise ValueError(f"{label}: 대상은 {', '.join(_NB_TARGETS)} 중 하나")
        g_rel = _NB_TARGETS[given] != "비특수관계인"
        if g_rel != bool(hits):
            why = "; ".join(f"{h['근거']}: {h['내용']}" for h in hits) or "주어진 관계 자료로는 특수관계 해당 없음"
            raise ValueError(f"{label}: 대상={given}인데 {company}↔{other} 법인세법 특수관계 판정은 "
                             f"{'해당' if hits else '해당 없음'}({why}) — 대상 또는 relations 확인 필요")
        if hits and ho in _NB_EMPLOYEE_ONLY and (_NB_TARGETS[given] == "직원") != ("직원" in roles):
            raise ValueError(f"{label}: 대상={given}인데 relations.employees[{company}]의 {other} 직원 여부와 다름 — "
                             f"규칙 제44조 {ho}는 직원 여부로 결론이 갈려 확인 필요")
        if hits and _NB_TARGETS[given] != _NB_TARGETS.get(derived) and not (derived == "기타특수관계인"):
            info["경고"] = f"대상={given}, 관계 자료로 본 역할={derived} — 결론(특수관계·직원 여부)은 같아 대상 그대로 씀"
        target = given
    law_ref = "법인세법 제2조제12호" if on >= "2019-01-01" else "법인세법 제52조①"
    if hits:
        msg = (f"{company}↔{other} 법인세법 특수관계인(기준일 {on}): " +
               "; ".join(f"{h['근거']} — {h['내용']}" for h in hits) + f" → 대상 {target}")
        basis = ", ".join([law_ref, *dict.fromkeys(re.sub(r"\(.*", "", h["근거"]) for h in hits)])
    else:
        msg = f"{company}↔{other} 법인세법 특수관계 해당 없음(기준일 {on}, 주어진 관계 자료 기준 — {name} {jo} 각 호 미해당) → 대상 {target}"
        basis = f"{law_ref}, {name} {jo}"
    if info.get("경고"):
        msg += f" [경고: {info['경고']}]"
    info["판단"], info["근거"] = msg, basis
    return target, info


def _nonbusiness_fiscal_period(advances, deposits, year, fiscal_start, fiscal_end):
    if (advances or deposits) and year is None and fiscal_start is None:
        raise ValueError("가지급금·가수금을 넣으면 year(사업연도, 개시일이 속하는 연도) 또는 fiscal_start 필요")
    if fiscal_start:
        fs = _nb_d(fiscal_start, "fiscal_start")
    else:
        fs = date(year or 2026, 1, 1)
    if fiscal_end:
        fe = _nb_d(fiscal_end, "fiscal_end")
    else:
        try:
            fe = date.fromordinal(fs.replace(year=fs.year + 1).toordinal() - 1)
        except ValueError:
            fe = date(fs.year + 1, 2, 28)
    if not (fs <= fe and (fe - fs).days < 366):
        raise ValueError("사업연도 기간 확인 필요(1년 이내)")
    if year is not None and fs.year != year:
        raise ValueError(f"year({year})와 fiscal_start({fs})의 연도가 다름 — year는 사업연도 개시일이 속하는 연도")
    if fs.year not in rate_years("cit.nonbusiness_years"):
        raise NoYearTable(f"{fs.year} 사업연도 — 2016~2027만 지원(추정 계산 안 함)")
    ydays = (fe - fs).days + 1
    return fs, fe, ydays


def _classify_borrowings(loans, ydays):
    # 1) 차입금 구분·적수
    rows, by = [], {1: 0, 2: 0, 4: 0}
    unclear = []
    interest, borrow = 0, 0
    for i, l in enumerate(loans):
        kind = l.get("kind")
        if kind not in _NB_LOAN_KIND:
            raise ValueError(f"loans[{i}].kind는 {', '.join(k for k in _NB_LOAN_KIND if k)} 중 하나")
        name, order = _NB_LOAN_KIND[kind]
        it = int(l["interest"])
        if order in (1, 2, 4):
            by[order] += it
            if order in (1, 2):
                unclear.append((order, it, l.get("withholding")))
            row = {"차입금": i, "구분": name, "지급이자": it, "처리": f"영 제55조 {order}호 순위로 먼저 손금불산입, 업무무관 산식의 지급이자·차입금에서 뺌"}
            if l.get("jeoksu") is not None:   # 서식 26(갑) ⑪·⑭(<17>)용 — 산식에는 쓰지 않음
                row["적수"] = int(l["jeoksu"])
            elif l.get("principal") is not None and l.get("days") is not None:
                row["적수"] = int(l["principal"]) * int(l["days"])
            elif l.get("rate"):
                row["적수"] = round(it * ydays / float(l["rate"]))
            if l.get("rate"):
                row["이자율"] = float(l["rate"])
            rows.append(row)
            continue
        if order == 0:
            rows.append({"차입금": i, "구분": name, "지급이자": it,
                         "처리": "총차입금에서 제외(영 제53조④" + ("2호 기업구매자금대출)" if name == "기업구매자금" else "1호 금융회사 등 차입금)") + " — 이자도 산식에서 뺌"})
            continue
        if l.get("jeoksu") is not None:
            j = int(l["jeoksu"]); how = "입력 적수"
        elif l.get("principal") is not None and l.get("days") is not None:
            j = int(l["principal"]) * int(l["days"]); how = f"원금 {int(l['principal']):,} × {int(l['days'])}일"
        elif l.get("rate"):
            j = round(it * ydays / float(l["rate"])); how = f"이자 {it:,} ÷ 이자율 {float(l['rate'])} × {ydays}일"
        else:
            raise ValueError(f"loans[{i}]: 차입금 적수(jeoksu) 또는 원금·일수(principal·days) 또는 이자율(rate) 필요")
        interest += it; borrow += j
        rows.append({"차입금": i, "구분": "일반", "지급이자": it, "적수": j, "적수_계산": how,
                     **({"이자율": float(l["rate"])} if l.get("rate") else {})})
    return rows, by, unclear, interest, borrow


def nonbusiness_interest_judge(loans, advances=None, deposits=None, nonbusiness_jeoksu=0, year=None,
                               fiscal_start=None, fiscal_end=None, company=None, relations=None):
    # 2027 사업연도: 제28조·영 제51조·제53조·제55조·규칙 제28조·제44조가 2027.1.1. 시행본에서 그대로(engine/verified2027.py)
    """법 제28조① 각 호 지급이자 손금불산입 판정 — 영 제55조 순위, 영 제53조 가지급금 적수·가수금 상계·차입금 제외."""
    advances, deposits = list(advances or []), deposits or []
    fs, fe, ydays = _nonbusiness_fiscal_period(advances, deposits, year, fiscal_start, fiscal_end)
    judge = []

    rows, by, unclear, interest, borrow = _classify_borrowings(loans, ydays)

    # 2) 가지급금 등 적수(동일인별) — 상대방이 있으면 법인세법 특수관계인 판정으로 대상을 정하거나 대조
    rels = {}
    if any(a.get("상대방") for a in advances):
        if not company or not relations:
            raise ValueError("가지급금에 상대방을 넣으면 company(법인 이름)와 relations(related_judge 관계 자료) 필요")
        if company not in relations["people"] or relations["people"][company].get("구분") != "법인":
            raise ValueError(f"company {company}이(가) relations.people에 법인으로 없음")
        for i, a in enumerate(advances):
            if a.get("상대방"):
                t, info = _nb_related(i, a, company, relations, fe)
                advances[i] = {**a, "대상": t}
                rels[i] = info
    adv_rows, persons, di_moves = [], {}, {}
    for i, a in enumerate(advances):
        incl, excl, msg, basis = _nb_advance(i, a, fs)
        if i in rels:
            msg, basis = f"{rels[i]['판단']} / {msg}", f"{rels[i]['근거']}, {basis}"
        who = a.get("이름") or (rels[i]["상대방"] if i in rels else None) or a.get("대상")
        if incl is None or (a.get("movements") and incl and not excl):
            # movements가 있고 전액 포함(제외액 0)이면 입력한 일자별 증감 그대로 — 금액으로 덮어쓰지 않는다
            mv = _nb_moves(a, None, fs, fe, f"가지급금[{i}]")
        elif incl == 0:
            mv = []
        else:
            mv = [(d, incl if x > 0 else -incl) for d, x in _nb_moves(a, incl, fs, fe, f"가지급금[{i}]")]
        j = _nb_jeoksu(mv, fs, fe) if mv else 0
        persons.setdefault(who, {"가지급금적수": 0, "가수금적수": 0, "상계불가_가수금적수": 0})["가지급금적수"] += j
        di_moves.setdefault(who, []).extend({"date": d.isoformat(), "amount": x} for d, x in mv)
        adv_rows.append({"가지급금": i, "대상": a.get("대상"), "이름": who, "사유": a.get("사유", "업무무관대여"),
                         **({"금액": a["금액"]} if "금액" in a else {}), "제외액": "전액" if excl is None else excl,
                         "포함액": "movements 전액" if incl is None else incl,
                         "적수": j, "판단": msg, "근거": basis,
                         **({"특수관계_판정": rels[i]} if i in rels else {})})
    dep_moves = {}
    for i, dpo in enumerate(deposits):
        who = dpo.get("이름") or dpo.get("대상")
        if not who:
            raise ValueError(f"가수금[{i}]: 이름 또는 대상 필요(동일인 상계)")
        dmv = _nb_moves(dpo, dpo.get("금액"), fs, fe, f"가수금[{i}]")
        j = _nb_jeoksu(dmv, fs, fe)
        p = persons.setdefault(who, {"가지급금적수": 0, "가수금적수": 0, "상계불가_가수금적수": 0})
        p["상계불가_가수금적수" if dpo.get("상계불가") else "가수금적수"] += j
        if not dpo.get("상계불가"):
            dep_moves.setdefault(who, []).extend(dmv)
    per = []
    adv_total = 0
    for who, p in persons.items():
        net = max(0, p["가지급금적수"] - p["가수금적수"])
        adv_total += net
        per.append({"이름": who, **p, "상계후_적수": net})
    if deposits:
        judge.append("동일인 가지급금 등과 가수금은 적수로 상계(영 제53조③ 후단), 가수금이 더 크면 0. "
                     "발생 시 상환기간·이자율 약정이 있어 상계할 수 없는 가수금은 상계하지 않음(규칙 제28조②).")
    if rels:
        judge.append("특수관계인 판정(법인세법 기준, 주어진 relations 자료 기준): " + "; ".join(
            f"{v['상대방']} → {v['판정_대상'] if v['특수관계'] else '비특수관계인'}"
            f"({', '.join(v['호']) if v['호'] else '각 호 미해당'}, 기준일 {v['기준일']})" for v in rels.values()))
    if advances:
        judge.append("적수: 영 제53조③은 '적수로 계산'만 정함 — 대여일 산입·회수일 불산입·사업연도 말일 산입으로 계산(실무 관행).")

    # 3) 영 제55조 순위
    asset = int(nonbusiness_jeoksu) + adv_total
    if interest and not borrow:
        raise ValueError("업무무관 산식 대상 지급이자가 있는데 차입금 적수가 0 — 입력 확인 필요")
    used = min(asset, borrow)
    nb = interest * used // borrow if borrow else 0   # 원 미만 절사
    if asset > borrow:
        judge.append(f"업무무관자산·가지급금 적수 {asset:,}가 총차입금 적수 {borrow:,}보다 커서 총차입금을 한도로 함(영 제53조② 산식 괄호, 법 제28조①4호 괄호) — 지급이자 전액 {interest:,}원")
    law_order = known_rate("cit_expense.interest_order_citation", fs.year).value
    steps = []
    for order, name, basis in ((1, "채권자불분명 사채이자", "법 제28조①1호, 영 제51조①"),
                               (2, "지급받은 자 불분명 채권·증권 이자(비실명)", "법 제28조①2호, 영 제51조②")):
        amt = by[order]
        if not amt:
            continue
        whs = [w for o, _, w in unclear if o == order]
        if all(w is not None for w in whs):
            wh = sum(int(w) for w in whs)
            steps.append({"순위": order, "구분": name, "손금불산입": amt, "근거": basis,
                          "소득처분": [{"금액": amt - wh, "처분": "대표자 상여(귀속 불분명, 영 제106조①1호 단서)"},
                                    {"금액": wh, "처분": "기타사외유출(원천징수세액 상당액, 영 제106조①3호라목)"}]})
        else:
            steps.append({"순위": order, "구분": name, "손금불산입": amt, "근거": basis,
                          "소득처분": [{"금액": amt, "처분": "대표자 상여 — 단, 원천징수세액 상당액은 기타사외유출(영 제106조①1호 단서·3호라목); "
                                                        "loans[].withholding을 넣으면 나눠 줌"}]})
    if by[4]:
        steps.append({"순위": 4, "구분": "건설자금이자(특정차입금)", "손금불산입": by[4], "근거": "법 제28조①3호, 영 제52조",
                      "소득처분": [{"금액": by[4], "처분": "유보(해당 자산 원가)"}]})
    steps.append({"순위": 6, "구분": "업무무관자산·가지급금 등 지급이자", "손금불산입": nb, "근거": "법 제28조①4호, 영 제53조②",
                  "산식": f"{interest:,} × min({asset:,}, {borrow:,}) ÷ {borrow:,}" if borrow else "지급이자 0",
                  "소득처분": [{"금액": nb, "처분": "기타사외유출(영 제106조①3호마목)"}]})
    total = by[1] + by[2] + by[4] + nb
    r = {"손금불산입_합계": total,
         "채권자불분명 사채이자": by[1], "비실명 채권·증권이자": by[2], "건설자금이자(유보)": by[4],
         "지급이자": interest, "차입금적수": borrow, "업무무관적수": asset,
         "업무무관자산적수(입력)": int(nonbusiness_jeoksu), "가지급금적수(상계후)": adv_total,
         "손금불산입(기타사외유출)": nb}
    # 별지 제26호서식(을) 3. ⑧가지급금 등·⑨가수금 등 적수 행(사람별, 일자순) — 서식 (갑) ④ = ⑧계 − ⑨계 + 가수금_상계초과적수
    ledger_adv, ledger_dep = [], []
    for who, mvs in di_moves.items():
        if mvs:
            ledger_adv += _nb_ledger(who, [(date.fromisoformat(m["date"]), m["amount"]) for m in mvs], fs, fe)
    for who, mvs in dep_moves.items():
        ledger_dep += _nb_ledger(who, mvs, fs, fe, deposit=True)
    calc_ = {"사업연도": f"{fs.isoformat()}~{fe.isoformat()}", "적용순서": steps, "차입금": rows,
             "가지급금": adv_rows, "동일인별": per,
             "업무무관자산적수": int(nonbusiness_jeoksu),
             "가지급금적수_합계": sum(p["가지급금적수"] for p in persons.values()),
             "가수금적수_합계": sum(p["가수금적수"] for p in persons.values()),
             "가수금_상계초과적수": sum(max(0, p["가수금적수"] - p["가지급금적수"]) for p in persons.values()),
             "불분명이자_합계": by[1] + by[2],
             "적수표": {"가지급금": ledger_adv, "가수금": ledger_dep},
             "순위_근거": f"{law_order}, 시행령 제55조(채권자불분명 → 비실명 → 건설자금 → 업무무관)"}
    pointer = None
    has_gajib = any(v for v in di_moves.values())
    has_gupum = any(v for v in dep_moves.values())
    if has_gajib or has_gupum:
        pointer = {"도구": "deemed_interest",
                   "안내": "같은 가지급금 등(규칙 제44조 제외분은 영 제89조⑤ 단서로 인정이자에서도 제외)에 인정이자를 계산하려면 "
                         "사람별 movements를 deemed_interest에 넣는다. 이자율은 가중평균차입이자율 원칙, 예외 시 당좌대출이자율(영 제89조③). "
                         "가수금이 있으면 deposits에도 사람별 가수금[{date, amount(원, 입금 +, 반환 -), offset_blocked(상계 불가 여부), 이름?}]을 넣는다.",
                   "movements_사람별": {k: v for k, v in di_moves.items() if v},
                   "deposits_사람별": {k: v for k, v in dep_moves.items() if v} if has_gupum else {},
                   "year_end": fe.isoformat(), "fiscal_start": fs.isoformat()}
    return r, calc_, judge, pointer


def deemed_interest_check(rate_market, rate_charged, balance_jeoksu, days=365):
    """가지급금 인정이자(시행령 제89조③, 제88조③): 시가(가중평균차입이자율 원칙, 예외 당좌대출이자율)와의 차액이
    3억 이상 또는 시가의 5% 이상이면 부당행위 → 차액 익금산입.
    시가이자·수령이자·차액은 원 미만 절사(trunc_won), 부당행위 판정(3억·5%)은 절사 전 정확값(Fraction) 기준."""
    from fractions import Fraction
    market_exact = Fraction(balance_jeoksu) * Fraction(rate_market) / days
    charged_exact = Fraction(balance_jeoksu) * Fraction(rate_charged) / days
    diff_exact = market_exact - charged_exact
    hit = diff_exact >= 300_000_000 or (market_exact > 0 and diff_exact >= market_exact * Fraction(5, 100))
    return {"시가이자": trunc_won(market_exact), "수령이자": trunc_won(charged_exact),
            "차액": trunc_won(diff_exact), "부당행위": bool(hit),
            "익금산입": trunc_won(diff_exact) if hit else 0}
