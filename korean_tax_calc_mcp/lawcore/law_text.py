"""조문 글 가공 — 조·항·호 번호 읽기, 항·호 고르기, 긴 조문 줄이기, 낱말 찾기.

법제처를 부르지 않고 캐시도 쓰지 않는 함수만 둔다.
"""
import re


PUBLIC_NAMES = (
    "ARTICLE_RE", "as_list", "payload_units", "jo_label", "title_compress", "title_score",
    "normalize_article", "article_scope", "requested_ho", "ho_text", "hang_circled", "hang_num",
)


def _list(x): return x if isinstance(x, list) else ([x] if x else [])


# ── 항 번호 ①~⑳ ↔ 1~20 (U+2460~U+2473) — 법제처 본문·인용·보기 번호가 모두 이 원문자를 쓴다 ──
def hang_circled(n):
    """1 → '①', …, 20 → '⑳'. 범위 밖이면 None."""
    return chr(0x2460 + n - 1) if 1 <= n <= 20 else None


def hang_num(s):
    """'①' → 1, …, '⑳' → 20. 원문자가 아니면 None(첫 글자만 본다)."""
    if not s or not (0x2460 <= ord(s[0]) <= 0x2473): return None
    return ord(s[0]) - 0x2460 + 1


_ARTICLE_RE = re.compile(
    r"(?:제\s*)?\d+\s*조\s*(?:의\s*\d+)?"
    r"|"
    r"(?:제\s*)?\d+\s*의\s*\d+"
    r"|"
    r"\d+\s*-\s*\d+"
    r"|"
    r"\d+"
)
def normalize_article(raw):
    """'26의2', '26조의2', '제26조의2', '26-2', '26_2', '§26의2', 'Art. 26-2' → '제26조의2'.
    '10', '10조', '제10조' → '제10조'.
    항·호가 붙은 입력('제26조의2 제1항', '26의2①')은 조 부분만 정규화하고 항 정보는 분리.
    '의정서'처럼 숫자가 아닌 값은 그대로 반환.
    정규화 실패 시 ValueError."""

    if raw is None:
        return None, None
    s = raw.strip()
    if not s:
        return None, None

    # 조약 '의정서' 등 숫자 아닌 값은 그대로 통과
    if not _ARTICLE_RE.search(s):
        return s, None

    # §/Art./영문 접두사 제거 (공백 포함)
    s2 = re.sub(r"^\s*(?:§|Art\.|Article)\s*", "", s)

    # 조 번호는 맨 앞 '제N조(의M)'·'N의M'·'N-M'만 읽고, 뒤에 오는 항·호 숫자는 조 번호에 섞지 않는다
    # ('제17조 제2항 제2호'가 제172조로 읽히던 문제)
    m = re.match(r"\s*(?:제\s*)?(\d+)\s*(?:조)?\s*(?:(?:의|-|_)\s*(\d+))?", s2)
    if not m:
        raise ValueError("조문은 '제52조' 형식 — 예: '제52조', '26의2', '26-2'")
    main_no = int(m.group(1))
    branch_no = int(m.group(2)) if m.group(2) else 0

    # 나머지에서 항(①~⑳ 또는 'N항') 우선, 항이 없으면 호('N호')
    rest = s2[m.end():]
    hang_info = None
    c = re.search(r"[①-⑳]", rest)
    h = re.search(r"(?:제\s*)?(\d+)\s*항", rest)
    if c:
        hang_info = f"제{hang_num(c.group(0))}항"
    elif h:
        hang_info = f"제{h.group(1)}항"
    else:
        ho = re.search(r"(?:제\s*)?(\d+)\s*호", rest)
        if ho:
            hang_info = f"제{ho.group(1)}호"

    norm = f"제{main_no}조" + (f"의{branch_no}" if branch_no else "")
    return norm, hang_info


def article_scope(raw):
    """조 번호 뒤에 지정된 항·호 표현을 원문 그대로 반환한다."""
    s = re.sub(r"^\s*(?:§|Art\.|Article)\s*", "", str(raw or ""))
    match = re.match(r"\s*(?:제\s*)?\d+\s*(?:조)?\s*(?:(?:의|-|_)\s*\d+)?", s)
    if not match:
        return ""
    rest = s[match.end():].strip()
    return rest if re.match(r"[①-⑳]|(?:제\s*)?\d+\s*[항호]", rest) else ""


def requested_ho(raw):
    """'제17조 제2항 제2호' → '제2호'. 항과 호가 함께 왔을 때 호만 돌려줌(없으면 None)."""
    if not raw: return None
    rest = article_scope(raw)
    if not (re.search(r"[①-⑳]", rest) or re.search(r"\d+\s*항", rest)): return None
    ho = re.search(r"(?:제\s*)?(\d+)\s*호", rest)
    if ho: return f"제{ho.group(1)}호"
    c = re.search(r"[①-⑳]\s*(\d+)\s*$", rest)    # '제17조②2'
    return f"제{c.group(1)}호" if c else None


def ho_text(body, hang, ho):
    """본문에서 hang(예: '제2항') 안의 ho(예: '제2호') 줄과 그 아래 목(가.·나.)까지 잘라 돌려줌. 못 찾으면 ''."""
    try:
        hn = int(re.sub(r"\D", "", hang)); hon = _ho_tuple(ho)
    except ValueError:
        return ""
    if not hon: return ""
    lines = body.split("\n")
    mark = hang_circled(hn)
    start = next((i for i, ln in enumerate(lines) if mark and ln.lstrip().startswith(mark)), None)
    if start is None: return ""
    out = []
    for ln in lines[start + 1:]:
        t = ln.lstrip()
        if re.match(r"^[①-⑳]", t): break                       # 다음 항
        m = _HO_LINE.match(t)
        if m:
            if out: break                                           # 다음 호(9의2 포함)
            if (int(m.group(1)), int(m.group(2) or 0)) == hon: out.append(ln)
            continue
        if out: out.append(ln)                                      # 목·이어지는 줄
    return "\n".join(out)


