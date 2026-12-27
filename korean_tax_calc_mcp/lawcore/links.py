"""법률·시행령·시행규칙의 위임과 조문 연결."""
import re
from functools import partial

from .calls import CallBudgetExceeded
from .runtime import cached, job_result
from .law_text import _jo_str, _list, normalize_article
from .edition import runtime, _get, _versions, as_of_or_today, jo6, today, version
from .text import _full_units, article


def _three_tier(law):
    mst, _ = version(law)
    return _three_tier_rows(mst) if mst else []


@cached(maxsize=64)
def _three_tier_rows(mst):
    d = _get("lawService.do", f"target=thdCmp&MST={mst}&knd=2")
    return _list(d.get("LspttnThdCmpLawXService", {}).get("위임조문삼단비교", {}).get("법률조문"))


_three_tier.cache_clear = _three_tier_rows.cache_clear  # type: ignore[attr-defined]  # 앞문 함수의 기존 캐시 초기화 속성


_DEF_RE = re.compile(r"(?:법|영)\s*(제\d+조(?:의\d+)?)((?:제\d+항)?)(?:제\d+호(?:의\d+)?)?(?:[가-하]목)?[^\"\u201c]{0,40}?에서\s*[\"\u201c]([^\"\u201d]{2,40})[\"\u201d]\s*(?:이)?란")


@cached(maxsize=32)
def _phrase_defs(lower_law, ef):
    """하위 법령(시행령→'법', 시행규칙→'영' 인용)에서 상위 조의 위임 구절을 정의한 곳 목록"""
    cite = "법" if lower_law.endswith("시행령") else "영"
    out = []
    for jo, hn, hon, t in _full_units(lower_law, ef):
        for m in _DEF_RE.finditer(t):
            if not t[m.start():].startswith(cite): continue
            out.append({"상위조": m.group(1), "상위항": m.group(2), "구절": m.group(3), "하위조": jo, "하위항": hn, "하위호": hon})
    return out


