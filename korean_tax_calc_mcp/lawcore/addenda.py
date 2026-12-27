"""연혁 비교, 시행본의 부칙과 사건일 적용례."""
import re
from functools import partial
from typing import NamedTuple

from .calls import CallBudgetExceeded
from .runtime import cached, job_result
from . import reading
from . import law_article
from .law_article import texts as _texts
from .law_text import _AMEND_TAG, _article_mentioned, _list, _name_key, normalize_article
from .edition import (
    _day_key, _version_order, _versions, as_of_or_today,
    edition_day, edition_order, jo6, runtime, today, version, version_row,
)
from .text import _eflaw, _jo, search_articles


PUBLIC_NAMES = (
    "ordered_editions", "body_changes", "history", "SupplementSection", "supplement_sections",
    "edition_addenda", "addenda", "addenda_for_event",
)


def ordered_editions(rows):
    """같은 날 시행된 서로 다른 MST는 남기고 중복 시행본만 합친다."""
    editions = {(str(row["법령일련번호"]), edition_day(row["시행일자"])): row for row in rows}
    return sorted(editions.values(), key=edition_order)


def body_changes(bodies):
    """읽지 못한 판(None)은 건너뛰고 직전에 확인한 본문과 비교한다."""
    previous = None
    for body in bodies:
        if body is None:
            yield "확인 불가"
        else:
            yield "기준" if previous is None else ("그대로" if body == previous else "바뀜")
            previous = body


def history(law, article_no, last=8, *, compare_editions=False):
    """최근 시행본에서 본문이 바뀐 시점. compare_editions는 같은 날 시행된 각 판도 비교한다."""
    norm, _ = normalize_article(article_no)
    day = today()
    versions = _versions(law)
    if compare_editions:
        allv = [{**v, "시행일자": edition_day(v["시행일자"])} for v in ordered_editions(versions)]
    else:
        # 정렬한 뒤 같은 시행일의 마지막 행을 남긴다.
        allv = list({_day_key(v["시행일자"]): v for v in sorted(versions, key=_version_order)}.values())
    past = [v for v in allv if _day_key(v["시행일자"]) <= day]
    future = [v for v in allv if _day_key(v["시행일자"]) > day]
    vs = past[-last:] + future      # 시행 예정본이 많아도 지난 시행본 last개는 항상 비교
    if not vs: return {"error": f"'{law}' 연혁을 찾지 못함 — 정식 법령명 확인"}
    jo = jo6(norm)
    def body(v):
        try:
            # 연혁은 편·장·절 머리도 비교한다. 한쪽에만 있는 머리는 전문만 보고 알 수 없다.
            d = _jo(v["법령일련번호"], v["시행일자"], jo)
            return re.sub(r"\s+", "", "".join(_texts(d.get("법령", d))))
        except (CallBudgetExceeded, *runtime.interrupted):
            raise                      # 망 장애·시간 예산 소진은 '확인 불가'로 덮지 않고 그대로 올림
        except Exception:
            return None
    with runtime.job_scope(6):
        jobs = [runtime.start_job(partial(body, v)) for v in vs]
        bodies = [job_result(wait) for wait in jobs]
    rows = []
    for v, change in zip(vs, body_changes(bodies)):
        상태 = "시행예정" if _day_key(v["시행일자"]) > day else ("현행" if past and v is past[-1] else "연혁")
        rows.append({"시행일": v["시행일자"], "공포일": v.get("공포일자", ""), "제개정": v.get("제개정구분명", ""),
                     "상태": 상태, "이 조 변경": change})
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
_CITED_BASIS = re.compile(
    rf"{_CITED_PROVISIONS}(?:에\s*(?:따(?:라|른)|의(?:하여|한)|근거하여)"
    r"|(?:에|[을를])\s*적용할\s*때|의\s*규정에\s*따(?:라|른))"
)
_WRAPPED_CHANGE = re.compile(rf"{_CITED_PROVISIONS}중")
_CHANGE_VERB = r"(?:한다|하고|하며|하되)(?=[\s.,]|$)"
_WRAPPED_PART = re.compile(rf"다음\s*각\s*호\s*외의\s*부분을\s*다음과\s*같이\s*{_CHANGE_VERB}")
_PROVISION_CHANGE = re.compile(
    rf"\s*(?:{_PROVISION_PART}\s*)*"
    rf"(?:중\s+.+?[을를]\s*(?:.+?로\s*{_CHANGE_VERB}|삭제한다)"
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
    r"\s*(?:(?:한다|하고|하며)\s*[.,]?$|하되(?=[\s.,]|$))"
)
_WORD_REPLACEMENT = re.compile(
    rf"{_REPLACEMENT_PHRASE}(?:$|\s*{_CHANGE_VERB})"
)
_PROVISION_MOVE_OR_TITLE = re.compile(
    rf"{_PROVISION_NUMBER}\s*[을를]\s*{_PROVISION_NUMBER}\s*(?:으)?로\s*(?:$|[.,]|{_CHANGE_VERB})"
    rf'|제\s*\d+\s*조(?:의\s*\d+)?의\s*제목\s*(?!{_REPLACEMENT_PHRASE})(?=[“"]|$)'
)
_OMITTED_ARTICLES = re.compile(r"제\d+조(?:의\d+)?\s*(?:부터\s*제\d+조(?:의\d+)?까지\s*)?생략")


