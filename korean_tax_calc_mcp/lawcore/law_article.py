"""시행일 기준 조문 조회와 법제처 응답 가공."""

import html
import re
import urllib.parse
from contextlib import contextmanager
from contextvars import ContextVar


_IMG = re.compile(r"<img\b[^>]*?src=\"([^\"]+)\"[^>]*>", re.I)
_FORMULA_IMG = re.compile(r"""<img\b[^>]*?\ssrc\s*=\s*["']([^"']+)["'][^>]*>""", re.I)
_ALT = re.compile(r"""\s(?:alt|title)\s*=\s*(["'])(.*?)\1""", re.I)
_FORMULA = re.compile(r"산식|계산식|수식|[=＝×÷]")
_FORMULA_NOTES = ContextVar("article_formula_notes", default=None)
_IMAGE_LABEL = re.compile(r"\[그림 \d+\]")


@contextmanager
def show_formula_sources():
    """law_article 요청 동안 조문별 그림 설명을 보관한다. 범위 선택을 마친 본문에만 넣는다."""
    token = _FORMULA_NOTES.set({})
    try:
        yield
    finally:
        _FORMULA_NOTES.reset(token)


def formula_body(row):
    body = row.get("본문", "")
    notes = (_FORMULA_NOTES.get() or {}).get((row.get("법령"), row.get("조"), row.get("적용 시행일")))
    return _IMAGE_LABEL.sub(lambda m: notes.get(m[0], m[0]), body) if notes else body


def _strip_img(body, source="", key=None):
    """본문의 <img …> 태그를 '[그림 N]' 표시로 바꾸고 링크 목록을 따로 돌려준다(계산식 그림 — 글자 상자는 본문에 남음)."""
    links = []
    notes = {}
    collected = _FORMULA_NOTES.get()

    def rep(m):
        links.append(m[1])
        label = f"[그림 {len(links)}]"
        if collected is None:
            return label
        descriptions = [html.unescape(a[2]).strip() for a in _ALT.finditer(m[0])]
        line = body[body.rfind("\n", 0, m.start()) + 1:m.start()]
        if not line.strip():
            line = body[:m.start()].rstrip().rsplit("\n", 1)[-1]
        if not _FORMULA.search(" ".join([line, *descriptions])):
            return label
        for desc in descriptions:
            if desc and not re.fullmatch(r"(?:img|image|그림|이미지|산식|계산식|수식)[\s_\d.-]*(?:png|gif|jpg)?", desc, re.I):
                notes[label] = f"{label} {desc}"
                return label
        notes[label] = f"{label} [그림 산식 — 원문 확인: {source}]"
        return label

    body = (_FORMULA_IMG if collected is not None else _IMG).sub(rep, body)
    if notes:
        collected[key] = notes
    body = re.sub(r"</?img\b[^>]*>", "", body, flags=re.I)
    return body, [f"[그림 {i}] {u}" for i, u in enumerate(links, 1)]