def _name_key(name):
    return re.sub(r"\s+", "", name or "")


def _last_cell(line):
    """표 한 줄의 마지막 칸 글자(테두리 줄에 걸친 병합 칸 값 포함). 표 줄이 아니면 ''."""
    t = line.rstrip()
    if not t or t[-1] not in "│┤": return ""
    t = t[:-1]
    cut = max(t.rfind(ch) for ch in "│┤┼├")
    return t[cut + 1:].strip(" ─") if cut >= 0 else ""


def _payload_units(p):
    return [u for u in _list(p.get("조문", {}).get("조문단위")) if isinstance(u, dict)] if p else []


def _jo_str(no, br, *, zero_is_main=False):
    """zero_is_main을 켜면 문자열 '0'을 포함한 영 가지번호도 본조로 읽는다."""
    if zero_is_main:
        br = int(br or 0)
    return f"제{int(no)}조" + (f"의{int(br)}" if br and br != "00" else "")


def _article_mentioned(line, norm):
    """부칙 줄이 이 조를 가리키는지 — '제87조'는 '제87조의2'와 구별."""
    line = re.sub(r"^\s*(?:부칙\s*)?제\d+조(?:의\d+)?\s*\([^)]*\)", "", line)
    line = re.sub(r"부칙\s*제\d+조(?:의\d+)?", "", line)
    # 다른 법령을 명시하여 인용한 조문은 이 법령의 조로 잡지 않는다.
    line = re.sub(r"「[^」]+」\s*(?:의\s*)?제\d+조(?:의\d+)?", "", line)
    if re.search(re.escape(norm) + r"(?!\s*의\s*\d|\d)", line):
        return True
    key = lambda value: tuple(map(int, re.findall(r"\d+", value)))
    for match in re.finditer(r"(제\d+조(?:의\d+)?)부터\s*(제\d+조(?:의\d+)?)까지", line):
        if key(match[1]) <= key(norm) <= key(match[2]):
            return True
    return False


def _kw_split(kw):
    words = re.findall(r"[가-힣A-Za-z0-9]+", kw)
    return list(dict.fromkeys(
        re.sub(r"(?<=[가-힣]{2})(?:으로|에서|에게|까지|부터|의|을|를|은|는|에)$", "", word)
        for word in words if word not in {"등", "및", "그", "대한", "관한"}
    ))