def links(law_name, article_no, as_of=""):
    """법령·조의 상위·하위 위임 연결.

    반환: {"상위": [{"법령","조","항"?,"구절"?,"출처"?}...], "하위": [...]}
    출처①: 법제처 3단비교 공식표(_three_tier). 법률·시행령·시행규칙 어느 쪽 입력이든 양방향 조회.
    출처②: 하위 법령 원문에서 '법 제N조…에서 "…으로 정하는 X"란'(시행규칙은 '영 제N조…') 위임 구절 정의로 상위 조문 특정.
    ①∪② 합집합, (법령, 조) 중복 제거(구절 정보 보존). 법령명 비교는 공백만 무시, 급(시행령·시행규칙) 유지.
    """
    norm, _ = normalize_article(article_no)
    j = jo6(norm); no, br = int(j[:4]), int(j[4:]) if j[4:] else 0
    N = lambda s: re.sub(r"\s+", "", s or "")

    # 입력이 법률/시행령/시행규칙인지에 따라 계열 법률과 유형 결정
    tier_type = "법률"
    base_law = law_name
    if law_name.endswith(" 시행령"):
        base_law = law_name[:-4]
        tier_type = "시행령"
    elif law_name.endswith(" 시행규칙"):
        base_law = law_name[:-5]
        tier_type = "시행규칙"

    try: ef = as_of_or_today(as_of)
    except ValueError: ef = today()   # 잘못된 기준일은 오늘로(호출자가 먼저 검증함)

    up, down = [], []

    lower_of = {"법률": base_law + " 시행령", "시행령": base_law + " 시행규칙"}
    definitions = list(dict.fromkeys(
        [lower_of[tier_type]] if tier_type == "법률" else
        [law_name, lower_of[tier_type]] if tier_type == "시행령" else [law_name]
    ))
    jobs = [lambda: _three_tier(base_law), *(lambda name=name: _phrase_defs(name, ef) for name in definitions)]
    (tier_rows, error), *definition_rows = runtime.batch(lambda job: job(), jobs)
    if error is not None:
        raise error
    phrase_rows = dict(zip(definitions, definition_rows))

    def phrases(name):
        rows, error = phrase_rows[name]
        if error is not None:
            raise error
        return rows

    # ── 출처①: 3단비교 공식표 ──
    for r in tier_rows:
        if tier_type == "법률":
            if not r.get("조번호") or int(r.get("조번호")) != no or int(r.get("조가지번호", "00")) != br: continue
        elif tier_type == "시행령":
            d = r.get("시행령조문") or {}
            if not d.get("조번호") or int(d.get("조번호")) != no or int(d.get("조가지번호", "00")) != br: continue
        elif tier_type == "시행규칙":
            s = r.get("시행규칙조문") or {}
            if not s.get("조번호") or int(s.get("조번호")) != no or int(s.get("조가지번호", "00")) != br: continue
        d = r.get("시행령조문") or {}
        s = r.get("시행규칙조문") or {}

        if tier_type == "법률":
            if d.get("조번호"):
                down.append({"법령": base_law + " 시행령", "조": _jo_str(d["조번호"], d.get("조가지번호")), "출처": "공식표"})
            if s.get("조번호"):
                down.append({"법령": base_law + " 시행규칙", "조": _jo_str(s["조번호"], s.get("조가지번호")), "출처": "공식표"})
        elif tier_type == "시행령":
            if r.get("조번호"):
                up.append({"법령": base_law, "조": _jo_str(r["조번호"], r.get("조가지번호")), "출처": "공식표"})
            if s.get("조번호"):
                down.append({"법령": base_law + " 시행규칙", "조": _jo_str(s["조번호"], s.get("조가지번호")), "출처": "공식표"})
        elif tier_type == "시행규칙":
            if r.get("조번호"):
                up.append({"법령": base_law, "조": _jo_str(r["조번호"], r.get("조가지번호")), "출처": "공식표"})
            if d.get("조번호"):
                up.append({"법령": base_law + " 시행령", "조": _jo_str(d["조번호"], d.get("조가지번호")), "출처": "공식표"})

    # ── 출처②: 하위 법령 원문의 구절 정의 '법(영) 제N조…에서 "…으로 정하는 X"란' (정밀 일치만) ──
    if tier_type in lower_of:   # 이 조를 인용해 구절을 정의한 하위 조문 → 하위
        for dfn in phrases(lower_of[tier_type]):
            if dfn["상위조"] == norm:
                down.append({"법령": lower_of[tier_type], "조": dfn["하위조"], "항": dfn["하위항"],
                             "구절": dfn["구절"], "상위항": dfn["상위항"], "출처": "원문정의"})
    if tier_type in ("시행령", "시행규칙"):   # 이 조 원문이 인용한 상위 조 → 상위
        upper = base_law if tier_type == "시행령" else base_law + " 시행령"
        for dfn in phrases(law_name):
            if dfn["하위조"] == norm:
                up.append({"법령": upper, "조": dfn["상위조"], "항": dfn["상위항"], "구절": dfn["구절"], "출처": "원문정의"})

    # ── ①∪② 합집합, (법령, 조) 중복 제거(구절 정보 보존) ──
    def dedup(items):
        # (법령, 조, 구절) 단위로 보존 — 한 조에 여러 위임 구절이 있으면 모두 남김. 구절 있는 항목이 있으면 같은 조의 구절 없는 중복은 제거
        out, seen = [], set()
        with_phrase = {(N(x["법령"]), x["조"]) for x in items if x.get("구절")}
        for x in items:
            k = (N(x["법령"]), x["조"], x.get("구절") or "")
            if k in seen: continue
            if not x.get("구절") and (k[0], k[1]) in with_phrase: continue
            seen.add(k); out.append(x)
        return out

    # 확인 수준 표시: 하위 조문 원문이 상위 조를 직접 인용하면 "원문인용", 공식표에만 있으면 "공식표만"(포괄 위임·간접 연결 가능)
    def _cited(lower, lower_jo, upper_jo):
        w = "법" if lower.endswith("시행령") else "영"
        txt = "\n".join(t for jo, _, _, t in _full_units(lower, ef) if jo == lower_jo)
        return bool(re.search(w + r"\s*" + re.escape(upper_jo) + r"(?![0-9]|의\d)", txt))
    def mark(items, direction):
        for x in items:
            if x.get("출처") == "원문정의":
                x["확인"] = "원문인용"; continue
            try:
                if direction == "하위":
                    ok = _cited(x["법령"], x["조"], norm) if (tier_type == "법률" and x["법령"].endswith("시행령")) or (tier_type == "시행령" and x["법령"].endswith("시행규칙")) else False
                else:
                    ok = _cited(law_name, norm, x["조"]) if (tier_type == "시행령" and not x["법령"].endswith("시행령")) or (tier_type == "시행규칙" and x["법령"].endswith("시행령")) else False
            except CallBudgetExceeded:
                raise
            except Exception:
                ok = False
            x["확인"] = "원문인용" if ok else "공식표만"
        return sorted(items, key=lambda x: x["확인"] != "원문인용")
    return {"상위": mark(dedup(up), "상위"), "하위": mark(dedup(down), "하위")}


