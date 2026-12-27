"""조문·별표의 본문, 목차와 근거 발췌."""
import re
from copy import deepcopy

from .runtime import cached
from . import law_article, law_toc
from .law_article import texts as _texts
from .law_text import (
    _apply_long_article_logic,
    _ho_tuple,
    _jo_str,
    _keyword_scope,
    _kw_split,
    _last_cell,
    _list,
    _name_key,
    _normalize_paragraph_spec,
    _parse_paragraphs,
    _payload_units,
    _pick_paragraph,
    _split_paragraphs,
    _추출_호_본문,
    _항_내_호_목록,
    _호_목_맥락_분할,
    _호_목록_본문,
    _호_목록_파싱,
    article_scope,
    hang_circled,
    hang_num,
    normalize_article,
)
from .calls import CallBudgetExceeded
from .edition import (
    runtime,
    _en_versions,
    _version_order,
    _get,
    _received_response,
    as_of_or_today,
    edition_day,
    jo6,
    name_notes,
    version,
    version_row,
)

_ARTICLE_CHANGE_NOTE = re.compile(r"[ 	]*<(?:개정|신설)[ 	]+[\d., 	]+>(?=[ 	]*$)", re.M)


def article(law, article_no, as_of="", *, edition=None, fetch_article=None):
    return law_article.article(
        law, article_no, as_of,
        normalize_article=normalize_article,
        version_row=version_row,
        jo6=jo6,
        fetch_article=_article_for_reading if fetch_article is None else fetch_article,
        name_notes=name_notes,
        hang_circled=hang_circled,
        edition=edition,
    )


@cached(maxsize=256)
def _jo(mst, ef, jo):
    """시행본의 조 하나(lawService eflaw JO) 응답 — law_article·verify_citations·article_history가 같은 조를 다시 받지 않게."""
    return _get("lawService.do", f"{_edition_query(mst, ef)}&JO={jo}")


def _edition_query(mst, ef):
    return f"target=eflaw&MST={mst}&efYd={ef}"


def _article_for_reading(mst, ef, jo, *, document=None):
    """조문 본문을 읽기 위한 응답. 전문 유래 기본정보에는 별표편집여부가 없다.
    기본정보 전체나 편·장·절 머리까지 비교하는 호출자는 단건 응답(_jo)을 쓴다.
    """
    query = _edition_query(mst, ef)
    single = _received_response("lawService.do", f"{query}&JO={jo}")
    if single is not None:
        return deepcopy(single)
    if document is None:
        full = _received_response("lawService.do", query)
        doc = (full or {}).get("법령", {})
    else:
        doc = document
    info = doc.get("기본정보")
    section = doc.get("조문")
    if (not doc.get("법령키") or not isinstance(info, dict) or info.get("시행일자") != ef
            or str(info.get("법령일련번호", doc.get("법령일련번호", mst))) != str(mst)
            or not isinstance(section, dict)):
        return _jo(mst, ef, jo)
    units = [u for u in _list(section.get("조문단위")) if isinstance(u, dict) and u.get("조문번호")
             and str(u["조문번호"]).zfill(4) + str(u.get("조문가지번호") or 0).zfill(2) == jo]
    if (not any(u.get("조문여부") == "조문" for u in units)
            or (document is not None and any(u.get("조문여부") != "조문" for u in units))):
        return _jo(mst, ef, jo)
    return {"법령": {"법령키": doc["법령키"], "기본정보": deepcopy(info),
                   "조문": {"조문단위": deepcopy(units[0] if len(units) == 1 else units)}}}


@cached(maxsize=32)
def _eflaw(mst, ef):
    """시행본 전문(lawService eflaw — 조문단위·부칙단위) 1회 다운로드 → '법령' 객체.
    _raw_units·_full_units·_fetch_law_articles가 모두 여기서 나눠 쓴다(전에는 각자 받아 같은 전문을 최대 3번 내려받았음)."""
    d = _get("lawService.do", _edition_query(mst, ef))
    return d.get("법령", d)


_APPENDIX_RE = re.compile(r"^\s*\[?\s*별표\s*(?:제\s*)?(\d+)?\s*(?:의\s*(\d+))?\s*호?\s*\]?\s*(제\s*\d+\s*호)?\s*$")
APPENDIX_MAX = 12000


