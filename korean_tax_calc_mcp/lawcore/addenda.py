"""연혁 비교, 시행본의 부칙과 사건일 적용례."""
import re
from functools import partial

from .runtime import cached, job_result
from . import reading
from . import law_article
from .law_article import texts as _texts
from .law_text import _AMEND_TAG, _article_mentioned, _jo_str, _list, _name_key, normalize_article
from .edition import runtime, _versions, as_of_or_today, jo6, today, version
from .text import _eflaw, _jo


def history(law, article_no, last=8):
    """조문의 연혁: 최근 시행본들(시행예정 포함)에서 이 조 본문이 바뀐 시점."""
    norm, _ = normalize_article(article_no)
    day = today()
    allv = sorted({v["시행일자"]: v for v in _versions(law)}.values(), key=lambda x: x["시행일자"])
    past = [v for v in allv if v["시행일자"] <= day]
    future = [v for v in allv if v["시행일자"] > day]
    vs = past[-last:] + future      # 시행 예정본이 많아도 지난 시행본 last개는 항상 비교
    if not vs: return {"error": f"'{law}' 연혁을 찾지 못함 — 정식 법령명 확인"}
    jo = jo6(norm)
    def body(v):
        try:
            d = _jo(v["법령일련번호"], v["시행일자"], jo)
            return re.sub(r"\s+", "", "".join(_texts(d.get("법령", d))))
        except runtime.interrupted:
            raise                      # 망 장애·시간 예산 소진은 '확인 불가'로 덮지 않고 그대로 올림
        except Exception:
            return None
    with runtime.job_scope(6):
        jobs = [runtime.start_job(partial(body, v)) for v in vs]
        bodies = [job_result(wait) for wait in jobs]
    rows, prev = [], None
    for v, b in zip(vs, bodies):
        changed = None if b is None or prev is None else (b != prev)
        상태 = "시행예정" if v["시행일자"] > day else ("현행" if past and v["시행일자"] == past[-1]["시행일자"] else "연혁")
        rows.append({"시행일": v["시행일자"], "공포일": v.get("공포일자", ""), "제개정": v.get("제개정구분명", ""),
                     "상태": 상태, "이 조 변경": "확인 불가" if b is None else ("기준" if prev is None else ("바뀜" if changed else "그대로"))})
        if b is not None: prev = b
    upcoming = [r for r in rows if r["상태"] == "시행예정" and r["이 조 변경"] == "바뀜"]
    changed_past = [r for r in rows if r["상태"] != "시행예정" and r["이 조 변경"] == "바뀜"]
    요약 = [("지난 시행본에서 이 조가 바뀐 시행일: " + ", ".join(f"{r['시행일']}(공포 {r['공포일']})" for r in changed_past)) if changed_past
            else f"비교한 지난 {len([r for r in rows if r['상태'] != '시행예정'])}개 시행본에서 이 조 변경 없음",
            ("시행 예정 개정에서 이 조가 바뀜: " + ", ".join(r["시행일"] for r in upcoming)) if upcoming else "시행 예정 개정 중 이 조 변경 없음"]
    return {"법령": law, "조": norm, "연혁": rows, "요약": " / ".join(요약),
            "주의": f"지난 시행본 {len([r for r in rows if r['상태'] != '시행예정'])}개 + 시행 예정본 비교(법률 조문 본문 기준, 상태는 오늘 날짜로 판정). "
                   f"{runtime.profile.history_hint}"}


_ADDENDA_HEADING = re.compile(r"^[ \t]*제\s*\d+\s*조(?:의\s*\d+)?[ \t]*\(([^\n)]+)\)", re.M)
_ADDENDA_OWNER = re.compile(r"^\s*부\s*칙\s*[（(]([^）)]+)[）)]")
_ADDENDA_ITEM = re.compile(r"^(?:[①-⑳㉑-㉟㊱-㊿]|<\d+>)\s*")
_ADDENDA_SECTION_TITLE = re.compile(r"(?:.*(?:법|령|시행규칙).*의\s*개정|시행일"
                                    r"|.*(?:적용례|경과조치)|다른\s*법(?:률|령)?과의\s*관계)")