def _addenda_text(unit):
    return "\n".join(_texts({"부칙내용": unit.get("부칙내용")}))


def _amends_cited_law(body, lines, index):
    # 인용한 조항에 따른다는 문장은 뒤에 삭제·교체 표현이 있어도 신설 조문의 본문이다.
    if _CITED_BASIS.match(body):
        return False
    if _WRAPPED_CHANGE.fullmatch(body):
        for following in range(index + 1, len(lines)):
            continuation = lines[following].strip()
            if continuation:
                return bool(_WORD_REPLACEMENT.match(continuation) or _WRAPPED_PART.match(continuation))
        return False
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
                amends = _amends_cited_law(clause[quoted.end():], lines, index)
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
    return max(matches, key=lambda pair: _version_order(pair[0]), default=None)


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
    except CallBudgetExceeded as error:
        return {**unverified(str(error)), "부분 결과": str(error)}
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
            except CallBudgetExceeded as error:
                return {**unverified(str(error)), "부분 결과": str(error)}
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


_APPLICATION = re.compile(r"적용례|경과조치|적용한다|부터\s*적용|종전의?\s*(?:규정|예)")
_INSTRUMENT = r"이\s*(?:법(?:률)?|영|규칙|고시|훈령|예규|규정|조례)"
_GENERAL_SCOPE = re.compile(_INSTRUMENT + r"(?:[은는]|의?\s*시행)")
_GENERAL_SUBJECT = re.compile(_INSTRUMENT + r"[은는]")
_ARTICLE_REFERENCE = re.compile(r"제\s*\d+(?:-\d+)?\s*조")
_ADDENDA_HEADER = re.compile(r"^\s*부\s*칙\s*(?:[（(][^）)]*[）)]\s*)?(?:<[^>]*>\s*)?")
_ISSUE = re.compile(r"(?:제\s*)?([0-9]+(?:-[0-9]+)*)(?:\s*호)?")