def _sentences_with_keywords(text, kw_words, max_chars=200):
    """키워드 단어가 모두 들어간 문장 1~2개(각 200자 이내)."""
    if not text or not kw_words:
        return []
    parts = re.split(r"\n+|(?<=。)|(?<=[^\d]\.)(?=\s|$)", text)
    sents = [part.strip() for part in parts if part.strip()]
    # 키워드 단어가 하나라도 포함된 문장 중, 많이 포함된 순서로 상위 2개
    scored_sents = []
    for s in sents:
        positions = [s.lower().find(w.lower()) for w in kw_words]
        hits = [pos for pos in positions if pos >= 0]
        if hits:
            start = max(0, min(min(hits) - max_chars // 3, len(s) - max_chars))
            scored_sents.append((len(hits), s[start:start + max_chars]))
    scored_sents.sort(key=lambda x: -x[0])
    return [s for _, s in scored_sents[:2]]


def _title_compress(s):
    """제목 정규화: 가운뎃점(ㆍ·)과 공백을 단어 구분자로 쓴 뒤,
    낱말 중 '등'·'등의'만 제거하고 이어 붙인다.

    예: '경정 등의 청구' → '경정청구', '가산세 감면 등' → '가산세감면',
         '사업자등록' → '사업자등록', '등기ㆍ등록 등' → '등기등록'
    """
    if not s:
        return ""
    # 가운뎃점을 공백으로 바꿔 단어 경계를 만든 뒤 분할
    s = s.replace("ㆍ", " ").replace("·", " ")
    words = s.split()
    words = [w for w in words if w not in ("등", "등의")]
    return "".join(words)


def _title_score(keyword, title, kw_words):
    if not title:
        return 0
    comp_kw = _title_compress(keyword)
    comp_title = _title_compress(title)
    tl = title.lower()
    if comp_kw and comp_title and comp_kw == comp_title:
        # 제목 압축형과 키워드 압축형이 완전히 같음 → 맨 위로 올리는 큰 가산점
        return 1000 + sum(title.count(w) for w in kw_words)
    if comp_kw and comp_title and comp_kw in comp_title:
        # 제목 압축형에 키워드 압축형이 들어 있음 → '모든 단어 있음'과 같게 취급
        return 100 + sum(title.count(w) for w in kw_words)
    if all(w.lower() in tl for w in kw_words):
        return 100 + sum(title.count(w) for w in kw_words)
    return sum(1 for w in kw_words if w.lower() in tl)


ARTICLE_RE = _ARTICLE_RE
as_list = _list
payload_units = _payload_units
jo_label = _jo_str
title_compress = _title_compress
title_score = _title_score


def _항_번호_파싱(s):
    """'①'·'1'·'제1항'·'2항' → '제N항'. N=1~20만 유효, 아니면 None."""
    if len(s) == 1 and hang_num(s):
        return f"제{hang_num(s)}항"
    m = re.match(r"^제(\d+)항", s)
    if m and 1 <= int(m.group(1)) <= 20:
        return f"제{m.group(1)}항"
    m = re.match(r"^(\d+)항", s)
    if m and 1 <= int(m.group(1)) <= 20:
        return f"제{m.group(1)}항"
    m = re.match(r"^(\d+)$", s)
    if m and 1 <= int(m.group(1)) <= 20:
        return f"제{m.group(1)}항"
    return None


def _호_문자열_파싱(s):
    """'2호'·'제2호' → '제2호'. 숫자+호, 없으면 None."""
    if not s:
        return None
    m = re.match(r"^제(\d+)호$", s)
    if m:
        return f"제{m.group(1)}호"
    m = re.match(r"^(\d+)호$", s)
    if m:
        return f"제{m.group(1)}호"
    return None


def _normalize_paragraph_spec(spec):
    """'①'·'1'·'제1항'·'②2호'·'제2항 제2호'·'제2항제2호'·'2,3' 등을 파싱.

    반환: (항번호_또는_None, 호번호_또는_None, 여러항목록_또는_None)
    - 항+호(P1): ("제2항", "제2호", None)
    - 단일 항(기존): ("제2항", None, None)
    - 여러 항(P3): (None, None, ["제2항", "제3항"])
    - 해석 불가(P5): (None, None, None)
    """
    if spec is None:
        return None, None, None
    s = str(spec).strip()
    if not s:
        return None, None, None

    paragraph_range = re.fullmatch(r"(?:제\s*)?(\d+)\s*항\s*(?:~|∼|-|부터)\s*(?:제\s*)?(\d+)\s*항(?:\s*까지)?", s)
    if paragraph_range:
        first, last = map(int, paragraph_range.groups())
        if 1 <= first <= last <= 20:
            return None, None, [f"제{n}항" for n in range(first, last + 1)]
        return None, None, None

    # 쉼표로 여러 항 구분 (P3)
    if "," in s:
        parts = [p.strip() for p in s.split(",")]
        parsed = []
        for p in parts:
            hn = _항_번호_파싱(p)
            if hn is None:
                return None, None, None
            parsed.append(hn)
        return None, None, parsed

    # P1 우선: 원문자 + 호 패턴 ("②2호", "②제2호")
    m = re.match(r"^([①-⑳])(.*)$", s)
    if m:
        hang = f"제{hang_num(m.group(1))}항"
        ho = _호_문자열_파싱(m.group(2).strip())
        if ho:
            return hang, ho, None
        return hang, None, None

    # 단일 항 파싱 (원문자 단독, "제N항", "N항", "N")
    hang = _항_번호_파싱(s)
    if hang is None:
        return None, None, None

    # 항 뒤의 호 파싱 ("제N항 제M호", "제N항제M호", "N항 M호")
    ho = _호_뒤_파싱(s, hang)
    if ho:
        return hang, ho, None

    return hang, None, None


_HO_ONE = re.compile(r"^제?\s*(\d+)(?:\s*의\s*(\d+))?\s*(호)?(?:\s*의\s*(\d+))?$")
def _호_하나(s):
    """'5'·'5호'·'제5호'·'9의2'·'제9호의2' → ((9, 2), 호 표시 여부). 못 읽으면 None."""
    m = _HO_ONE.match(s.strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2) or m.group(4) or 0)), bool(m.group(3))


def _호_목록_파싱(spec):
    """호 여러 개·구간 지정을 읽는다(실사용 점검 #110). '5호,6호'·'5,6호'·'5~6호'·'①5호,6호'·'제1항 제5호~제6호'.

    반환: (항 또는 None, [("하나", (n, b)) | ("구간", (n, b), (n, b))]) — 호 지정 형식이 아니면 None.
    '2,3'처럼 '호'가 하나도 없으면 여러 항 지정이므로 None.
    """
    s = str(spec or "").strip()
    if "호" not in s:
        return None
    hang, rest = None, s
    m = re.match(r"^([①-⑳])\s*(.*)$", s) or re.match(r"^제?\s*(\d+)\s*항\s*(.*)$", s)
    if m:
        g = m.group(1)
        hang = f"제{hang_num(g) or int(g)}항"
        rest = m.group(2)
    items, marked = [], False
    for part in re.split(r"\s*(?:,|ㆍ|·|、|/|및)\s*", rest.strip()):
        if not part:
            continue
        ends = re.split(r"\s*(?:~|∼|-|부터)\s*", re.sub(r"\s*까지$", "", part))
        if len(ends) == 1:
            one = _호_하나(ends[0])
            if not one:
                return None
            items.append(("하나", one[0])); marked |= one[1]
        elif len(ends) == 2:
            a, b = _호_하나(ends[0]), _호_하나(ends[1])
            if not (a and b):
                return None
            items.append(("구간", a[0], b[0])); marked |= a[1] or b[1]
        else:
            return None
    if not items or not marked:
        return None
    return hang, items


def _호_목록_선택(para_text, items):
    """항 텍스트에서 items에 해당하는 호 tuple 목록(본문 순서)과 없는 호 라벨 목록."""
    have = [_ho_tuple(h) for h in _항_내_호_목록(para_text)]
    pick, missing = [], []
    for it in items:
        if it[0] == "하나":
            if it[1] in have:
                pick.append(it[1])
            else:
                missing.append(_ho_label(*it[1]))
        else:
            lo, hi = it[1], it[2]
            got = [t for t in have if lo <= t <= hi]
            if not got:
                missing.append(f"{_ho_label(*lo)}~{_ho_label(*hi)}")
            pick += got
    seen = set()
    pick = [t for t in have if t in pick and not (t in seen or seen.add(t))]
    return pick, missing