_AMENDMENT_START = re.compile(r"(?:「[^」]+」|[가-힣\d ·ㆍ]+?)\s*(?:일부|전부)를\s*다음과\s*같이\s*개정")
_QUOTED_LAW = re.compile(r"「([^」]+(?:법|법률|령|규칙|규정|조례))」")
_PROVISION_NUMBER = r"제\s*\d+\s*(?:조|항|호)(?:의\s*\d+)?"
_PROVISION_PART = (rf"(?:{_PROVISION_NUMBER}|[가-힣]목|별표\s*\d+|부칙"
                   r"|각\s*호\s*외의\s*부분|본문|단서|전단|후단|제목)")
_CITED_PROVISIONS = (rf"\s*(?:(?:{_PROVISION_PART}|같은\s*[법조항호목]|\([^()]+\)"
                     r"|부터|까지|및|또는|[·ㆍ,와과의])\s*)*")
_CITED_BASIS = re.compile(rf"{_CITED_PROVISIONS}에\s*따(?:라|른)")
_WRAPPED_CHANGE = re.compile(rf"{_CITED_PROVISIONS}중")
_PROVISION_CHANGE = re.compile(
    rf"\s*(?:{_PROVISION_PART}\s*)*"
    r"(?:중\s+.+?[을를]\s*(?:.+?로\s*(?:한다|하고|하며)|삭제한다)"
    r"|[을를]\s*(?:다음과\s*같이\s*(?:한다|개정|신설)|삭제한다)"
    rf"|에\s*{_PROVISION_NUMBER}[을를]\s*(?:다음과\s*같이\s*)?신설한다)"
)
_QUOTED_WORDS = r'(?:“[^”]+”|"[^"]+")'
# '중'이나 '제목' 뒤에 인용문 두 개가 오면 문구 교체 표지가 서술어까지 판정한다.
_REPLACEMENT_PHRASE = rf"{_QUOTED_WORDS}\s*[을를]\s*(?:각각\s*)?{_QUOTED_WORDS}\s*(?:으)?로"
# '한다'만으로는 본문의 금액·대상을 정하는 문장과 구분할 수 없다.
# '제3항을 각각 제4항 및 제5항으로'처럼 개정 대상과 바뀔 내용을 함께 본다.
_AMENDMENT_END = re.compile(
    r"(?:[을를]\s*(?:각각\s*)?(?:다음과\s*같이\s*)?(?:삭제|신설)|다음과\s*같이\s*개정"
    rf"|{_PROVISION_PART}(?:까지)?\s*[을를]\s*(?:각각\s*)?"
    rf"(?:다음과\s*같이|(?:{_PROVISION_PART}[^.]*?|{_QUOTED_WORDS}|[^\s.]+)(?:으)?로)"
    rf'|중\s+(?!{_REPLACEMENT_PHRASE})(?:{_QUOTED_WORDS}|[^.“”"]+?)\s*[을를]\s*[^.]+?로)'
    r"\s*(?:한다|하고|하며)\s*[.,]?$"
)
_WORD_REPLACEMENT = re.compile(
    rf"{_REPLACEMENT_PHRASE}(?:$|\s*(?:한다|하고|하며)(?=[\s.,]|$))"
)
_PROVISION_MOVE_OR_TITLE = re.compile(
    rf"{_PROVISION_NUMBER}\s*[을를]\s*{_PROVISION_NUMBER}\s*(?:으)?로(?=[\s.,]|$)"
    rf'|제\s*\d+\s*조(?:의\s*\d+)?의\s*제목\s*(?!{_REPLACEMENT_PHRASE})(?=[“"]|$)'
)
_OMITTED_ARTICLES = re.compile(r"제\d+조(?:의\d+)?\s*(?:부터\s*제\d+조(?:의\d+)?까지\s*)?생략")


def _addenda_text(unit):
    return "\n".join(_texts({"부칙내용": unit.get("부칙내용")}))