def _provision_excerpts(text, norm, name, *, foreign=False):
    """같은 부칙에서도 시행일, 조문별 문언, 법 전체의 적용 문언을 구별한다."""
    owner = _ADDENDA_OWNER.match(text)
    if owner:
        foreign = _name_key(owner[1]) != _name_key(name)
    header = _ADDENDA_HEADER.match(text)
    body = text[header.end():] if header else text
    if not body.strip() or re.search(r"(?:^|\s|\()생략(?:\)|[.\s]*$)", body, re.M):
        yield "확인 필요", "부칙에 생략 표시 또는 빈 본문이 있습니다."
    # 행정규칙은 '…한다.제2조(적용례)…'처럼 한 줄로도 온다.
    headings = re.finditer(r"(?:^|(?<=[>.]))[ \t]*제\s*\d+\s*조(?:의\s*\d+)?[ \t]*\([^\n)]+\)", body, re.M)
    # 시행일 다음 줄에 조 제목 없이 법 전체의 적용 시점을 쓰는 부칙도 있다.
    sentences = re.finditer(r"(?<=\.)\r?\n(?=[ \t]*" + _GENERAL_SCOPE.pattern + ")", body)
    starts = sorted({0, len(body), *(m.start() for m in headings), *(m.end() for m in sentences)})
    for start, end in zip(starts, starts[1:]):
        section = body[start:end].rstrip()
        heading = _ADDENDA_HEADING.match(section)
        title = heading[1] if heading else ""
        content = section[heading.end():] if heading else section
        if foreign:
            target = re.escape(norm) if norm else _ARTICLE_REFERENCE.pattern
            if not re.search(r"(?<![가-힣])" + re.escape(name) + r"」?\s*(?:의\s*)?" + target + r"(?!의\d|\d)", section):
                continue
        if heading and not content.strip():
            yield "확인 필요", "부칙 조의 제목만 있고 본문이 없습니다."
            continue
        if "시행일" in title or (not heading and re.search(r"부터\s*시행한다", content)):
            yield "시행일", section
        if not _APPLICATION.search(title + content):
            continue
        mention = (title + " " + content).replace("「" + name + "」", name)
        reference = _ARTICLE_REFERENCE.search(mention)
        general_title = re.search(r"일반(?:적)?\s*(?:적용례|경과조치)", title)
        unqualified_title = not title or title in ("적용례", "경과조치", "시행일")
        general_scope = _GENERAL_SUBJECT.match(content.lstrip()) or (not reference and _GENERAL_SCOPE.search(content))
        if not foreign and (general_title or (unqualified_title and general_scope)):
            yield "일반 적용례", section
        elif not norm or _article_mentioned(mention, norm):
            yield "조문별 적용례·경과조치", section
        elif not foreign and not reference:
            yield "확인 필요", "적용 범위를 특정할 수 없는 부칙 문구: " + section


def application_excerpts(text, norm, name):
    """이 조를 언급한 적용례·경과조치 원문 목록."""
    return [excerpt for kind, excerpt in _provision_excerpts(text, norm, name)
            if kind == "조문별 적용례·경과조치"]


def _issue_number(raw):
    match = _ISSUE.fullmatch(str(raw or "").strip())
    return tuple(map(int, match[1].split("-"))) if match else ()


def _valid_issue_date(date):
    if not isinstance(date, str) or not re.fullmatch(r"[0-9]{8}", date):
        return False
    try:
        as_of_or_today(date)
    except ValueError:
        return False
    return True


def _after_issue(date, number, selected_date, selected_number):
    if not _valid_issue_date(date):
        return None
    if date != selected_date:
        return date > selected_date
    if not number or not selected_number or number[:-1] != selected_number[:-1]:
        return None
    return number > selected_number


def statute_addenda_units(edition):
    raw = _eflaw(edition["법령일련번호"], edition["시행일자"])
    if raw.get("error") or not law_article._same_edition(edition, raw.get("기본정보") or {}, edition["법령명한글"]):
        raise ValueError("부칙 원문과 선택한 시행본의 정보가 다릅니다.")
    for unit in _list((raw.get("부칙") or {}).get("부칙단위")):
        if not isinstance(unit, dict):
            yield None, None, ""
        else:
            yield unit.get("부칙공포일자"), unit.get("부칙공포번호"), _addenda_text(unit)


_STATUTE_FIELDS = ("공포일자", "공포번호", "법령일련번호")


def _scope_date(day):
    return f"{day[:4]}. {int(day[4:6])}. {int(day[6:])}."