def appendix(law, article, as_of="", keyword=""):
    """별표 원문(시행본 전문에 들어 있는 '별표단위') — '별표 1', '별표 3의2'. 번호 없이 '별표'면 목록만.
    표는 법제처가 주는 글자 그림 그대로 돌려준다(줄 끝 공백만 정리). 서식(별지)은 본문이 없어 목록에서 뺀다."""
    m = _APPENDIX_RE.match(article or "")
    if not m: return None
    ef = as_of_or_today(as_of)
    mst, vef = version(law, ef)
    if not mst: return {"error": f"'{law}'의 {ef} 시행본을 찾지 못했습니다"}
    us = (_eflaw(mst, vef).get("별표") or {}).get("별표단위") or []
    us = us if isinstance(us, list) else [us]
    us = [u for u in us if isinstance(u, dict) and u.get("별표구분") != "서식"]
    def no(u): return f"별표 {int(u.get('별표번호') or 0)}" + (f"의{int(u['별표가지번호'])}" if int(u.get("별표가지번호") or 0) else "")
    listing = [{"별표": no(u), "제목": (u.get("별표제목") or "").strip()} for u in us]
    base = {"법령": law, "적용 시행일": vef, "적용 기준일": f"{ef[:4]}년 {int(ef[4:6])}월 {int(ef[6:])}일"}
    if not m.group(1):
        return {**base, "별표 목록": listing, "다음 단계": runtime.profile.appendix_lookup}
    want = f"별표 {int(m.group(1))}" + (f"의{int(m.group(2))}" if m.group(2) else "")
    u = next((x for x in us if no(x) == want), None)
    if u is None:
        return {"error": f"'{law}' {vef} 시행본에 {want}이(가) 없습니다", "별표 목록": listing}
    c = u.get("별표내용") or []
    lines = [x.rstrip() for row in (c if isinstance(c, list) else [c]) for x in (row if isinstance(row, list) else [row]) if isinstance(x, str)]
    lines = [x for x in lines if x.strip()]
    out = {**base, "별표": want, "제목": (u.get("별표제목") or "").strip(), "별표 시행일": u.get("별표시행일자") or ""}
    if m[3]:
        scope = re.sub(r"\s+", "", m[3])
        picked = _추출_호_본문("\n".join(lines), scope)
        if not picked:
            return {**out, "error": f"{want}에서 {scope}의 본문을 확인하지 못했습니다.",
                    "다음 단계": f"article='{want}'로 전체 별표 조회"}
        lines = picked.splitlines()
        out["요청 호"] = scope
    if not lines and u.get("별표서식PDF파일링크"):
        out["안내"] = "텍스트 본문이 없는 별표입니다. 원문 파일에서 확인하세요."
    if keyword:
        words = _kw_split(keyword)
        hit = [i for i, x in enumerate(lines) if words and all(w in re.sub(r"\s+", "", x) for w in words)]
        keep = sorted({j for i in hit for j in range(max(0, i - 3), min(len(lines), i + 4))})
        out["본문"] = "\n".join(lines[j] for j in keep)
        merged = []            # 병합된 칸(금액 등)은 그 묶음 위쪽 줄에 놓인다 — 일치한 줄 위에서 가장 가까운 마지막 칸 글자를 함께 준다
        for i in hit:
            if _last_cell(lines[i]):          # 일치한 줄에서 값이 시작 — 아래로 이어지는 줄까지
                k = j = i
                while j + 1 < len(lines) and _last_cell(lines[j + 1]): j += 1
            else:
                j = next((k for k in range(i - 1, -1, -1) if _last_cell(lines[k])), None)
                if j is None: continue
                k = j
            while k > 0 and _last_cell(lines[k - 1]): k -= 1
            v = " ".join(_last_cell(lines[x]) for x in range(k, j + 1))
            if v not in merged: merged.append(v)
        if merged: out["병합 칸 값"] = merged
        out["반환 범위"] = f"'{keyword}'가 든 줄과 앞뒤 3줄({len(hit)}곳) — 전체 {len(lines)}줄"
        if not hit and lines: out["안내"] = "키워드가 든 줄이 없습니다 — 표는 낱말이 줄 사이에서 끊길 수 있으니 짧은 낱말이나 분류기호로 다시 찾으세요"
    else:
        text = "\n".join(lines)
        out["본문"] = text[:APPENDIX_MAX]
        out["반환 범위"] = "전체" if len(text) <= APPENDIX_MAX else f"앞 {APPENDIX_MAX:,}자 — 전체 {len(text):,}자. keyword로 필요한 줄만 조회"
    if u.get("별표서식PDF파일링크"): out["원문 파일"] = "https://www.law.go.kr" + u["별표서식PDF파일링크"]
    out["읽는 법"] = "표는 법제처 제공 글자 그림 그대로입니다. 병합된 칸의 값(금액 등)은 테두리 줄 사이에 놓이므로 위아래 행과 함께 읽으세요"
    return out