def _호_목록_본문(body, paragraph, spec):
    """호 목록 지정(spec = _호_목록_파싱 결과)으로 본문을 고른다. 반환: dict(본문, 반환 범위, 안내?) 또는 None(항·호를 못 찾음)."""
    hang, items = spec
    _, paragraphs = _split_paragraphs(body)
    note = ""
    if not paragraphs:                                   # 항 없이 호만 있는 조문
        cands = [("", _split_article_title(body)[1])]
    elif hang:
        cands = [(hn, pt) for hn, pt in paragraphs if hn == hang]
    else:
        # 항을 주지 않으면 제1항의 호로 본다. 제1항에 그 호가 없으면 그 호가 있는 첫 항
        cands = sorted(paragraphs, key=lambda x: x[0] != "제1항")
    for hn, pt in cands:
        pick, missing = _호_목록_선택(pt, items)
        if not pick:
            continue
        if paragraphs and not hang:
            note = f"항을 지정하지 않아 {hn}의 호로 봄 — 다른 항이면 '제2항 5호,6호'처럼 항을 함께 지정"
        if missing:
            note = (note + ". " if note else "") + f"{', '.join(missing)}가 {hn or '이 조'}에 없음 — 호 목록: {', '.join(_항_내_호_목록(pt))}"
        head = re.sub(r"<개정[^>]*>|<개정\b|<신설[^>]*>|<신설\b", "", pt.split("\n")[0]).strip() if hn else ""
        parts = [head] if head else []
        parts += [_추출_호_본문(pt, _ho_label(*t)) or "" for t in pick]
        out = {"본문": "\n".join(p for p in parts if p),
               "반환 범위": (f"{hn} " if hn else "") + ", ".join(_ho_label(*t) for t in pick)}
        if note:
            out["안내"] = note
        return out
    return None


def _호_뒤_파싱(전체_입력, 항_번호):
    """항 번호 뒤의 호 부분을 추출. '②2호'·'제2항 제2호' 등에서 '제N호' 반환."""
    # 1. 입력이 원문자(①~⑳)로 시작하면 그 원문자 뒤 추출
    if 전체_입력 and hang_num(전체_입력):
        m = re.match(rf"^{re.escape(전체_입력[0])}(.*)$", 전체_입력)
        if m:
            return _호_문자열_파싱(m.group(1).strip())
    # 2. '제N항'·'N항' 형태 뒤 추출
    항_숫자 = re.sub(r"\D", "", 항_번호)  # "제2항" → "2"
    m = re.match(rf"^(?:제\s*)?{항_숫자}항\s*(.*)$", 전체_입력)
    if m:
        return _호_문자열_파싱(m.group(1).strip())
    return None


_ARTICLE_TITLE_RE = re.compile(r"^(제\d+조(?:의\d+)?)\s*\(")
# 줄 맨 앞 원문자(①~⑳)로 항 경계를 찾는 공용 정규식
_PARA_START = re.compile(r"^[ \t]*([①-⑳])")
def _split_paragraphs(body):
    """본문(항 부분만)에서 조 제목 분리 후 항 경계 원문자 기준으로 항 텍스트를 추출.

    반환: (조_제목_줄, [(항_번호, 항_텍스트_strip), ...])
    항 마커가 하나도 없으면 빈 리스트.
    조 제목 줄이 없으면 빈 문자열.
    """
    jo_head, para_body = _split_article_title(body)
    if not para_body:
        return jo_head, []
    lines = para_body.split("\n")
    paragraphs = []  # [(hang_no, start_line_idx), ...]
    current_no = None
    current_start = None
    for i, ln in enumerate(lines):
        m = _PARA_START.match(ln)
        if m:
            no = hang_num(m.group(1))
            if no:
                if current_no is not None:
                    paragraphs.append((current_no, current_start))
                current_no = f"제{no}항"
                current_start = i
    if current_no is not None:
        paragraphs.append((current_no, current_start))

    out = []
    for idx, (hang_no, start) in enumerate(paragraphs):
        end = paragraphs[idx + 1][1] if idx + 1 < len(paragraphs) else len(lines)
        chunk = "\n".join(lines[start:end]).strip()
        out.append((hang_no, chunk))
    return jo_head, out


def _split_article_title(body):
    """본문에서 조 제목 줄과 항 텍스트를 분리.

    반환: (조_제목_줄, 항_텍스트)
    조 제목이 없으면 ("", body)를 반환.
    """
    if not body:
        return "", ""
    lines = body.split("\n")
    if not lines:
        return "", ""
    first = lines[0].strip()
    if _ARTICLE_TITLE_RE.match(first):
        jo_line = lines[0]
        body_lines = lines[1:]
        # DRF 응답에서 조 제목 라인에 붙는 개정/신설 태그 제거
        jo_clean = re.sub(r"<개정[^>]*>|<개정\b|<신설[^>]*>|<신설\b", "", jo_line).strip()
        return jo_clean, "\n".join(body_lines)
    return "", body