def texts(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k.endswith("내용") and k != "개정문내용" and isinstance(v, str): yield v
            elif k.endswith("내용") and k != "개정문내용" and isinstance(v, list) and all(isinstance(x, str) for x in v):
                yield "\n".join(v)   # 여러 줄짜리 목(가·나·다)은 문자열 목록으로 온다 — 빠뜨리면 공제율 등 핵심 문언이 사라짐
            elif isinstance(v, list) and v and all(isinstance(x, list) for x in v):
                for row in v: yield "\n".join(x for x in row if isinstance(x, str))
            else: yield from texts(v)
    elif isinstance(o, list):
        for v in o: yield from texts(v)


_DRF_PARAGRAPH_MARK = re.compile(r"^(\s*)<(1[6-9]|20)>(?=[ \t])")
_ARTICLE_LABEL = re.compile(r"^\s*(제\d+조(?:의\d+)?)(?=\s*(?:\(|삭제|$))")
_BODY_FIELDS = {"조문내용", "본문내용", "항", "항내용", "호", "호내용", "목", "목내용"}


def _article_content(payload, jo, norm):
    """조항호목만 읽는다. 같은 번호의 장·절 머리와 가지조문은 별도 단위다."""
    section = payload.get("조문", payload)
    if not isinstance(section, dict) or "조문단위" not in section:
        # 이전 응답은 조문 또는 Law 아래에 본문 줄을 바로 담기도 한다.
        raw = payload.get("조문", payload.get("Law", payload))
        units = raw if isinstance(raw, list) else [raw]
        content = [{k: v for k, v in unit.items() if k in _BODY_FIELDS}
                   for unit in units if isinstance(unit, dict)]
        labels = {m[1] for line in texts(content) if (m := _ARTICLE_LABEL.match(line))}
        if labels and labels != {norm}:
            return None, False
        return content, bool(labels)
    units = section["조문단위"]
    if not isinstance(units, list):
        units = [units]
    selected = []
    for unit in units:
        if not isinstance(unit, dict) or unit.get("조문여부", "조문") != "조문":
            continue
        heading = next(texts({"조문내용": unit.get("조문내용")}), "")
        label = _ARTICLE_LABEL.match(heading)
        if label and label[1] != norm:
            continue
        number = unit.get("조문번호")
        if number is not None:
            branch = unit.get("조문가지번호") or 0
            if str(number).zfill(4) + str(branch).zfill(2) != jo:
                continue
        content = {k: v for k, v in unit.items() if k in _BODY_FIELDS}
        if number is None and not label:
            if len(units) == 1:
                return content, False
            continue
        selected.append(content)
    return selected, bool(selected)


def _same_edition(row, metadata, name):
    """본문이 밝힌 시행본 식별 정보가 연혁 목록과 충돌하는지 확인한다."""
    actual_name = metadata.get("법령명_한글")
    if actual_name and "".join(actual_name.split()) != "".join(name.split()):
        return False
    return all(str(metadata[key]).lstrip("0") == str(row[key]).lstrip("0")
               for key in ("시행일자", "공포일자", "공포번호", "법령ID", "법령일련번호")
               if metadata.get(key) and row.get(key))


def _source_scope(norm, body, identified):
    if not body or not identified or body.startswith("조문 없음"):
        return "시행본 목록 (조문 미확인)"
    if body == norm or re.fullmatch(re.escape(norm) + r"\s*\((?:[^()\n]|\([^()\n]*\))*\)", body):
        return f"{norm} 제목"
    if body.startswith(norm + " 삭제"):
        return f"{norm} 삭제 표시"
    return f"{norm} 본문"


def article(law, article_no, as_of, *, normalize_article, version_row, jo6,
            fetch_article, name_notes, hang_circled, edition=None):
    """시행본을 골라 해당 조문을 조회하고 응답을 구성한다."""
    norm, _ = normalize_article(article_no)
    row = edition if edition is not None else version_row(law, as_of)
    if not row: return {"error": f"'{law}'를 찾지 못했거나 {as_of or '오늘'} 이전 시행본이 없음 — 정식 법령명 확인"}
    mst, ef = row["법령일련번호"], row["시행일자"]
    jo = jo6(norm)
    d = fetch_article(mst, ef, jo)
    payload = d.get("법령", d) if isinstance(d, dict) else d
    if not isinstance(payload, dict):
        payload = {"조문": payload}
    name = row.get("법령명한글") or law
    metadata = payload.get("기본정보") or {}
    error = None
    if (isinstance(d, dict) and d.get("error")) or payload.get("error"):
        error = "조문 미확인 — 법제처 조문 조회 오류"
    elif not _same_edition(row, metadata, name):
        error = "조문 미확인 — 응답의 시행본 정보가 조회한 시행본과 다름"
    content, identified = (None, False) if error else _article_content(payload, jo, norm)
    lines = [
        _DRF_PARAGRAPH_MARK.sub(lambda match: match[1] + hang_circled(int(match[2])), t.strip())
        for t in texts(content) if t.strip()
    ]
    # DRF 응답 구조상 "항"→"호" 순회가 "조문내용"보다 먼저 yield될 수 있으므로
    # 조 제목 라인(제N조(...) 형태)과 편·장·절·관 제목을 명시적으로 분리한다.
    HEAD_RE = re.compile(r'^제\d+조(?:의\d+)?\s*\(')
    GUAN_RE = re.compile(r'^제\d+(?:편|장|절|관)\b')
    head = None
    body_lines = []
    for ln in lines:
        if GUAN_RE.match(ln):
            continue  # 편·장·절·관 제목 제거
        if HEAD_RE.match(ln) and head is None:
            head = ln  # 조 제목 라인 저장 (맨 앞에 배치)
            continue
        body_lines.append(ln)
    if head is not None:
        # 머리말 라인에서 개정/신설 표시 제거 (완전 태그 + 잘린 꺾쇠)
        head = re.sub(r'<개정[^>]*>|<개정\b|<신설[^>]*>|<신설\b', '', head).strip()
        body_lines.insert(0, head)
    source = (f"https://www.law.go.kr/LSW/lsSideInfoP.do?lsiSeq={mst}&efYd={ef}"
              f"&joNo={jo[:4]}&joBrNo={jo[4:]}&docCls=jo&urlMode=lsScJoRltInfoR")
    body, imgs = _strip_img("\n".join(body_lines), source, (name, norm, ef))
    out = {"법령": name, "조": norm, "적용 시행일": ef, "본문": body or "조문 없음 — 조번호 확인",
           "링크": f"https://www.law.go.kr/법령/{urllib.parse.quote(name)}/{norm}"}
    # 검색 결과의 상세링크에는 인증 인자가 붙을 수 있어 공개 열람 주소만 구성한다.
    # 출처가 없는 이전 응답에는 확인 표시를 붙이지 않는다.
    has_source = (metadata.get("시행일자") or row.get("법령상세링크")
                  or (row.get("공포일자") and row.get("공포번호")))
    if has_source and re.fullmatch(r"[0-9]+", str(mst)) and re.fullmatch(r"[0-9]{8}", str(ef)):
        out["원문 위치"] = f"https://www.law.go.kr/lsInfoP.do?efYd={ef}&lsiSeq={mst}"
        out["확인 범위"] = _source_scope(norm, body, identified)
    if error:
        out["error"] = error
    if imgs: out["그림"] = imgs
    out.update(name_notes(law, as_of))
    return out