def _law_payload(law, ef):
    """(법령, 기준일) → 그 시행본 전문('법령' 객체). 시행본이 없으면 None. 다운로드·TTL·잠금은 _eflaw."""
    mst, vef = version(law, ef)
    return _eflaw(mst, vef) if mst else None


def _units(law, ef):
    """전문의 조문단위 목록(전문=장·절 머리 포함). 시행본이 없으면 []."""
    return _payload_units(_law_payload(law, ef))


@cached(maxsize=32)
def _raw_units(law, ef):
    """법령 전체 조문단위 원본 목록(전문=장·절 머리 포함) — 목차용. 전문은 _law_payload에서."""
    return _units(law, ef)


@cached(maxsize=32)
def _full_units(law, ef):
    """법령 전체 → [(조, 항, 호, 단위 원문)] 문서 순서. 50조 제한 없음. 전문은 _law_payload에서."""
    return _structured_units(_units(law, ef))


def article_in_force(unit, as_of):
    """기준일이 조문 시행일과 효력 종료일 사이인지 확인한다. 양 끝 날짜를 포함한다."""
    return _in_force_on(unit, edition_day(as_of))


def _in_force_on(unit, day):
    start = unit.get("조문시행일자") or unit.get("조시행일자")
    end = unit.get("조문효력종료일자")
    return (not start or edition_day(start) <= day) and (not end or day <= edition_day(end))


def _unit_passages(unit):
    """조 머리, 항, 호, 목의 본문을 원문 순서로 읽는다."""
    for line in _texts({"조문내용": unit.get("조문내용")}):
        yield "", "", line
    for paragraph in _list(unit.get("항")):
        if not isinstance(paragraph, dict):
            continue
        hang = paragraph.get("항번호") or ""
        for line in _texts({"항내용": paragraph.get("항내용")}):
            yield hang, "", line
        for item in _list(paragraph.get("호")):
            if not isinstance(item, dict):
                continue
            ho = item.get("호번호") or ""
            for line in _texts({"호내용": item.get("호내용")}):
                yield hang, ho, line
            for subitem in _list(item.get("목")):
                if isinstance(subitem, dict):
                    for line in _texts({"목내용": subitem.get("목내용")}):
                        yield hang, ho, line


def search_articles(document, effective, *, as_of=None, zero_is_main=False):
    """호출자가 고른 시행본에서 검색용 조·제목·본문을 읽는다. 조회나 캐시 기록은 하지 않는다."""
    day = edition_day(as_of) if as_of is not None else None
    articles = []
    for unit in _payload_units(document):
        if unit.get("조문여부") != "조문" or (day is not None and not _in_force_on(unit, day)):
            continue
        label = _jo_str(unit.get("조문번호", "0"), unit.get("조문가지번호"), zero_is_main=zero_is_main)
        title = (unit.get("조문제목") or "").strip()
        content = unit.get("조문내용") or ""
        if not title and re.match(r"^제\d+조(?:의\d+)?\s*삭제\b", content.strip()):
            continue
        body = "\n".join(line for _, _, line in _unit_passages(unit)).strip()
        title = re.sub(r"<개정[^>]*>|<개정\b|<신설[^>]*>|<신설\b", "", title).strip()
        articles.append({"조": label, "제목": title, "본문": body, "적용 시행일": effective})
    return articles


def _structured_units(units, *, as_of=None, zero_is_main=False):
    day = edition_day(as_of) if as_of is not None else None
    out = []
    for u in units:
        if u.get("조문여부") != "조문": continue
        if day is not None and not _in_force_on(u, day):
            continue
        jo = _jo_str(u.get("조문번호", "0"), u.get("조문가지번호") or "00", zero_is_main=zero_is_main)
        for hang, ho, line in _unit_passages(u):
            out.append((jo, hang.strip(), ho.strip(), line))
    return out