def _추출_호_본문(para_text, ho):
    """항 텍스트 내에서 ho(예: '제2호')에 해당하는 호 본문(호 줄 + 목·가·나 포함) 추출.
    호 줄은 줄 맨 앞 'N.' (숫자+점). 다음 호(N. 다른 숫자) 직전까지."""
    ho_no = _ho_tuple(ho)
    if not ho_no:
        return None
    lines = para_text.split("\n")
    out = []
    found = False
    for ln in lines:
        t = ln.lstrip()
        # 첫 줄의 항 마커(원문자)는 건너뛰고, 그 이후 원문자는 다음 항 경계로 처리
        if not found and re.match(r"^[①-⑳]\s*", t):
            continue
        if re.match(r"^[①-⑳]", t):            # 다음 항 경계
            break
        m = _HO_LINE.match(t)
        if m:
            if found:
                break                         # 다음 호(9의2 포함) → 종료
            if (int(m.group(1)), int(m.group(2) or 0)) == ho_no:
                found = True
                out.append(ln)
            continue
        if found:
            out.append(ln)                    # 목·이어지는 줄
    return "\n".join(out) if out else None


def _항_내_호_목록(para_text):
    """항 텍스트에서 호 번호 목록(줄 맨 앞 'N.' 형태) 추출."""
    lines = para_text.split("\n")
    hos = []
    for ln in lines:
        t = ln.lstrip()
        # 첫 줄의 항 마커(원문자)는 건너뛰기
        if not hos and re.match(r"^[①-⑳]\s*", t):
            continue
        if re.match(r"^[①-⑳]", t):
            break
        m = _HO_LINE.match(t)
        if m:
            hos.append(m.group(1) + (f"의{m.group(2)}" if m.group(2) else ""))
    return hos


def _ho_label(no, branch=None):
    return f"제{int(no)}호" + (f"의{int(branch)}" if branch else "")


def _ho_tuple(s):
    """'제9호의2'·'9의2'·'제9호'·'9' → (9, 2)·(9, 0). 못 읽으면 None."""
    m = re.search(r"(\d+)\s*(?:호)?\s*(?:의\s*(\d+))?", s or "")
    return (int(m.group(1)), int(m.group(2) or 0)) if m else None


_HO_LINE = re.compile(r"^(\d+)(?:의(\d+))?\.")   # 줄 맨 앞 호 표시: '9.'·'9의2.'


def _parse_paragraphs(body):
    """본문을 줄 맨 앞 원문자(①~⑳) 기준 항으로 분할.

    반환: [{"항 번호": "제N항", "첫 문장": <항 기호 뒤 첫 줄, 최대 80자>, "길이": <항 텍스트 길이>}, ...]
    줄 맨 앞 항 기호가 하나도 없으면 빈 리스트.
    조 제목 줄은 어느 항에도 속하지 않으며, 항 텍스트 길이에도 포함되지 않는다.
    """
    if not body:
        return []
    _, paragraphs = _split_paragraphs(body)
    if not paragraphs:
        return []

    out = []
    for hang_no, para_text in paragraphs:
        first_line = para_text.split("\n")[0].lstrip()
        fm = re.match(r"^[ \t]*[①-⑳]\s*", first_line)
        text_after = first_line[fm.end():] if fm else first_line
        first_sentence = text_after.strip()[:80]
        out.append({"항 번호": hang_no, "첫 문장": first_sentence, "길이": len(para_text)})
    return out


def _pick_paragraph(body, paragraph_spec):
    """paragraph_spec에 해당하는 항 본문 반환(줄 맨 앞 원문자 기준, 길이 제한 없음).

    P1(항+호): 해당 항 내 특정 호부터 다음 호 직전까지(가·나·다 목 포함).
    P3(여러 항): 지정한 항들을 원래 순서대로 이어 붙임.
    단일 항(기존): 해당 항 전체.
    없으면 None."""
    if not body or not paragraph_spec:
        return None
    hang, ho, multi = _normalize_paragraph_spec(paragraph_spec)
    if hang is None and ho is None and multi is None:
        return None
    _, paragraphs = _split_paragraphs(body)
    if not paragraphs:
        if ho and hang in (None, "제1항"):
            return _추출_호_본문(body, ho) or None
        return None

    # P3: 여러 항 — 지정한 항들을 순서대로 이어서 반환
    if multi is not None:
        chunks = []
        for h in multi:
            for hn, pt in paragraphs:
                if hn == h:
                    if pt:
                        chunks.append(pt)
                    break
        if chunks:
            return "\n".join(chunks)
        return None

    # P1: 항+호 — 항 머리말(개정 태그 제거) + 해당 호 본문 추출
    if ho is not None:
        for hn, para_text in paragraphs:
            if hn == hang:
                ho_body = _추출_호_본문(para_text, ho)
                if ho_body:
                    lines = para_text.split("\n")
                    head_line = lines[0].strip() if lines else ""
                    head_clean = re.sub(r"<개정[^>]*>|<개정\b|<신설[^>]*>|<신설\b", "", head_line).strip()
                    if head_clean:
                        return head_clean + "\n" + ho_body
                    return ho_body
                return None  # 호를 못 찾았으면 None → _article_body_with_scope에서 P4 처리
        return None

    # 단일 항(기존)
    for hang_no, para_text in paragraphs:
        if hang_no == hang:
            return para_text if para_text else None
    return None


def _항_범위(raw_paragraphs, suffix="전문"):
    """포함된 항 범위 문자열. 하나뿐이면 '제N항 전문', 여러 개면 '제N항~제M항 전문'.
    생략 항 표시에도 같은 방식으로 쓴다( suffix='생략' )."""
    first = raw_paragraphs[0][0]
    last = raw_paragraphs[-1][0]
    if first == last:
        return f"{first} {suffix}"
    return f"{first}~{last} {suffix}"