def _amends_cited_law(body, next_line):
    # 인용한 조항에 따른다는 문장은 뒤에 삭제·교체 표현이 있어도 신설 조문의 본문이다.
    if _CITED_BASIS.match(body):
        return False
    if _WRAPPED_CHANGE.fullmatch(body):
        return bool(_WORD_REPLACEMENT.match(next_line.strip()))
    return any(marker.search(body) for marker in (_AMENDMENT_END, _WORD_REPLACEMENT, _PROVISION_MOVE_OR_TITLE))


def _foreign_amendment_excerpt(text, name):
    """다른 법 부칙에서는 요청 법령을 명시한 조·항과 그 이어지는 줄만 읽는다."""
    target = re.compile(r"(?<![가-힣])「?" + re.escape(name)
                        + r"」?(?=\s*(?:일부|전부|중|제\d+조|(?:등\s*)?의\s*개정|에\s*(?:관한|따른|대한)))")
    keep = False
    named_heading = False
    article_paragraphs = False
    excerpt = []
    lines = text.splitlines()[1:]
    for index, line in enumerate(lines):
        clause = line.strip()
        heading = _ADDENDA_HEADING.match(clause)
        if heading:
            clause = clause[heading.end():].lstrip()
            names_target = bool(target.search(heading[1]))
            if names_target or _ADDENDA_SECTION_TITLE.fullmatch(heading[1]):
                keep = named_heading = names_target
                article_paragraphs = False
            else:
                # 신설 조문의 '제N조(제목) ① …'와 다음 줄의 '② …'는 같은 개정 본문이다.
                article_paragraphs = keep and (not clause or bool(_ADDENDA_ITEM.match(clause)))
        item = _ADDENDA_ITEM.match(clause)
        if item:
            clause = clause[item.end():]
        quoted = _QUOTED_LAW.match(clause) if item or article_paragraphs else None
        amends = _AMENDMENT_START.match(clause)
        starts_target = target.match(clause)
        if quoted:
            same_law = _name_key(quoted[1]) == _name_key(name)
            if article_paragraphs and not same_law:
                starts_target = False
                next_line = lines[index + 1] if index + 1 < len(lines) else ""
                amends = _amends_cited_law(clause[quoted.end():], next_line)
            elif item:
                amends = amends or _PROVISION_CHANGE.match(clause, quoted.end())
                if article_paragraphs or amends:
                    starts_target = amends and same_law
        if starts_target:
            keep = True
            article_paragraphs = False
        elif amends or _OMITTED_ARTICLES.match(clause):
            keep = named_heading = article_paragraphs = False
        elif item and (not article_paragraphs or clause.startswith(("생략", "부터"))):
            keep = named_heading
            article_paragraphs = False
        if keep:
            excerpt.append(line)
    return "\n".join(excerpt)


def _amendment_mentions_article(line, norm):
    # _article_mentioned는 부칙 자체의 조 번호를 제외한다. 개정 본문의 조 제목은 번호도 대조한다.
    heading = _ADDENDA_HEADING.match(line)
    if heading and not _ADDENDA_SECTION_TITLE.fullmatch(heading[1]):
        if re.sub(r"\s+", "", heading[0].split("(", 1)[0]) == norm:
            return True
    return _article_mentioned(line, norm)