def _scope_edition(row, date_key, number_key):
    number = _issue_number(row.get(number_key))
    label = "제" + "-".join(map(str, number)) + "호" if number else "번호 미확인"
    kind = row.get("법령구분명") or row.get("행정규칙종류") or ""
    if isinstance(kind, dict):
        kind = kind.get("content")
    return " ".join(filter(None, (_scope_date(row[date_key]), kind, label)))


def selected_provisions(name, norm, edition, read_units=statute_addenda_units, fields=_STATUTE_FIELDS):
    date_key, number_key, _ = fields
    date, number = edition.get(date_key), _issue_number(edition.get(number_key))
    if not _valid_issue_date(date) or not number:
        raise ValueError("선택 판 부칙의 날짜 또는 번호를 확인할 수 없습니다.")
    result = {"공포일": date, "공포번호": edition[number_key], "시행일": [], "일반 적용례": [], "조문별 적용례·경과조치": []}
    matched = False
    reasons = []
    for day, raw_number, text in read_units(edition):
        unit_number = _issue_number(raw_number)
        if not _valid_issue_date(day) or (day == date and not unit_number):
            reasons.append("부칙의 날짜 또는 번호를 확인할 수 없습니다.")
        if (day, unit_number) != (date, number):
            continue
        matched = True
        for kind, excerpt in _provision_excerpts(text, norm, name, foreign=edition.get("제개정구분명") == "타법개정"):
            if kind == "확인 필요":
                reasons.append(excerpt)
            else:
                result[kind].append(excerpt)
    if not matched:
        reasons.append("선택 판의 날짜와 번호에 일치하는 부칙 원문을 받지 못했습니다.")
    result["확인 상태"] = ("부분 결과" if matched else "확인 불가") if reasons else "원문 확인"
    if not reasons:
        label = _scope_edition(edition, date_key, number_key)
        result["찾아본 범위"] = f"{label}의 날짜·번호에 일치하는 부칙 원문 전체"
    return {"선택 판 부칙": result, **({"부분 결과": " ".join(dict.fromkeys(reasons))} if reasons else {})}