def _apply_long_article_logic(a, body, limit, prefix=""):
    """조문이 limit자 초과일 때 항 단위 절단, 생략된 항 표시, 반환 범위를 돌려준 내용대로 a에 반영한다.

    짧은 조문은 아무 역할도 하지 않는다.
    prefix: paragraph를 못 찾은 경우 안내 앞에 붙일 문구.
    """
    if len(body) <= limit:
        return
    jo_head, raw_paragraphs = _split_paragraphs(body)
    paragraphs = _parse_paragraphs(body)
    truncated, cut_hang, omitted = _build_truncated_body(jo_head, body, raw_paragraphs, limit)
    a["본문"] = truncated
    a["항 목록"] = paragraphs
    if not paragraphs:
        a["호 목록"] = _항_내_호_목록(body)
    if cut_hang:
        a["잘린 항"] = cut_hang
    if omitted:
        a["생략된 항"] = omitted
    base = "keyword 또는 paragraph로 필요한 항만 조회하세요."
    if omitted:
        omitted_str = f"{omitted[0]}~{omitted[-1]}"
        a["안내"] = prefix + base + f" 생략된 항: {omitted_str}"
    else:
        a["안내"] = prefix + base

    # 반환 범위: 실제로 돌려준 항·본문 범위
    if not raw_paragraphs:
        # 항 기호 없는 긴 본문: 잘라낸 앞부분 글자 수 + 항 목록
        a["반환 범위"] = f"앞 {len(truncated):,}자(전체 {len(body):,}자) + 항 목록"
    else:
        # 항 기호 있음: 포함된 항 범위 + (잘린 항) + (생략된 항) + 항 목록
        if omitted:
            first_omitted = omitted[0]
            omitted_idx = next(i for i, (hn, _) in enumerate(raw_paragraphs) if hn == first_omitted)

        if cut_hang:
            cut_idx = next(i for i, (hn, _) in enumerate(raw_paragraphs) if hn == cut_hang)
            if cut_idx == 0:
                included = f"{raw_paragraphs[0][0]} 일부(잘림)"
            else:
                included = _항_범위(raw_paragraphs[:cut_idx])
        elif omitted:
            if omitted_idx >= 0:
                included = _항_범위(raw_paragraphs[:omitted_idx])
            else:
                included = ""
        else:
            included = _항_범위(raw_paragraphs)

        parts = [included] if included else []
        if omitted:
            parts.append(_항_범위(raw_paragraphs[omitted_idx:], suffix="생략"))
        parts.append("항 목록")
        if len(parts) > 1:
            a["반환 범위"] = " — ".join(parts[:-1]) + " + " + parts[-1]
        else:
            a["반환 범위"] = parts[0]