def _own_article_addenda(edition, units, norm, raw):
    """타법개정이 다른 조를 바꾼 경우, 시행된 자체 개정 중 이 조를 명시한 가장 최근 부칙을 찾는다."""
    name = edition.get("법령명한글") or raw.get("기본정보", {}).get("법령명_한글")
    candidates = {}
    for unit in units:
        if not isinstance(unit, dict):
            continue
        text = _addenda_text(unit)
        owner = _ADDENDA_OWNER.match(text)
        if owner and _name_key(owner[1]) != _name_key(name):
            continue
        if not (any(_article_mentioned(line, norm) for line in text.splitlines())
                or any(_article_mentioned(m[1], norm) for m in _ADDENDA_HEADING.finditer(text))):
            continue
        candidates[(unit.get("부칙공포일자"), str(unit.get("부칙공포번호")).lstrip("0"))] = text
    if not candidates:
        return None
    content, _ = law_article._article_content(raw, jo6(norm), norm)
    dates = [f"{int(y):04}{int(m):02}{int(d):02}"
             for line in _texts(content) for tag in _AMEND_TAG.findall(line)
             for y, m, d in re.findall(r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})", tag)]
    enacted = [row for row in _versions(name) if row.get("시행일자", "99999999") <= edition["시행일자"]
               and row.get("제개정구분명") != "타법개정"]
    # 조문에 개정일 표시가 없으면 가장 최근에 공포되어 시행 중인 자체 개정까지만 본다.
    latest_change = max(dates, default=None) or max((r.get("공포일자") or "" for r in enacted), default="")
    matches = []
    for row in enacted:
        key = (row.get("공포일자"), str(row.get("공포번호")).lstrip("0"))
        if key in candidates and key[0] == latest_change:
            matches.append((row, candidates[key]))
    return max(matches, key=lambda pair: (pair[0]["시행일자"], pair[0]["공포일자"]), default=None)


def edition_addenda(edition, norm, event_date=""):
    """선택한 시행본과 공포일·공포번호가 일치하는 부칙 전문을 반환한다."""
    mst = edition["법령일련번호"]
    effective = edition["시행일자"]
    date = edition.get("공포일자")
    number = edition.get("공포번호")
    result = {
        "개정 식별 정보": {"공포일": date, "공포번호": number},
        "시행일": effective,
        "일반 적용례": [],
        "조문별 적용례": [],
        "경과조치": [],
        "원문 위치": f"https://www.law.go.kr/lsInfoP.do?lsiSeq={mst}",
        "확인 상태": "원문 확인 필요",
    }
    if event_date:
        result["사건일"] = event_date
        result["시행일과 비교"] = (
            "시행일 전" if event_date < effective else "시행일 당일" if event_date == effective else "시행일 후"
        )

    def unverified(reason):
        result["안내"] = reason
        result["대체 조회"] = runtime.profile.addenda_lookup
        return result

    if not date or not number:
        return unverified("시행본의 공포일 또는 공포번호를 확인할 수 없습니다.")
    try:
        raw = _eflaw(mst, effective)
    except (OSError, RuntimeError, ValueError, AttributeError):
        # 부칙 조회 실패는 이미 받은 조문 응답에 영향을 주지 않는다.
        return unverified("부칙 원문 조회 실패. 받은 조문 본문은 그대로 볼 수 있습니다.")
    if not isinstance(raw, dict) or not raw or raw.get("error"):
        return unverified("부칙 원문 조회 실패. 법제처 응답을 확인하세요.")
    metadata = raw.get("기본정보") or {}
    if not isinstance(metadata, dict) or not law_article._same_edition(edition, metadata, edition.get("법령명한글", "")):
        return unverified("부칙 원문과 조문이 가리키는 시행본 정보가 다릅니다.")
    addenda = raw.get("부칙")
    if not addenda and ("기본정보" in raw or "조문" in raw or "부칙" in raw):
        return unverified("조회한 시행본 응답에 부칙 없음.")
    if not isinstance(addenda, dict):
        return unverified("부칙 원문 조회 실패. 부칙 목록을 확인할 수 없습니다.")
    units = _list(addenda.get("부칙단위"))
    if not units:
        return unverified("조회한 시행본 응답에 부칙 없음.")
    matched = [
        unit for unit in units
        if isinstance(unit, dict)
        and str(unit.get("부칙공포일자") or "") == str(date)
        and str(unit.get("부칙공포번호") or "").lstrip("0") == str(number).lstrip("0")
    ]
    if not matched:
        return unverified("해당 공포일과 공포번호에 일치하는 부칙을 찾지 못했습니다.")
    texts = [_addenda_text(unit) for unit in matched]
    if not any(text.strip() for text in texts):
        return unverified("일치하는 부칙의 본문이 비어 있습니다.")
    full_text = "\n".join(text for text in texts if text.strip())
    owner = _ADDENDA_OWNER.match(full_text)
    name = edition.get("법령명한글") or metadata.get("법령명_한글", "")
    if edition.get("제개정구분명") == "타법개정" or owner and _name_key(owner[1]) != _name_key(name):
        excerpt = _foreign_amendment_excerpt(full_text, name) if name else ""
        own = None
        mentions_article = any(_amendment_mentions_article(line, norm) for line in excerpt.splitlines())
        if name and not mentions_article:
            try:
                own = _own_article_addenda(edition, units, norm, raw)
            except (OSError, RuntimeError, ValueError):
                return unverified("타법개정과 이 조의 자체 개정 연혁을 대조하지 못했습니다.")
        if own:
            row, full_text = own
            result["개정 식별 정보"] = {"공포일": row["공포일자"], "공포번호": row["공포번호"]}
            result["안내"] = (f"시행일은 조회한 시행본의 날짜입니다. {norm}의 적용례는 "
                            f"법령 자체 개정(제{row['공포번호']}호)의 부칙에서 발췌했습니다.")
        else:
            if not excerpt:
                return unverified("타법개정 부칙에서 이 법에 해당하는 조항을 특정할 수 없습니다.")
            result["전문"] = excerpt
            note = "타법개정 부칙 중 이 법 관련 문구만 발췌했습니다."
            if not mentions_article:
                note += " 요청한 조의 적용례는 별도로 확인하세요."
            return unverified(note)
    result["전문"] = full_text
    headings = list(_ADDENDA_HEADING.finditer(full_text))
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(full_text)
        title = heading[1]
        excerpt = full_text[heading.start():end].rstrip()
        if "경과조치" in title:
            result["경과조치"].append(excerpt)
        if "적용례" in title:
            if re.search(r"일반(?:적)?\s*적용례", title):
                result["일반 적용례"].append(excerpt)
            elif _article_mentioned(title, norm) or any(
                _article_mentioned(line, norm) for line in full_text[heading.end():end].splitlines()
            ):
                result["조문별 적용례"].append(excerpt)
    if all(text.strip() for text in texts) and not re.search(r"(?m)(?:^|\s)생략[. ]*$", full_text):
        result["확인 상태"] = "원문 확인"
        return result
    return unverified("부칙 원문에 생략 표시 또는 빈 본문이 있습니다.")