def later_edition_provisions(name, norm, selected, versions, read_units, fields, *, include_heading):
    date_key, number_key, id_key = fields
    published, number = selected.get(date_key), _issue_number(selected.get(number_key))
    if not _valid_issue_date(published) or not versions:
        raise ValueError("선택 판의 공포일 또는 개정 연혁을 확인할 수 없습니다.")
    if not selected.get(id_key) or not any(row.get(id_key) == selected[id_key] for row in versions):
        raise ValueError("선택 판을 개정 연혁에서 확인할 수 없습니다.")
    later, expected, foreign_keys = [], set(), set()
    reasons = []

    def follows(day, no):
        after = _after_issue(day, no, published, number)
        if after is None:
            reasons.append("같은 날 공포·발령된 판의 번호로 선후를 가릴 수 없습니다." if day == published
                           else "개정 부칙의 날짜를 확인할 수 없습니다.")
        return after

    for row in versions:
        if row.get(id_key) == selected[id_key] and row.get("시행일자") == selected.get("시행일자"):
            continue
        day, no = row.get(date_key), _issue_number(row.get(number_key))
        if day == published and no and no == number:
            reasons.append("같은 날 다른 시행본의 공포·발령번호가 같아 선후를 가릴 수 없습니다.")
        if follows(day, no):
            later.append(row)
            if (day, no) in expected:
                reasons.append("같은 날짜·번호의 여러 시행본을 부칙 원문과 각각 대조할 수 없습니다.")
            expected.add((day, no))
            if row.get("제개정구분명") == "타법개정":
                foreign_keys.add((day, no))
    applications, effective, seen = [], [], set()
    if later:
        # 누적 부칙은 공포 순서로 찾는다. 같은 공포의 시행본들은 시행일과 MST로 구분한다.
        def published_order(row):
            if fields == _STATUTE_FIELDS:
                effective, issued, issue, serial = _version_order(row)
                return issued, issue, effective, serial
            return row[date_key], _issue_number(row.get(number_key)), row["시행일자"]

        later.sort(key=published_order)
        units = sorted(read_units(later[-1]), key=lambda u: (str(u[0] or ""), _issue_number(u[1])))
        for day, raw_number, text in units:
            no = _issue_number(raw_number)
            if not follows(day, no):
                continue
            seen.add((day, no))
            row = {"공포일": day}
            if day == published and raw_number:
                row["공포번호"] = raw_number
            if include_heading and text.strip():
                row["부칙"] = text.splitlines()[0]
            for kind, excerpt in _provision_excerpts(text, norm, name, foreign=(day, no) in foreign_keys):
                if kind == "확인 필요":
                    reasons.append(excerpt)
                elif kind == "시행일":
                    effective.append({**row, "원문": excerpt})
                elif kind == "일반 적용례":
                    applications.append({**row, "구분": kind, "원문": excerpt})
                else:
                    applications.append({**row, "원문": excerpt})
        if expected - seen or any(not no for _, no in expected | seen):
            reasons.append("일부 개정의 번호 또는 일치하는 부칙 원문을 확인할 수 없습니다.")
        if seen - expected:
            reasons.append("일부 부칙의 날짜·번호를 개정 연혁에서 확인할 수 없습니다.")
    out = {"뒤 개정 적용례": applications or "확인 불가"}
    if not applications and not reasons:
        action = "발령" if date_key == "발령일자" else "공포"
        label = _scope_edition(selected, date_key, number_key)
        scope = f"선택 판({label}) 뒤에 {action}된 판"
        if later:
            first = _scope_edition(later[0], date_key, number_key)
            last = _scope_edition(later[-1], date_key, number_key)
            span = first if len(later) == 1 else f"{first} ~ {last}"
            scope += f" {len(later)}개({span})의 부칙 원문 전체에서 {norm} 언급 적용례·경과조치와 일반 적용례 없음"
        else:
            scope += f" 없음(연혁 {len(versions)}개 확인, 마지막 {action} {_scope_date(published)})"
        out.update({"뒤 개정 적용례": "없음", "찾아본 범위": scope})
    if effective:
        out["뒤 개정 시행일"] = effective
    if reasons:
        out["부분 결과"] = " ".join(dict.fromkeys(reasons))
    return out


def _later_event_addenda(law, norm, selected):
    return later_edition_provisions(law, norm, selected, _versions(law), statute_addenda_units,
                                    _STATUTE_FIELDS, include_heading=True)