def tiers(law, article_no, as_of="", notes=None, *, edition=None):
    """법령 조문 → [상위·해당·하위 단계] 원문(기준일 시행본). 법률·시행령·시행규칙 모두 지원.
    notes(list)를 주면 연결 실패·시간 예산 초과로 못 받은 부분을 거기 적고 받은 단계만으로 계속한다
    (못 받은 단계는 {"단계","법령","조","error"}). 주지 않으면 전과 같이 예외를 올린다."""
    norm, _ = normalize_article(article_no)
    j = jo6(norm); no, br = j[:4], j[4:]

    # 입력이 시행령·시행규칙이면 계열 법률 찾기
    base_law = law
    if law.endswith(" 시행령"):
        base_law = law[:-4]
    elif law.endswith(" 시행규칙"):
        base_law = law[:-5]

    with runtime.job_scope(4):
        tier = runtime.start_job(partial(_three_tier, base_law))
        for name in (base_law, base_law + " 시행령", base_law + " 시행규칙"):
            runtime.start_job(partial(_versions, name))
        try:
            tier = job_result(tier)
        except (CallBudgetExceeded, *runtime.interrupted) as error:
            if notes is None: raise
            note = "위임체계: 3단비교 목록(입력한 조문만 조회)"
            notes.append(f"{note} ({error})" if isinstance(error, CallBudgetExceeded) else note)
            tier = []

    # 입력이 법률이면: 법률 조문 번호(no, br)로 행 찾기
    # 입력이 시행령이면: 시행령 조문 번호(no, br)로 행 찾기
    # 입력이 시행규칙이면: 시행규칙 조문 번호(no, br)로 행 찾기
    matched_rows = []
    for r in tier:
        if law == base_law:
            if r.get("조번호") != no or r.get("조가지번호", "00") != br: continue
        elif law.endswith(" 시행령"):
            d = r.get("시행령조문") or {}
            if d.get("조번호") != no or d.get("조가지번호", "00") != br: continue
        elif law.endswith(" 시행규칙"):
            s = r.get("시행규칙조문") or {}
            if s.get("조번호") != no or s.get("조가지번호", "00") != br: continue
        matched_rows.append(r)

    parents, dec, rul = [], [], []
    for r in matched_rows:
        d = r.get("시행령조문") or {}
        s = r.get("시행규칙조문") or {}
        if r.get("조번호"):
            parents.append(_jo_str(r["조번호"], r.get("조가지번호")))
        if d.get("조번호"):
            dec.append(_jo_str(d["조번호"], d.get("조가지번호")))
        if s.get("조번호") and "서식" not in (s.get("조제목") or ""):
            rul.append(_jo_str(s["조번호"], s.get("조가지번호")))

    if law == base_law:
        parents = [norm]
    elif law.endswith(" 시행령"):
        dec = [norm]
    else:
        rul = [norm]
    steps = [
        (stage, name, jo)
        for stage, name, articles in (
            ("법률", base_law, parents),
            ("시행령", base_law + " 시행령", dec),
            ("시행규칙", base_law + " 시행규칙", rul),
        )
        for jo in dict.fromkeys(articles)
    ]

    def one(x):
        try:
            selected = {"edition": edition} if edition is not None and x[1:] == (law, norm) else {}
            return {"단계": x[0], "법령": x[1], "조": x[2], **article(x[1], x[2], as_of, **selected)}
        except (CallBudgetExceeded, *runtime.interrupted) as e:
            if notes is None: raise
            note = f"위임체계: {x[1]} {x[2]}"
            notes.append(f"{note} ({e})" if isinstance(e, CallBudgetExceeded) else note)
            return {"단계": x[0], "법령": x[1], "조": x[2], "error": str(e)}

    with runtime.job_scope(6):
        jobs = [runtime.start_job(partial(one, x)) for x in steps]
        rows = [job_result(wait) for wait in jobs]
    return rows


# ── 영문 법령(법제처 공식 번역본, 법적 효력 없음) — OC 키에 「영문법령」 사용 신청 필요 ──