def addenda(law, article_no=None, promulgated=None, since=None, n=8, as_of=None, line_offset=0):
    """부칙(시행일·적용례·경과조치) 조회.
    article_no: 이 조를 언급한 부칙 줄만. promulgated: 그 공포일(YYYYMMDD) 부칙 전체(일반 적용례 포함).
    since: 이 날짜(YYYYMMDD) 이후 공포 부칙만. as_of: 부칙 목록을 가져올 시행본 기준일(기본 오늘)."""
    ef = as_of_or_today(as_of)
    _, units = _fetch_law_articles_with_addenda(law, ef)
    if not units:
        return {"error": f"'{law}' 부칙을 찾지 못함 — 정식 법령명 확인"}
    norm = normalize_article(article_no)[0] if article_no else None
    def ymd(u):
        d = re.sub(r"\D", "", u.get("date") or "")
        if not d:
            m = re.search(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", u.get("head", ""))
            d = f"{m.group(1)}{int(m.group(2)):02d}{int(m.group(3)):02d}" if m else ""
        return d
    out = []
    for u in sorted(units, key=ymd, reverse=True):
        d = ymd(u)
        if since and d and d < since: continue
        if promulgated and d != promulgated: continue
        lines = [ln.strip() for ln in u["lines"] if ln.strip()]
        if norm and not promulgated:
            hit = [i for i, ln in enumerate(lines) if _article_mentioned(ln, norm)]
            if not hit: continue
            general = [i for i, ln in enumerate(lines)
                       if "적용례" in ln or re.match(r"^(?:제\d+조|[①-⑳])\s*\(시행일\)", ln)]
            row = {"부칙": u["head"], "공포일": d, "이 조 관련": [lines[i] for i in hit[:6]],
                   "시행일·일반 적용례": [lines[i] for i in general[:3]]}
            row["이 조 관련"] = [lines[i] for i in hit[line_offset:line_offset + 6]]
            if len(hit) > 6:
                row["관련 줄 전체건수"] = len(hit)
                if line_offset + 6 < len(hit):
                    row["다음 줄 오프셋"] = line_offset + 6
            selected = set(hit[line_offset:line_offset + 6] + general[:3])
        else:
            row = {"부칙": u["head"], "공포일": d, "전문": lines[line_offset:line_offset + 60]}
            selected = set(range(line_offset, min(len(lines), line_offset + 60)))
            if line_offset + 60 < len(lines):
                row["전체 줄 수"] = len(lines)
                row["다음 줄 오프셋"] = line_offset + 60
        out.append(reading.attach_reading_notes(row, "\n".join(lines), addenda=True,
                                                selected_lines=selected, compact=True))
        if len(out) >= n: break
    if promulgated and not out and as_of is None:
        # 공포됐지만 아직 시행 전인 개정의 부칙은 오늘 시행본에 없다 — 그 개정이 처음 시행되는 시행본에서 찾는다.
        later = [str(row["시행일자"]) for row in _versions(law) if str(row.get("공포일자")) == promulgated and str(row.get("시행일자")) > ef]
        if later:
            return {**addenda(law, article_no, promulgated, since, n, min(later), line_offset),
                    "시행 전 개정": f"{min(later)} 시행 예정 — 그 시행본의 부칙"}
    return {"법령": law, **({"조": norm} if norm else {}), "부칙": out,
            "읽는 법": runtime.profile.addenda_guide,
            "주의": "부칙 문언 대조 결과 — 법적 판단은 원문으로 확인"}
def addenda_for_event(law, article_no, event_date, last=20):
    """사건 일자 기준 부칙 고르기(2026-11-18). 판단하지 않고 부칙 줄을 원문 그대로 낸다.
    - 근거: 이 조를 직접 언급한 부칙(적용례·경과조치)을 사건 일자 전·후 공포로 나눔(시행 예정 개정 부칙 포함).
    - 참고: 이 조 본문이 바뀐 시행일(연혁). 연혁의 공포일은 같은 시행일에 다른 개정이 겹치면 다른 법 공포일이 붙어 있을 수 있어 근거로 쓰지 않음."""
    ev = as_of_or_today(event_date)
    norm = normalize_article(article_no)[0]
    h = history(law, norm, last=last)
    if h.get("error"): return h
    rows = h["연혁"]
    latest = max([r["시행일"] for r in rows] + [today()])
    got = addenda(law, norm, None, None, 20, as_of=latest)   # 시행 예정 개정의 부칙까지 보려고 가장 늦은 시행본 기준
    if got.get("error"): return got
    units = got["부칙"]
    before = [u for u in units if u["공포일"] and u["공포일"] <= ev][:3]
    after = sorted([u for u in units if u["공포일"] > ev], key=lambda u: u["공포일"])[:3]
    try: in_force = version(law, ev)[1]
    except Exception: in_force = None
    return {"법령": law, "조": norm, "사건 일자": ev,
            "사건 일자 시행본": in_force or "찾지 못함 — law_article(as_of)로 확인",
            "사건 전 공포 부칙(이 조 언급)": before or runtime.profile.prior_addenda_hint,
            "사건 뒤 공포 부칙(이 조 언급)": after or "없음",
            "사건 뒤 시행일·사건 전 공포일(최근 시행본 비교)": [
                {"시행일": r["시행일"], "공포일": r["공포일"]} for r in rows
                if r.get("공포일") and r["공포일"] <= ev < r["시행일"] and r["이 조 변경"] == "바뀜"
            ],
            "이 조 본문이 바뀐 시행일(최근 시행본 비교)": {"사건 전": [r["시행일"] for r in rows if r["이 조 변경"] == "바뀜" and r["시행일"] <= ev][-3:],
                                         "사건 뒤": [r["시행일"] for r in rows if r["이 조 변경"] == "바뀜" and r["시행일"] > ev][:3]},
            "읽는 법": runtime.profile.event_guide,
            "주의": "부칙 문언을 고른 것 — 어느 규정이 적용되는지는 원문으로 판단. 이 조를 언급하지 않는 일반 적용례는 위 목록에 없음"}


@cached(maxsize=32)
def _fetch_law_articles_with_addenda(law, ef):
    """(법령, 기준일)의 전체 조문과 부칙을 같은 시행본 응답에서 읽는다."""
    mst, actual_ef = version(law, ef)
    if not mst:
        return [], []
    law_obj = _eflaw(mst, actual_ef)   # 전문 다운로드는 _raw_units·_full_units와 같은 캐시에서 1회
    units = [u for u in _list(law_obj.get("조문", {}).get("조문단위")) if isinstance(u, dict)]
    addenda_units = [u for u in _list(law_obj.get("부칙", {}).get("부칙단위")) if isinstance(u, dict)]

    articles = []
    for u in units:
        # "전문"(장·절 머리)은 버리고 "조문"만 쓴다
        if u.get("조문여부") != "조문":
            continue
        jo = _jo_str(u.get("조문번호", "0"), u.get("조문가지번호") or "00")
        title = (u.get("조문제목") or "").strip()
        content = u.get("조문내용") or ""
        # 삭제 조문: 제목이 비어 있고 내용이 '제N조(의M)? 삭제'로 시작하면 버린다
        if not title and re.match(r"^제\d+조(?:의\d+)?\s*삭제\b", content.strip()):
            continue
        # 본문: 조문내용 + 항→호→목 내용을 _full_units와 같은 순서로 이어붙인다
        body_parts = []
        for t in _texts({"조문내용": content}):
            body_parts.append(t)
        for h in _list(u.get("항")):
            if not isinstance(h, dict):
                continue
            for t in _texts({"항내용": h.get("항내용")}):
                body_parts.append(t)
            for ho in _list(h.get("호")):
                if not isinstance(ho, dict):
                    continue
                for t in _texts({"호내용": ho.get("호내용")}):
                    body_parts.append(t)
                for mk in _list(ho.get("목")):
                    if isinstance(mk, dict):
                        for t in _texts({"목내용": mk.get("목내용")}):
                            body_parts.append(t)
        body = "\n".join(body_parts).strip()
        # 제목 정규화: <개정…>, <신설…> 태그 제거
        title_clean = re.sub(r"<개정[^>]*>|<개정\b|<신설[^>]*>|<신설\b", "", title).strip()
        articles.append({"조": jo, "제목": title_clean, "본문": body, "적용 시행일": actual_ef})

    for item in _list((law_obj.get("별표") or {}).get("별표단위")):
        if not isinstance(item, dict) or item.get("별표구분") == "서식" or not item.get("별표번호"):
            continue
        number = int(item["별표번호"])
        if not number:
            continue
        branch = int(item.get("별표가지번호") or 0)
        label = f"별표 {number}" + (f"의{branch}" if branch else "")
        body = "\n".join(_texts({"별표내용": item.get("별표내용") or ""}))
        articles.append({"조": label, "제목": (item.get("별표제목") or "").strip(),
                         "본문": body, "적용 시행일": actual_ef})
    # 부칙 단위 파싱: 각 부칙마다 '줄 목록'과 '부칙공포일자'를 둔다 (줄바꿈 기준, 문장 부호 분할 없음)
    addenda = []
    for au in addenda_units:
        add_text = au.get("부칙내용") or ""
        raw = "\n".join(t.strip() for t in _texts({"부칙내용": add_text}) if t.strip())
        add_lines = [ln for ln in raw.split("\n") if ln.strip()] if raw else []
        if add_lines:
            head_line = add_lines[0]
        else:
            br_no = au.get("부칙공포번호") or ""
            br_date = au.get("부칙공포일자") or ""
            head_line = f"부칙 <제{br_no},{br_date}>"
        addenda.append({"lines": add_lines, "head": head_line, "date": au.get("부칙공포일자", "")})

    return articles, addenda