structured_units = _structured_units
PUBLIC_NAMES = (
    "structured_units", "search_articles", "article_in_force", "article", "appendix", "evidence_version",
    "evidence_excerpt", "article_en", "toc", "toc_outline",
)


def evidence_version(law, as_of):
    """선택한 시행본의 원문과 출처를 같은 MST 및 시행일에 고정한다."""
    row = version_row(law, as_of)
    if not row:
        return None
    mst, ef = row.get("법령일련번호"), row.get("시행일자")
    if not re.fullmatch(r"[0-9]+", str(mst)) or not ef:
        return None
    name = row.get("법령명한글") or law
    payload = _eflaw(mst, ef)
    metadata = payload.get("기본정보") or {}
    if (metadata.get("시행일자", ef) != ef
            or _name_key(metadata.get("법령명_한글", name)) != _name_key(name)):
        return None
    source = {
        "법령": name, "시행본": str(mst), "적용 시행일": ef,
        "출처": f"https://www.law.go.kr/lsInfoP.do?efYd={ef}&lsiSeq={mst}",
    }
    return source, _structured_units(_payload_units(payload))


def evidence_excerpt(units, article):
    """구조화 원문에서 지정한 조·항·호와 상위 문맥을 문서 순서대로 가져온다."""
    norm, hang = normalize_article(article)
    scope = article_scope(article)
    paragraph = int(hang[1:-1]) if hang and hang.endswith("항") else None
    item = _ho_tuple(scope.rsplit("항", 1)[-1]) if "호" in scope else None
    rows = [(h, ho, text) for jo, h, ho, text in units if jo == norm and text.strip()]
    if any(law_toc.is_deleted_article(text, norm) for h, ho, text in rows if not h and not ho):
        return ""
    if paragraph is None and item is None:
        return "\n".join(text for _, _, text in rows)

    def paragraph_number(mark):
        return hang_num(mark) or (int(mark[1:-1]) if re.fullmatch(r"제[0-9]+항", mark) else None)

    parents = {h for h, ho, _ in rows
               if (paragraph is None or paragraph_number(h) == paragraph)
               and (item is None or _ho_tuple(ho) == item)}
    if len(parents) != 1:
        return ""
    return "\n".join(text for h, ho, text in rows
                     if (not h and not ho) or (h in parents and (not ho or item is None or _ho_tuple(ho) == item)))


def article_en(law, article_no):
    norm, _ = normalize_article(article_no)
    vs = _en_versions(law)
    if not vs:
        return {"error": runtime.profile.english_key_error}
    v = max(vs, key=_version_order)
    d = _get("lawService.do", f"target=elaw&MST={v['법령일련번호']}&JO={jo6(norm)}")
    body = "\n".join(t.strip() for t in _texts(d) if t.strip())
    if not body:
        # 2026-11-15: 영문법령 응답이 {"Law": {"JoSection": {"Jo": [{joNo, joBrNo, joYn, joCts}]}}} 형식으로 오고 JO 인자와 관계없이 전문이 옴 —
        # 조 번호(4자리)·가지번호(2자리)가 같은 조문 행(joYn == "Y")의 joCts를 본문으로 쓴다
        jo = jo6(norm)
        rows = _list(((d.get("Law") or {}).get("JoSection") or {}).get("Jo"))
        body = "\n".join((r.get("joCts") or "").strip() for r in rows
                         if r.get("joYn") == "Y" and r.get("joNo") == jo[:4] and (r.get("joBrNo") or "00") == jo[4:6])
    return {"법령": v.get("법령명영문") or re.sub(r"<[^>]+>", "", v.get("법령명한글") or "") or law, "조": norm, "적용 시행일": v.get("시행일자"), "본문": body or "article not found",
            "주의": "Official English translation by the Korea Legislation Research Institute — not legally binding and may lag behind amendments; "
                   "the Korean text prevails. Translation edition may differ from the as_of date."}


# ── law_article용 항(paragraph) 파싱 헬퍼 ─────────────────────────────────────