def addenda_for_event(law, article_no, event_date, last=20, *, after_promulgated=None, with_search_scope=False):
    """사건 일자 기준 부칙 고르기(2026-11-18). 판단하지 않고 부칙 줄을 원문 그대로 낸다.
    - after_promulgated: 선택 판의 공포일·공포번호 뒤의 적용례·경과조치 원문 전체(사건일 전 공포 포함).
    - 근거: 이 조를 직접 언급한 부칙(적용례·경과조치)을 사건 일자 전·후 공포로 나눔(시행 예정 개정 부칙 포함).
    - 참고: 이 조 본문이 바뀐 시행일(연혁). 연혁의 공포일은 같은 시행일에 다른 개정이 겹치면 다른 법 공포일이 붙어 있을 수 있어 근거로 쓰지 않음."""
    ev = as_of_or_today(event_date)
    norm = normalize_article(article_no)[0]
    if after_promulgated is not None:
        selected = after_promulgated
        if not isinstance(selected, dict):
            row = version_row(law, ev)
            selected = row if row and row.get("공포일자") == after_promulgated else {"공포일자": after_promulgated}
        return _later_event_addenda(law, norm, selected)
    h = history(law, norm, last=last)
    if h.get("error"): return h
    rows = h["연혁"]
    latest = max([r["시행일"] for r in rows] + [today()])
    limit = 20
    got = addenda(law, norm, None, None, limit, as_of=latest)   # 시행 예정 개정의 부칙까지 보려고 가장 늦은 시행본 기준
    if got.get("error"): return got
    units = got["부칙"]
    dated = [u for u in units if _valid_issue_date(u["공포일"])] if with_search_scope else units
    before = [u for u in dated if u["공포일"] and u["공포일"] <= ev][:3]
    after = sorted([u for u in dated if u["공포일"] > ev], key=lambda u: u["공포일"])[:3]
    try: in_force = version(law, ev)[1]
    except CallBudgetExceeded:
        raise
    except Exception: in_force = None
    scope = {}
    if with_search_scope and (not before or not after):
        sides = "·".join(label for label, rows in (("전", before), ("뒤", after)) if not rows)
        scope["찾아본 범위"] = (f"사건 {sides} 공포 부칙(이 조 언급): {latest} 기준 시행본에서 "
                           f"{norm}를 언급한 부칙 {len(units)}건(최근 최대 {limit}건)의 공포일을 사건일 {ev}와 대조")
        if len(dated) != len(units):
            unknown = "확인 불가 — 이 조를 언급한 부칙 중 공포일을 확인할 수 없는 항목이 있습니다."
            before, after = before or unknown, after or unknown
    return {"법령": law, "조": norm, "사건 일자": ev, **scope,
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


class SupplementSection(NamedTuple):
    text: str
    edition_promulgated: str
    promulgated: str


_PRINTED_DATE = re.compile(r"(\d{4})[.\s]+(\d{1,2})[.\s]+(\d{1,2})")
_SUPPLEMENT_HEAD = re.compile(
    r"\s*부\s*칙\s*(?:<(?P<angle>[^>]+)>|\((?P<paren>\s*\d{4}[.\s][^)]*)\))"
)
_SUPPLEMENT_OPENING = re.compile(r"\s*(?:①|제\s*1\s*조\s*\(|이\s*(?:조례|규칙|법|영|훈령)\s*[은는])")


def supplement_sections(body, *, unit_promulgated="", edition_promulgated=""):
    """부칙 머리마다 본문과 두 공포일을 돌려준다. 머리 없는 첫 조각의 날짜는 미상이다."""
    heads = []
    for head in _SUPPLEMENT_HEAD.finditer(body):
        if head["paren"] and head.start():
            # 본문 중 '부칙 (날짜) 제1조에 따라' 같은 인용과 새 머리를 구별한다.
            if body[head.start() - 1] not in ".다함" or not _SUPPLEMENT_OPENING.match(body, head.end()):
                continue
        heads.append(head)
    sections = []
    start = heads[0].start() if heads else len(body)
    prefix = body[:start].strip()
    fallback = unit_promulgated or edition_promulgated
    if prefix:
        sections.append(SupplementSection(prefix, edition_promulgated, "" if heads else fallback))
    for index, head in enumerate(heads):
        date = _PRINTED_DATE.search(head["angle"] or head["paren"])
        issued = "{:04d}{:02d}{:02d}".format(*map(int, date.groups())) if date else fallback
        stop = heads[index + 1].start() if index + 1 < len(heads) else len(body)
        sections.append(SupplementSection(body[head.start():stop].strip(), edition_promulgated, issued))
    return sections


@cached(maxsize=32)
def _fetch_law_articles_with_addenda(law, ef):
    """(법령, 기준일)의 전체 조문과 부칙을 같은 시행본 응답에서 읽는다."""
    mst, actual_ef = version(law, ef)
    if not mst:
        return [], []
    law_obj = _eflaw(mst, actual_ef)   # 전문 다운로드는 _raw_units·_full_units와 같은 캐시에서 1회
    addenda_units = [u for u in _list(law_obj.get("부칙", {}).get("부칙단위")) if isinstance(u, dict)]
    articles = search_articles(law_obj, actual_ef)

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