def _cut_at_line_break(text, limit):
    """text를 limit자 안에서 마지막 줄바꿈 앞까지 자름. 줄바꿈이 없으면 limit자에서 자름."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    last_nl = head.rfind("\n")
    if last_nl >= 0:
        return text[:last_nl]
    return text[:limit]


def _build_truncated_body(jo_head, body, paragraphs, limit):
    """조 제목 + 항들을 순서대로 이어붙이되 limit자 이하가 되는 데까지 포함.

    반환: (본문, 잘린_항_or_None, 생략된_항_목록)
    - 항 기호 없는 긴 본문: limit자 안에서 마지막 줄바꿈 앞까지 자름
    - 첫 항만으로도 limit 초과: 조 제목 + 첫 항을 limit 안에서 마지막 줄바꿈 앞까지, 잘린_항="제1항"
    paragraphs: _split_paragraphs가 반환한 [(항_번호, 항_텍스트), ...] 리스트.
    """
    if not paragraphs:
        # 항 기호 없는 본문: 조 제목 + 본문 전체를 limit 안에서 마지막 줄바꿈 앞까지
        _, para_text = _split_article_title(body)
        full = jo_head + ("\n" + para_text if para_text else "")
        return _cut_at_line_break(full, limit), None, []

    # 조 제목 + 항 순서대로 이어붙이기 (항 텍스트는 이미 _split_paragraphs에서 추출됨)
    accumulated = jo_head if jo_head else ""
    for idx, (hang_label, para_text) in enumerate(paragraphs):
        if not para_text:
            para_text = ""
        sep = "\n" if accumulated else ""
        candidate = accumulated + sep + para_text
        if len(candidate) <= limit:
            accumulated = candidate
        else:
            # 이 항에서 초과
            if idx == 0:
                # 첫 항만으로도 초과: 조 제목 + 첫 항을 limit 안에서 마지막 줄바꿈 앞까지
                truncated = _cut_at_line_break(candidate, limit)
                omitted = [paragraphs[i][0] for i in range(1, len(paragraphs))]
                return truncated, hang_label, omitted
            else:
                # 이미 포함된 항들까지만. 생략된 항 시작점 = idx
                omitted = [paragraphs[i][0] for i in range(idx, len(paragraphs))]
                return accumulated, None, omitted

    return accumulated, None, []


# ── law_article 키워드 필터: 호·목 단위 (SPEC t5b) ──────────────────────────────

_HO_HOL = re.compile(r"제(\d+)호(?:의(\d+))?")          # 제1호, 제9호의2 …
_HO_NUM = re.compile(r"^\s*(\d{1,2})(?:의(\d+))?[\.\)]")   # 1. …, 2) …, 9의2. (호 번호는 1~2자리, 가지 번호 '의N')
_MOK = re.compile(r"(?:^|\s)[가-힣]\.|\([가-힣]+\)")  # (가), (나) …, 가. 나. … (문장 말미 "다." 오인 방지)
# 항 블록 내 호 마커 탐색용: 줄 시작(\n 뒤) 위치의 호 마커만 인식.
# 항 머리말 내 "제1호에 해당하는" 같은 문장 내 제N호를 호 마커로 오인하지 않도록,
# 호 마커는 반드시 \n 뒤에 있는 것으로 제한 (블록 시작 위치 제외).
# '9의2.'처럼 가지 번호가 붙은 호도 호 경계다 — 빠지면 9의2호 문장이 9호에 묶여 '제9호'로 표시됐다(점검 #65·#67).
_HO_MARKER_IN_BLOCK = re.compile(r"\n\s*(?:제\d+호(?:의\d+)?|\d{1,2}(?:의\d+)?\.)")
def _호_목_분할(body):
    """본문을 항 → 호 → 목 트리 리스트로 분할.

    반환: [{"항": "제1항", "항_머리말": "…", "호": [{"호": "제1호", "목": ["가.", "나."], "본문": "…"}]}]
    항 표시가 없으면 전체를 하나의 항으로, 호 표시만 있으면 그 호들로 분할.
    항 마커는 줄 맨 앞 동그라미 숫자(①~⑳)를 쓴다(줄 맨 앞 표시가 없을 때만 문장 안 ①~⑩). 텍스트 "제1항"은
    문장 내 참조일 수 있어 항 마커로 사용하지 않는다(중복 필터링 불필요).
    ⑪ 이후 항이 ⑩에 묶여 '제10항'으로 표시되지 않게 줄 맨 앞 ⑪~⑳도 항 경계로 본다.
    """
    if not body:
        return []
    ant = [re.compile(r"[①-⑳]").search(body, m.start(1)) for m in re.finditer(r"(?m)^[ \t]*([①-⑳])", body)] \
        or list(re.finditer(r"[①-⑩]", body))
    if not ant:
        return [_항_블록(body, None)]
    out = []
    for idx, m in enumerate(ant):
        start = m.start()
        end = ant[idx + 1].start() if idx + 1 < len(ant) else len(body)
        block = body[start:end].strip()
        if block:
            norm = _항_번호_파싱(m.group(0))
            out.append(_항_블록(block, norm))
    return out


def _항_블록(block, 항_norm):
    """하나의 항 블록을 호·목으로 분할.

    반환: {"항": …, "항_머리말": …, "호": […]}
    항_머리말은 항 마커 뒤 첫 호 마커 앞까지의 텍스트(항의 도입부).
    개정 태그(<개정 …>) 내 날짜 숫자(예: 2019.12.31)가 호 마커로 오인되지 않도록
    호 마커 탐색 전에 개정 태그를 제거한다.
    호 마커는 \n 뒤에만 있는 것으로 제한하여 항 머리말 내 제N호를 오인하지 않는다.
    """
    # 개정 태그 제거 (호 마커 탐색용 별도 문자열)
    block_for_ho = re.sub(r"<개정[^>]*>|<개정\b[^>]*>", "", block)
    hos = list(re.finditer(_HO_MARKER_IN_BLOCK, block_for_ho))
    if not hos:
        return {"항": 항_norm or "전체", "항_머리말": block.strip(), "호": [{"호": None, "목": [], "본문": block.strip()}]}
    # 첫 호 마커 앞의 텍스트를 항_머리말로 보존 (원문 기준).
    first_ho_match = hos[0]
    항_머리말 = block[:first_ho_match.start()].strip()
    out = []
    for idx, m in enumerate(hos):
        # 호 마커 매치: \n\s*(제\d+호|\d{1,2}[\.\)])
        # 매치 그룹에서 호 번호 추출
        full_match = m.group(0)
        # 호 마커 부분 추출 (첫 줄바꿈 제외)
        ho_marker = full_match.strip()  # "\n1." → "1."
        # 호 라벨 파싱
        gm = _HO_HOL.match(ho_marker)
        gn = _HO_NUM.match(ho_marker)
        if gm:
            ho_label = _ho_label(gm.group(1), gm.group(2))
        elif gn:
            ho_label = _ho_label(gn.group(1), gn.group(2))
        else:
            ho_label = None
        # 호 내용 시작 위치: 매치 끝 위치 (호 마커 직후)
        body_start = m.end()
        # 다음 호 마커까지의 텍스트
        end = hos[idx + 1].start() if idx + 1 < len(hos) else len(block_for_ho)
        chunk = block_for_ho[body_start:end].strip()
        mok_seq = [m2.group() for m2 in _MOK.finditer(chunk)]
        out.append({"호": ho_label, "목": mok_seq, "본문": chunk})
    merged = []
    for b in out:
        if b["호"] is None and not merged:
            merged.append({"호": None, "목": b["목"], "본문": b["본문"]})
        else:
            merged.append(b)
    return {"항": 항_norm or "전체", "항_머리말": 항_머리말, "호": merged}


_AMEND_TAG = re.compile(r"<(?:개정|신설|전문개정|본조신설|타법개정|제목개정)[^>]*>")
def _kw_norm(s):
    """keyword 대조용 정규화 — 개정·신설 표시 제거, 공백 무시, 가운뎃점 통일, 소문자(실사용 점검 #92)."""
    s = _AMEND_TAG.sub("", s or "")
    s = re.sub(r"[·•‧∙]", "ㆍ", s)
    return re.sub(r"\s+", "", s).lower()


def _ho_runs(labels, all_labels):
    """같은 항의 호 라벨 목록을 연속 구간으로 묶는다. ['제1호','제2호','제3호'] → ['제1호~제3호']."""
    pos = {h: i for i, h in enumerate(all_labels)}
    runs, cur = [], []
    for h in labels:
        if cur and pos.get(h, -9) == pos.get(cur[-1], -9) + 1:
            cur.append(h)
        else:
            if cur: runs.append(cur)
            cur = [h]
    if cur: runs.append(cur)
    return [r[0] if len(r) == 1 else f"{r[0]}~{r[-1]}" for r in runs]


_MOK_LINE = re.compile(r"^\s*([가-하])\.\s")
def _mok_suffix(ho_body, kwn):
    """호 본문에서 keyword가 목(가.·나.) 줄에만 있으면 ' 아목'·' 가목·아목'을 돌려준다(2026-11-18).
    호 머리 줄에 있거나 줄 단위로 못 찾으면 ''(호까지만 표시). 목 아래 세목('1)')은 그 목에 속한다."""
    cur, moks, head_hit = None, [], False
    for ln in ho_body.split("\n"):
        m = _MOK_LINE.match(ln)
        if m: cur = m.group(1)
        if kwn in _kw_norm(ln):
            if cur is None: head_hit = True
            elif cur not in moks: moks.append(cur)
    if head_hit or not moks: return ""
    return " " + "·".join(m + "목" for m in moks)


def _keyword_scope(body, keyword, jo_label=""):
    """keyword가 든 항 머리말(각 호 외의 부분)·호·호 없는 항을 찾아 (본문, 일치_위치, 맥락_위치)를 돌려준다. 없으면 None.

    - 항 머리말에 keyword가 있으면 '제N항 각 호 외의 부분'으로 일치 표시(실사용 점검 #92 — 머리말을 안 봐서 '일치 없음'이던 문제).
    - 그 머리말이 "다음 각 호"로 이어지면 그 항의 호 전부를 함께 붙이되, keyword가 없는 호는 '맥락_위치'로 따로 적는다(#100).
    - 대조는 공백·개정 표시를 무시한다.
    """
    kwn = _kw_norm(keyword)
    if not body or not kwn:
        return None
    first_line = body.split("\n")[0].strip()
    jo_head = re.sub(r"<개정[^>]*>|<개정\b", "", first_line).strip()
    match_locs, ctx_locs, chunks = [], [], []
    for ant in _호_목_분할(body):
        disp = jo_label if ant["항"] == "전체" else ant["항"]
        head = ant.get("항_머리말", "")
        hos = [h for h in ant["호"] if h["본문"]]
        has_ho = any(h["호"] for h in hos)
        head_hit = has_ho and kwn in _kw_norm(head)
        with_all = head_hit and "각호" in _kw_norm(head)
        if head_hit:
            match_locs.append(f"{disp} 각 호 외의 부분" if disp else "각 호 외의 부분")
        lines, ctx = [], []
        for h in hos:
            hb = h["본문"]
            if not h["호"]:
                if kwn in _kw_norm(hb):          # 호 없는 항 — 본문이 곧 항 전체
                    match_locs.append(disp or "전체")
                    lines.append(hb)
                continue
            hit = kwn in _kw_norm(hb)
            if hit or with_all:
                n, b = _ho_tuple(h["호"])
                lines.append(f"{n}{'의' + str(b) if b else ''}. {hb}")
                if hit:
                    match_locs.append(f"{disp} {h['호']}{_mok_suffix(hb, kwn)}".strip())
                else:
                    ctx.append(h["호"])
        if not (head_hit or lines):
            continue
        if has_ho:
            항_head = re.sub(r"<개정[^>]*>|<개정\b", "", head).strip()
            if 항_head and 항_head != jo_head:
                chunks.append(항_head)
        chunks.extend(lines)
        all_hos = [h["호"] for h in hos if h["호"]]
        ctx_locs += [f"{disp} {r}".strip() for r in _ho_runs(ctx, all_hos)]
    if not match_locs:
        return None
    return jo_head + "\n" + "\n".join(chunks), match_locs, ctx_locs


def _호_목_맥락_분할(body):
    """호 본문 + 항/호 머리말(한 줄 요약) 정보를 함께 반환.

    반환: [{"항": …, "항_머리말": …, "호": …, "호_머리말": …, "본문": …}]
    - 항 마커가 없는 호-only 구조에서는 항_머리말을 비운다(호 간 중복 방지).
    - 각 항의 항_머리말은 `_호_목_분할`이 보존한 실제 항 머리말(항 마커 뒤 첫 호 앞 텍스트)을 사용한다.
      호-only 구조에서는 항 마커 없이 호들만 있으므로 항_머리말을 ""로 둔다.
    """
    tree = _호_목_분할(body)
    # 항 마커가 하나도 없는 호-only 구조 → 항_머리말 사용 안 함
    no_ant_markers = bool(tree) and tree[0]["항"] == "전체"
    out = []
    for ant in tree:
        항_label = ant["항"]
        if no_ant_markers:
            head = ""
        else:
            # `_호_목_분할` → `_항_블록`이 보존한 실제 항 머리말 사용
            head = ant.get("항_머리말", "")
        for ho in ant["호"]:
            hb = ho["본문"]
            hfirst = hb.split("\n")[0].strip()[:80] if hb else ""
            out.append({"항": 항_label, "항_머리말": head, "호": ho["호"],
                        "호_머리말": hfirst, "본문": hb})
    return out