def _article_body_with_scope(law_name, norm, hang_from_input, ef, paragraph, keyword, *, requested_ho=None, annotate=None, edition=None):
    """law_article 본문 반환 — paragraph/keyword 제한, 긴 본문 항 목록 처리.

    keyword 지정 시 항 → 호 → 목 순으로 필터링. 일치한 호 단위만 반환하되
    조 제목·해당 항 머리말 문장(상위 문맥)을 한 줄로 함께 붙인다.
    일치 위치("일치_위치")와, 일치 없을 때 "일치 없음" + 항·호 목록을 반환.
    """
    a = article(law_name, norm, ef, **({"edition": edition} if edition is not None else {}))
    body = a.get("본문", "")
    body = "\n".join(re.sub(r" {2,}", " ", line) if any(c in line for c in "|│┌└├┤┐┘─") else line.rstrip()
                     for line in body.split("\n"))
    body = re.sub(r"\n{3,}", "\n\n", body)
    paragraph = paragraph or " ".join(filter(None, (hang_from_input, requested_ho)))
    clipped = False

    ho_spec = _호_목록_파싱(paragraph) if paragraph else None
    if ho_spec and (ho_spec[0] is None or len(ho_spec[1]) > 1
                    or ho_spec[1][0][0] == "구간" or ho_spec[1][0][1][1]):
        # 호 여러 개·구간·항 없는 호 지정 — '5호,6호'·'제1항 제5호~제6호'·'6호' (실사용 점검 #110)
        got = _호_목록_본문(body, paragraph, ho_spec)
        if got:
            a.update(got)
        else:
            a["항 목록"] = _parse_paragraphs(body)
            clipped = len(body) > 4000
            a["본문"] = body[:4000]
            a["반환 범위"] = "전체" if len(body) <= 4000 else "항 목록"
            a["안내"] = f"'{paragraph}'의 호를 이 조문 본문에서 찾지 못함 — 항·호 번호 확인"
    elif paragraph:
        hang, ho, multi = _normalize_paragraph_spec(paragraph)

        if hang is None and ho is None and multi is None:
            # P5: 해석 불가 → 형식 예시 안내
            a["항 목록"] = _parse_paragraphs(body)
            clipped = len(body) > 4000
            if clipped:
                _apply_long_article_logic(a, body, 4000, prefix="")
            else:
                a["본문"] = body
                a["반환 범위"] = "전체"
            a["안내"] = (
                f"'{paragraph}'은 항·호 지정으로 인식할 수 없음 — "
                "받을 수 있는 형식: ②, 제2항, ②2호, 제2항 제2호, 2,3(여러 항), ①5호,6호·제1항 제5호~제6호(여러 호)"
            )
        else:
            picked = _pick_paragraph(body, paragraph)
            if picked is not None:
                # P1(항+호), P3(여러 항), 단일 항(기존)
                a["본문"] = picked
                if multi is not None:
                    a["반환 범위"] = ", ".join(multi)              # "제2항, 제3항"
                elif ho is not None:
                    a["반환 범위"] = f"{hang} {ho}"               # "제2항 제2호"
                else:
                    a["반환 범위"] = hang                          # "제2항"
            else:
                # P2 / P4 / 일반 not-found
                handled = False

                # P4: 항+호 지정인데 해당 호 없음 → 항 전체 + 호 목록 안내
                if hang is not None and ho is not None and multi is None:
                    para_text = _pick_paragraph(body, hang)
                    if para_text:
                        a["본문"] = para_text
                        a["반환 범위"] = hang
                        hos = _항_내_호_목록(para_text)
                        ho_num = re.sub(r"\D", "", ho)
                        a["안내"] = f"제{ho_num}호가 없음. 호 목록: {', '.join(hos)}"
                        handled = True

                # P2: 숫자 하나(항 번호)인데 제N항 없고 제1항 제N호 있음 → 폴백
                if not handled and hang is not None and ho is None and multi is None:
                    s = str(paragraph).strip()
                    num_m = re.match(r"^(\d+)$", s)
                    if num_m:
                        ho_no = num_m.group(1)
                        _, paragraphs = _split_paragraphs(body)
                        first_para = _pick_paragraph(body, "제1항") if paragraphs else body
                        if first_para:
                            ho_result = _추출_호_본문(first_para, f"제{ho_no}호")
                            if ho_result:
                                a["본문"] = ho_result
                                scope = f"제1항 제{ho_no}호" if paragraphs else f"제{ho_no}호"
                                a["반환 범위"] = scope
                                a["안내"] = f"제{ho_no}항이 없어 {scope}로 봄"
                                handled = True

                # 일반 not-found (P2/P4 실패 시)
                if not handled:
                    clipped = len(body) > 4000
                    prefix = f"'{paragraph}'항은 이 조문 본문에서 확인되지 않음 — 항 번호 확인. "
                    _apply_long_article_logic(a, body, 4000, prefix=prefix)
                    if "항 목록" not in a:
                        a["항 목록"] = _parse_paragraphs(body)
                    if not clipped:
                        a["항 목록"] = _parse_paragraphs(body)
                        a["안내"] = f"'{paragraph}'항은 이 조문 본문에서 확인되지 않음 — 항 번호 확인"
                        a["반환 범위"] = "전체"
    elif keyword:
        hit = _keyword_scope(body, keyword, a.get("조", ""))
        if hit:
            a["본문"], a["일치_위치"], ctx_locs = hit
            a["반환 범위"] = f"keyword 일치: {', '.join(a['일치_위치'])}"
            if ctx_locs:
                # 각 호 앞 문장에 keyword가 있어 함께 붙인 호 — 그 호 자체에는 keyword가 없다(실사용 점검 #100)
                a["맥락_위치"] = ctx_locs
                a["반환 범위"] += f" / 맥락으로 함께 붙인 호(keyword 없음): {', '.join(ctx_locs)}"
        else:
            # 항·호·목 어디에도 keyword 없음 → "일치 없음" + 항·호 목록(번호+앞30자)
            ctx_all = _호_목_맥락_분할(body)
            jo_label = a.get("조", "")
            ho_list = []
            for c in ctx_all:
                disp_항 = jo_label if c['항'] == "전체" else c['항']
                label = f"{disp_항} {c['호']}" if c['호'] else disp_항
                snippet = c['호_머리말'] or c['항_머리말'] or c['본문'][:30]
                ho_list.append({"위치": label, "앞30자": snippet[:30]})
            # 항 단위 보기 추가 (항 정보만, 호 없으면 호 목록)
            if not ho_list:
                # 항 마커조차 없는 짧은 본문 → 본문 앞 30자
                ho_list.append({"위치": "전체", "앞30자": body[:30]})
            a["일치 없음"] = f"'{keyword}'가 포함된 항·호·목이 확인되지 않음"
            a["항_호_목록"] = ho_list
            if len(body) <= 4000:
                a["본문"] = body
                a["반환 범위"] = "일치 없음 — 전체"
            else:
                prefix = f"'{keyword}'가 든 항·호·목이 없음. "
                clipped = True
                _apply_long_article_logic(a, body, 4000, prefix=prefix)
                a["반환 범위"] = "일치 없음 — " + a["반환 범위"]
    # Editorial dates travel with the text but should not displace a paragraph
    # when the complete legislative text fits within the default budget.
    elif not paragraph and len(_ARTICLE_CHANGE_NOTE.sub("", body)) > 4000:
        clipped = True
        _apply_long_article_logic(a, body, 4000)
    else:
        a["본문"] = body
        a["반환 범위"] = "전체"

    if hang_from_input:
        a["요청 항"] = hang_from_input

    # 그림 링크는 돌려준 본문에 [그림 N] 표시가 남은 것만
    if a.get("그림"):
        a["그림"] = [g for g in a["그림"] if g.split("]")[0] + "]" in a.get("본문", "")]
        if not a["그림"]: del a["그림"]

    if annotate:
        annotate(a, body if clipped else a.get("본문", ""))
    return a


# ── law_article 목차 (SPEC t1) ────────────────────────────────────────────────────

def toc_outline(units, article_no, max_chars=1500):
    """법령 조문단위 목록에서 전체 또는 요약 목차를 반환한다."""
    return law_toc.toc_outline(
        units, article_no, max_chars, normalize_article=normalize_article, jo_label=_jo_str
    )


def toc(law, article_no, as_of=""):
    """version 조회(이미 캐시 활용) → 법 전체 조문단위 조회 → toc_outline."""
    norm, _ = normalize_article(article_no)
    mst, ef = version(law, as_of)
    if not mst:
        return {"error": f"'{law}'를 찾지 못했거나 {as_of or '오늘'} 이전 시행본이 없음"}
    try:
        units = _raw_units(law, ef)
        return toc_outline(units, norm)
    except (CallBudgetExceeded, *runtime.interrupted):
        raise   # 호출한 쪽이 '부분 결과'로 표시
    except Exception as e:
        return {"error": runtime.mask(str(e))}
